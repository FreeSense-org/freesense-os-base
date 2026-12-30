#!/usr/bin/env python3
"""Check the few trust boundaries that must remain true across the build."""

from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess


ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"


def read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(message)


expected_workflows = {
    "development-multiarch.yml", "development-multiarch-publish.yml", "component-farm.yml",
    "qualified-repository-document.yml", "publish-qualified-development.yml",
    "broker.yml", "ci.yml", "mirror.yml", "observe.yml",
    "packages.yml", "pin.yml", "pin-mirrors.yml",
    "pin-target.yml", "release.yml",
    "retention.yml", "runner-build.yml", "stable.yml", "stable-refresh.yml", "system.yml",
    "testing.yml",
}
workflow_paths = sorted(WORKFLOWS.glob("*.yml"))
require({path.name for path in workflow_paths} == expected_workflows,
        "workflow surface differs from the supported control plane")

action_reference = re.compile(r"uses:\s+[^\s]+@([^\s#]+)")
for workflow in workflow_paths:
    text = workflow.read_text(encoding="utf-8")
    for reference in action_reference.findall(text):
        require(bool(re.fullmatch(r"[0-9a-f]{40}", reference)),
                f"{workflow.name} has an unpinned action: {reference}")
    if "runs-on: [self-hosted, build-runner]" in text:
        require(workflow.name in {"pin.yml", "pin-target.yml", "runner-build.yml"},
                f"{workflow.name} bypasses the supported build-runner entry points")

reusable = read(".github/workflows/runner-build.yml")
farm_workflow = read(".github/workflows/component-farm.yml")
multiarch_workflow = read(".github/workflows/development-multiarch.yml")
system_stage = read("scripts/runner/stages/system.sh")
common = read("scripts/runner/worker-common.sh")
pin_workflow = read(".github/workflows/pin.yml")
for value in ("security_rollover:", "SECURITY_REFERENCE", "Early security rollover requires"):
    require(value in pin_workflow, f"Pin FreeBSD security rollover contract is missing {value!r}")
require("force:" not in pin_workflow and "FORCE_PIN" not in pin_workflow,
        "Pin FreeBSD retains a generic early-force escape hatch")
pin_mirrors_workflow = read(".github/workflows/pin-mirrors.yml")
# The overlays decide which ports are source-built, so both the staleness check
# and the recorded mirror must see them.
# Each package train is cut from its own branch's overlays: Stable's differ.
for value in ('scripts/pin_mirrors.py "${train_args[@]}" "${overlays[@]}" missing',
              'scripts/pin_mirrors.py "${train_args[@]}" "${overlays[@]}" record',
              "overlay-development-", "overlay-stable-", '-f "train=${kind}"',
              "dispatch observe.yml", "dispatch mirror.yml", "gh pr merge"):
    require(value in pin_mirrors_workflow, f"pin-mirrors is missing {value!r}")
require("uses: ./.github/workflows/mirror.yml" not in pin_mirrors_workflow,
        "mirror.yml must be dispatched directly; the broker issues mirror-writer to no caller")
require("apt-get" not in pin_workflow,
        "the dedicated pin runner must be provisioned outside workflows")
for value in ("build_host", "ubuntu-24.04", "Prepare disposable GitHub build host",
              "if: inputs.build_host != 'dedicated'", "BUILD_VCPUS", "BUILD_MEMORY_MIB",
              "freesense-hosted-", "freesense-kvm-host"):
    require(value in reusable, f"reusable runner routing is missing {value!r}")
for name in ("component-farm.yml", "release.yml"):
    require("uses: ./.github/workflows/runner-build.yml" in read(f".github/workflows/{name}"),
            f"{name} bypasses the reusable KVM executor")
# Stable builds nothing itself: System and Optional run on the delta farm and
# the images on release.yml, both of which go through the reusable executor.
for value in ("uses: ./.github/workflows/component-farm.yml", "uses: ./.github/workflows/release.yml"):
    require(value in read(".github/workflows/stable.yml"),
            f"stable.yml bypasses the reusable build workflows: {value!r}")
require("uses: ./.github/workflows/runner-build.yml" not in read(".github/workflows/stable.yml"),
        "stable.yml must not call the retired single-job build path")
for name in ("component-farm.yml", "release.yml"):
    require("build_host:" in read(f".github/workflows/{name}"),
            f"Development workflow {name} does not select a build host")
require("options: [dedicated, github-amd64]" in read(".github/workflows/stable.yml") and
        "default: dedicated" in read(".github/workflows/stable.yml"),
        "Stable must default to the dedicated build host")
require("schedule:" in multiarch_workflow,
        "the daily multiarch cycle is not scheduled")
# The System and Optional workflows are farm components now. A standalone
# planner would reserve a generation outside the frozen pair, so neither may
# regain a trigger of its own.
for name in ("system.yml", "packages.yml"):
    component = read(f".github/workflows/{name}")
    require("uses: ./.github/workflows/component-farm.yml" in component,
            f"{name} does not build through the multiarch component farm")
    for trigger in ("schedule:", "workflow_dispatch:", "workflow_run:"):
        require(trigger not in component,
                f"{name} retains a standalone {trigger} entry point")
