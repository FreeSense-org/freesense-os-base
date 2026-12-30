#!/usr/bin/env python3
"""Resolve immutable inputs and decide whether one build-runner job is required."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_platform import image_profile, load_policy, manifest_name, pin_target, release_profiles, target
from multiarch_pin import mirror_for, source_archive
import release_lock


ROOT = Path(__file__).resolve().parents[1]
SHA = re.compile(r"^[0-9a-f]{40}$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")
USER_AGENT = "FreeSense-build/1"
OPTIONAL_PACKAGE_CONFIG_PATHS = (
    "tools/conf/pfPorts/make.conf",
)
# Top-level entries a build never reads, per source repository. A component
# names the content of everything else rather than the commit, so a commit that
# only touches these reuses the stored result. Anything added later counts
# until it is listed here.
SOURCE_UNREAD = {
    # LICENSE is embedded in packages by builder_common.sh, so it is read.
    "FreeSense-org/freesense": (".editorconfig", ".github", "BOOTSTRAP.md", "README.md",
                                "rector.php", "tests"),
    "FreeSense-org/freesense-system-ports": (".github", "README.md", "tests"),
    # tools/ and policy/ serve the repository's own CI audits only.
    "FreeSense-org/freesense-packages": (".github", "README.md", "docs", "policy", "tools"),
}
SOURCE_TREE_CACHE = Path(tempfile.gettempdir()) / "freesense-source-trees"
SOURCE_URL = "https://github.com/{repository}.git"
SEMVER = re.compile(r"^([0-9]+)\.([0-9]+)\.([0-9]+)$")
TRAIN = re.compile(r"^[0-9]+\.[0-9]+$")


def mirror_train_for(kind: str, policy_train: str, closure_train: str) -> str:
    """The train whose mirror a plan builds against.

    An image plan has no release lock, so the policy names Development's train.
    It follows the selected System instead, which was built from its own
    train's mirror.
    """
    if kind in {"iso", "cloud", "appliance"} and closure_train:
        return closure_train
    return policy_train


def release_policy(policy: dict, channel: str, version: str) -> tuple[str, str]:
    configured = policy.get("release")
    if not isinstance(configured, dict):
        raise SystemExit("build policy has no release policy")
    match = SEMVER.fullmatch(version) if isinstance(version, str) else None
    if match is None:
        raise SystemExit("release version must be semantic X.Y.Z")
    train = f"{match.group(1)}.{match.group(2)}"
    key = "stable_train" if channel == "stable" else "development_train"
    expected = configured.get(key)
    if not isinstance(expected, str) or not TRAIN.fullmatch(expected):
        raise SystemExit(f"build policy has an invalid {key}")
    if train != expected:
        raise SystemExit(f"{channel} release {version} does not match configured train {expected}")
    lifecycle = configured.get(
        "stable_lifecycle" if channel == "stable" else "development_lifecycle"
    )
    expected_lifecycle = "supported" if channel == "stable" else "experimental"
    if lifecycle != expected_lifecycle:
        raise SystemExit(f"{channel} release lifecycle must be {expected_lifecycle}")
    return train, lifecycle


def remote_sha(repository: str, branch: str = "main") -> str:
    output = subprocess.check_output(
        ["git", "ls-remote", f"https://github.com/{repository}.git", f"refs/heads/{branch}"],
        text=True,
    ).strip()
    value = output.split()[0] if output else ""
    if not SHA.fullmatch(value):
        raise SystemExit(f"could not resolve {repository}@{branch}")
    return value


def remote_recipe_digest(repository: str, commit: str, paths: tuple[str, ...]) -> str:
    if not SHA.fullmatch(commit):
        raise SystemExit("remote recipe commit must be a full Git commit")
    digest = hashlib.sha256()
    for path in sorted(paths):
        if not path or path.startswith("/") or ".." in Path(path).parts:
            raise SystemExit("remote recipe path is invalid")
        url = f"https://raw.githubusercontent.com/{repository}/{commit}/{path}"
        request = urllib.request.Request(
            url,
            headers={"Accept": "application/octet-stream", "User-Agent": USER_AGENT},
        )
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                data = response.read()
        except urllib.error.HTTPError as error:
            raise SystemExit(
                f"remote recipe fetch failed for {path} with HTTP {error.code}"
            ) from error
        except (OSError, urllib.error.URLError) as error:
            raise SystemExit(f"remote recipe fetch failed for {path}: {error}") from error
        relative = path.encode()
        digest.update(len(relative).to_bytes(4, "big"))
        digest.update(relative)
        digest.update(len(data).to_bytes(8, "big"))
        digest.update(data)
    return digest.hexdigest()


def source_tree_entries(repository: str, commit: str) -> list[list[str]]:
    """Top-level (name, type, object id) of one commit, fetched without blobs."""
    if not SHA.fullmatch(commit):
        raise SystemExit(f"{repository} source identity needs a full Git commit")
    cache = SOURCE_TREE_CACHE / repository.replace("/", "_")
    if not (cache / "HEAD").is_file():
        cache.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", "-q", "--bare", str(cache)], check=True)
    present = subprocess.run(["git", "-C", str(cache), "cat-file", "-e", f"{commit}^{{tree}}"],
                             capture_output=True).returncode == 0
    if not present:
        subprocess.run(["git", "-C", str(cache), "fetch", "-q", "--depth", "1", "--filter=blob:none",
                        SOURCE_URL.format(repository=repository), commit], check=True)
    listing = subprocess.check_output(["git", "-C", str(cache), "ls-tree", "--full-tree", commit],
                                      text=True)
    entries = []
    for line in listing.splitlines():
        meta, name = line.split("\t", 1)
        mode, kind, oid = meta.split()
        entries.append([name, mode, kind, oid])
    if not entries:
        raise SystemExit(f"{repository}@{commit} has an empty tree")
    return entries


def source_tree_digest(repository: str, commit: str) -> str:
    """Identity of what a build reads from one repository at one commit.

    Git object ids are content hashes, so an entry whose content did not change
    keeps its id across commits.
    """
    unread = set(SOURCE_UNREAD[repository])
    read = [entry for entry in source_tree_entries(repository, commit) if entry[0] not in unread]
    return fingerprint({"schema": 1, "kind": "source-tree", "repository": repository, "entries": read})


def recipe_digest(paths: list[Path]) -> str:
    digest = hashlib.sha256()
    for path in sorted(paths):
        relative = path.relative_to(ROOT).as_posix().encode()
        digest.update(len(relative).to_bytes(4, "big"))
        digest.update(relative)
        data = path.read_bytes()
        digest.update(len(data).to_bytes(8, "big"))
        digest.update(data)
    return digest.hexdigest()


def fingerprint(value: dict[str, object]) -> str:
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(canonical).hexdigest()


def release_artifact_fingerprint(kind: str, repository_closure: dict,
                                 profile: dict, recipe: str, **specific: object) -> str:
    """Fingerprint one image without coupling it to sibling release artifacts."""
    return fingerprint({
        "schema": 1, "kind": kind, "repository_closure": repository_closure,
        "profile": profile, "recipe": recipe, **specific,
    })


def validate_bootstrap_snapshot(lock: dict, pinned_osversion: int) -> None:
    bootstrap = lock.get("bootstrap_snapshot")
    if bootstrap is None:
        return
    bootstrap_osversion = bootstrap.get("osversion") if isinstance(bootstrap, dict) else None
    bootstrap_commit = bootstrap.get("commit", "") if isinstance(bootstrap, dict) else ""
    if (
        not isinstance(bootstrap_osversion, int)
        or not SHA.fullmatch(bootstrap_commit)
        or pinned_osversion < bootstrap_osversion
        or pinned_osversion - bootstrap_osversion > 1
    ):
        raise SystemExit("FreeBSD bootstrap snapshot is not compatible with pinned source")


def validate_target_bootstrap(
    target_pin: dict, bootstrap_osversion: int | None, pinned_osversion: int
) -> None:
    jail_osversion = target_pin.get("jail_seed", {}).get("osversion")
    catalog_osversion = target_pin.get("package_catalog", {}).get("osversion")
    # These fields were added to v3 pins when source and weekly bootstrap
    # revisions first diverged. Preserve compatibility with earlier v3 locks.
    if jail_osversion is None and catalog_osversion is None:
        return
    if (
        not isinstance(bootstrap_osversion, int)
        or not isinstance(jail_osversion, int)
        or not isinstance(catalog_osversion, int)
        or jail_osversion != bootstrap_osversion
        # A package compiled for the immediately preceding CURRENT revision
        # remains compatible with the newer weekly userland.  This allows the
        # independently-published ARM64 catalog to lag the base snapshot once.
        or catalog_osversion < bootstrap_osversion - 1
        or catalog_osversion > pinned_osversion
        or pinned_osversion - catalog_osversion > 2
    ):
        raise SystemExit("FreeBSD target inputs are outside the bounded bootstrap window")


def current_component_record(manifest_url: str, component: str, channel: str = "devel") -> dict:
    try:
        request = urllib.request.Request(
            manifest_url,
            headers={"Accept": "application/json", "User-Agent": USER_AGENT},
        )
        with urllib.request.urlopen(request, timeout=15) as response:
            envelope = json.load(response)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return {}
        raise SystemExit(f"channel manifest fetch failed with HTTP {error.code}") from error
    except (OSError, urllib.error.URLError) as error:
        raise SystemExit(f"channel manifest fetch failed: {error}") from error

    try:
        if not isinstance(envelope, dict) or envelope.get("schema_version") != "freesense.repositories/v3":
            raise ValueError("unsupported channel envelope")
        payload_bytes = base64.b64decode(envelope["payload"], validate=True)
        signature = base64.b64decode(envelope["signature"], validate=True)
        with tempfile.TemporaryDirectory() as directory:
            payload_file = Path(directory, "payload")
            signature_file = Path(directory, "signature")
            payload_file.write_bytes(payload_bytes)
            signature_file.write_bytes(signature)
            subprocess.run(
                ["openssl", "dgst", "-sha256", "-verify", str(ROOT / "config/channel-signing-public.pem"),
                 "-signature", str(signature_file), str(payload_file)],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        payload = json.loads(payload_bytes)
        if not isinstance(payload, dict) or payload.get("schema_version") not in {
            "freesense.channels/v1", "freesense.channels/v2", "freesense.channels/v3"
        }:
            raise ValueError("unsupported signed channel payload")
        selected = payload.get("channels", {}).get(channel, {}).get(component)
        if selected is None:
            return {}
        if not isinstance(selected, dict):
            raise ValueError("current component is not an object")
        value = selected.get("fingerprint", "")
        if not SHA256.fullmatch(value):
            raise ValueError("current component has an invalid fingerprint")
        return selected
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        raise SystemExit(f"channel manifest verification failed: {error}") from error


def current_component(manifest_url: str, component: str) -> str:
    return current_component_record(manifest_url, component).get("fingerprint", "")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("kind", choices=("system", "packages", "iso", "cloud", "appliance"))
    parser.add_argument("--target", default="amd64")
    parser.add_argument("--build-host", choices=("github-amd64", "github-arm64", "dedicated"))
    parser.add_argument("--image-profile")
    parser.add_argument("--filesystem", choices=("ufs", "zfs"))
    parser.add_argument("--github-output", type=Path)
    parser.add_argument("--os-base-sha", default=os.environ.get("GITHUB_SHA", ""))
    parser.add_argument("--system-closure", type=Path)
    parser.add_argument("--resolved-inputs", type=Path, help="one coordinator-resolved source snapshot for both targets")
    parser.add_argument("--immutable-only", action="store_true", help="plan immutable artifacts without consulting mutable channel pointers")
    parser.add_argument("--release-lock", metavar="VERSION",
                        help="plan System/Optional for this sealed Stable release (or release candidate, 1.2.0-RC1) instead of the rolling Development line")
    parser.add_argument("--line-version", metavar="VERSION",
                        help="plan System/Optional for the rolling Testing line of the Stable train at this next patch")
    args = parser.parse_args()
    if args.line_version and (args.kind not in {"system", "packages"} or args.release_lock):
        raise SystemExit("--line-version plans only Testing System and Optional builds")
    if args.release_lock and (args.kind not in {"system", "packages"} or args.resolved_inputs):
        raise SystemExit("--release-lock plans only System and Optional builds, from the lock's own commits")
    resolved = {}
    if args.resolved_inputs:
        resolved = json.loads(args.resolved_inputs.read_text(encoding="utf-8"))
        if set(resolved) != {"source", "system_ports", "packages"} or any(
                not isinstance(value, str) or not SHA.fullmatch(value) for value in resolved.values()):
            raise SystemExit("resolved inputs require exact source, System ports and Optional Packages commits")
    if args.kind == "cloud" and args.filesystem is None:
        raise SystemExit("cloud planning requires --filesystem ufs or zfs")
    if args.kind != "cloud" and args.filesystem is not None:
        raise SystemExit("--filesystem is valid only for cloud planning")
    if args.kind not in {"iso", "cloud", "appliance"} and args.image_profile is not None:
        raise SystemExit("--image-profile is valid only for image planning")

    if args.kind in {"packages", "iso", "cloud", "appliance"}:
        if args.system_closure is None:
            raise SystemExit("--system-closure is required")
        try:
            closure = json.loads(args.system_closure.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise SystemExit(f"selected System closure is unreadable: {error}") from error
        if not isinstance(closure, dict):
            raise SystemExit("selected System closure must be a JSON object")
    else:
        closure = {}

    system_id = closure.get("fingerprint", "")
    channel_name = closure.get("channel", "devel")
    channel_generation = closure.get("generation", 0)
    channel_package_train = closure.get("package_train", "")
    channel_release_version = closure.get("release_version", "")
    channel_payload_sha256 = closure.get("payload_sha256", "")
    channel_payload_base64 = closure.get("payload_base64", "")
    channel_signature_base64 = closure.get("signature_base64", "")
    channel_system_verified = closure.get("verified", "false")
    system_platform_id = closure.get("artifact_platform", "")
    system_source_sha = closure.get("artifact_source_sha", "")
    system_system_sha = closure.get("artifact_system_sha", "")
    system_packages_sha = closure.get("artifact_packages_sha", "")
    system_os_base_sha = closure.get("artifact_os_base_sha", "")
    system_freebsd_sha = closure.get("artifact_freebsd_sha", "")
    system_ports_sha = closure.get("artifact_ports_sha", "")
    system_image_sha256 = closure.get("artifact_image_sha256", "")
    system_worker_tools_sha256 = closure.get("artifact_worker_tools_sha256", "")
    system_jail_object = closure.get("artifact_jail_object", "")
    system_signing_public_key_sha256 = closure.get("artifact_signing_public_key_sha256", "")
    system_freebsd_pin_id = closure.get("artifact_freebsd_pin_id", "")
    current_packages_fingerprint = closure.get("packages_fingerprint", "")
    current_packages_generation = closure.get("packages_generation", 0)
    current_packages_verified = closure.get("packages_verified", "false")
    channel_osversion = closure.get("osversion", 0)
    channel_architecture = closure.get("architecture", "amd64")
    channel_package_arch = closure.get("package_arch", "amd64")

    if args.kind == "system" and not SHA.fullmatch(args.os_base_sha):
        raise SystemExit("--os-base-sha must be a full Git commit")
    lock = json.loads((ROOT / "config/freebsd-16.json").read_text())
    policy = load_policy(ROOT / "config/build-policy.json")
    sealed = None
    if args.release_lock:
        sealed = (release_lock.load_candidate(ROOT, policy, args.release_lock)
                  if release_lock.CANDIDATE.fullmatch(args.release_lock)
                  else release_lock.load(ROOT, policy, args.release_lock))
        policy = release_lock.policy_for(policy, sealed)
        resolved = release_lock.sources(sealed)
    if args.line_version:
        match = SEMVER.fullmatch(args.line_version)
        stable_train = policy["release"]["stable_train"]
        if match is None or f"{match.group(1)}.{match.group(2)}" != stable_train:
            raise SystemExit(f"--line-version must be an exact {stable_train}.x version")
        # Testing builds the Stable train as a Development build of its next
        # patch: train 1.1, version 1.1.6, product version 1.1.6-DEVELOPMENT.
        policy = {**policy, "package_train": stable_train,
                  "release": {**policy["release"], "development_version": args.line_version}}
    selected_target = target(policy, args.target)
    if not selected_target["build_enabled"]:
        raise SystemExit(f"target {args.target} builds are disabled")
    target_pin = pin_target(lock, args.target)
    # A frozen mirror is cut at the ports commit upstream actually published
    # from. Poudriere judges a seeded package stale at any other commit and
    # rebuilds it from source, so the build has to use the mirror's.
    # A train whose sources differ from Development's has its own mirror and
    # plan: Development's plan lists ports Stable does not have and misses the
    # overlays Stable carries.
    mirror_train = mirror_train_for(args.kind, policy["package_train"], channel_package_train)
    target_mirror = mirror_for(target_pin, mirror_train)
    pinned_ports_commit = target_mirror.get("ports_commit") or lock["freebsd_ports"]["commit"]
    execution_inputs = {}
    worker_image = lock.get("worker_image", {})
    worker_tools = lock.get("worker_tools", {})
    if lock.get("schema_version") == "freesense.freebsd-pin/v4":
        from multiarch_pin import worker
        build_host = args.build_host or "github-amd64"
        execution_inputs = worker(lock, args.target, build_host, mirror_train)
        worker_image = execution_inputs["worker_image"]
        worker_tools = execution_inputs["worker_tools"]
        selected_target["executor"] = execution_inputs["executor"]
    elif args.build_host is not None:
        raise SystemExit("explicit executor selection requires a verified v4 pin")
    jail_seed = target_pin["jail_seed"]
    selected_profile = image_profile(policy, args.image_profile, args.target)
    installer_profile = image_profile(policy, None, args.target)
    if args.kind in {"packages", "iso", "cloud", "appliance"} and (
        channel_architecture != selected_target["architecture"]
        or channel_package_arch != selected_target["package_arch"]
    ):
        raise SystemExit("selected System closure belongs to a different architecture")
    abi_match = re.fullmatch(r"FreeBSD:([0-9]+):(amd64|aarch64)", selected_target["abi"])
    pinned_osversion = lock.get("freebsd_source", {}).get("osversion")
    if (
        abi_match is None
        or not isinstance(pinned_osversion, int)
        or not int(abi_match.group(1)) * 100000
        <= pinned_osversion
        < (int(abi_match.group(1)) + 1) * 100000
    ):
        raise SystemExit("FreeBSD lock has no exact OSVERSION matching its ABI")
    validate_bootstrap_snapshot(lock, pinned_osversion)
    validate_target_bootstrap(
        target_pin,
        lock.get("bootstrap_snapshot", {}).get("osversion"),
        pinned_osversion,
    )
    try:
        valid_from = datetime.fromisoformat(lock["valid_from"].replace("Z", "+00:00"))
        valid_until = datetime.fromisoformat(lock["valid_until"].replace("Z", "+00:00"))
    except (KeyError, TypeError, ValueError) as error:
        raise SystemExit("FreeBSD lock has no valid 14-day window") from error
    now = datetime.now(timezone.utc)
    if valid_until - valid_from != timedelta(days=14):
        raise SystemExit("FreeBSD lock window must be exactly 14 days")
    if now < valid_from or now >= valid_until:
        raise SystemExit("FreeBSD lock is outside its active 14-day window")
    worker_tools_lock_sha256 = (
        worker_tools.get("sha256", "") if isinstance(worker_tools, dict) else ""
    )
    if sealed is not None:
        release_lock.check_pin(
            sealed, lock, osversion=pinned_osversion, jail_object=jail_seed["object"],
            worker_image_sha256=worker_image["sha256"], worker_tools_sha256=worker_tools_lock_sha256,
            target=args.target,
        )
    # A sealed release is told apart from a Development build of the same
    # sources by its version, which the rolling identities do not name.
    release_identity = (
        {"release": sealed["release"], "product_version": sealed["product_version"]}
        if sealed is not None
        # A Testing build is told apart from Stable and from its own next
        # version (the version is stamped into the System).
        else {"line": "testing", "release": args.line_version,
              "product_version": f"{args.line_version}-DEVELOPMENT"}
        if args.line_version else {}
    )
    if args.kind == "system" and (
        not SHA256.fullmatch(worker_tools_lock_sha256)
        or worker_tools.get("object") != "inputs/sha256/" + worker_tools_lock_sha256
    ):
        raise SystemExit("FreeBSD lock has no pinned worker-tool bundle; run Pin FreeBSD")

    artifact_policy = {
        "package_train": policy["package_train"],
        "abi": selected_target["abi"],
        "altabi": selected_target["altabi"],
        "public_base_url": policy["public_base_url"],
    }
    signing_public_key_sha256 = hashlib.sha256(
        (ROOT / "config/channel-signing-public.pem").read_bytes()
    ).hexdigest()
    freebsd_pin_id = fingerprint({
        "schema": 2,
        "kind": "freebsd-pin",
        "freebsd_source": lock["freebsd_source"]["commit"],
        # The build's own ports commit, and the mirror it layers on. Without
        # them an artifact built over one mirror is reused for a plan naming
        # another, and the reuse gate short-circuits the farm before any worker
        # could notice.
        "freebsd_ports": pinned_ports_commit,
        "mirror": target_mirror.get("fingerprint", ""),
        "jail_seed": jail_seed["sha256"],
        "package_catalog": target_pin.get("package_catalog", {}).get("sha256", ""),
        "package_catalog_osversion": target_pin.get("package_catalog", {}).get("osversion", 0),
        "worker_image": worker_image["sha256"],
        "worker_tools": worker_tools_lock_sha256,
        "abi": selected_target["abi"],
        "altabi": selected_target["altabi"],
        **({"execution_inputs": execution_inputs} if execution_inputs else {}),
    })
    # The worker's input acquisition (install-worker-tools.sh, worker-inputs.sh)
    # is not part of any recipe: it only fetches inputs pinned elsewhere -- the
    # worker-tools hash, commits, inputs/sha256 objects -- and fails unless they
    # match, so changing it cannot change what is built.
    patch_files = [ROOT / "apply.sh", ROOT / "manifest.env", *sorted((ROOT / "patches").glob("*.patch")),
                   ROOT / "scripts/kernel-contrib.sh", ROOT / "config/kernel-contrib.json"]
    platform_recipe = recipe_digest([
        ROOT / "scripts/runner/worker-common.sh",
            ROOT / "scripts/runner/stages/system.sh",
            ROOT / "scripts/partition_roots.py",
            ROOT / "config/multiarch-shards.json",
        *patch_files,
    ])
    runner_recipe = recipe_digest([ROOT / "scripts/runner/run-vm.sh"])
    latest_source_sha = ""
    latest_system_sha = ""
    desired_system = ""
    if args.kind == "system":
        latest_source_sha = resolved.get("source") or remote_sha("FreeSense-org/freesense")
        latest_system_sha = resolved.get("system_ports") or remote_sha("FreeSense-org/freesense-system-ports")
        # What the build reads, not the commit: a commit that touches only
        # unread paths keeps the identity, so the stored System is reused.
        source_tree = source_tree_digest("FreeSense-org/freesense", latest_source_sha)
        system_ports_tree = source_tree_digest("FreeSense-org/freesense-system-ports", latest_system_sha)
        desired_platform = fingerprint({
            "schema": 4,
            "kind": "platform",
            "freebsd_source": lock["freebsd_source"]["commit"],
            "freebsd_ports": pinned_ports_commit,
            "mirror": target_mirror.get("fingerprint", ""),
            "jail_seed": jail_seed["sha256"],
            "worker_image": worker_image["sha256"],
            "worker_tools": worker_tools_lock_sha256,
            "source_tree": source_tree,
            "system_ports_tree": system_ports_tree,
            "package_train": policy["package_train"],
            "artifact_policy": artifact_policy,
            "runner_policy": policy["runner"],
            "runner_recipe": runner_recipe,
            "signing_public_key": signing_public_key_sha256,
            "recipe": platform_recipe,
            **({"execution_inputs": execution_inputs} if execution_inputs else {}),
            **({} if args.target == "amd64" else {"target": selected_target}),
            **release_identity,
        })
        desired_system = fingerprint({
            "schema": 3,
            "kind": "system",
            "platform": desired_platform,
            "source_tree": source_tree,
            "system_ports_tree": system_ports_tree,
            "package_train": policy["package_train"],
            "recipe": recipe_digest([
                ROOT / "scripts/render-worker.py",
                ROOT / "scripts/runner/worker-common.sh",
                ROOT / "scripts/runner/stages/system.sh",
            ]),
            **release_identity,
        })

    selected_package_train = policy["package_train"]
    if args.kind in {"packages", "iso", "cloud", "appliance"}:
        sha_inputs = {
            "source": system_source_sha,
            "system": system_system_sha,
            "os base": system_os_base_sha,
            "FreeBSD": system_freebsd_sha,
            "ports": system_ports_sha,
        }
        if args.kind in {"iso", "cloud", "appliance"}:
            sha_inputs["optional packages"] = system_packages_sha
        sha256_inputs = {
            "System": system_id,
            "platform": system_platform_id,
            "image": system_image_sha256,
            "worker tools": system_worker_tools_sha256,
            "signing key": system_signing_public_key_sha256,
            "FreeBSD pin": system_freebsd_pin_id,
        }
        if any(not isinstance(value, str) or not SHA.fullmatch(value) for value in sha_inputs.values()):
            raise SystemExit("selected System closure contains an invalid Git commit")
        if any(not isinstance(value, str) or not SHA256.fullmatch(value) for value in sha256_inputs.values()):
            raise SystemExit("selected System closure contains an invalid SHA-256 identity")
        if not isinstance(channel_package_train, str) or not re.fullmatch(r"[0-9]+\.[0-9]+", channel_package_train):
            raise SystemExit("selected System package train is invalid")
        if not isinstance(system_jail_object, str) or not re.fullmatch(r"inputs/sha256/[0-9a-f]{64}", system_jail_object):
            raise SystemExit("selected System jail object is invalid")
        if system_signing_public_key_sha256 != signing_public_key_sha256:
            raise SystemExit("selected System uses a different repository signing trust root")
        if execution_inputs and any((
            system_freebsd_pin_id != freebsd_pin_id,
            system_image_sha256 != worker_image["sha256"],
            system_worker_tools_sha256 != worker_tools_lock_sha256,
            system_jail_object != jail_seed["object"],
            system_freebsd_sha != lock["freebsd_source"]["commit"],
            system_ports_sha != pinned_ports_commit,
        )):
            raise SystemExit("selected System differs from the frozen v4 pin or executor")
        if args.kind == "packages":
            if channel_name != "devel" or channel_package_train != policy["package_train"]:
                raise SystemExit("optional packages require the current devel package train")
            if current_packages_fingerprint and not SHA256.fullmatch(current_packages_fingerprint):
                raise SystemExit("selected channel has an invalid packages fingerprint")
        else:
            if channel_name not in {"devel", "stable"} or not isinstance(channel_generation, int) or channel_generation <= 0:
                raise SystemExit("selected release channel identity is invalid")
            release_policy(policy, channel_name, channel_release_version)
            if (
                channel_system_verified != "true"
                or not SHA256.fullmatch(current_packages_fingerprint)
                or not isinstance(current_packages_generation, int)
                or current_packages_generation <= 0
                or current_packages_verified != "true"
            ):
                raise SystemExit("selected release channel is not a verified System/Packages pair")
            try:
                payload = base64.b64decode(channel_payload_base64, validate=True)
                signature = base64.b64decode(channel_signature_base64, validate=True)
            except (TypeError, ValueError) as error:
                raise SystemExit("selected release channel document is invalid") from error
            if (not isinstance(channel_payload_sha256, str)
                    or not SHA256.fullmatch(channel_payload_sha256)
                    or hashlib.sha256(payload).hexdigest() != channel_payload_sha256
                    or (selected_target["publish_enabled"] and not signature and channel_name == "stable")):
                raise SystemExit("selected release channel document is invalid")
        selected_package_train = channel_package_train
        source_sha = system_source_sha
        system_sha = system_system_sha
        packages_sha = (
            (resolved.get("packages") or remote_sha("FreeSense-org/freesense-packages"))
            if args.kind == "packages" else system_packages_sha
        )
        os_base_sha = system_os_base_sha
        freebsd_sha = system_freebsd_sha
        ports_sha = system_ports_sha
        image_sha256 = system_image_sha256
        worker_tools_sha256 = system_worker_tools_sha256
        jail_object = system_jail_object
        platform = system_platform_id
        system = system_id
        freebsd_pin_id = system_freebsd_pin_id
    else:
        source_sha = latest_source_sha
        system_sha = latest_system_sha
        packages_sha = "0" * 40
        os_base_sha = args.os_base_sha
        freebsd_sha = lock["freebsd_source"]["commit"]
        ports_sha = pinned_ports_commit
        image_sha256 = worker_image["sha256"]
        worker_tools_sha256 = worker_tools_lock_sha256
        jail_object = jail_seed["object"]
        platform = desired_platform
        system = desired_system
    package_build_config = (
        remote_recipe_digest(
            "FreeSense-org/freesense",
            source_sha,
            OPTIONAL_PACKAGE_CONFIG_PATHS,
        )
        if args.kind == "packages"
        else "0" * 64
    )
    optional_architecture_policy = (
        remote_recipe_digest(
            "FreeSense-org/freesense-packages", packages_sha,
            ("architecture-policy.json",),
        )
        if args.kind == "packages" else "0" * 64
    )
    # Only a packages plan uses this identity; release images take the
    # published one from the channel (current_packages_fingerprint).
    packages_tree = (source_tree_digest("FreeSense-org/freesense-packages", packages_sha)
                     if args.kind == "packages" else "")
    packages = fingerprint({
        "schema": 5,
        "kind": "packages",
        "freebsd_pin": freebsd_pin_id,
        "packages_tree": packages_tree,
        "package_build_config": package_build_config,
        "architecture_policy": optional_architecture_policy,
        "package_train": selected_package_train,
        "signing_public_key": signing_public_key_sha256,
        "recipe": recipe_digest([
            ROOT / "scripts/render-worker.py",
            ROOT / "scripts/runner/worker-common.sh",
            ROOT / "scripts/runner/stages/packages.sh",
            ROOT / "scripts/partition_roots.py",
            ROOT / "config/multiarch-shards.json",
        ]),
        **({} if args.target == "amd64" else {"package_arch": selected_target["package_arch"]}),
        # Testing packages are built as a Development build; a Stable candidate
        # of the same sources builds its own.
        # The same holds for a release candidate, which shares its train with
        # Development.
        **({"line": "testing"} if args.line_version
           else {"line": "rc"} if sealed is not None and release_lock.is_candidate(sealed) else {}),
    })
    release_version = (
        channel_release_version
        if args.kind in {"iso", "cloud", "appliance"}
        else policy["release"]["development_version"]
    )
    if args.kind in {"iso", "cloud", "appliance"}:
        release_policy(policy, channel_name, release_version)
    shared_assembly = {
        "schema": 2,
        "system": system,
        "packages": current_packages_fingerprint,
        "platform": platform,
        "source": source_sha,
        "freebsd_source": freebsd_sha,
        "freebsd_ports": ports_sha,
        "worker_image": image_sha256,
        "worker_tools": worker_tools_sha256,
        "channel": channel_name,
        "channel_payload": channel_payload_sha256,
        "release_version": release_version,
        "package_train": selected_package_train,
        "signing_public_key": signing_public_key_sha256,
        "runner_policy": policy["runner"],
        "runner_recipe": runner_recipe,
        "assembly_recipe": recipe_digest([
            ROOT / "scripts/render-worker.py",
            ROOT / "scripts/runner/worker-common.sh",
            ROOT / "scripts/runner/assembly-common.sh",
        ]),
        **({} if args.target == "amd64" else {
            "architecture": selected_target["architecture"],
            "package_arch": selected_target["package_arch"],
        }),
    }
    iso = release_artifact_fingerprint(
        "installer", shared_assembly, installer_profile,
        recipe_digest([
            ROOT / "scripts/runner/stages/iso.sh",
            ROOT / "patches/0005-installer.patch",
        ]),
    )
    cloud_variants = installer_profile.get("variants", {})
    cloud_enabled = installer_profile["capabilities"].get("cloud_init") is True
    expected_cloud_variants = {"ufs", "zfs"} if cloud_enabled else set()
    if (not isinstance(cloud_variants, dict)
            or set(cloud_variants) != expected_cloud_variants):
        raise SystemExit("cloud variants do not match the selected profile capabilities")
    for filesystem, variant in cloud_variants.items():
        if (not isinstance(variant, dict)
                or not isinstance(variant.get("virtual_size_gib"), int)
                or variant["virtual_size_gib"] <= 0
                or variant.get("root_growth") is not True):
            raise SystemExit(f"cloud {filesystem} variant is invalid")
    cloud_ids = {
        filesystem: release_artifact_fingerprint(
            "cloud", shared_assembly, installer_profile,
            recipe_digest([ROOT / "scripts/runner/stages/cloud.sh"]),
            filesystem=filesystem, variant=variant,
        )
        for filesystem, variant in cloud_variants.items()
    }
    selected_filesystem = args.filesystem or "ufs"
    if args.kind == "cloud" and not cloud_enabled:
        raise SystemExit(f"image profile {selected_profile['name']} does not support cloud images")
    cloud = cloud_ids.get(selected_filesystem, "")
    appliance_profiles = [
        profile for profile in release_profiles(policy, args.target, channel_name)
        if profile.get("kind") == "appliance"
    ]
    appliance_recipe = recipe_digest([ROOT / "scripts/runner/stages/appliance.sh"])
    appliance_ids = {
        profile["name"]: release_artifact_fingerprint(
            "appliance", shared_assembly, profile, appliance_recipe,
            boot_inputs=profile["boot_inputs"],
        ) for profile in appliance_profiles
    }
    appliance = appliance_ids.get(selected_profile["name"], "")
    if args.kind == "appliance" and not appliance:
        raise SystemExit(f"image profile {selected_profile['name']} is not an appliance")
    ordered_artifacts = [iso]
    if cloud_enabled:
        ordered_artifacts.extend(cloud_ids[name] for name in ("ufs", "zfs"))
    ordered_artifacts.extend(appliance_ids[profile["name"]] for profile in appliance_profiles)
    bundle = fingerprint({
        "schema": 2,
        "kind": "release-bundle",
        "architecture": selected_target["architecture"],
        "artifacts": ordered_artifacts,
    })
    identifiers = {
        "platform": platform, "system": system, "packages": packages,
        "bundle": bundle, "iso": iso, "cloud": cloud, "appliance": appliance,
        "cloud_ufs": cloud_ids.get("ufs", ""), "cloud_zfs": cloud_ids.get("zfs", ""),
        "appliance_rpi4b": appliance_ids.get("arm64-rpi4b", ""),
        "appliance_rpi5_d0": appliance_ids.get("arm64-rpi5-d0", ""),
    }
    selected = identifiers[args.kind]
    manifest_url = policy["public_base_url"] + "/" + manifest_name(
        selected_target, legacy=args.target == "amd64"
    )
    if args.immutable_only or args.kind in {"iso", "cloud", "appliance"}:
        current = ""
    elif args.kind == "packages":
        current = current_packages_fingerprint
    else:
        # Experimental targets build into immutable staging prefixes before
        # they are allowed to publish a signed channel root.
        current = (current_component(manifest_url, "system")
                   if selected_target["publish_enabled"] else "")
    values: dict[str, object] = {
        **identifiers,
        "fingerprint": selected,
        "current_fingerprint": current,
        "needed": selected != current,
        "source_sha": source_sha,
        "system_sha": system_sha,
        "packages_sha": packages_sha,
        "packages_fingerprint": (
            current_packages_fingerprint if args.kind in {"iso", "cloud", "appliance"} else ""
        ),
        "package_build_config_sha256": package_build_config,
        "optional_architecture_policy_sha256": optional_architecture_policy,
        "os_base_sha": os_base_sha,
        "freebsd_sha": freebsd_sha,
        "ports_sha": ports_sha,
        "mirror_plan_object": target_mirror.get("object", ""),
        # Pinned one-commit archives the worker clones from instead of GitHub;
        # empty for a pin cut before they were stored.
        "freebsd_src_object": source_archive(lock, freebsd_sha, "freebsd/freebsd-src"),
        "ports_object": source_archive(lock, ports_sha, "freebsd/freebsd-ports"),
        "image_sha256": image_sha256,
        "worker_tools_sha256": worker_tools_sha256,
        "build_host": execution_inputs.get("host", "github-amd64"),
        "host_architecture": execution_inputs.get("host_architecture", "amd64"),
        "binary_seed_object": execution_inputs.get("binary_seed", {}).get("object", ""),
        "binary_seed_provenance_sha256": execution_inputs.get("binary_seed", {}).get("provenance_sha256", ""),
        "jail_object": jail_object,
        "package_train": selected_package_train,
        "target": args.target,
        "architecture": selected_target["architecture"],
        "package_arch": selected_target["package_arch"],
        "freebsd_target": selected_target["freebsd_target"],
        "freebsd_target_arch": selected_target["freebsd_target_arch"],
        "poudriere_arch": selected_target["poudriere_arch"],
        "kernel": selected_target["kernel"],
        "executor": selected_target["executor"],
        "publish_enabled": selected_target["publish_enabled"],
        "image_profile": selected_profile["name"],
        "firmware": ",".join(selected_profile["firmware"]),
        "image_capabilities": json.dumps(selected_profile["capabilities"], sort_keys=True, separators=(",", ":")),
        "installer_format": selected_profile["installer"],
        "cloud_enabled": cloud_enabled,
        "appliance_enabled": selected_profile.get("kind") == "appliance",
        "boot_inputs": json.dumps(selected_profile.get("boot_inputs", {}), sort_keys=True, separators=(",", ":")),
        "target_models": json.dumps(selected_profile.get("target_models", []), separators=(",", ":")),
        "partition_scheme": selected_profile["partition_scheme"],
        "filesystem": selected_profile.get("filesystem", ""),
        "artifact_format": selected_profile.get("format", selected_profile["installer"]),
        "compression": selected_profile.get("compression", "none" if selected_profile["installer"] == "iso" else "xz"),
        "publication_ready": all(
            profile.get("boot_inputs", {}).get("redistribution_review") in (None, "complete")
            for profile in appliance_profiles
        ),
        "appliance_rpi4b_spec": json.dumps(next((profile for profile in appliance_profiles if profile["name"] == "arm64-rpi4b"), {}), sort_keys=True, separators=(",", ":")),
        "appliance_rpi5_d0_spec": json.dumps(next((profile for profile in appliance_profiles if profile["name"] == "arm64-rpi5-d0"), {}), sort_keys=True, separators=(",", ":")),
        "abi": selected_target["abi"],
        "altabi": selected_target["altabi"],
        "osversion": pinned_osversion if args.kind == "system" else channel_osversion,
        "public_base_url": policy["public_base_url"],
        "channel": channel_name,
        "channel_generation": channel_generation,
        "release_version": release_version,
        "channel_payload_sha256": channel_payload_sha256,
        "channel_payload_base64": channel_payload_base64,
        "channel_signature_base64": channel_signature_base64,
        "signing_public_key_sha256": signing_public_key_sha256,
        "freebsd_pin_id": freebsd_pin_id,
        "cloud_filesystem": selected_filesystem,
        "cloud_virtual_size_gib": cloud_variants.get(selected_filesystem, {}).get("virtual_size_gib", 0),
        "cloud_ufs_virtual_size_gib": cloud_variants.get("ufs", {}).get("virtual_size_gib", 0),
        "cloud_zfs_virtual_size_gib": cloud_variants.get("zfs", {}).get("virtual_size_gib", 0),
        "product_version": (sealed["product_version"] if sealed is not None
                            else f"{release_version}-RELEASE"
                            if args.kind in {"iso", "cloud", "appliance"} and channel_name == "stable"
                            else f"{release_version}-DEVELOPMENT"),
    }
    print(json.dumps(values, indent=2, sort_keys=True))
    if args.github_output:
        with args.github_output.open("a", encoding="utf-8") as output:
            for key, value in values.items():
                output.write(f"{key}={str(value).lower() if isinstance(value, bool) else value}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
