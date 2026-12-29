#!/usr/bin/env python3
"""Checks for ordinary folder names with odd characters, and for true reasons."""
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


def run_rows(needs, logs, json_out=False):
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
    text = (out + err).decode("utf-8", "replace")
    payload = json.loads(out.decode("utf-8")) if json_out and out.strip().startswith(b"{") else None
    return proc.returncode, text, payload


def log_line(folders, skipped="", status=None, when="2026-06-09 01:00", name="PC-1", hw="AA01"):
    return [when, name, hw, status or ("COMPLETED WITH WARNINGS" if skipped else "COMPLETED"), "cloud", folders, skipped, "", ""]


class OddNameTests(unittest.TestCase):
    def test_plus_and_ampersand_names_are_one_folder(self):
        for folder in (r"D:\Projects\C++", r"D:\Dev\Notepad++", r"D:\R&D", "/Users/amy/C++/src"):
            parent = folder.rsplit("/" if folder.startswith("/") else "\\", 1)[0]
            code, _, payload = run_rows([["PC-1", "AA01", folder]], [log_line(parent)], json_out=True)
            self.assertEqual(code, 0, folder)
            self.assertEqual(payload["not_safe"], [], folder)

    def test_smiths_apostrophe_path_is_one_folder(self):
        code, _, payload = run_rows(
            [["PC-1", "AA01", "/Volumes/The Smiths'/2026"]],
            [log_line("/Volumes/The Smiths'/2026")],
            json_out=True,
        )
        self.assertEqual(code, 0)
        self.assertEqual(payload["not_safe"], [])

    def test_onedrive_note_after_skip_is_not_proof(self):
        needed = r"C:\Users\amy\OneDrive - Contoso"
        code, _, payload = run_rows(
            [["PC-1", "AA01", needed]],
            [log_line(r"C:\Users", needed + " (access denied)")],
            json_out=True,
        )
        self.assertEqual(code, 1)
        self.assertEqual(payload["not_safe"], ["AA01"])

    def test_other_note_starts_are_not_proof(self):
        for note in (" -> locked", " — locked", ' "locked"', "(locked)"):
            code, _, payload = run_rows(
                [["PC-1", "AA01", r"C:\Books"]],
                [log_line("C:\\", r"C:\Books" + note)],
                json_out=True,
            )
            self.assertEqual(code, 1, note)

    def test_strasse_is_not_strasse_eszett_when_copied(self):
        code, _, payload = run_rows(
            [["PC-1", "AA01", r"D:\Straße"]],
            [log_line(r"D:\Strasse")],
            json_out=True,
        )
        self.assertEqual(code, 1)
        self.assertEqual(payload["not_safe"], ["AA01"])

    def test_strasse_skip_still_matches_with_casefold(self):
        code, _, payload = run_rows(
            [["PC-1", "AA01", r"D:\Straße"]],
            [log_line("D:\\", r"D:\STRASSE")],
            json_out=True,
        )
        self.assertEqual(code, 1)

    def test_excel_short_id_with_plus_is_blank(self):
        code, text, _ = run_rows(
            [["PC-1", "1E+15", r"C:\Books"]],
            [log_line(r"C:\Books", hw="1E+15")],
        )
        self.assertEqual(code, 1)
        self.assertIn("1E+15", text)

    def test_joined_log_folders_do_not_say_nothing_was_listed(self):
        code, text, _ = run_rows(
            [["PC-1", "AA01", r"C:\Books"]],
            [log_line(r"C:\Books, D:\SQL")],
        )
        self.assertEqual(code, 1)
        self.assertIn("semicolon", text.lower())
        self.assertNotIn("does not list any folders", text.lower())
        self.assertNotIn("saved nothing", text.lower())

    def test_dotdot_log_folder_says_plain_path(self):
        code, text, _ = run_rows(
            [["PC-1", "AA01", r"C:\Books"]],
            [log_line(r"C:\Users\..\Books")],
        )
        self.assertEqual(code, 1)
        self.assertIn("plain path", text.lower())
        self.assertIn("line", text.lower())
        self.assertNotIn("does not list any folders", text.lower())

    def test_fake_needs_id_is_said_once(self):
        code, text, _ = run_rows(
            [["PC-1", "N/A", r"C:\Books"]],
            [log_line(r"C:\Books", hw="ZZ01")],
        )
        self.assertEqual(code, 1)
        self.assertIn("N/A", text)
        self.assertIn("line", text.lower())
        self.assertNotIn("missing hardware id", text.lower())

    def test_three_names_are_listed_in_plain_english(self):
        code, text, _ = run_rows(
            [["PC-1", "AA01", r"C:\Books"]],
            [
                log_line(r"C:\Books", name="PC-1"),
                log_line(r"C:\Books", name="PC-2"),
                log_line(r"C:\Books", name="PC-3"),
            ],
        )
        self.assertEqual(code, 1)
        self.assertIn("PC-1, PC-2 and PC-3", text)
        self.assertNotIn("two names", text.lower())

    def test_missing_hardware_id_heading_has_one_pair_of_brackets(self):
        code, text, _ = run_rows(
            [["PC-1", "", r"C:\Books"]],
            [log_line(r"C:\Books")],
        )
        self.assertEqual(code, 1)
        self.assertIn("PC-1 (no hardware ID)", text)
        self.assertNotIn("((no hardware ID))", text)


if __name__ == "__main__":
    unittest.main()