for value in ("max-parallel: ${{ fromJSON(inputs.plan).build_host == 'dedicated' && 1 || 9 }}", "farm_layout: delta-v1",
              "shard_policy_version: dependency-cost-v2",
              "system_shard_count: '8'", "system_part: finalize",
              "needs: [prepare, parts]", "publish_enabled: ${{ 'false' }}"):
    require(value in farm_workflow,
            f"multiarch component farm orchestration is missing {value!r}")
for value in ("freesense-hosted-{0}-{1}-{2}-{3}-{4}",
              "Reuse completed System farm checkpoint",
              "Render credential-free System farm worker",
              "FREESENSE_REPO_SIGNING_KEY: ''",
              "inputs.system_part == 'core'"):
    require(value in reusable,
            f"reusable System farm isolation is missing {value!r}")
for value in ('fetch_system_checkpoint core core',
              'while [ "${shard}" -lt "${SYSTEM_SHARD_COUNT}" ]',
              'seed_poudriere_repository "${shard_seed}"',
              "net/cloud-init", "sysutils/%%PRODUCT_NAME%%-cloud-init",
              'partition_roots.py', '--batches-output /tmp/system-shard-batches.json',
              'prepare_system_ports full', "phase system-closure-check",
              '>>"${meta_dependencies}" || {',
              "dependencies contain unresolved variables"):
    require(value in system_stage,
            f"System farm checkpoint/repair path is missing {value!r}")
require(common.index('upload_immutable "${package}"') <
        common.index('upload_immutable "${checkpoint_marker}"'),
        "System checkpoint marker is not published after its package payload")
for value in ("uses: ./.github/workflows/system.yml",
              "uses: ./.github/workflows/packages.yml",
              "uses: ./.github/workflows/release.yml",
              "target: arm64", "channel: devel", "operation: bundle"):
    require(value in multiarch_workflow,
            f"the multiarch cycle is missing {value!r}")
require("'{generation:$generation}' >\"${RUNNER_TEMP}/pair-generation.json\"" not in multiarch_workflow
        and 'schema_version:"freesense.generation/v1",fingerprint:.cycle.pair_fingerprint' in multiarch_workflow,
        "a resumed multiarch cycle must write the full pair reservation verify_pair checks")
require('.inputs.built_against_system = $system' in common,
        "the Optional packages artifact does not record its immutable build System")
require("cron: '0 1 * * *'" in multiarch_workflow,
        "the daily multiarch cycle is not fixed at 01:00 UTC")
retention_workflow = read(".github/workflows/retention.yml")
for value in ('cron: "30 4 * * *"', "scripts/r2_retention.py",
              "--keep-devel 3", "--keep-mirrors 4", "--orphan-grace-hours 168",
              "--completed-grace-hours 0", "--keep-smoke 1",
              "--role retention-build-reader",
              "--role retention-download-reader",
              "--role retention-build-deleter",
              "--role retention-download-deleter",
              "--role retention-state-writer",
              "v1/state/retention.json", "two-run-confirmation"):
    require(value in retention_workflow,
            f"daily guarded R2 retention is missing {value!r}")
retention_source = read("scripts/r2_retention.py")
for value in ("minimum_interval: timedelta = timedelta(hours=20)",
              "retention deletion exceeds the per-run safety cap",
              "select_deletion_batch", '"candidate_groups_sha256"',
              '"deferred_totals"', '"actionable_by_bucket"',
              '"max_delete_objects_per_bucket"',
              '"/stable/" in key', "superseded broker smoke marker",
              'for entry in devel["iso"] + devel["cloud"]',
              'inputs.get("packages")',
              "retained legacy Development ISO has no Packages fingerprint",
              "release_locks=release_locks(args.config)",
              "if path.name == \"withdrawn.json\" or path.stem in withdrawn:"):
    require(value in retention_source,
            f"R2 retention safety boundary is missing {value!r}")
stable_workflow = read(".github/workflows/stable.yml")
require("schedule:" not in stable_workflow and "channel seal-stable" in stable_workflow and
        '--release "${{ inputs.release }}"' in stable_workflow,
        "Stable train is not an explicit checked patch publication")
for value in ("--packages-built-against-system", "packages-complete.json",
              ".inputs.built_against_system // .inputs.system"):
    require(value in stable_workflow,
            f"stable package reuse provenance is missing {value!r}")
for value in ("queue_development", "needs: [release, release-arm64]",
              "gh workflow run development-multiarch.yml", "actions: write"):
    require(value in stable_workflow,
            f"stable-to-development ordered handoff is missing {value!r}")
# Release policy (docs/release-policy.md): a Stable release is a candidate
# first, and only an approved seal stage makes it live and tags it.
for value in ("default: candidate",
              "if: inputs.stage == 'candidate' || inputs.stage == 'rc'\n", "if: inputs.stage == 'seal'",
              "environment: stable-publisher", "scripts/stable_gate.py --release",
              'args=(--stage "${{ inputs.stage }}")', "scripts/tag_release.py"):
    require(value in stable_workflow, f"stable release-policy gate is missing {value!r}")
