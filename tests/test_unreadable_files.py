#!/usr/bin/env python3
"""Regression checks for the review findings. Each test is one numbered item."""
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
SAFE_NEEDS = "PC-1,AA01,C:\\Users\n"
SAFE_LOG = "2026-06-09 01:00,PC-1,AA01,COMPLETED,cloud,C:\\Users,,ok,\n"


def write_pair(needs_text, log_text, needs_bytes=None, log_bytes=None):
    folder = tempfile.mkdtemp()
    needs = os.path.join(folder, "needs.csv")
    log = os.path.join(folder, "log.csv")
    if needs_bytes is None:
        with open(needs, "w") as handle:
            handle.write(needs_text)
    else:
        with open(needs, "wb") as handle:
            handle.write(needs_bytes)
    if log_bytes is None:
        with open(log, "w") as handle:
            handle.write(log_text)
    else:
        with open(log, "wb") as handle:
            handle.write(log_bytes)
    return needs, log


def run_files(needs, log, extra=None, json_out=True, env=None):
    extra = extra or []
    cmd = [sys.executable, SCRIPT, needs, log, "--now", NOW] + extra
    if json_out:
        cmd.append("--json")
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    out, err = proc.communicate()
    return proc.returncode, out, err


def run_check(needs_rows, log_rows, extra=None, json_out=True, env=None, needs_header=None, log_header=None):
    needs, log = write_pair(
        (needs_header or NEEDS_HEADER) + "".join(needs_rows),
        (log_header or LOG_HEADER) + "".join(log_rows),
    )
    code, out, err = run_files(needs, log, extra=extra, json_out=json_out, env=env)
    text = out.decode("utf-8", "replace")
    payload = None
    if json_out and text.strip().startswith("{"):
        payload = json.loads(text)
    return code, text, err.decode("utf-8", "replace"), payload


def skip_log(skipped):
    return "2026-06-09 01:00,PC-1,AA01,COMPLETED WITH WARNINGS,cloud,C:\\Users,%s,warn,\n" % skipped


