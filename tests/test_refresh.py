"""Tests for the periodic refresh: the live database must stay untouched unless a complete new one is ready."""
import os
import shutil
import sqlite3
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import refresh  # noqa: E402

LIVE = os.path.join(refresh.ROOT, "data", "railways.db")


class RefreshTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db = os.path.join(self.tmp, "railways.db")
        shutil.copy(LIVE, self.db)
        self.saved = (refresh.DATA, refresh.STATE_PATH, refresh.LOCK_PATH, refresh.LOG_PATH, refresh._run)
        refresh.DATA = self.tmp
        refresh.STATE_PATH = os.path.join(self.tmp, "state.json")
        refresh.LOCK_PATH = os.path.join(self.tmp, "lock")
        refresh.LOG_PATH = os.path.join(self.tmp, "log")

    def tearDown(self):
        refresh.DATA, refresh.STATE_PATH, refresh.LOCK_PATH, refresh.LOG_PATH, refresh._run = self.saved
        shutil.rmtree(self.tmp)

    def fake_run(self, fetch_ok=True, build="copy"):
        def run(cmd, log):
            if "fetch_osm_rail.py" in cmd[1]:
                return 0 if fetch_ok else 1
            out = cmd[cmd.index("--out") + 1]
            if build == "copy":
                shutil.copy(LIVE, out)
            elif build == "empty":
                con = sqlite3.connect(out)
                con.executescript("CREATE TABLE trains(a);CREATE TABLE stations(a);CREATE TABLE stops(a);CREATE TABLE states(a);")
                con.close()
            return 0
        return run

    def test_success_swaps_and_keeps_previous(self):
        before = os.stat(self.db).st_ino
        refresh._run = self.fake_run()
        ok, msg = refresh.refresh_now(self.db)
        self.assertTrue(ok, msg)
        self.assertTrue(os.path.exists(self.db + ".prev"))
        self.assertEqual(os.stat(self.db + ".prev").st_ino, before)  # the old file is the backup
        self.assertFalse(os.path.exists(self.db + ".new"))
        self.assertIsNotNone(refresh.status()["last_success"])

    def test_failed_download_keeps_live_db(self):
        before = os.stat(self.db).st_ino
        refresh._run = self.fake_run(fetch_ok=False)
        ok, msg = refresh.refresh_now(self.db)
        self.assertFalse(ok)
        self.assertEqual(os.stat(self.db).st_ino, before)
        self.assertIn("could not download", refresh.status()["last_error"])

    def test_incomplete_new_db_is_rejected(self):
        before = os.stat(self.db).st_ino
        refresh._run = self.fake_run(build="empty")
        ok, msg = refresh.refresh_now(self.db)
        self.assertFalse(ok)
        self.assertIn("rejected", msg)
        self.assertEqual(os.stat(self.db).st_ino, before)
        self.assertFalse(os.path.exists(self.db + ".new"))

    def test_schedule(self):
        os.environ["RAIL_REFRESH_DAYS"] = "0"
        try:
            self.assertIsNone(refresh.next_due())
            self.assertFalse(refresh.status()["enabled"])
            os.environ["RAIL_REFRESH_DAYS"] = "30"
            refresh.write_state(last_success=time.time())
            self.assertGreater(refresh.next_due(), time.time() + 29 * 86400)
            refresh.write_state(last_attempt=time.time() - 7 * 3600, last_error="boom")
            self.assertLess(refresh.next_due(), time.time())  # a failed attempt is retried after the retry delay
        finally:
            os.environ.pop("RAIL_REFRESH_DAYS")


if __name__ == "__main__":
    unittest.main()
