"""Offline publication of the signed System repository and the devel channel file."""
# Copyright (c) 2026 The FreeSense Project. SPDX-License-Identifier: Apache-2.0

from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/ci"))
import publish
import publish_optional
import publish_system as system

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
A, B, C = "a" * 64, "b" * 64, "c" * 64


class Bucket:
    """A fake freesense-pkg2 that honours If-Match and If-None-Match like R2."""

    def __init__(self):
        self.objects = {}
        self.puts = []

    def __call__(self, command, environment):
        args = dict(zip(command[2:-1:2], command[3::2])) if command[1] == "get-object" else dict(zip(command[2::2], command[3::2]))
        key = args["--key"]
        if command[1] == "head-object":
            found = self.objects.get(key)
            return (0, json.dumps({"ContentLength": len(found[0]), "ETag": found[1], "Metadata": {"sha256": found[2]}})) if found else (254, "404")
        if command[1] == "get-object":
            if "--if-match" in args and args["--if-match"] != self.objects[key][1]:
                return 254, "412"
            Path(command[-1]).write_bytes(self.objects[key][0])
            return 0, "{}"
        body = Path(args["--body"]).read_bytes()
        if "--if-none-match" in args and key in self.objects:
            return 254, "412"
        if "--if-match" in args and (key not in self.objects or self.objects[key][1] != args["--if-match"]):
            return 254, "412"
        self.objects[key] = (body, f'"etag{len(self.puts)}"', args["--metadata"].removeprefix("sha256="))
        self.puts.append(key)
        return 0, "{}"


class SystemTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.bucket = Bucket()
        self.session = system.SystemSession({})
        patcher = patch.object(self.session, "credentials", return_value={})
        patcher.start()
        self.addCleanup(patcher.stop)

    def live(self):
        return lambda key, limit=0: self.bucket.objects[key][0]

    def test_system_snapshot_uses_its_own_record_schema_and_native_members(self):
        contents = {"All/FreeBSD-kernel-freesense-16.0.pkg": b"kernel", "meta": b"m", "meta.conf": b"m", "packagesite.pkg": b"signed"}
        archive, record = self.root / "system-repository.tar", self.root / "system.json"
        with tarfile.open(archive, "w") as tar:
            for name, body in contents.items():
                member = tarfile.TarInfo("./" + name)
                member.size = len(body)
                tar.addfile(member, io.BytesIO(body))
        packages = [{"file": "FreeBSD-kernel-freesense-16.0.pkg", "sha256": hashlib.sha256(b"kernel").hexdigest(), "size": 6}]
        record.write_text(json.dumps({"repository": "FreeSense-system", "packages": packages}), encoding="utf-8")
        staging = self.root / "staging"
        staging.mkdir()
        objects = system.snapshot(archive, record, publish.sha256(archive), publish.sha256(record), staging)
        self.assertEqual("complete.json", objects[-1][0])
        self.assertEqual("freesense.v2-system/v1", json.loads(objects[-1][1].read_bytes())["schema"])
        url = publish_optional.upload(objects, publish.sha256(archive), self.session, self.bucket,
                                      lambda key, path, digest: self.assertEqual(path.read_bytes(), self.bucket.objects[key][0]),
                                      root=system.ROOT)
        self.assertEqual(f"{publish_optional.PUBLIC}/v2/system/{publish.sha256(archive)}/amd64/", url)
        self.assertTrue(all(key.startswith("v2/system/") for key in self.bucket.puts))
        self.assertTrue(self.bucket.puts[-1].endswith("/complete.json"))
        # An Optional record is not a System record.
        record.write_text(json.dumps({"repository": "FreeSense-optional", "packages": packages}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "unexpected repository"):
            system.snapshot(archive, record, publish.sha256(archive), publish.sha256(record), staging)

    def test_channel_is_created_then_keeps_the_other_repository(self):
        self.assertTrue(system.update_channel({"system": system.entry("system", A, "2.0.0-dev.20261203.1")}, self.session, self.bucket,
                                              self.live(), lambda: NOW, lambda _: None))
        first = json.loads(self.bucket.objects[system.CHANNEL][0])
        self.assertEqual({"system"}, set(first["repositories"]))
        self.assertTrue(system.update_channel({"optional": system.entry("optional", B, "2.0.0-dev.20261203.2")}, self.session,
                                              self.bucket, self.live(), lambda: NOW, lambda _: None))
        second = json.loads(self.bucket.objects[system.CHANNEL][0])
        self.assertEqual({"system", "optional"}, set(second["repositories"]))
        self.assertEqual(A, second["repositories"]["system"]["digest"])
        self.assertEqual(B, second["repositories"]["optional"]["digest"])
        self.assertTrue(system.update_channel({"system": system.entry("system", C, "x")}, self.session, self.bucket, self.live(),
                                              lambda: NOW, lambda _: None))
        third = json.loads(self.bucket.objects[system.CHANNEL][0])
        self.assertEqual((C, B), (third["repositories"]["system"]["digest"], third["repositories"]["optional"]["digest"]))

    def test_unchanged_channel_is_not_written_and_a_foreign_one_is_not_replaced(self):
        entries = {"system": system.entry("system", A, "b")}
        system.update_channel(entries, self.session, self.bucket, self.live(), lambda: NOW, lambda _: None)
        writes = len(self.bucket.puts)
        self.assertFalse(system.update_channel(entries, self.session, self.bucket, self.live(), lambda: NOW, lambda _: None))
        self.assertEqual(writes, len(self.bucket.puts))
        for bad in ({"schema": "other", "channel": "devel", "repositories": {}},
                    {"schema": system.CHANNEL_SCHEMA, "channel": "devel", "repositories": {"system": {"digest": "short"}}}):
            with self.subTest(bad), self.assertRaisesRegex(ValueError, "not replaced|not valid"):
                system.merge_channel(bad, entries, NOW)

    def test_a_concurrent_change_is_refused_by_the_etag(self):
        system.update_channel({"system": system.entry("system", A, "b")}, self.session, self.bucket, self.live(), lambda: NOW, lambda _: None)
        original = system.read_channel

        def stale(session, run):
            document, etag = original(session, run)
            self.bucket.objects[system.CHANNEL] = (self.bucket.objects[system.CHANNEL][0], '"moved"', "x")
            return document, etag

        with patch.object(system, "read_channel", stale), self.assertRaisesRegex(ValueError, "writing the channel file failed"):
            system.update_channel({"optional": system.entry("optional", B, "b")}, self.session, self.bucket, self.live(),
                                  lambda: NOW, lambda _: None)

    def test_channel_only_follows_a_live_complete_repository(self):
        good = json.dumps({"schema": "freesense.v2-system/v1", "fingerprint": A, "architecture": "amd64", "files": [{}]}).encode()
        system.verify_receipt("system", A, lambda key, limit: good)
        for body in (good.replace(A.encode(), B.encode()), b'{"schema": "freesense.v2-optional/v1"}'):
            with self.subTest(body), self.assertRaisesRegex(ValueError, "receipt"):
                system.verify_receipt("system", A, lambda key, limit: body)
        with self.assertRaises(ValueError):
            system.verify_receipt("system", "../x", lambda key, limit: good)
        with self.assertRaises(KeyError):
            system.verify_receipt("freebsd", A, lambda key, limit: good)

    def test_public_channel_mismatch_fails_after_the_write(self):
        with self.assertRaisesRegex(ValueError, "not the one just written"):
            system.update_channel({"system": system.entry("system", A, "b")}, self.session, self.bucket, lambda key, limit=0: b"stale",
                                  lambda: NOW, lambda _: None)

    def test_dedicated_broker_role_and_bucket(self):
        from test_publish import Broker
        from test_publish import OIDC
        broker = Broker(bucket=system.SystemSession.bucket)
        session = system.SystemSession(OIDC, fetcher=broker, now=lambda: broker.clock[0], say=lambda _: None)
        session.credentials()
        self.assertEqual("v2-system-writer", json.loads(broker.requests[-1].data)["role"])
        wrong = Broker()
        with self.assertRaisesRegex(ValueError, "another bucket"):
            system.SystemSession(OIDC, fetcher=wrong, now=lambda: wrong.clock[0], say=lambda _: None).credentials()

    def test_channel_entry_urls_are_immutable_digest_paths(self):
        self.assertEqual({"digest": A, "url": f"https://pkg2.freesense.org/v2/system/{A}/amd64/", "build_id": "i"},
                         system.entry("system", A, "i"))
        self.assertEqual(f"https://pkg2.freesense.org/v2/optional/{B}/amd64/", system.entry("optional", B, "i")["url"])


if __name__ == "__main__":
    unittest.main()