# The Testing line (stage=testing) builds RELENG heads as the next patch and
# publishes only the testing channel, queued with Development publication.
for value in ("options: [candidate, seal, testing, rc, rc-publish]", "args+=(--testing)",
              "python3 scripts/stable_farm_plan.py --os-base-sha \"${GITHUB_SHA}\"",
              "if: inputs.stage != 'testing'", "channel seal-testing",
              "(inputs.stage == 'testing' || inputs.stage == 'rc-publish') && 'development-multiarch' || 'release-control'",
              'if [[ "${{ inputs.testing_arm64 }}" != true ]]; then args+=(--only-amd64); fi'):
    require(value in stable_workflow, f"stable Testing line is missing {value!r}")
require(stable_workflow.count("channel seal-stable") == 2 and stable_workflow.count("channel seal-testing") == 2,
        "Stable seals and Testing publications must stay separate jobs")
# A release candidate (R10) is built (stage=rc) and published to the rc channel
# (stage=rc-publish) in separate dispatches, amd64 only unless asked.
require(stable_workflow.count("channel seal-rc") == 2
        and stable_workflow.count("needs: plan\n    if: inputs.stage == 'rc-publish'") == 2
        and 'if [[ "${{ inputs.stage }}" == seal || "${{ inputs.stage }}" == rc-publish ]]; then' in stable_workflow
        and 'if [[ "${{ inputs.stage }}" == rc || "${{ inputs.stage }}" == rc-publish ]]; then' in stable_workflow,
        "release candidates must be built, gated and published in their own stages")
testing_workflow = read(".github/workflows/testing.yml")
require("gh workflow run stable.yml" in testing_workflow and "-f stage=testing" in testing_workflow
        and "vars.TESTING_CHANNEL_ENABLED == 'true'" in testing_workflow and "stage=seal" not in testing_workflow and "stage=rc" not in testing_workflow and "stage=candidate" not in testing_workflow,
        "testing.yml may only dispatch the opt-in Testing stage")
require('-f testing_arm64="${ARM64}"' in testing_workflow and "ARM64: ${{ inputs.arm64 == true }}" in testing_workflow,
        "the Testing nightly must stay amd64 only unless a manual run asks for arm64")
require(stable_workflow.count("needs: [plan, approve]") == 2,
        "both Stable seal jobs must wait for the stable-publisher approval")
require("scripts/check_release_locks.py --base" in read(".github/workflows/ci.yml"),
        "CI does not check release locks against the release policy")
release_workflow = read(".github/workflows/release.yml")
require("retry-stable-bundle" in release_workflow and
        "recovery operation requires the configured sealed Stable train" in release_workflow,
        "the Stable bundle recovery entry point is missing or unguarded")
for value in ("Require an upstream publication and complete release pair",
              'select(.name == "publish")', "packages_verified",
              "needs.release_gate.outputs.ready == 'true'"):
    require(value in release_workflow,
            f"automatic ISO publication gating is missing {value!r}")
for value in ("Reserve immutable release generation", "system_generation",
              "--fingerprint \"${{ steps.plan.outputs.bundle }}\"",
              'proposed="${GITHUB_RUN_NUMBER}"',
              "--proposed \"${proposed}\""):
    require(value in release_workflow,
            f"independent ISO release generation is missing {value!r}")
require("if: always() && needs.iso-plan.result == 'success'" in release_workflow,
        "manual installer jobs do not survive the intentionally skipped release gate")
for value in (
        "if: always() && needs.iso-plan.result == 'success' && needs.iso-plan.outputs.target == 'arm64'",):
    require(value in release_workflow,
            "Raspberry Pi appliance jobs do not survive the intentionally skipped release gate")
for value in (
        "if: always() && needs.iso-plan.result == 'success' && needs.iso-plan.outputs.cloud_enabled == 'true'",):
    require(value in release_workflow,
            "cloud jobs do not survive the intentionally skipped release gate")
require("needs.iso.result == 'success'" in release_workflow and
        "needs.cloud-ufs.result == 'success' && needs.cloud-zfs.result == 'success'" in release_workflow,
        "release publication must wait for installer and both cloud checks")
require('expected_system = values["built_against_system"]' in read("scripts/channel.py"),
        "rebound optional packages are not verified against their build System")
for value in ("sync-downloads", "scripts/migrate_downloads.py",
              "scripts/publish_iso.sh", "vars.R2_DOWNLOAD_BUCKET",
              "--role download-writer",
              "/v1/releases/${{ needs.iso-plan.outputs.channel }}.json"):
    require(value in release_workflow,
            f"independent download publication is missing {value!r}")
require("channel: stable" in stable_workflow and "operation: bundle" in stable_workflow,
        "stable publication does not publish its images and release document through release.yml")
for value in ("--system-ports", "--packages", "GITHUB_TOKEN",
              'needs.iso-plan.outputs.os_base_sha'):
    require(value in release_workflow,
            f"development release changelog provenance is missing {value!r}")
