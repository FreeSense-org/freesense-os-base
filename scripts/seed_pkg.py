"""Fetch the pkg-static package from the pinned signed catalog."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

from binary_seed import verify_catalogue
from resolve_worker_tools import _safe_remote_path, verify_download


def fetch_pkg(target, catalog, fingerprint, output):
    pinned = target["package_catalog"]
    if hashlib.sha256(catalog.read_bytes()).hexdigest() != pinned["sha256"]:
        raise ValueError("jail bootstrap catalog changed")
    records = verify_catalogue(catalog, fingerprint)
    packages = [item for item in records if item["name"] == "pkg" and item["origin"] == "ports-mgmt/pkg"]
    if len(packages) != 1:
        raise ValueError("expected exactly one official pkg bootstrap")
    package = packages[0]
    url = pinned["url"].rsplit("/", 1)[0] + "/" + _safe_remote_path(package["repopath"])
    subprocess.run(["curl", "--fail", "--location", "--proto", "=https", "--silent", "--show-error",
                    "--retry", "5", "--output", str(output), url], check=True)
    return verify_download(output, package["sum"], package["pkgsize"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("common", type=Path)
    parser.add_argument("arch", choices=("amd64", "arm64"))
    parser.add_argument("inputs", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    target = json.loads(args.common.read_text())["targets"][args.arch]
    fingerprint = json.loads((args.inputs / "worker-tools.json").read_text())["trusted_key_sha256"]
    print(fetch_pkg(target, args.inputs / "packagesite.pkg", fingerprint, args.output))
