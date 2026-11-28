#!/usr/bin/env python3
"""Write base-provides.json from the pinned official pkgbase repository: record_base.py REPOSITORY.tar

Run it when the pin moves (lock.json freebsd_base): it checks the tar against the lock and records, for every package an
appliance could take, its dependencies and the shared libraries it needs and provides. `check` resolves from this file,
so it needs no download of the repository itself.
"""
# Copyright (c) 2026 The FreeSense Project. SPDX-License-Identifier: Apache-2.0

import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile

sys.dont_write_bytecode = True
BUILD = Path(__file__).resolve().parent
sys.path.insert(0, str(BUILD))
import source  # noqa: E402

# Never on an appliance: debug symbols, 32-bit libraries, the test suite and the source tree.
LEFT_OUT = re.compile(r"-(dbg|lib32|tests)(-|$)|^FreeBSD-(set-(src|tests|lib32|.*-dbg)|src|tests)")


def catalogue(archive: Path, directory: str) -> list[dict]:
    with tempfile.TemporaryDirectory() as temporary, tarfile.open(archive) as repository:
        member = repository.extractfile(f"./{directory}/packagesite.pkg")
        packed = Path(temporary) / "packagesite.pkg"
        packed.write_bytes(member.read())
        text = subprocess.run(["tar", "-xOf", str(packed), "packagesite.yaml"], check=True, capture_output=True).stdout
    return [json.loads(line) for line in text.decode("utf-8").splitlines() if line.strip()]


def record(entries: list[dict], version: str) -> dict:
    packages = {}
    for entry in entries:
        name = entry["name"]
        # The repository also carries pkg itself; ours comes from the package catalogue.
        if not name.startswith("FreeBSD-") or LEFT_OUT.search(name):
            continue
        if entry["version"] != version:
            raise ValueError(f"{name} is {entry['version']}, the lock says {version}")
        packages[name] = {key: sorted(entry.get(key) or []) for key in ("deps", "shlibs_required", "shlibs_provided")}
    return dict(sorted(packages.items()))


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    lock = json.loads((BUILD / "lock.json").read_text(encoding="utf-8"))
    entry, archive = lock["freebsd_base"], Path(sys.argv[1])
    if source.sha256(archive) != entry["sha256"]:
        sys.exit(f"FAIL: {archive} does not have the sha256 in the lock")
    value = {"comment": "Written by record_base.py from the pinned official pkgbase repository (lock.json freebsd_base).",
             "freebsd_commit": lock["freebsd_source"]["commit"], "pkgbase_sha256": entry["sha256"], "version": entry["version"],
             "packages": record(catalogue(archive, entry["directory"]), entry["version"])}
    (BUILD / "base-provides.json").write_text(json.dumps(value, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(value['packages'])} packages recorded")


if __name__ == "__main__":
    main()
