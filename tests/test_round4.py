#!/usr/bin/env python3
"""Checks for the last review. Each test is one numbered item."""
from __future__ import print_function

import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "backup_check.py")
NOW = "2026-06-09 12:05"
NEEDS_HEADER = "name,hardware_id,folders\n"
LOG_HEADER = "time,name,hardware_id,status,where,folders,skipped,note,tested_copy\n"


def write_pair(needs_text, log_text):
    folder = tempfile.mkdtemp()
    needs = os.path.join(folder, "needs.csv")
    log = os.path.join(folder, "log.csv")
    with open(needs, "w") as handle:
        handle.write(needs_text)
    with open(log, "w") as handle:
        handle.write(log_text)
    return needs, log


def run_check(needs_text, log_text, json_out=True):
    needs, log = write_pair(needs_text, log_text)
    cmd = [sys.executable, SCRIPT, needs, log, "--now", NOW]
    if json_out:
        cmd.append("--json")
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out, err = proc.communicate()
    text = out.decode("utf-8", "replace")
    payload = json.loads(text) if json_out and text.strip().startswith("{") else None
    return proc.returncode, text, err.decode("utf-8", "replace"), payload


def reasons_for(payload, folder):
    return [reason for reason in payload["computers"][0]["reasons"] if reason.startswith(folder + ":")]


class Round4Tests(unittest.TestCase):
    def test_01_short_name_with_extension_is_not_proof(self):
        code, _, _, payload = run_check(
            NEEDS_HEADER + "PC-1,AA01,D:\\MyData Files.old\n",
            LOG_HEADER
            + "2026-06-09 01:00,PC-1,AA01,COMPLETED WITH WARNINGS,cloud,D:\\MyData Files.old,"
            + "D:\\MYDATA~1.OLD\\x,warn,\n",
        )
        self.assertEqual(code, 1)
        self.assertEqual(payload["not_safe"], ["AA01"])

    def test_02_non_path_item_matches_the_same_text(self):
        code, _, _, payload = run_check(
            NEEDS_HEADER + "PC-1,AA01,System State\n",
            LOG_HEADER + "2026-06-09 01:00,PC-1,AA01,COMPLETED,cloud,system state,,ok,\n",
        )
        self.assertEqual(code, 0)
        self.assertEqual(payload["not_safe"], [])
        self.assertEqual(payload["computers"][0]["reasons"], [])

        code, _, _, payload = run_check(
            NEEDS_HEADER + "PC-1,AA01,System State\n",
            LOG_HEADER
            + "2026-06-09 01:00,PC-1,AA01,COMPLETED WITH WARNINGS,cloud,System State,something,warn,\n",
        )
        self.assertEqual(code, 1)
        self.assertEqual(payload["not_safe"], ["AA01"])

    def test_03_unplaceable_skip_is_not_about_every_folder(self):
        code, _, _, payload = run_check(
            NEEDS_HEADER + "PC-1,AA01,D:\\SQL; D:\\Shares\n",
            LOG_HEADER
            + "2026-06-09 01:00,PC-1,AA01,COMPLETED WITH WARNINGS,cloud,D:\\SQL,outlook.pst,warn,\n",
        )
        sql = " ".join(reasons_for(payload, "D:\\SQL"))
        shares = " ".join(reasons_for(payload, "D:\\Shares"))
        self.assertIn("outlook.pst", sql)
        self.assertNotIn("outlook.pst", shares)
        self.assertTrue(shares)

        code, _, _, payload = run_check(
            NEEDS_HEADER + "PC-1,AA01,D:\\SQL; D:\\Shares\n",
            LOG_HEADER
            + "2026-06-09 09:00,PC-1,AA01,RUNNING,cloud,D:\\SQL,%TEMP%\\x,40% done,\n",
        )
        sql = " ".join(reasons_for(payload, "D:\\SQL")).lower()
        shares = " ".join(reasons_for(payload, "D:\\Shares")).lower()
        self.assertIn("running", sql)
        self.assertNotIn("running", shares)
        self.assertNotIn("%temp%", shares)

    def test_04_untrusted_report_does_not_say_all_safe(self):
        code, text, _, _ = run_check(
            NEEDS_HEADER + "PC-1,AA01,C:\\Users\nPC-2,BB02,C:\\Users\n",
            LOG_HEADER
            + "2026-06-09 01:00,PC-1,AA01,COMPLETED,cloud,C:\\Users,,ok,\n"
            + "2026-06-09 01:00,PC-2,BB02,COMPLETED,cloud,C:\\Users,,ok,\n"
            + "2026-06-09 01:01,PC-1,,FAILED,cloud,C:\\Users,,disk full,\n",
            json_out=False,
        )
        lines = text.splitlines()
        self.assertEqual(code, 1)
        self.assertIn("can't be trusted", lines[0].lower())
        self.assertNotIn("all 2 computers are safe", lines[1].lower())
        self.assertIn("no computer is marked unsafe so far", lines[1].lower())

    def test_05_reason_names_every_problem_with_the_copy(self):
        code, _, _, payload = run_check(
            NEEDS_HEADER + "PC-1,AA01,C:\\Users\n",
            LOG_HEADER
            + "2026-06-07 01:00,PC-1,AA01,COMPLETED WITH WARNINGS,local,C:\\Users,C:\\Users\\amy,warn,\n",
        )
        reason = " ".join(payload["computers"][0]["reasons"]).lower()
        self.assertIn("skipped", reason)
        self.assertIn("local", reason)
        self.assertTrue("26 hours" in reason or "too old" in reason or "more than" in reason)

    def test_06_csv_errors_are_plain_and_name_the_line(self):
        needs, log = write_pair(
            NEEDS_HEADER + "PC-1,AA01,C:\\Users\n",
            LOG_HEADER + '2026-06-09 01:00,PC-1,AA01,COMPLETED,cloud,C:\\Users,,"half a note,\n',
        )
        proc = subprocess.Popen(
            [sys.executable, SCRIPT, needs, log, "--now", NOW],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        _, err = proc.communicate()
        text = err.decode("utf-8", "replace").lower()
        self.assertEqual(proc.returncode, 2)
        self.assertNotIn("traceback", text)
        self.assertNotIn("expected after", text)
        self.assertIn("line", text)
        self.assertTrue("quot" in text or "quote" in text)

        needs, log = write_pair(
            NEEDS_HEADER + "PC-1,AA01,C:\\Users\n",
            LOG_HEADER + '2026-06-09 01:00,PC-1,AA01,COMPLETED,cloud,C:\\Users,,"%s",\n' % ("x" * 200000),
        )
        proc = subprocess.Popen(
            [sys.executable, SCRIPT, needs, log, "--now", NOW],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        _, err = proc.communicate()
        text = err.decode("utf-8", "replace").lower()
        self.assertEqual(proc.returncode, 2)
        self.assertNotIn("traceback", text)
        self.assertIn("line", text)
        self.assertTrue("too long" in text or "too large" in text)

    def test_07_name_mismatch_ignores_capitals(self):
        code, text, _, _ = run_check(
            NEEDS_HEADER + "PC-1,AA01,C:\\Users\n",
            LOG_HEADER + "2026-06-09 01:00,pc-1,AA01,COMPLETED,cloud,C:\\Users,,ok,\n",
            json_out=False,
        )
        self.assertEqual(code, 0)
        self.assertNotIn("Also check:", text)
        self.assertNotIn("pc-1", text)


if __name__ == "__main__":
    unittest.main()