release_publisher = read("scripts/publish_download.py")
for value in ("github_compare", "build_release_notes", '"release_notes": release_notes',
              "system_package_inventory", "parse_message"):
    require(value in release_publisher,
            f"canonical release changelog generation is missing {value!r}")
# Optional Packages are part of what a release delivers and are listed; build
# and publication work in os-base is described by hand in the release lock.
require('("packages", "FreeSense-org/freesense-packages", "Optional packages")' in release_publisher,
        "release notes do not list Optional Packages changes")
# Devices update from the repositories every day, but the download document that
# carries the notes only changes with images. The log is rewritten on every
# Development publication, and must never stop the repositories from publishing.
development_publisher = read(".github/workflows/publish-qualified-development.yml")
for value in ("scripts/publish_notes.py", "releases/devel.notes.json", "multiarch-plan"):
    require(value in development_publisher,
            f"the Development release-notes log step is missing {value!r}")
notes_step = development_publisher[development_publisher.index("Publish the Development release-notes log"):]
require("continue-on-error: true" in notes_step.split("\n      - name:")[0],
        "a failing release-notes log must not block the repository publication")
require('("os_definition", "FreeSense-org/freesense-os-base"' not in release_publisher,
        "appliance release notes still include the internal os-base repository")
require("s3://${R2_BUCKET}/v1/releases.json" not in release_workflow + stable_workflow,
        "release workflows still overwrite the combined legacy download index")
broker_source = read("broker/src/index.js")
for value in ("releases/stable.json", "releases/devel.json"):
    require(value in broker_source,
            f"channel-writer credentials do not authorize {value!r}")
require("`${R2_PREFIX}/releases.json`" not in broker_source,
        "channel-writer credentials still authorize the legacy combined download index")
for value in ('"download-writer"', 'bucket: "downloads"', "R2_DOWNLOAD_BUCKET"):
    require(value in broker_source,
            f"downloads-bucket credential boundary is missing {value!r}")
publisher = read("scripts/publish_iso.sh")
for value in ("https://downloads.freesense.org/v1/releases/", "sha256sum --check",
              "count > 0",
              "refusing to overwrite a conflicting downloads object"):
    require(value in publisher, f"ISO publisher is missing {value!r}")
require("freebsd_pin_id" in reusable and "product_version" in reusable,
        "reusable builds omit the release or FreeBSD pin identity")
for value in ("packages_id", "PACKAGES_ID", '--packages-id "${PACKAGES_ID}"',
              '--packages "${PACKAGES_ID}"'):
    require(value in reusable,
            f"reusable ISO build omits the Packages identity binding {value!r}")
require("system_generation" in reusable and "SYSTEM_GENERATION" in
        read("scripts/runner/worker-common.sh") + read("scripts/runner/stages/iso.sh"),
        "ISO builds do not separate release and signed System generations")

policy = json.loads(read("config/build-policy.json"))
require(policy.get("runner") == {"vcpus": 12, "memory_mib": 32768, "disk_gib": 160},
        "runner policy differs from the dedicated host contract")
runner = read("scripts/runner/run-vm.sh")
for value in ('-smp "$vcpus"', '-m "$memory_mib"',
              'qemu-img resize -q "$overlay" "${disk_gib}G"',
              "minimum_free_gib=80", "vcpus=$(nproc)",
              "host_memory_available_kib * 80 / 100", "/dev/kvm", "cleanup_orphans",
              "trap cleanup EXIT", "qemu_owns_overlay", "arm64:x86_64)",
              "tcg,thread=multi", "--serve-dir", "10.0.2.2"):
    require(value in runner, f"KVM runner contract is missing {value!r}")
require('sha256sum "$base_image"' in runner and 'sha256sum "$download"' in runner,
        "cached and downloaded worker images are not SHA-256 checked")

installer = read("scripts/runner/install-worker-tools.sh")
common = read("scripts/runner/worker-common.sh")
probe = read("scripts/runner/probe.sh")
worker = installer + "\n" + common
require(not re.search(
    r"(?m)^[ \t]*(?:env[ \t]+[^#\n]*[ \t]+)?pkg[ \t]+(?:update|install|bootstrap)(?:[ \t]|$)",
    worker,
), "worker depends on a mutable live package catalogue")
require("FREESENSE_USE_PACKAGE_FETCH=1" not in common and "PACKAGE_FETCH_URL=" not in common,
        "Poudriere binary-package fetching bypasses the pinned ports tree")
for value in ("/inputs/sha256/${WORKER_TOOLS_SHA256}",
              'sha256 -q "${worker_tools_archive}"',
              'pkg add "${worker_tools}/${package}"', "pkg check -d -n -q -a"):
    require(value in installer, f"worker-tool integrity contract is missing {value!r}")
require("pkg add -f" not in installer,
        "worker-tool installation bypasses package ABI checks")

stage_dir = ROOT / "scripts" / "runner" / "stages"
# "mirror" publishes a frozen subset of FreeBSD's signed catalogue under the
# FreeSense key. It builds nothing, so it is the one stage that neither creates
# a jail nor runs Poudriere.
require({path.stem for path in stage_dir.glob("*.sh")} == {"system", "packages", "iso", "cloud", "appliance", "mirror"},
        "stage surface differs from system/packages/iso/cloud/appliance/mirror")
