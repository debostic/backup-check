#!/usr/bin/env python3
"""Checks for the second review. Each test is one numbered item."""
from __future__ import print_function

import json
import os
import subprocess
import sys
import tempfile
import unicodedata
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "backup_check.py")
NOW = "2026-06-09 12:05"
NEEDS_HEADER = "name,hardware_id,folders\n"
LOG_HEADER = "time,name,hardware_id,status,where,folders,skipped,note,tested_copy\n"
TWO = "PC-1,AA01,D:\\SQL; D:\\Shares\n"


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


class Round3Tests(unittest.TestCase):
    def test_01_failed_sql_job_is_not_blamed_on_shares(self):
        code, _, _, payload = run_check(
            NEEDS_HEADER + TWO,
            LOG_HEADER
            + "2026-06-09 01:00,PC-1,AA01,COMPLETED,cloud,D:\\SQL,,ok,\n"
            + "2026-06-09 02:00,PC-1,AA01,FAILED,cloud,D:\\SQL,,disk is full,\n",
        )
        self.assertEqual(code, 1)
        shares = " ".join(reasons_for(payload, "D:\\Shares")).lower()
        self.assertTrue(shares)
        self.assertNotIn("disk is full", shares)
        self.assertNotIn("last job failed", shares)

    def test_02_running_sql_job_is_not_blamed_on_shares(self):
        code, _, _, payload = run_check(
            NEEDS_HEADER + TWO,
            LOG_HEADER + "2026-06-09 09:00,PC-1,AA01,RUNNING,cloud,D:\\SQL,,40% done,\n",
        )
        self.assertEqual(code, 1)
        shares = " ".join(reasons_for(payload, "D:\\Shares")).lower()
        sql = " ".join(reasons_for(payload, "D:\\SQL")).lower()
        self.assertIn("running", sql)
        self.assertNotIn("running", shares)

    def test_03_shares_skip_is_not_hidden_by_later_sql_copy(self):
        code, _, _, payload = run_check(
            NEEDS_HEADER + TWO,
            LOG_HEADER
            + "2026-06-09 00:30,PC-1,AA01,COMPLETED WITH WARNINGS,cloud,D:\\Shares,D:\\Shares\\HR,warn,\n"
            + "2026-06-09 01:30,PC-1,AA01,COMPLETED,cloud,D:\\SQL,,ok,\n",
        )
        shares = " ".join(reasons_for(payload, "D:\\Shares"))
        self.assertIn("D:\\Shares\\HR", shares)
        self.assertNotIn("saved D:\\SQL", shares)

    def test_04_local_shares_copy_is_not_hidden_by_later_sql_copy(self):
        code, _, _, payload = run_check(
            NEEDS_HEADER + TWO,
            LOG_HEADER
            + "2026-06-09 00:30,PC-1,AA01,COMPLETED,local,D:\\Shares,,ok,\n"
            + "2026-06-09 01:30,PC-1,AA01,COMPLETED,cloud,D:\\SQL,,ok,\n",
        )
        shares = " ".join(reasons_for(payload, "D:\\Shares")).lower()
        self.assertIn("local", shares)
        self.assertNotIn("saved d:\\sql", shares)

    def test_05_failed_shares_job_is_not_hidden_by_later_sql_copy(self):
        code, _, _, payload = run_check(
            NEEDS_HEADER + TWO,
            LOG_HEADER
            + "2026-06-09 00:30,PC-1,AA01,FAILED,cloud,D:\\Shares,,access denied,\n"
            + "2026-06-09 01:30,PC-1,AA01,COMPLETED,cloud,D:\\SQL,,ok,\n",
        )
        shares = " ".join(reasons_for(payload, "D:\\Shares")).lower()
        self.assertIn("access denied", shares)
        self.assertNotIn("saved d:\\sql", shares)

    def test_06_running_reason_says_last_copy_was_local(self):
        code, _, _, payload = run_check(
            NEEDS_HEADER + "PC-1,AA01,C:\\Users\n",
            LOG_HEADER
            + "2026-06-09 01:00,PC-1,AA01,COMPLETED,local,C:\\Users,,ok,\n"
            + "2026-06-09 09:00,PC-1,AA01,RUNNING,cloud,C:\\Users,,40% done,\n",
        )
        reason = " ".join(payload["computers"][0]["reasons"]).lower()
        self.assertIn("running", reason)
        self.assertIn("local", reason)

    def test_07_old_failed_restore_test_is_not_called_usable(self):
        code, _, _, payload = run_check(
            NEEDS_HEADER + "PC-1,AA01,C:\\Users\n",
            LOG_HEADER
            + "2026-06-07 01:00,PC-1,AA01,COMPLETED,cloud,C:\\Users,,ok,\n"
            + "2026-06-07 02:00,PC-1,AA01,RESTORE TEST FAILED,,,,,2026-06-07 01:00\n",
        )
        reason = " ".join(payload["computers"][0]["reasons"]).lower()
        self.assertIn("restore test", reason)
        self.assertNotIn("usable", reason)

    def test_08_failed_job_reason_mentions_old_restore_failure(self):
        code, _, _, payload = run_check(
            NEEDS_HEADER + "PC-1,AA01,C:\\Users\n",
            LOG_HEADER
            + "2026-06-08 11:00,PC-1,AA01,COMPLETED,cloud,C:\\Users,,ok,\n"
            + "2026-06-08 12:00,PC-1,AA01,RESTORE TEST FAILED,,,,,2026-06-08 11:00\n"
            + "2026-06-09 02:00,PC-1,AA01,FAILED,cloud,C:\\Users,,disk is full,\n",
        )
        reason = " ".join(payload["computers"][0]["reasons"]).lower()
        self.assertIn("disk is full", reason)
        self.assertIn("restore test", reason)

    def test_09_wildcard_is_judged_by_the_folder_before_it(self):
        code, _, _, payload = run_check(
            NEEDS_HEADER + "PC-1,AA01,C:\\Users\n",
            LOG_HEADER + "2026-06-09 01:00,PC-1,AA01,COMPLETED WITH WARNINGS,cloud,C:\\Users,C:\\U*,warn,\n",
        )
        self.assertEqual(code, 1)
        self.assertEqual(payload["not_safe"], ["AA01"])

    def test_10_network_paths_are_not_treated_as_drive_letters(self):
        code, _, _, payload = run_check(
            NEEDS_HEADER + "PC-1,AA01,C:\\Users\n",
            LOG_HEADER
            + "2026-06-09 01:00,PC-1,AA01,COMPLETED WITH WARNINGS,cloud,C:\\Users,\\\\PC-1\\C$\\Users\\bob,warn,\n",
        )
        self.assertEqual(code, 1)
        self.assertEqual(payload["not_safe"], ["AA01"])

        code, _, _, payload = run_check(
            NEEDS_HEADER + "PC-1,AA01,\\\\files\\books\n",
            LOG_HEADER
            + "2026-06-09 01:00,PC-1,AA01,COMPLETED WITH WARNINGS,cloud,\\\\files\\books,\\\\10.0.0.5\\books\\2026,warn,\n",
        )
        self.assertEqual(code, 1)
        self.assertEqual(payload["not_safe"], ["AA01"])

    def test_11_csv_errors_exit_2_without_a_traceback(self):
        needs, log = write_pair(
            NEEDS_HEADER + "PC-1,AA01,C:\\Users\n",
            LOG_HEADER
            + '2026-06-09 01:00,PC-1,AA01,COMPLETED,cloud,C:\\Users,,"half a note,\n'
            + "2026-06-09 02:00,PC-1,AA01,RESTORE TEST FAILED,,,,,2026-06-09 01:00\n"
            + '2026-06-09 03:00,PC-1,AA01,COMPLETED,cloud,C:\\Users,,"ok",\n',
        )
        proc = subprocess.Popen(
            [sys.executable, SCRIPT, needs, log, "--now", NOW],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        out, err = proc.communicate()
        self.assertEqual(proc.returncode, 2)
        self.assertNotIn(b"Traceback", err)
        self.assertTrue(err.strip())

        needs, log = write_pair(
            NEEDS_HEADER + "PC-1,AA01,C:\\Users\n",
            LOG_HEADER + '2026-06-09 01:00,PC-1,AA01,COMPLETED,cloud,C:\\Users,,"%s",\n' % ("x" * 200000),
        )
        proc = subprocess.Popen(
            [sys.executable, SCRIPT, needs, log, "--now", NOW],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        out, err = proc.communicate()
        self.assertEqual(proc.returncode, 2)
        self.assertNotIn(b"Traceback", err)
        self.assertTrue(err.strip())

    def test_12_mac_folder_names_match_after_unicode_normalization(self):
        nfc = unicodedata.normalize("NFC", "/Users/jos\u00e9")
        nfd = unicodedata.normalize("NFD", "/Users/jos\u00e9")
        self.assertNotEqual(nfc, nfd)
        code, _, _, payload = run_check(
            NEEDS_HEADER + "PC-1,AA01,%s\n" % nfc,
            LOG_HEADER
            + "2026-06-09 01:00,PC-1,AA01,COMPLETED WITH WARNINGS,cloud,%s,%s/Documents,warn,\n" % (nfc, nfd),
        )
        self.assertEqual(code, 1)
        self.assertEqual(payload["not_safe"], ["AA01"])

    def test_13_extra_spreadsheet_columns_are_ignored(self):
        code, _, err, payload = run_check(
            "name,hardware_id,folders,,\nPC-1,AA01,C:\\Users,,\n",
            LOG_HEADER + "2026-06-09 01:00,PC-1,AA01,COMPLETED,cloud,C:\\Users,,ok,\n",
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(payload["not_safe"], [])

        code, _, err, payload = run_check(
            "name,hardware_id,folders,note,note\nPC-1,AA01,C:\\Users,a,b\n",
            LOG_HEADER + "2026-06-09 01:00,PC-1,AA01,COMPLETED,cloud,C:\\Users,,ok,\n",
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(payload["not_safe"], [])

    def test_14_temp_files_with_tilde_can_be_clearly_outside(self):
        code, _, _, payload = run_check(
            NEEDS_HEADER + "PC-1,AA01,C:\\Users\n",
            LOG_HEADER
            + "2026-06-09 01:00,PC-1,AA01,COMPLETED WITH WARNINGS,cloud,C:\\Users,"
            + "C:\\Windows\\Temp\\~DF12.tmp; D:\\~$budget.xlsx,warn,\n",
        )
        self.assertEqual(code, 0)
        self.assertEqual(payload["not_safe"], [])

        code, _, _, payload = run_check(
            NEEDS_HEADER + "PC-1,AA01,C:\\Users\n",
            LOG_HEADER
            + "2026-06-09 01:00,PC-1,AA01,COMPLETED WITH WARNINGS,cloud,C:\\Users,C:\\PROGRA~1\\App,warn,\n",
        )
        self.assertEqual(code, 1)

    def test_15_long_path_prefix_is_converted_then_judged(self):
        code, _, _, payload = run_check(
            NEEDS_HEADER + "PC-1,AA01,C:\\Users\n",
            LOG_HEADER
            + "2026-06-09 01:00,PC-1,AA01,COMPLETED WITH WARNINGS,cloud,C:\\Users,\\\\?\\C:\\Windows\\Temp,warn,\n",
        )
        self.assertEqual(code, 0)
        self.assertEqual(payload["not_safe"], [])

        code, _, _, payload = run_check(
            NEEDS_HEADER + "PC-1,AA01,\\\\server\\share\n",
            LOG_HEADER
            + "2026-06-09 01:00,PC-1,AA01,COMPLETED,cloud,\\\\?\\UNC\\server\\share,,ok,\n",
        )
        self.assertEqual(code, 0)
        self.assertEqual(payload["not_safe"], [])

    def test_16_drive_letter_means_the_whole_drive(self):
        code, _, _, payload = run_check(
            NEEDS_HEADER + "PC-1,AA01,D:\n",
            LOG_HEADER
            + "2026-06-09 01:00,PC-1,AA01,COMPLETED WITH WARNINGS,cloud,D:\\,C:\\pagefile.sys,warn,\n",
        )
        self.assertEqual(code, 0)
        self.assertEqual(payload["not_safe"], [])

        code, _, _, payload = run_check(
            NEEDS_HEADER + "PC-1,AA01,D:\n",
            LOG_HEADER
            + "2026-06-09 01:00,PC-1,AA01,COMPLETED WITH WARNINGS,cloud,D:\\,D:\\Old,warn,\n",
        )
        self.assertEqual(code, 1)
        self.assertEqual(payload["not_safe"], ["AA01"])

    def test_17_missing_needs_wording(self):
        code, _, _, payload = run_check(
            NEEDS_HEADER + "PC-1,AA01,C:\\Users\n,BB02,\n",
            LOG_HEADER + "2026-06-09 01:00,PC-1,AA01,COMPLETED,cloud,C:\\Users,,ok,\n",
        )
        reasons = " ".join(
            reason for row in payload["computers"] for reason in row["reasons"]
        )
        self.assertNotIn("a folders", reasons)
        self.assertIn("folders", reasons)

    def test_18_untrusted_report_still_shows_the_unsafe_count(self):
        code, text, _, _ = run_check(
            NEEDS_HEADER + "PC-1,AA01,C:\\Users\nPC-2,BB02,C:\\Users\n",
            LOG_HEADER
            + "2026-06-09 01:00,PC-1,AA01,COMPLETED,cloud,C:\\Users,,ok,\n"
            + "2026-06-09 01:01,PC-1,,FAILED,cloud,C:\\Users,,disk full,\n",
            json_out=False,
        )
        lines = text.splitlines()
        self.assertIn("can't be trusted", lines[0].lower())
        self.assertIn("not safe", lines[1].lower())
        self.assertIn("1 of 2", lines[1])

    def test_19_name_mismatch_is_listed_under_also_check(self):
        code, text, _, payload = run_check(
            NEEDS_HEADER + "PC-1,AA01,C:\\Users\n",
            LOG_HEADER + "2026-06-09 01:00,RENAMED,AA01,COMPLETED,cloud,C:\\Users,,ok,\n",
            json_out=False,
        )
        self.assertEqual(code, 0)
        self.assertIn("Also check:", text)
        self.assertIn("RENAMED", text)
        self.assertIn("PC-1", text)


if __name__ == "__main__":
    unittest.main()
