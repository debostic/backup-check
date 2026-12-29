#!/usr/bin/env python3
"""Checks for untidy spreadsheet cells, notes, and hardware IDs."""
from __future__ import print_function

import csv
import json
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


def run_rows(needs, logs, json_out=True):
    folder = tempfile.mkdtemp()
    needs_path = os.path.join(folder, "needs.csv")
    log_path = os.path.join(folder, "log.csv")
    write_csv(needs_path, NH, needs)
    write_csv(log_path, LH, logs)
    cmd = [sys.executable, SCRIPT, needs_path, log_path, "--now", NOW]
    if json_out:
        cmd.append("--json")
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out, err = proc.communicate()
    text = out.decode("utf-8", "replace")
    payload = json.loads(text) if json_out and text.strip().startswith("{") else None
    return proc.returncode, text, err.decode("utf-8", "replace"), payload


def log_line(folders, skipped="", status=None, where="cloud", when="2026-06-09 01:00", name="PC-1", hw="AA01", note=""):
    return [when, name, hw, status or ("COMPLETED WITH WARNINGS" if skipped else "COMPLETED"), where, folders, skipped, note, ""]


class MessyFileTests(unittest.TestCase):
    def test_comma_joined_needs_are_not_one_folder(self):
        code, text, _, payload = run_rows(
            [["PC-1", "AA01", r"C:\Users\amy, D:\Books"]],
            [log_line(r"C:\Users")],
            json_out=False,
        )
        self.assertEqual(code, 1)
        self.assertIn("semicolon", text.lower())
        self.assertIn(r"C:\Users\amy, D:\Books", text)

    def test_line_break_separates_needed_folders(self):
        code, _, _, payload = run_rows(
            [["PC-1", "AA01", "C:\\Books\nD:\\SQL"]],
            [log_line(r"C:\Books; D:\SQL")],
        )
        self.assertEqual(code, 0)
        self.assertEqual(payload["not_safe"], [])

    def test_skipped_comma_list_hides_a_needed_folder(self):
        code, _, _, payload = run_rows(
            [["PC-1", "AA01", r"C:\Users\amy"]],
            [log_line(r"C:\Users", r"C:\pagefile.sys, C:\Users\amy")],
        )
        self.assertEqual(code, 1)
        self.assertEqual(payload["not_safe"], ["AA01"])

    def test_skipped_comma_list_of_system_files_is_harmless(self):
        code, _, _, payload = run_rows(
            [["PC-1", "AA01", r"C:\Books"]],
            [log_line("C:\\", r"C:\pagefile.sys, C:\hiberfil.sys")],
        )
        self.assertEqual(code, 0)
        self.assertEqual(payload["not_safe"], [])

    def test_skipped_comma_list_with_unplaceable_item_is_not_proof(self):
        code, _, _, payload = run_rows(
            [["PC-1", "AA01", r"C:\Books"]],
            [log_line("C:\\", r"C:\pagefile.sys, outlook.pst")],
        )
        self.assertEqual(code, 1)

    def test_quoted_comma_list_with_trailing_slash_is_not_one_folder(self):
        code, text, _, _ = run_rows(
            [["PC-1", "AA01", '/Volumes/My Data/,"/Volumes/Books"']],
            [log_line("/Volumes/My Data;/Volumes/Books")],
            json_out=False,
        )
        self.assertEqual(code, 1)
        self.assertIn("semicolon", text.lower())

    def test_ordinary_comma_name_stays_safe(self):
        code, _, _, payload = run_rows(
            [["PC-1", "AA01", r"D:\Smith, Jones and Co"]],
            [log_line(r"D:\Smith, Jones and Co")],
        )
        self.assertEqual(code, 0)
        self.assertEqual(payload["not_safe"], [])

    def test_log_folders_joined_by_comma_inside_window(self):
        code, text, _, _ = run_rows(
            [["PC-1", "AA01", r"C:\Books"]],
            [log_line(r"C:\Books, D:\SQL")],
            json_out=False,
        )
        self.assertEqual(code, 1)
        self.assertIn("semicolon", text.lower())
        self.assertIn("line", text.lower())

    def test_log_folders_joined_by_comma_before_window_are_ignored(self):
        code, _, _, payload = run_rows(
            [["PC-1", "AA01", r"C:\Books"]],
            [log_line(r"C:\Books, D:\SQL", when="2026-06-05 01:00"), log_line(r"C:\Books")],
        )
        self.assertEqual(code, 0)
        self.assertEqual(payload["not_safe"], [])

    def test_note_after_skipped_folder_is_not_proof(self):
        for note in (" (access denied)", " [in use]", " - in use", " – locked", ": access denied"):
            code, _, _, payload = run_rows(
                [["PC-1", "AA01", r"C:\Books"]],
                [log_line("C:\\", r"C:\Books" + note)],
            )
            self.assertEqual(code, 1, note)
            self.assertEqual(payload["not_safe"], ["AA01"], note)

    def test_longer_sibling_skip_stays_harmless(self):
        code, _, _, payload = run_rows(
            [["PC-1", "AA01", r"C:\Users\amy"]],
            [log_line(r"C:\Users", r"C:\Users\Amy Smith")],
        )
        self.assertEqual(code, 0)

    def test_invisible_characters_in_skip_are_ignored_for_comparison(self):
        code, _, _, payload = run_rows(
            [["PC-1", "AA01", r"C:\Books"]],
            [log_line("C:\\", "C:\\\u200bBooks")],
        )
        self.assertEqual(code, 1)
        code, _, _, payload = run_rows(
            [["PC-1", "AA01", r"C:\My Data"]],
            [log_line("C:\\", "C:\\My\u00a0Data")],
        )
        self.assertEqual(code, 1)

    def test_dotdot_in_needed_folder_is_not_a_plain_path(self):
        code, text, _, _ = run_rows(
            [["PC-1", "AA01", r"C:\Users\..\Books"]],
            [log_line(r"C:\Users")],
            json_out=False,
        )
        self.assertEqual(code, 1)
        self.assertIn("plain path", text.lower())

    def test_fake_hardware_ids_are_treated_as_blank(self):
        for hw in ("N/A", "None", "0000", "1.23457E+15", "To be filled by O.E.M."):
            code, text, _, _ = run_rows(
                [["PC-1", hw, r"C:\Books"]],
                [log_line(r"C:\Books", hw=hw)],
                json_out=False,
            )
            self.assertEqual(code, 1, hw)
            self.assertIn(hw, text)

    def test_real_hardware_ids_still_match(self):
        for hw in ("0001", "1E10", "4C4C4544-0051-3510-8052-B4C04F564433"):
            code, _, _, payload = run_rows(
                [["PC-1", hw, r"C:\Books"]],
                [log_line(r"C:\Books", hw=hw)],
            )
            self.assertEqual(code, 0, hw)
            self.assertEqual(payload["not_safe"], [])

    def test_one_id_under_two_names_in_the_window(self):
        code, text, _, _ = run_rows(
            [["PC-1", "AA01", r"C:\Books"]],
            [
                log_line(r"C:\Books", status="FAILED", name="PC-1"),
                log_line(r"C:\Books", when="2026-06-09 02:00", name="PC-2"),
            ],
            json_out=False,
        )
        self.assertEqual(code, 1)
        self.assertIn("PC-1", text)
        self.assertIn("PC-2", text)

    def test_renamed_computer_stays_a_note(self):
        code, text, _, _ = run_rows(
            [["PC-1", "AA01", r"C:\Books"]],
            [log_line(r"C:\Books", name="PC-1-OLD")],
            json_out=False,
        )
        self.assertEqual(code, 0)
        self.assertIn("PC-1-OLD", text)

    def test_unknown_where_and_multiline_note_wording(self):
        code, text, _, _ = run_rows(
            [["PC-1", "AA01", r"C:\Books"]],
            [log_line(r"C:\Books", where="Cloud (Wasabi)")],
            json_out=False,
        )
        self.assertEqual(code, 1)
        self.assertNotIn("is cloud (wasabi), not in the cloud", text.lower())
        self.assertIn("neither cloud nor local", text.lower())

        code, text, _, _ = run_rows(
            [["PC-1", "AA01", r"C:\Books"]],
            [log_line(r"C:\Books", status="FAILED", note="disk\nis full")],
            json_out=False,
        )
        self.assertEqual(code, 1)
        self.assertIn("disk is full", text)
        self.assertNotIn("disk\nis full", text)


if __name__ == "__main__":
    unittest.main()