system_stage = read("scripts/runner/stages/system.sh")
packages_stage = read("scripts/runner/stages/packages.sh")
iso_stage = read("scripts/runner/stages/iso.sh")
cloud_stage = read("scripts/runner/stages/cloud.sh")
appliance_stage = read("scripts/runner/stages/appliance.sh")
iso_smoke = read("scripts/runner/smoke-iso.sh")
cloud_smoke = read("scripts/runner/smoke-cloud.sh")
require(".generation == $generation" not in iso_smoke + cloud_smoke and
        ".bundle_fingerprint == $bundle" not in cloud_smoke and
        '(.generation | type == "number" and . > 0 and floor == .)' in iso_smoke and
        '(.generation | type == "number" and . > 0 and floor == .)' in cloud_smoke,
        "boot smoke still binds reusable artifacts to one bundle generation")
require("-S115200 -Dh" in iso_stage and not re.search(
            r'(?m)^console="comconsole,vidconsole"$', iso_stage),
        "ISO console selection is not firmware-aware dual-console mode")
for value in ("recover_configxml.sh", "import_foreign_config.sh",
              "config_import_pkgmap.map", "installer recovery helper was not installed",
              "installer foreign-config package map was not installed"):
    require(value in iso_stage,
            f"exact ISO assembly omits installer recovery payload {value!r}")
for value in ('TMPFS_BLACKLIST="rust telegraf"',
              "TMPFS_BLACKLIST_TMPDIR=/usr/local/poudriere/data/cache/tmp"):
    require(value in common and value not in packages_stage,
            f"shared heavy-package disk workdir contract is missing {value!r}")
for value in ("run_poudriere_build()", "logs/errors/*.log",
              "FreeSense Poudriere failure diagnostics begin"):
    require(value in common,
            f"Poudriere failure diagnostics are missing {value!r}")
require("run_poudriere_build env NOLINUX=yes" in system_stage and
        "run_poudriere_build env NOLINUX=yes" in packages_stage,
        "System and Optional Packages builds do not preserve failed port logs")
for value in ("verify_repository()", "packagesite.yaml.sig",
              "repository packages do not match the signed catalog",
              'pkg checksum -q -c "${checksum}" "${package}"'):
    require(value in common, f"signed repository verification is missing {value!r}")
for value in ("pkg checksum -q", "2$gf8mcrnmm6p6hg6wa9xkfb98zo8g6nx"):
    require(value in probe, f"worker-image checksum capability probe is missing {value!r}")
require("--immutable --checksum --multi-thread-streams 0" in common,
        "artifact uploads can overwrite or duplicate immutable results")
require("optional-closure-check" in packages_stage and "'%dn|%dv'" in packages_stage,
        "optional dependency closure is not validated")
repository_payload = common.rfind('upload_immutable "${file}"')
repository_complete = common.rfind('upload_immutable "${directory}/complete.json"')
require(repository_payload >= 0 and repository_complete > repository_payload,
        "repository completion marker is not uploaded last")
iso_payload = iso_stage.rfind('upload_immutable "${image}"')
iso_assembled = iso_stage.rfind('upload_immutable /tmp/assembled.json')
require(iso_payload >= 0 and iso_assembled > iso_payload,
        "ISO assembled marker is not uploaded last")
cloud_payload = cloud_stage.rfind('upload_immutable /root/')
cloud_assembled = cloud_stage.rfind('upload_immutable /tmp/assembled.json')
require(cloud_payload >= 0 and cloud_assembled > cloud_payload,
        "cloud assembled marker is not uploaded last")
require("result promote --stage iso" in reusable and
        "result promote --stage cloud" in reusable and
        "result promote --stage appliance" in reusable,
        "host boot smoke does not commit verified completion markers")
require(reusable.count("steps.reuse.outputs.assembled != 'true'") == 2,
        "assembled release images are not reused for smoke-only recovery")
assembly_common = read("scripts/runner/assembly-common.sh")
require("repos.manifest.json" not in iso_stage + assembly_common and
        "CHANNEL_PAYLOAD_B64" in assembly_common and "CHANNEL_SIGNATURE_B64" in assembly_common,
        "ISO does not consume the exact selected signed channel payload")
planner_source = read("scripts/plan.py")
kernel_patch = read("patches/0001-kernel-config.patch")
require("diff --git a/sys/arm64/conf/pfSense" in kernel_patch and
        "HIFN_RNDTEST" not in kernel_patch,
        "ARM64 kernel configuration is missing or retains removed FreeBSD options")
require('"packages": current_packages_fingerprint' in planner_source and
        '"packages_fingerprint": (' in planner_source and
        '"channel_payload": channel_payload_sha256' in planner_source,
        "ISO identity omits the optional package pair or signed channel payload")
for value in ('"kind": "release-bundle"', '"cloud", shared_assembly',
              '"appliance", shared_assembly', '"artifacts": ordered_artifacts'):
    require(value in planner_source, f"bundle/cloud identity is missing {value!r}")
