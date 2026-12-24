"""Release candidates (docs/release-policy.md, R10): locks, planning and gate."""
from __future__ import annotations

from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import release_lock  # noqa: E402
import stable_refresh  # noqa: E402


def load_script(name: str, relative: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check = load_script("freesense_rc_check", "scripts/check_release_locks.py")
farm = load_script("freesense_rc_farm", "scripts/stable_farm_plan.py")
gate = load_script("freesense_rc_gate", "scripts/stable_gate.py")
retention = load_script("freesense_rc_retention", "scripts/r2_retention.py")
POLICY = {"release": {"stable_train": "1.1", "development_train": "1.2", "candidate_train": "1.2"}}


def lock(name: str = "1.2.0-RC1", **changes) -> dict:
    return {
        "schema_version": "freesense.release-lock/v1", "release": name.split("-")[0], "product_version": name,
        "package_train": "1.2", "sealed": True,
        "source_sha": "1" * 40, "system_ports_sha": "2" * 40, "packages_sha": "3" * 40,
        "freebsd_source_sha": "4" * 40, "freebsd_ports_sha": "5" * 40, "freebsd_osversion": 1600033,
        "jail_object": "inputs/sha256/" + "6" * 64,
        "worker_image_sha256": "7" * 64, "worker_tools_sha256": "8" * 64,
        "arm64": {"jail_object": "inputs/sha256/" + "9" * 64}, **changes,
    }


class CandidateLockTests(unittest.TestCase):
    def tree(self, files: dict) -> Path:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        (root / "config/releases").mkdir(parents=True)
        (root / "config/release-candidates").mkdir()
        for name, document in files.items():
            (root / "config/release-candidates" / f"{name}.json").write_text(json.dumps(document), encoding="utf-8")
        return root

    def test_a_candidate_is_the_coming_release_with_its_own_product_version(self):
        root = self.tree({"1.2.0-RC1": lock()})
        loaded = release_lock.load_candidate(root, POLICY, "1.2.0-RC1")
        self.assertTrue(release_lock.is_candidate(loaded))
        self.assertEqual(release_lock.targets(loaded), ["amd64", "arm64"])
        self.assertEqual(release_lock.policy_for(POLICY, loaded)["release"]["development_version"], "1.2.0")

    def test_other_trains_names_and_labels_are_refused(self):
        root = self.tree({"1.2.0-RC1": lock(product_version="1.2.0-RELEASE")})
        for name in ("1.2.0-RC1", "1.2.0-RC2", "1.1.22-RC1", "1.2.0", "1.2.0-RC0", "1.3.0-RC1", "../1.2.0-RC1"):
            with self.subTest(name=name), self.assertRaises(SystemExit):
                release_lock.load_candidate(root, POLICY, name)

    def test_a_candidate_is_never_a_stable_release(self):
        with self.assertRaises(SystemExit):
            release_lock.validate(lock(), "1.2.0")
        self.assertFalse(release_lock.is_candidate(lock(product_version="1.2.0-RELEASE")))

    def test_numbers_run_without_gaps(self):
        self.assertEqual(check.check_candidates(self.tree({"1.2.0-RC1": lock(), "1.2.0-RC2": lock("1.2.0-RC2")})), [])
        self.assertEqual(check.check_candidates(self.tree({})), [])
        self.assertIn("without gaps", check.check_candidates(self.tree({"1.2.0-RC2": lock("1.2.0-RC2")}))[0])
        self.assertEqual(len(check.check_candidates(self.tree({"1.2.0-RC1": lock("1.2.0-RC2")}))), 1)

    def test_retention_keeps_the_builds_of_a_candidate(self):
        root = self.tree({"1.2.0-RC1": lock()})
        (root / "config/releases/withdrawn.json").write_text(json.dumps(
            {"schema_version": "freesense.withdrawn-releases/v1", "withdrawn": []}), encoding="utf-8")
        systems, packages = retention.lock_identities(retention.release_locks(root / "config"))
        self.assertEqual((systems, packages), ({("1" * 40, "4" * 40)}, {("3" * 40, "4" * 40)}))

    def test_the_checked_in_candidates_follow_the_policy(self):
        self.assertEqual(check.check_candidates(ROOT), [])


class CandidatePlanTests(unittest.TestCase):
    def test_the_farm_plans_from_the_candidate_lock_and_seeds_from_rc_then_devel(self):
        calls, seeds = [], []

        def run_plan(kind, release, *rest, testing_inputs=None):
            calls.append((kind, release, testing_inputs))
            return {}
        with mock.patch.object(farm.release_lock, "load_candidate", lambda root, policy, release: lock()), \
                mock.patch.object(farm, "run_plan", run_plan), \
                mock.patch.object(farm, "planning_closure", lambda system: {}), \
                mock.patch.object(farm, "stable_seed",
                                  lambda manifest, component, planned, channels: seeds.append(channels) or ""):
            result = farm.resolve("1.2.0-RC1", "4" * 40, "dedicated", ["amd64"])
        self.assertEqual(calls, [("system", "1.2.0-RC1", None), ("packages", "1.2.0-RC1", None)])
        self.assertEqual(seeds, [("rc", "devel")] * 2)
        self.assertEqual((result["lock"]["release"], list(result["targets"])), ("1.2.0", ["amd64"]))


class CandidateGateTests(unittest.TestCase):
    def run_gate(self, *args, sources=(), complete=()):
        with mock.patch.object(sys, "argv", ["stable_gate.py", "--release", "1.2.0-RC1", *args]), \
                mock.patch.object(gate.release_lock, "load_candidate", lambda root, policy, release: lock()), \
                mock.patch.object(gate, "check_sources", lambda *a: list(sources)), \
                mock.patch.object(gate, "check_candidate", lambda *a: list(complete)), \
                mock.patch.object(gate, "live_stable", side_effect=AssertionError("no soak time for a candidate")):
            return gate.main()

    def test_build_and_publish_pass(self):
        self.assertEqual(self.run_gate("--stage", "rc"), 0)
        self.assertEqual(self.run_gate("--stage", "rc-publish", "--system", "a", "--packages", "b"), 0)

    def test_sources_off_the_branch_and_an_unfinished_build_are_refused(self):
        self.assertEqual(self.run_gate("--stage", "rc", sources=["not on RELENG_1_2"]), 1)
        self.assertEqual(self.run_gate("--stage", "rc-publish", "--system", "a", "--packages", "b",
                                       complete=["not complete"]), 1)
        with self.assertRaises(SystemExit):
            self.run_gate("--stage", "rc-publish")


class CandidateProposalTests(unittest.TestCase):
    HEADS = {"freesense": "1" * 40, "freesense-system-ports": "2" * 40, "freesense-packages": "3" * 40}

    def test_the_lock_holds_the_branch_heads_and_the_pin(self):
        values = {key: value for key, value in lock().items() if key.startswith(("freebsd_", "worker_"))
                  or key in ("jail_object", "arm64")}
        with mock.patch.object(stable_refresh, "pin_values", lambda *a: values):
            made = stable_refresh.candidate_lock("1.2.0-RC1", POLICY, {}, self.HEADS, datetime.now(timezone.utc))
            self.assertEqual(made, lock())
            for name, heads in (("1.1.22-RC1", self.HEADS), ("1.2.0-RC1", {**self.HEADS, "freesense": None})):
                with self.subTest(name=name), self.assertRaises(SystemExit):
                    stable_refresh.candidate_lock(name, POLICY, {}, heads, datetime.now(timezone.utc))


if __name__ == "__main__":
    unittest.main()
