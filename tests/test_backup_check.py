#!/usr/bin/env python3
"""Hand-written checks for backup_check.py. No eval folder required."""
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


def run_check(needs_rows, log_rows, extra=None, expect_json=True):
    extra = extra or []
    folder = tempfile.mkdtemp()
    needs = os.path.join(folder, "needs.csv")
    log = os.path.join(folder, "log.csv")
    with open(needs, "w") as handle:
        handle.write(NEEDS_HEADER)
        handle.write("".join(needs_rows))
    with open(log, "w") as handle:
        handle.write(LOG_HEADER)
        handle.write("".join(log_rows))
    cmd = [sys.executable, SCRIPT, needs, log, "--now", NOW] + extra
    if expect_json:
        cmd.append("--json")
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out, err = proc.communicate()
    text = out.decode("utf-8")
    payload = json.loads(text) if expect_json and proc.returncode in (0, 1) and text.strip() else None
    return proc.returncode, text, err.decode("utf-8"), payload


def ids(payload):
    return set(payload["not_safe"])


class BackupCheckTests(unittest.TestCase):
    def test_one_folder_copied_other_failed(self):
        code, _, _, payload = run_check(
            ["COUNTER-36,10A1,D:\\SQL; D:\\Shares\n"],
            [
                "2026-06-09 01:30,COUNTER-36,10A1,COMPLETED,cloud,D:\\SQL,,4682 files,\n",
                "2026-06-09 05:06,COUNTER-36,10A1,FAILED,cloud,D:\\Shares,,disk is full,\n",
            ],
        )
        self.assertEqual(code, 1)
        self.assertEqual(ids(payload), {"10A1"})
        self.assertTrue(any("D:\\Shares" in reason for reason in payload["computers"][0]["reasons"]))

    def test_skipped_needed_folder(self):
        code, _, _, payload = run_check(
            ["MGR-22,1B88,C:\\Users; C:\\Books\n"],
            [
                "2026-06-09 00:26,MGR-22,1B88,COMPLETED WITH WARNINGS,cloud,C:\\Users; C:\\Books,C:\\Books,skipped books,\n",
            ],
        )
        self.assertEqual(code, 1)
        self.assertEqual(ids(payload), {"1B88"})
        self.assertTrue(any("skipped" in reason.lower() for reason in payload["computers"][0]["reasons"]))

    def test_skipped_something_inside_needed_folder(self):
        code, _, _, payload = run_check(
            ["FRONT-01,AA01,C:\\Users\n"],
            [
                "2026-06-09 01:00,FRONT-01,AA01,COMPLETED WITH WARNINGS,cloud,C:\\Users,C:\\Users\\Public,skipped public,\n",
            ],
        )
        self.assertEqual(code, 1)
        self.assertEqual(ids(payload), {"AA01"})

    def test_skipped_outside_needed_folder_is_harmless(self):
        code, _, _, payload = run_check(
            ["MGR-30,155A,D:\\Jobs\n"],
            [
                "2026-06-09 00:19,MGR-30,155A,COMPLETED WITH WARNINGS,cloud,D:\\Jobs,C:\\pagefile.sys,ok,\n",
            ],
        )
        self.assertEqual(code, 0)
        self.assertEqual(ids(payload), set())

    def test_old_computer_same_name_is_ignored(self):
        code, _, _, payload = run_check(
            ["BOOKS-16,A10A,D:\\Jobs\n"],
            [
                "2026-06-09 01:00,BOOKS-16,BDEF,COMPLETED,cloud,D:\\Jobs,,old pc,\n",
                "2026-06-07 20:44,BOOKS-16,A10A,COMPLETED,cloud,D:\\Jobs,,too old,\n",
            ],
        )
        self.assertEqual(code, 1)
        self.assertEqual(ids(payload), {"A10A"})
        self.assertTrue(any("BDEF" in note for note in payload["notes"]))

    def test_newest_restore_failed_older_copy_still_good(self):
        code, _, _, payload = run_check(
            ["BOOKS-26,45D8,D:\\Jobs\n"],
            [
                "2026-06-08 19:27,BOOKS-26,45D8,COMPLETED,cloud,D:\\Jobs,,older,\n",
                "2026-06-08 21:02,BOOKS-26,45D8,RESTORE TEST PASSED,,,,,2026-06-08 19:27\n",
                "2026-06-09 01:20,BOOKS-26,45D8,COMPLETED,cloud,D:\\Jobs,,newest,\n",
                "2026-06-09 03:30,BOOKS-26,45D8,RESTORE TEST FAILED,,,,,2026-06-09 01:20\n",
            ],
        )
        self.assertEqual(code, 0)
        self.assertEqual(ids(payload), set())

    def test_old_restore_failed_newest_fine(self):
        code, _, _, payload = run_check(
            ["OFFICE-19,59B1,E:\\Data\n"],
            [
                "2026-06-08 13:16,OFFICE-19,59B1,COMPLETED,cloud,E:\\Data,,older,\n",
                "2026-06-09 01:01,OFFICE-19,59B1,COMPLETED,cloud,E:\\Data,,newest,\n",
                "2026-06-09 03:11,OFFICE-19,59B1,RESTORE TEST FAILED,,,,,2026-06-08 13:16\n",
            ],
        )
        self.assertEqual(code, 0)
        self.assertEqual(ids(payload), set())

    def test_still_running_does_not_count(self):
        code, _, _, payload = run_check(
            ["MGR-01,2C70,E:\\Data\n"],
            [
                "2026-06-08 09:15,MGR-01,2C70,COMPLETED,cloud,E:\\Data,,too old,\n",
                "2026-06-09 09:28,MGR-01,2C70,RUNNING,cloud,E:\\Data,,81% done,\n",
            ],
        )
        self.assertEqual(code, 1)
        self.assertEqual(ids(payload), {"2C70"})
        self.assertTrue(any("still running" in reason for reason in payload["computers"][0]["reasons"]))

    def test_finished_at_edge_of_window_counts(self):
        code, _, _, payload = run_check(
            ["EDGE-01,ED01,C:\\Users\n"],
            ["2026-06-08 10:05,EDGE-01,ED01,COMPLETED,cloud,C:\\Users,,edge,\n"],
        )
        self.assertEqual(code, 0)
        self.assertEqual(ids(payload), set())

    def test_finished_just_outside_window_does_not_count(self):
        code, _, _, payload = run_check(
            ["EDGE-02,ED02,C:\\Users\n"],
            ["2026-06-08 10:04,EDGE-02,ED02,COMPLETED,cloud,C:\\Users,,outside,\n"],
        )
        self.assertEqual(code, 1)
        self.assertEqual(ids(payload), {"ED02"})

    def test_windows_paths_ignore_case_and_trailing_slash(self):
        code, _, _, payload = run_check(
            ["WIN-01,AA02,C:\\Users\n"],
            ["2026-06-09 01:00,WIN-01,AA02,COMPLETED,cloud,c:\\users\\,,ok,\n"],
        )
        self.assertEqual(code, 0)
        self.assertEqual(ids(payload), set())

    def test_parent_folder_covers_needed_folder(self):
        code, _, _, payload = run_check(
            ["WIN-02,AA03,C:\\Users\\Dan\n"],
            ["2026-06-09 01:00,WIN-02,AA03,COMPLETED,cloud,C:\\Users,,ok,\n"],
        )
        self.assertEqual(code, 0)
        self.assertEqual(ids(payload), set())

    def test_unknown_status_is_not_safe(self):
        code, _, _, payload = run_check(
            ["WIN-03,AA04,C:\\Users\n"],
            [
                "2026-06-09 01:00,WIN-03,AA04,COMPLETED,cloud,C:\\Users,,ok,\n",
                "2026-06-09 02:00,WIN-03,AA04,PAUSED,cloud,C:\\Users,,odd,\n",
            ],
        )
        self.assertEqual(code, 1)
        self.assertEqual(ids(payload), {"AA04"})
        self.assertTrue(any("don't know" in reason for reason in payload["computers"][0]["reasons"]))

    def test_blank_cells_on_needs_file_cannot_be_used(self):
        folder = tempfile.mkdtemp()
        needs = os.path.join(folder, "needs.csv")
        log = os.path.join(folder, "log.csv")
        with open(needs, "w") as handle:
            handle.write(NEEDS_HEADER)
            handle.write("WIN-04,,C:\\Users\n")
        with open(log, "w") as handle:
            handle.write(LOG_HEADER)
        proc = subprocess.Popen(
            [sys.executable, SCRIPT, needs, log, "--now", NOW],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        _, err = proc.communicate()
        self.assertEqual(proc.returncode, 2)
        self.assertIn("missing", err.decode("utf-8").lower())

    def test_blank_status_is_not_safe(self):
        code, _, _, payload = run_check(
            ["WIN-05,AA05,C:\\Users\n"],
            ["2026-06-09 01:00,WIN-05,AA05,,cloud,C:\\Users,,,\n"],
        )
        self.assertEqual(code, 1)
        self.assertEqual(ids(payload), {"AA05"})

    def test_bad_date_is_not_safe(self):
        code, _, _, payload = run_check(
            ["WIN-06,AA06,C:\\Users\n"],
            ["not-a-date,WIN-06,AA06,COMPLETED,cloud,C:\\Users,,,\n"],
        )
        self.assertEqual(code, 1)
        self.assertEqual(ids(payload), {"AA06"})

    def test_future_time_is_not_safe(self):
        code, _, _, payload = run_check(
            ["WIN-07,AA07,C:\\Users\n"],
            ["2026-06-09 13:00,WIN-07,AA07,COMPLETED,cloud,C:\\Users,,,\n"],
        )
        self.assertEqual(code, 1)
        self.assertEqual(ids(payload), {"AA07"})
        self.assertTrue(any("after the check time" in reason for reason in payload["computers"][0]["reasons"]))

    def test_restore_test_that_matches_no_copy(self):
        code, _, _, payload = run_check(
            ["WIN-08,AA08,C:\\Users\n"],
            [
                "2026-06-09 01:00,WIN-08,AA08,COMPLETED,cloud,C:\\Users,,,\n",
                "2026-06-09 02:00,WIN-08,AA08,RESTORE TEST FAILED,,,,,2026-06-09 00:01\n",
            ],
        )
        self.assertEqual(code, 1)
        self.assertEqual(ids(payload), {"AA08"})
        self.assertTrue(any("not in the log" in reason for reason in payload["computers"][0]["reasons"]))

    def test_duplicate_hardware_ids(self):
        code, _, _, payload = run_check(
            ["WIN-09,AA09,C:\\Users\n", "WIN-10,AA09,D:\\Jobs\n"],
            [
                "2026-06-09 01:00,WIN-09,AA09,COMPLETED,cloud,C:\\Users,,,\n",
                "2026-06-09 01:01,WIN-10,AA09,COMPLETED,cloud,D:\\Jobs,,,\n",
            ],
        )
        self.assertEqual(code, 1)
        self.assertEqual(ids(payload), {"AA09"})
        self.assertTrue(all(not row["safe"] for row in payload["computers"]))

    def test_log_line_for_computer_not_on_list(self):
        code, text, _, payload = run_check(
            ["WIN-11,AA11,C:\\Users\n"],
            [
                "2026-06-09 01:00,WIN-11,AA11,COMPLETED,cloud,C:\\Users,,,\n",
                "2026-06-09 01:05,OLD-11,ZZ11,COMPLETED,cloud,C:\\Users,,,\n",
            ],
        )
        self.assertEqual(code, 0)
        self.assertEqual(ids(payload), set())
        self.assertTrue(any("ZZ11" in note for note in payload["notes"]))
        code, text, _, _ = run_check(
            ["WIN-11,AA11,C:\\Users\n"],
            [
                "2026-06-09 01:00,WIN-11,AA11,COMPLETED,cloud,C:\\Users,,,\n",
                "2026-06-09 01:05,OLD-11,ZZ11,COMPLETED,cloud,C:\\Users,,,\n",
            ],
            expect_json=False,
        )
        self.assertIn("ZZ11", text)
        self.assertIn("not on the needs list", text)

    def test_local_copy_is_not_enough(self):
        code, _, _, payload = run_check(
            ["SRV-02,1A28,C:\\Users\n"],
            ["2026-06-09 00:48,SRV-02,1A28,COMPLETED,local,C:\\Users,,,\n"],
        )
        self.assertEqual(code, 1)
        self.assertEqual(ids(payload), {"1A28"})

    def test_missing_file_exit_2(self):
        proc = subprocess.Popen(
            [sys.executable, SCRIPT, "no-such-needs.csv", "no-such-log.csv"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        proc.communicate()
        self.assertEqual(proc.returncode, 2)

    def test_plain_english_starts_with_count(self):
        code, text, _, _ = run_check(
            ["WIN-12,AA12,C:\\Users\n", "WIN-13,AA13,C:\\Users\n"],
            ["2026-06-09 01:00,WIN-12,AA12,COMPLETED,cloud,C:\\Users,,,\n"],
            expect_json=False,
        )
        self.assertEqual(code, 1)
        self.assertTrue(text.startswith("1 of 2 computers are not safe."))
        self.assertIn("WIN-13 (AA13)", text)


if __name__ == "__main__":
    unittest.main()
