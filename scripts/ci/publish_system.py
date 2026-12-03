#!/usr/bin/env python3
"""Publish the signed 2.0 System repository to its immutable pkg2 digest URL and move the devel channel file.

usage: publish_system.py --build-id ID [--artifact DIR --repository-sha256 HEX --record-sha256 HEX] [--optional-digest HEX]

The System repository (stage repo, signed by the sign job) goes to v2/system/<sha256 of its tar>/amd64/, payloads first,
complete.json last, each object verified through pkg2. Then v2/channels/devel.json is updated: it names the current
digest of each repository. The entry of a repository this run did not publish stays as it is; --optional-digest names
the Optional repository a run published just before (its complete.json must be live and match). The channel file is
the last write of the run and only follows objects that were verified live. It is the one object that is replaced, with
a conditional PUT (If-Match on the ETag that was read, or If-None-Match when it does not exist yet).

Runs only in v2-publish-system.yml (broker role v2-system-writer; docs/credential-broker.md of freesense-os-base main).
"""
# Copyright (c) 2026 The FreeSense Project. SPDX-License-Identifier: Apache-2.0

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

import publish
import publish_optional as shared

ROOT = "v2/system"
OPTIONAL_ROOT = shared.ROOT
CHANNEL = "v2/channels/devel.json"
CHANNEL_SCHEMA = "freesense.v2-channel/v1"
SYSTEM_SCHEMA = "freesense.v2-system/v1"
RECEIPTS = {"system": (ROOT, SYSTEM_SCHEMA), "optional": (OPTIONAL_ROOT, "freesense.v2-optional/v1")}
# The channel file is read by devices on every check; the edge must revalidate it.
CHANNEL_CACHE = "no-cache"
MAX_CHANNEL = 65536


class SystemSession(publish.Session):
    role = "v2-system-writer"
    bucket = "freesense-pkg2"


def snapshot(archive: Path, record: Path, archive_hash: str, record_hash: str, staging: Path) -> list:
    return shared.snapshot(archive, record, archive_hash, record_hash, staging, repository="FreeSense-system",
                           schema=SYSTEM_SCHEMA, label="System")


def public_url(key: str) -> str:
    return shared.PUBLIC + "/" + urllib.parse.quote(key, safe="/")


def public_bytes(key: str, limit: int = MAX_CHANNEL, fetch=None) -> bytes:
    """A small public object through pkg2, with the publisher's user agent (the edge refuses the default one)."""
    opener = urllib.request.build_opener(publish.NoRedirect)
    request = urllib.request.Request(public_url(key), headers={"User-Agent": "freesense-v2-publish", "Cache-Control": "no-cache"})
    for attempt in range(1, publish.ATTEMPTS + 1):
        try:
            with (fetch or opener.open)(request, timeout=60) as response:
                body = response.read(limit + 1)
            publish.require(len(body) <= limit, f"oversized response for {key}")
            return body
        except urllib.error.HTTPError as error:
            if error.code not in (404, 429, 500, 502, 503, 504) or attempt == publish.ATTEMPTS:
                raise
        except OSError:
            if attempt == publish.ATTEMPTS:
                raise
        time.sleep(attempt * attempt)
    raise AssertionError("unreachable")


def verify_receipt(kind: str, digest: str, fetch=public_bytes) -> None:
    """The repository named by a digest is complete on pkg2: its receipt is live and names exactly that digest."""
    root, schema = RECEIPTS[kind]
    publish.require(publish.HEX.fullmatch(digest), f"invalid {kind} digest")
    receipt = json.loads(fetch(f"{root}/{digest}/amd64/complete.json", 4 * 1024 * 1024))
    publish.require(receipt.get("schema") == schema and receipt.get("fingerprint") == digest
                    and receipt.get("architecture") == "amd64" and receipt.get("files"),
                    f"the {kind} receipt on pkg2 is not that of {digest}")


def entry(kind: str, digest: str, build_id: str) -> dict:
    return {"digest": digest, "url": f"{shared.PUBLIC}/{RECEIPTS[kind][0]}/{digest}/amd64/", "build_id": build_id}


def merge_channel(current: dict | None, updates: dict, now: datetime) -> dict | None:
    """The new channel document, or None when it would not change. Entries of repositories not in `updates` stay."""
    publish.require(updates, "nothing to put in the channel")
    if current is None:
        current = {"schema": CHANNEL_SCHEMA, "channel": "devel", "repositories": {}}
    publish.require(current.get("schema") == CHANNEL_SCHEMA and current.get("channel") == "devel"
                    and isinstance(current.get("repositories"), dict),
                    "the channel file on pkg2 is not a devel channel of this schema; it is not replaced")
    for name, kept in current["repositories"].items():
        publish.require(isinstance(kept, dict) and publish.HEX.fullmatch(str(kept.get("digest"))),
                        f"the channel entry {name} is not valid; the file is not replaced")
    repositories = {**current["repositories"], **updates}
    if repositories == current["repositories"]:
        return None
    return {"schema": CHANNEL_SCHEMA, "channel": "devel", "updated": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "repositories": dict(sorted(repositories.items()))}