class ReviewFixTests(unittest.TestCase):
    def test_01_unplaceable_skips_are_not_proof(self):
        cases = [
            ("outlook.pst", "C:\\Users"),
            ("*.pst", "C:\\Users"),
            ("C:\\*.pst", "C:\\Users"),
            ("%USERPROFILE%\\Documents", "C:\\Users"),
            ("\\\\?\\C:\\Users\\bob\\Documents", "C:\\Users"),
            ("\\\\?\\GLOBALROOT\\Device\\HarddiskVolumeShadowCopy7\\Users\\bob", "C:\\Users"),
            ("C:\\\\Users\\\\bob", "C:\\Users"),
            ("C:\\Windows\\..\\Users\\bob", "C:\\Users"),
            ("/users/Amy/Documents", "/Users/amy"),
        ]
        for skipped, needed in cases:
            code, _, _, payload = run_check(
                ["PC-1,AA01,%s\n" % needed],
                [skip_log(skipped) if needed.startswith("C:") else
                 "2026-06-09 01:00,PC-1,AA01,COMPLETED WITH WARNINGS,cloud,%s,%s,warn,\n" % (needed, skipped)],
            )
            self.assertEqual(code, 1, skipped)
            self.assertEqual(payload["not_safe"], ["AA01"], skipped)

    def test_01_clear_outside_skip_is_still_harmless(self):
        code, _, _, payload = run_check(
            [SAFE_NEEDS],
            ["2026-06-09 01:00,PC-1,AA01,COMPLETED WITH WARNINGS,cloud,C:\\Users,C:\\pagefile.sys,ok,\n"],
        )
        self.assertEqual(code, 0)
        self.assertEqual(payload["not_safe"], [])

    def test_02_warnings_with_empty_skipped_are_not_proof(self):
        code, _, _, payload = run_check(
            [SAFE_NEEDS],
            ["2026-06-09 01:00,PC-1,AA01,COMPLETED WITH WARNINGS,cloud,C:\\Users,,warn,\n"],
        )
        self.assertEqual(code, 1)
        self.assertEqual(payload["not_safe"], ["AA01"])

    def test_03_wrong_cell_count_cannot_count_as_a_clean_copy(self):
        needs, log = write_pair(
            NEEDS_HEADER + SAFE_NEEDS,
            LOG_HEADER + "2026-06-09 01:00,PC-1,AA01,COMPLETED WITH WARNINGS,cloud,C:\\Users\n",
        )
        code, out, err = run_files(needs, log, json_out=False)
        self.assertEqual(code, 2)
        self.assertTrue(err.strip())
        self.assertNotIn(b"Traceback", err)

        needs, log = write_pair(
            NEEDS_HEADER + SAFE_NEEDS,
            LOG_HEADER + "2026-06-09 01:00,PC-1,AA01,COMPLETED,cloud,C:\\Users, and more,,ok,\n",
        )
        code, out, err = run_files(needs, log, json_out=False)
        self.assertEqual(code, 2)

        needs, log = write_pair(
            NEEDS_HEADER + "PC-1,AA01,C:\\Users, extra\n",
            LOG_HEADER + SAFE_LOG,
        )
        code, out, err = run_files(needs, log, json_out=False)
        self.assertEqual(code, 2)

    def test_04_only_semicolon_splits_folders(self):
        code, _, _, payload = run_check(
            ["PC-1,AA01,D:\\Sales; D:\\Sales and Marketing\n"],
            ["2026-06-09 01:00,PC-1,AA01,COMPLETED,cloud,D:\\Sales; D:\\Research and Marketing,,ok,\n"],
        )
        self.assertEqual(code, 1)
        self.assertEqual(payload["not_safe"], ["AA01"])

        code, _, _, payload = run_check(
            [SAFE_NEEDS],
            ["2026-06-09 01:00,PC-1,AA01,COMPLETED,cloud,C:\\Users,,ok,\n",
             "2026-06-09 02:00,PC-1,AA01,RESTORE TEST PASSED,,,,,copy of 2026-06-09 01:00\n"],
        )
        self.assertEqual(code, 1)
        self.assertEqual(payload["not_safe"], ["AA01"])

    def test_05_blank_hardware_id_makes_the_result_untrusted(self):
        code, text, _, payload = run_check(
            [SAFE_NEEDS],
            [SAFE_LOG, "2026-06-09 01:01,PC-1,,FAILED,cloud,C:\\Users,,disk full,\n"],
        )
        self.assertEqual(code, 1)
        self.assertFalse(payload["trusted"])
        self.assertTrue(payload["untrusted_reasons"])
        code, text, _, _ = run_check(
            [SAFE_NEEDS],
            [SAFE_LOG, "2026-06-09 01:01,PC-1,,FAILED,cloud,C:\\Users,,disk full,\n"],
            json_out=False,
        )
        first = text.splitlines()[0].lower()
        self.assertIn("can't be trusted", first)
        self.assertNotIn("safe", first)
        self.assertNotIn("1 computers", text)

    def test_06_duplicate_headings_exit_2(self):
        needs, log = write_pair(
            NEEDS_HEADER + SAFE_NEEDS,
            "time,name,hardware_id,status,where,folders,skipped,note,tested_copy,status\n"
            "2026-06-09 01:00,PC-1,AA01,FAILED,cloud,C:\\Users,,x,,COMPLETED\n",
        )
        code, out, err = run_files(needs, log, json_out=False)
        self.assertEqual(code, 2)
        self.assertIn(b"status", err.lower())

    def test_07_old_odd_lines_do_not_keep_a_computer_unsafe(self):
        code, _, _, payload = run_check(
            [SAFE_NEEDS],
            [
                "2026-05-01 01:00,PC-1,AA01,CANCELLED,cloud,C:\\Users,,stopped,\n",
                "2026-05-01 02:00,PC-1,AA01,COMPLETED,cloud,,,no folders,\n",
                SAFE_LOG,
            ],
        )
        self.assertEqual(code, 0)
        self.assertEqual(payload["not_safe"], [])

    def test_08_blank_needs_row_does_not_stop_the_others(self):
        code, text, _, payload = run_check(
            ["PC-1,AA01,C:\\Users\n", ",BB02,C:\\Users\n", "PC-3,CC03,C:\\Users\n"],
            [
                SAFE_LOG,
                "2026-06-09 01:00,PC-3,CC03,COMPLETED,cloud,C:\\Users,,ok,\n",
            ],
        )
        self.assertEqual(code, 1)
        self.assertEqual(set(payload["not_safe"]), {"BB02"})
        self.assertTrue(any(row["hardware_id"] == "BB02" and not row["safe"] for row in payload["computers"]))
        self.assertTrue(any("name" in reason.lower() or "missing" in reason.lower()
                            for row in payload["computers"] if row["hardware_id"] == "BB02"
                            for reason in row["reasons"]))

    def test_09_unreadable_files_and_bad_hours_exit_2(self):
        needs, log = write_pair(NEEDS_HEADER + "PC-1,AA01,C:\\Users\n", LOG_HEADER + SAFE_LOG)
        with open(needs, "wb") as handle:
            handle.write(b"name,hardware_id,folders\nPC-1,AA01,C:\\Users\nR\xe9sum\xe9,BB02,C:\\Users\n")
        code, out, err = run_files(needs, log, json_out=False)
        self.assertEqual(code, 2)
        self.assertNotIn(b"Traceback", err)
        self.assertTrue(err.strip())

        utf16 = ("name,hardware_id,folders\nPC-1,AA01,C:\\Users\n").encode("utf-16")
        needs, log = write_pair("", LOG_HEADER + SAFE_LOG, needs_bytes=utf16)
        code, out, err = run_files(needs, log, json_out=False)
        self.assertEqual(code, 2)
        self.assertNotIn(b"Traceback", err)

        needs, log = write_pair(
            NEEDS_HEADER + SAFE_NEEDS,
            LOG_HEADER + SAFE_LOG,
            log_bytes=(LOG_HEADER + SAFE_LOG).encode("utf-8") + b"\x00",
        )
        code, out, err = run_files(needs, log, json_out=False)
        self.assertEqual(code, 2)
        self.assertNotIn(b"Traceback", err)

        needs, log = write_pair(NEEDS_HEADER + SAFE_NEEDS, LOG_HEADER + SAFE_LOG)
        for hours in ("nan", "inf", "1e12"):
            code, out, err = run_files(needs, log, extra=["--hours", hours], json_out=False)
            self.assertEqual(code, 2, hours)
            self.assertNotIn(b"Traceback", err)
            self.assertTrue(err.strip())

    def test_10_undisplayable_name_still_prints(self):
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "ascii"
        code, text, err, _ = run_check(
            ["\u6771\u4eac,AA01,C:\\Users\n"],
            [],
            json_out=False,
            env=env,
        )
        self.assertEqual(code, 1)
        self.assertNotIn("Traceback", err)
        self.assertTrue(text.strip())

    def test_11_running_after_failed_does_not_call_the_failure_a_copy(self):
        code, _, _, payload = run_check(
            [SAFE_NEEDS],
            [
                "2026-06-09 01:00,PC-1,AA01,FAILED,cloud,C:\\Users,,disk full,\n",
                "2026-06-09 09:00,PC-1,AA01,RUNNING,cloud,C:\\Users,,40% done,\n",
            ],
        )
        self.assertEqual(code, 1)
        reason = " ".join(payload["computers"][0]["reasons"])
        self.assertNotIn("last finished copy is from 2026-06-09 01:00", reason)
        self.assertTrue("no finished copy" in reason.lower() or "failed" in reason.lower())

    def test_12_running_reason_mentions_failed_restore_test(self):
        code, _, _, payload = run_check(
            [SAFE_NEEDS],
            [
                "2026-06-09 01:00,PC-1,AA01,COMPLETED,cloud,C:\\Users,,ok,\n",
                "2026-06-09 02:00,PC-1,AA01,RESTORE TEST FAILED,,,,,2026-06-09 01:00\n",
                "2026-06-09 09:00,PC-1,AA01,RUNNING,cloud,C:\\Users,,40% done,\n",
            ],
        )
        self.assertEqual(code, 1)
        reason = " ".join(payload["computers"][0]["reasons"]).lower()
        self.assertIn("restore test", reason)

    def test_13_line_numbers_survive_blank_and_multiline_rows(self):
        needs, log = write_pair(
            NEEDS_HEADER + SAFE_NEEDS,
            LOG_HEADER
            + "\n"
            + '2026-06-09 01:00,PC-1,AA01,COMPLETED,cloud,C:\\Users,,"line one\nline two",\n'
            + "not-a-date,PC-1,AA01,COMPLETED,cloud,C:\\Users,,,\n",
        )
        code, out, err = run_files(needs, log, json_out=True)
        payload = json.loads(out.decode("utf-8"))
        reasons = " ".join(payload["computers"][0]["reasons"])
        self.assertIn("line 5", reasons.lower())
        self.assertNotIn("line 3", reasons.lower())
        self.assertNotIn("line 4", reasons.lower())

    def test_14_skipped_reason_names_only_what_matters(self):
        code, _, _, payload = run_check(
            ["PC-1,AA01,C:\\Users; C:\\Books\n"],
            [
                "2026-06-09 01:00,PC-1,AA01,COMPLETED WITH WARNINGS,cloud,C:\\Users; C:\\Books,"
                "C:\\Books; C:\\pagefile.sys,warn,\n"
            ],
        )
        self.assertEqual(code, 1)
        reasons = payload["computers"][0]["reasons"]
        books = [reason for reason in reasons if "C:\\Books" in reason]
        self.assertTrue(books)
        self.assertTrue(any("C:\\Books" in reason and "pagefile" not in reason.lower() for reason in books))


if __name__ == "__main__":
    unittest.main()