for value in ("freesense.appliance/v1", "arm64-rpi4b", "arm64-rpi5-d0",
              "RPI_EFI.fd", "BOOTAA64.EFI", "bcm2712d0-rpi-5-b.dtb",
              "u-boot.bin", 'growfs_enable="YES"', "force_growfs",
              "FreeSense-cloud-init", "qemu-aarch64-static",
              "for required_package in FreeSense-base FreeSense-kernel-FreeSense",
              "FreeSense-system FreeSense-default-config-serial FreeSense-repoc",
              "newfs_msdos -F 16 -L FREESENSE",
              "newfs_msdos -F 32 -c 1 -L FREESENSE",
              "/dev/msdosfs/FREESENSE", "enable_uart=1",
              "usb_max_current_enable=1", "framebuffer_depth=32",
              "<primaryconsole>serial</primaryconsole>"):
    require(value in appliance_stage, f"appliance assembly is missing {value!r}")
for value in ("freesense.cloud-image/v1", "qemu-img convert",
              "CLOUD_VIRTUAL_SIZE_GIB", "CLOUD_FILESYSTEM",
              "FreeSense/ROOT/default", "gptzfsboot", "force_growfs",
              'growfs_enable="YES"', 'growfs_swap_size="0"',
              "FreeSense-base", "FreeSense-kernel-FreeSense", "FreeSense-rc",
              "FreeSense-repoc", "FreeSense-system",
              "FreeSense-cloud-init", "qemu-guest-agent", "open-vm-tools-nox11",
              "prepare_release_inputs",
              '${root}/boot/kernel/kernel', '${root}/boot/kernel/kernel.gz',
              "for kernel_module in zfs.ko opensolaris.ko",
              "for boot_hook in FreeSense-rc FreeSense-rc.shutdown",
              "install -f -y -r FreeSenseAssembly",
              'package_owner=$(pkg which "/etc/${boot_hook}")',
              "*FreeSense-system-*)",
              '[ -s "${root}/etc/${boot_hook}" ]',
              'ln -sf FreeSense-rc "${root}/etc/pfSense-rc"',
              'ln -sf FreeSense-rc.shutdown "${root}/etc/pfSense-rc.shutdown"',
              'cat >"${root}/boot.config"', "-S115200 -Dh",
              'boot_multicons="YES"', 'boot_serial="YES"',
              'comconsole_speed="115200"'):
    require(value in cloud_stage, f"cloud image stage is missing {value!r}")
require('console="comconsole,vidconsole"' not in cloud_stage,
        "cloud console hard-codes the BIOS-only video console")
for value in ('signature_type: "fingerprints"',
              'fingerprints: "/tmp/assembly-keys"',
              'fingerprints: "/usr/local/share/FreeSense/keys/pkg"',
              "FreeBSD: { enabled: no }",
              "FreeBSD-kmods: { enabled: no }",
              "REPOS_DIR=/tmp/cloud-repos",
              "REPOS_DIR=/tmp/assembly-repos",
              "run_in_cloud_chroot()",
              "mount -t devfs devfs",
              'chroot "${cloud_chroot_root}"',
              "pkg-bootstrap.pkg",
              'PKG_INSTALL_EPOCH="${SOURCE_DATE_EPOCH}"'):
    require(value in cloud_stage,
            f"cloud package trust boundary is missing {value!r}")
require('signature_type: "pubkey"' not in cloud_stage,
        "cloud assembly uses an incompatible repository trust mode")
require('pkg -r "${root}"' not in cloud_stage,
        "cloud package installation bypasses the image-root chroot")
for value in ("prepare_qga()", "shutdown_guest()", "/sbin/shutdown -p now",
              "-device virtio-serial-pci",
              "name=org.qemu.guest_agent.0", '"${qga_args[@]}"',
              "--failure-dir", "package_failure_artifacts()",
              "disk-post-boot.qcow2"):
    require(value in read("scripts/runner/smoke-cloud.sh"),
            f"cloud smoke guest-agent channel is missing {value!r}")
require("Upload cloud smoke failure artifacts" in reusable,
        "cloud smoke failures are not uploaded as GitHub Actions artifacts")
require('"freesense.iso/v2"' in iso_stage and '"freesense.installer/v1"' in iso_stage and
        "packages:$packages" in iso_stage,
        "ISO completion markers omit the exact Packages artifact")
for value in ("FREESENSE_INSTALLER_PATCH_B64", "git apply --check",
              "FREESENSE_ASSEMBLY_INSTALLER_OVERLAY", "startbsdinstall",
              "copy_configxml_from_usb", "fix_fstab"):
    require(value in iso_stage or value in read("scripts/render-worker.py"),
            f"ISO installer payload contract is missing {value!r}")
installer_patch = read("patches/0005-installer.patch")
patch_check = subprocess.run(
    ["git", "apply", "--stat", "patches/0005-installer.patch"],
    cwd=ROOT,
    text=True,
    capture_output=True,
)
require(
    patch_check.returncode == 0,
    "installer patch is structurally invalid: " + patch_check.stderr.strip(),
)
require("mdconfig -a -u 3 -s 32m" in installer_patch and
        "mdconfig -a -u 3 -s 8m" not in installer_patch,
        "installer /etc memory disk is too small for configuration recovery")
