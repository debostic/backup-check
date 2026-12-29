#!/usr/bin/env python3
"""Checks for Mac and Linux paths joined by an odd space or a colon."""
from __future__ import print_function

import csv
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "backup_check.py")
NOW = "2026-06-09 12:05"
NH = ["name", "hardware_id", "folders"]
LH = ["time", "name", "hardware_id", "status", "where", "folders", "skipped", "note", "tested_copy"]


def write_csv(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def run_rows(needs, logs):
    folder = tempfile.mkdtemp()
    needs_path = os.path.join(folder, "needs.csv")
    log_path = os.path.join(folder, "log.csv")
    write_csv(needs_path, NH, needs)
    write_csv(log_path, LH, logs)
    proc = subprocess.Popen(
        [sys.executable, SCRIPT, needs_path, log_path, "--now", NOW],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    out, err = proc.communicate()
    return proc.returncode, (out + err).decode("utf-8", "replace")


def log_line(folders, skipped=""):
    return ["2026-06-09 01:00", "PC-1", "AA01", "COMPLETED WITH WARNINGS" if skipped else "COMPLETED", "cloud", folders, skipped, "", ""]


class JoinedPathTests(unittest.TestCase):
    def test_hard_space_and_colon_joins_are_not_one_folder(self):
        for join in ("\u00a0", ",\u00a0", " \u200b", "\u2003", ":"):
            code, _ = run_rows(
                [["PC-1", "AA01", "/Users/amy" + join + "/Volumes/Books"]],
                [log_line("/Users")],
            )
            self.assertEqual(code, 1, join)

    def test_ordinary_colon_and_smb_names_stay_safe(self):
        for folder in ("/Volumes/Q1: plans", "/Users/amy/a:b", "/Volumes/The Smiths'/2026", "smb://nas/files"):
            code, _ = run_rows(
                [["PC-1", "AA01", folder]],
                [log_line(folder)],
            )
            self.assertEqual(code, 0, folder)

    def test_missing_needs_lists_two_fields_in_plain_english(self):
        code, text = run_rows(
            [["PC-1", "", ""]],
            [log_line(r"C:\Users")],
        )
        self.assertEqual(code, 1)
        self.assertIn("missing hardware ID and folders", text)


if __name__ == "__main__":
    unittest.main()