def read_channel(session: publish.Session, run=publish.aws) -> tuple[dict | None, str | None]:
    """The channel file as stored (not through the edge) and its ETag; (None, None) when it does not exist yet."""
    found = publish.head(CHANNEL, session, run)
    if found is None:
        return None, None
    publish.require(found.get("ContentLength", MAX_CHANNEL + 1) <= MAX_CHANNEL and found.get("ETag"), "the channel file is unusable")
    with tempfile.TemporaryDirectory(prefix="freesense-channel.") as directory:
        target = Path(directory) / "channel.json"
        status, output = run(["s3api", "get-object", "--bucket", session.bucket, "--key", CHANNEL, "--endpoint-url", publish.ENDPOINT,
                              "--if-match", found["ETag"], str(target)], session.credentials())
        publish.require(status == 0 and target.is_file(), f"reading the channel file failed: {output.strip()[-200:]}")
        return json.loads(target.read_text(encoding="utf-8")), found["ETag"]


def write_channel(document: dict, etag: str | None, session: publish.Session, run=publish.aws, public=public_bytes) -> None:
    body = (json.dumps(document, indent=1) + "\n").encode()
    with tempfile.TemporaryDirectory(prefix="freesense-channel.") as directory:
        path = Path(directory) / "devel.json"
        path.write_bytes(body)
        condition = ["--if-match", etag] if etag else ["--if-none-match", "*"]
        status, output = run(["s3api", "put-object", "--bucket", session.bucket, "--key", CHANNEL, "--body", str(path),
                              "--endpoint-url", publish.ENDPOINT, *condition, "--cache-control", CHANNEL_CACHE,
                              "--content-type", "application/json", "--metadata", f"sha256={publish.sha256(path)}"],
                             session.credentials())
        found = publish.head(CHANNEL, session, run)
        publish.require(found is not None and publish.same(found, path, publish.sha256(path)),
                        f"writing the channel file failed (status {status}): {output.strip()[-300:]}")
    publish.require(public(CHANNEL) == body, "the channel file on pkg2 is not the one just written")


def update_channel(updates: dict, session: publish.Session, run=publish.aws, public=public_bytes,
                   now=lambda: datetime.now(timezone.utc), say=print) -> bool:
    """Name the given digests in the channel. Every one must be live and complete first. True when the file changed."""
    current, etag = read_channel(session, run)
    document = merge_channel(current, updates, now())
    if document is None:
        say(f"the channel already names these digests: {CHANNEL}")
        return False
    write_channel(document, etag, session, run, public)
    say(f"channel moved: {CHANNEL}")
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--build-id", required=True)
    parser.add_argument("--artifact", type=Path)
    parser.add_argument("--repository-sha256", default="")
    parser.add_argument("--record-sha256", default="")
    parser.add_argument("--optional-digest", default="")
    args = parser.parse_args()
    publish.require(publish.BUILD_ID.fullmatch(args.build_id), "invalid 2.0 build ID")
    system = bool(args.repository_sha256 or args.record_sha256 or args.artifact)
    publish.require(system or args.optional_digest, "neither a System repository nor an Optional digest to publish")
    publish.require(not system or (args.artifact and args.repository_sha256 and args.record_sha256),
                    "a System publication needs --artifact, --repository-sha256 and --record-sha256")
    shared.require_release_key(os.environ.get("OPTIONAL_RELEASE_KEY_SHA256", ""), shared.PUBLIC_KEY)
    session = SystemSession(dict(os.environ))
    updates = {}
    if system:
        with tempfile.TemporaryDirectory(prefix="freesense-system-publish.") as staging:
            objects = snapshot(args.artifact / "system-repository.tar", args.artifact / "system.json",
                               args.repository_sha256, args.record_sha256, Path(staging))
            shared.upload(objects, args.repository_sha256, session, root=ROOT)
        verify_receipt("system", args.repository_sha256)
        updates["system"] = entry("system", args.repository_sha256, args.build_id)
    if args.optional_digest:
        verify_receipt("optional", args.optional_digest)
        updates["optional"] = entry("optional", args.optional_digest, args.build_id)
    update_channel(updates, session)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as stream:
            stream.write(f"## Published for {args.build_id}\n\n" + "".join(f"- {name}: {value['url']}\n" for name, value in updates.items())
                         + f"- channel: {public_url(CHANNEL)}\n")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError, tarfile.TarError, subprocess.SubprocessError) as error:
        sys.exit(f"FAIL: {error}")