require("OPTIONAL_PACKAGE_CONFIG_PATHS" in planner_source and
        '"package_build_config": package_build_config' in planner_source,
        "optional package identity omits its source build configuration")
stable_planner_source = read("scripts/stable_plan.py")
require("OPTIONAL_PACKAGE_CONFIG_PATHS" in stable_planner_source and
        '"package_build_config": package_build_config' in stable_planner_source,
        "stable optional package identity omits its pinned source build configuration")
require('INSTALLED_VERSION="${INSTALLED_VERSION%%-*}"' in iso_stage and
        "v1.0 repoc compatibility overlay" in iso_stage,
        "the sealed 1.0 System repoc compatibility overlay is missing")
require('printf \'%s\\n\' "${PRODUCT_VERSION}" >src/etc/version' in common and
        '"${_repoc_root}/etc/version"' in iso_stage,
        "checked release versions are not stamped into source and ISO roots")
require("name: Reuse completed immutable result" in reusable and
        "name: Verify required System result" in reusable and
        '--image-profile "${SYSTEM_IMAGE_PROFILE}"' in reusable and
        release_workflow.count("system_image_profile: generic-arm64-uefi") == 2,
        "host-side immutable reuse or prerequisite check is missing")
require("create_source_archive" in system_stage and "create_source_archive" in packages_stage,
        "package builds do not create their deterministic source distfile")

lock = json.loads(read("config/freebsd-16.json"))
require(all(target.get("kernel") == "FreeSense" for target in policy["targets"].values()) and
        "default: FreeSense" in reusable,
        "build descriptors do not select the post-rebrand FreeSense kernel")
require(lock.get("schema_version") in {"freesense.freebsd-pin/v3", "freesense.freebsd-pin/v4"} and
        lock.get("targets", {}).get("amd64", {}).get("ready") is True,
        "FreeBSD lock has no ready amd64 target in supported schema v3 or v4")
for name in ("freebsd_source", "freebsd_ports"):
    require(bool(re.fullmatch(r"[0-9a-f]{40}", lock.get(name, {}).get("commit", ""))),
            f"{name} is not pinned to a full Git commit")
abi_major = int(policy["targets"]["amd64"]["abi"].split(":")[1])
osversion = lock.get("freebsd_source", {}).get("osversion")
require(isinstance(osversion, int) and
        abi_major * 100000 <= osversion < (abi_major + 1) * 100000,
        "FreeBSD source is not pinned to an exact OSVERSION matching the ABI")

if lock.get("schema_version") == "freesense.freebsd-pin/v4":
    require(lock.get("targets", {}).get("arm64", {}).get("ready") is True,
            "FreeBSD v4 lock has no ready arm64 target")
    for arch in ("amd64", "arm64"):
        target = lock["targets"][arch]
        for item_name in ("jail_seed", "package_catalog", "binary_seed", "worker_image", "worker_tools"):
            item = target.get(item_name, {})
            sha = item.get("sha256", "")
            require(bool(re.fullmatch(r"[0-9a-f]{64}", sha)) and
                    item.get("object") == f"inputs/sha256/{sha}" and
                    isinstance(item.get("size"), int) and item["size"] > 0,
                    f"{arch} {item_name} is not a complete content-addressed pin")
else:
    for name, item in (
        ("amd64 jail_seed", lock.get("targets", {}).get("amd64", {}).get("jail_seed", {})),
        ("worker_image", lock.get("worker_image", {})),
        ("worker_tools", lock.get("worker_tools", {})),
    ):
        sha = item.get("sha256", "")
        require(bool(re.fullmatch(r"[0-9a-f]{64}", sha)) and
                item.get("object") == f"inputs/sha256/{sha}" and
                isinstance(item.get("size"), int) and item["size"] > 0,
                f"{name} is not a complete content-addressed pin")
    arm_pin = lock.get("targets", {}).get("arm64", {})
    require(isinstance(arm_pin, dict) and
            arm_pin.get("jail_seed", {}).get("url", "").endswith("/arm64/16.0-CURRENT/base.txz") and
            arm_pin.get("package_catalog", {}).get("url", "").startswith("https://pkg.freebsd.org/FreeBSD:16:aarch64/"),
            "FreeBSD lock has no canonical aarch64 inputs")

pin_target_workflow = read(".github/workflows/pin-target.yml")
require("  jail_seed:" in pin_target_workflow and "--receive-file" in pin_target_workflow
        and "freebsd-pin-${{ inputs.architecture }}-jail-seed" in pin_target_workflow,
        "pin-target must build the pkgbase jail seed in the worker VM (FreeBSD no longer publishes base.txz)")
pin_workflow = read(".github/workflows/pin.yml")
require("PKGBASE-REPOS/16.0-CURRENT" in pin_workflow and "/MANIFEST" not in pin_workflow,
        "the FreeBSD pin must resolve the pkgbase repository, not the removed base.txz distribution sets")
