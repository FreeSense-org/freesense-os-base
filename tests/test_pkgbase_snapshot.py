"""Dated FreeBSD snapshots on partially synchronized mirrors."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from freebsd_snapshots import select


class SnapshotSelectionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.files = {}
        self.repos = {"amd64": "repo/x", "arm64": "repo/y"}
        self.images = {"amd64": "vm/x", "arm64": "vm/y"}
        for arch, name in (("amd64", "amd64"), ("arm64", "arm64-aarch64")):
            (self.directory / arch).mkdir()
            for base, kind, ext in ((self.repos, "pkgbase-repo", ".tar"),
                                    (self.images, "BASIC-CLOUDINIT", "-ufs.qcow2.xz")):
                root = base[arch] + "/"
                self.files[root] = '<a href="Latest/">'
                for date in ("20261109", "20261117"):
                    snapshot = date + "-abcdef123456-1234"
                    self.files[root] += f'<a href="{date}/">'
                    url = root + date + "/"
                    checksum = "CHECKSUM.SHA256-" + snapshot
                    self.files[url] = f'<a href="{checksum}">' * 2
                    filename = f"FreeBSD-16.0-CURRENT-{name}-{kind}-{snapshot}{ext}"
                    self.files[url + checksum] = f"SHA256 ({filename}) = {'a'*64}"

    def choose(self, minimum="20261109"):
        return select(self.directory, self.repos, self.images, minimum, self.files.__getitem__)

    def test_newest_complete(self):
        self.assertEqual(self.choose(), "20261117-abcdef123456-1234")

    def test_lagging_image(self):
        self.files["vm/y/"] = '<a href="20261109/">'
        self.assertTrue(self.choose().startswith("20261109"))
        with self.assertRaises(ValueError):
            self.choose("20261117")

    def test_ambiguous_or_mismatched(self):
        for listing in ("", '<a href="CHECKSUM.SHA256-20261117-0123456789ab-1234">',
                        self.files["repo/x/20261117/"] + '<a href="CHECKSUM.SHA256-20261117-0123456789ab-1234">'):
            self.files["repo/x/20261117/"] = listing
            self.assertTrue(self.choose().startswith("20261109"))

    def test_missing_image_record(self):
        self.files["vm/x/20261117/CHECKSUM.SHA256-20261117-abcdef123456-1234"] = ""
        self.assertTrue(self.choose().startswith("20261109"))
