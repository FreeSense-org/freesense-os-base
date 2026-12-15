"""Recovery must use the previous verified pair and a new signed catalog."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import resolve_multiarch_pin as pin
import seed_pkg


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.previous = json.loads((ROOT / "config/freebsd-16.json").read_text())
        self.now = datetime.fromisoformat(self.previous["valid_until"]) + timedelta(days=19)
        snapshot = self.previous["bootstrap_snapshot"]
        self.meta = dict(reuse_snapshot=True, window_end=self.now.isoformat(),
                         build_date=snapshot["build_date"], revision=snapshot["revision_prefix"],
                         source_commit=snapshot["commit"], osversion=snapshot["osversion"],
                         pkgbase_snapshot=self.previous["targets"]["amd64"]["jail_seed"]["source"]["snapshot"],
                         trusted_key_sha256="a"*64)
        for arch in pin.TARGETS:
            (self.root / arch).mkdir()
            (self.root / arch / "packagesite.pkg").write_bytes(b"catalog")

    def resolve(self, security=False):
        worker = {"ports_sha": "f"*40, "osversion": self.meta["osversion"]}
        with patch.object(pin, "verify_catalogue", return_value=[]), \
                patch.object(pin, "resolve_worker_tools", return_value=worker):
            return pin.resolve(self.previous, self.root, self.meta, {}, security, self.now)

    def test_expired_pair_with_new_window(self):
        result = self.resolve()
        self.assertEqual(datetime.fromisoformat(result["valid_from"]), self.now)
        self.assertEqual(datetime.fromisoformat(result["valid_until"]), self.now + timedelta(days=14))
        for arch, target in result["targets"].items():
            old = self.previous["targets"][arch]
            self.assertEqual(target["worker_image_mirror"], old["worker_image"]["sha256"])
            self.assertEqual(target["jail_seed"]["mirror"], old["jail_seed"]["sha256"])
            self.assertNotIn("worker_image_compressed", target)

    def test_rejects_mismatch_and_early_reuse(self):
        with self.assertRaises(ValueError):
            self.resolve(True)
        with self.assertRaises(ValueError):
            pin.mirrored_inputs(self.previous, self.meta, "amd64", self.now - timedelta(days=20))
        self.previous["targets"]["arm64"]["jail_seed"]["source"]["snapshot"] = "different"
        with self.assertRaises(ValueError):
            self.resolve()

    def test_pkg_content_must_match_catalog(self):
        catalog = self.root / "amd64/packagesite.pkg"
        target = {"package_catalog": {"url": "https://example.invalid/packagesite.pkg",
                                      "sha256": hashlib.sha256(catalog.read_bytes()).hexdigest()}}
        output = self.root / "pkg.pkg"
        output.write_bytes(b"pkg")
        package = dict(name="pkg", origin="ports-mgmt/pkg", repopath="All/Hashed/pkg-2~2$abc.pkg",
                       sum=hashlib.sha256(b"pkg").hexdigest(), pkgsize=3)
        with patch.object(seed_pkg, "verify_catalogue", return_value=[package]), \
                patch.object(seed_pkg.subprocess, "run") as run:
            self.assertEqual(seed_pkg.fetch_pkg(target, catalog, "a"*64, output), package["sum"])
            self.assertTrue(run.call_args.args[0][-1].endswith(package["repopath"]))
            output.write_bytes(b"bad")
            with self.assertRaises(ValueError):
                seed_pkg.fetch_pkg(target, catalog, "a"*64, output)
            catalog.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                seed_pkg.fetch_pkg(target, catalog, "a"*64, output)
