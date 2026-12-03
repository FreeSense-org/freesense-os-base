#!/usr/bin/env python3
"""Record the signed System repository (stage repo, signed by build/sign-repo) in the publication handoff.

usage: record_system.py REPOSITORY OUTPUT   (OUTPUT already holds system-repository.tar, made from REPOSITORY)

Writes OUTPUT/system.json, the inventory of REPOSITORY/All, and prints the two checksums the publisher is given.
"""
# Copyright (c) 2026 The FreeSense Project. SPDX-License-Identifier: Apache-2.0

import argparse
import json
from pathlib import Path

import source
import stages


def record(repository: Path, output: Path) -> dict:
    packages = stages.listing(repository / "All")
    if not packages or not (repository / "packagesite.pkg").is_file():
        raise ValueError(f"{repository} is not a System package repository with a catalogue")
    archive = output / "system-repository.tar"
    if not archive.is_file():
        raise ValueError("the repository archive is missing")
    (output / "system.json").write_text(json.dumps({"repository": "FreeSense-system", "packages": packages}, indent=1) + "\n",
                                        encoding="utf-8", newline="\n")
    return {"repository_sha256": source.sha256(archive), "record_sha256": source.sha256(output / "system.json")}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    for name, value in record(args.repository, args.output).items():
        print(f"{name}={value}")
