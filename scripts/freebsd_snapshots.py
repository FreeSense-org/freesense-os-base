"""Select one dated pkgbase and cloud image set for both workers."""
import argparse
from pathlib import Path
import re
import subprocess
import sys

from resolve_multiarch_pin import TARGETS, image, pkgbase_repo


def fetch(url):
    return subprocess.check_output([
        "curl", "--fail", "--silent", "--show-error", "--location", "--proto", "=https",
        "--retry", "3", "--max-time", "90", url,
    ], text=True)


def select(directory, repos, images, minimum, read=fetch):
    roots = [*repos.values(), *images.values()]
    common = set.intersection(*(set(re.findall(r'href="([0-9]{8})/"', read(root + "/"))) for root in roots))
    for date in sorted(common, reverse=True):
        if date < minimum:
            break
        try:
            names = [set(re.findall(rf'href="CHECKSUM\.SHA256-({date}-[0-9a-f]{{12}}-[0-9]+)"',
                                    read(f"{root}/{date}/"))) for root in roots]
            if len(names[0]) != 1 or any(entry != names[0] for entry in names):
                raise ValueError("missing, ambiguous or mismatched checksums")
            snapshot = next(iter(names[0]))
            checksum = "/CHECKSUM.SHA256-" + snapshot
            for arch, (dist, package) in TARGETS.items():
                root = repos[arch] + "/" + date
                vm = images[arch] + "/" + date
                repo = directory / arch / "PKGBASE.SHA256"
                checks = directory / arch / "CHECKSUM.SHA256"
                repo.write_text(read(root + checksum))
                checks.write_text(read(vm + checksum))
                pkgbase_repo(repo, root, dist, package, snapshot)
                worker = image(checks, vm, dist, package, date, snapshot.split("-")[1])
                if not worker["url"].endswith(snapshot + "-ufs.qcow2.xz"):
                    raise ValueError(f"{arch} image generation mismatch")
            return snapshot
        except (ValueError, subprocess.CalledProcessError) as error:
            print(f"Skipping incomplete snapshot {date}: {error}", file=sys.stderr)
    raise ValueError(f"no complete dual-architecture FreeBSD snapshot since {minimum}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("minimum")
    parser.add_argument("repos", nargs=2)
    parser.add_argument("images", nargs=2)
    args = parser.parse_args()
    print(select(args.directory, dict(zip(TARGETS, args.repos)), dict(zip(TARGETS, args.images)), args.minimum))