require(r"{commit:\$commit,committed_at:\$committed_at,requirements:\$requirements[0]}" in pin_target_workflow,
        "pin-target guest jq filter must not expand host $commit under set -u")
require("git clone --bare https://github.com/freebsd/freebsd-ports.git" in pin_workflow,
        "Pin FreeBSD must clone freebsd-ports on the native host")
require("freebsd/freebsd-ports.git" not in pin_target_workflow,
        "pin-target must not clone freebsd-ports inside the guest")
require("10.0.2.2:8765/ports.git.tar" in pin_target_workflow,
        "pin-target guest must fetch the cached ports tree from the host")
require("--owner=0 --group=0 --numeric-owner" in pin_workflow,
        "host ports tar must not preserve the GitHub runner uid")
require("tar -C /root --no-same-owner" in pin_target_workflow and
        "safe.directory /root/ports" in pin_target_workflow,
        "guest ports extract must not trip git safe.directory")
require("git clone --no-checkout /root/ports.git /root/ports" in pin_target_workflow,
        "guest must turn the cached bare ports repo into a work tree")
require("split_pin_candidates.py" in pin_workflow and "split_pin_candidates.py" in pin_target_workflow,
        "chunked pin candidates are missing")
require("strategy:" in pin_target_workflow and "matrix:" in pin_target_workflow,
        "pin-target does not split candidates across jobs")
resolve_multiarch_pin = read("scripts/resolve_multiarch_pin.py")
assemble_multiarch_pin = read("scripts/assemble_multiarch_pin.py")
multiarch_pin_module = read("scripts/multiarch_pin.py")
pin_contract = (pin_workflow + pin_target_workflow + resolve_multiarch_pin +
                assemble_multiarch_pin + multiarch_pin_module + read("scripts/pin-worker-tools.sh") +
                read("scripts/split_pin_candidates.py"))
for value in ("scripts/resolve_worker_tools.py", "packagesite.yaml.sig",
              "packagesite.yaml.pub", "install_worker_tools"):
    require(value in pin_contract, f"Pin FreeBSD trust contract is missing {value!r}")
require("bootstrap_snapshot" in pin_contract and "bootstrap_osversion" in pin_contract,
        "Pin FreeBSD does not record its bounded bootstrap snapshot")
require("max_bootstrap_osversion_delta = 2" in pin_contract and
        "catalog OSVERSION is outside the bounded bootstrap window" in pin_contract,
        "Pin FreeBSD does not validate the target catalog bootstrap window")
for value in ("target_amd64:", "target_arm64:", "ports_cache:",
              "needs: [resolve, ports_cache]",
              "needs: [resolve, target_amd64, target_arm64]",
              "scripts/assemble_multiarch_pin.py", "arm64_runner:",
              "runner: ${{ inputs.arm64_runner || '' }}"):
    require(value in pin_workflow, f"Pin v4 workflow orchestrator contract is missing {value!r}")
require("git push origin" in pin_workflow and "--force" not in pin_workflow,
        "Pin PR automation must not force-push shared history")

publish_workflow = read(".github/workflows/development-multiarch-publish.yml")
for value in (
    "Verify independently committed qualified documents before the aggregate commit point",
    "Commit the complete pair atomically",
    "Refresh legacy amd64 aliases after the commit point",
    "multiarch verify",
    "multiarch commit",
    "scripts/verify_multiarch_publication.py",
):
    require(value in publish_workflow, f"Development multiarch publication workflow is missing {value!r}")

idx_qualified = publish_workflow.index("Verify independently committed qualified documents before the aggregate commit point")
idx_commit = publish_workflow.index("Commit the complete pair atomically")
idx_legacy = publish_workflow.index("Refresh legacy amd64 aliases after the commit point")
require(idx_qualified < idx_commit < idx_legacy,
        "multiarch publication commit ordering violation: qualified documents must precede commit, and legacy aliases must follow commit")

retention_script = read("scripts/r2_retention.py")
for value in (
    "v1/releases/devel.multiarch.json",
    "verify_multiarch(completion_envelope",
    "release_documents",
):
    require(value in retention_script, f"r2_retention.py is missing multiarch binding {value!r}")

broker = read("broker/src/index.js")
for role in ("coordinator", "artifact-writer", "pin-writer", "channel-writer",
             "download-writer", "retention-build-reader",
             "retention-download-reader", "retention-build-deleter",
             "retention-download-deleter", "retention-state-writer",
             "broker-smoke", "download-smoke"):
    require(role in broker, f"credential broker lacks {role}")
# The log step may not fail its job, so a role that cannot write the log goes
# unnoticed: from 2026-11-15 to 2026-12-21 every upload was refused.
channel_role = broker[broker.index('"channel-writer": {'):broker.index('"download-writer": {')]
require("/releases/devel.notes.json`" in channel_role,
        "the channel-writer role cannot write the Development release-notes log")
require("GITHUB_REPOSITORY_ID" in broker and "ref_protected" in broker,
        "credential broker is not bound to protected main")

print("Build control-plane integrity boundaries: valid")
