#!/usr/bin/env python3
"""Check which computers have a backup you could restore from.

A computer is safe only when every folder it needs has at least one copy that
finished inside the time window, is in the cloud, and has not failed a restore
test. If this script cannot tell, the computer is not safe.
"""
from __future__ import print_function

import argparse
import csv
import json
import re
import sys
from datetime import datetime, timedelta

KNOWN = {
    "COMPLETED",
    "COMPLETED WITH WARNINGS",
    "FAILED",
    "RUNNING",
    "RESTORE TEST PASSED",
    "RESTORE TEST FAILED",
}
NEEDS_COLS = ("name", "hardware_id", "folders")
LOG_COLS = (
    "time",
    "name",
    "hardware_id",
    "status",
    "where",
    "folders",
    "skipped",
    "note",
    "tested_copy",
)
TIME_FORMATS = ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S")


class FileError(Exception):
    pass


def parse_time(text):
    text = (text or "").strip()
    if text.lower().startswith("copy of "):
        text = text[8:].strip()
    for fmt in TIME_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            pass
    return None


def split_paths(text):
    text = (text or "").strip()
    if not text:
        return []
    parts = re.split(r"\s*;\s*|\s+and\s+", text)
    return [p.strip() for p in parts if p.strip()]


def is_windows_path(path):
    return bool(re.match(r"^[A-Za-z]:", path) or "\\" in path)


def norm_path(path):
    path = (path or "").strip()
    if not path:
        return ""
    if is_windows_path(path):
        path = path.replace("/", "\\").casefold()
        if len(path) == 2 and path[1] == ":":
            return path + "\\"
        if len(path) > 3:
            path = path.rstrip("\\")
        return path
    if path != "/":
        path = path.rstrip("/")
    return path


def path_covers(copied, needed):
    copied, needed = norm_path(copied), norm_path(needed)
    if not copied or not needed:
        return False
    if copied == needed:
        return True
    sep = "\\" if is_windows_path(copied) or is_windows_path(needed) else "/"
    prefix = copied if copied.endswith(sep) else copied + sep
    return needed.startswith(prefix)


def skip_spoils(skipped, needed):
    return path_covers(skipped, needed) or path_covers(needed, skipped)


def copy_covers(folders, skipped, needed):
    if any(skip_spoils(item, needed) for item in skipped):
        return False
    return any(path_covers(folder, needed) for folder in folders)


def read_csv(path, required):
    try:
        handle = open(path, "r", newline="", encoding="utf-8-sig")
    except OSError as exc:
        raise FileError("Can't read %s: %s" % (path, exc))
    with handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise FileError("%s has no header row." % path)
        headers = [(h or "").strip().lower() for h in reader.fieldnames]
        missing = [col for col in required if col not in headers]
        if missing:
            raise FileError("%s is missing column(s): %s" % (path, ", ".join(missing)))
        rows = []
        for raw in reader:
            row = {}
            for key, value in raw.items():
                if key is None:
                    continue
                row[key.strip().lower()] = (value or "").strip()
            if not any(row.get(col) for col in required):
                continue
            rows.append(row)
        return rows


def load_needs(path):
    rows = read_csv(path, NEEDS_COLS)
    if not rows:
        raise FileError("%s has no computers." % path)
    computers = []
    for i, row in enumerate(rows, start=2):
        name, hw, folders = row.get("name", ""), row.get("hardware_id", ""), split_paths(row.get("folders", ""))
        if not name or not hw or not folders:
            raise FileError("%s line %d is missing a name, hardware ID, or folders." % (path, i))
        computers.append({"name": name, "hardware_id": hw, "hw_key": hw.casefold(), "folders": folders})
    return computers


def load_log(path):
    rows = read_csv(path, LOG_COLS)
    entries = []
    for i, row in enumerate(rows, start=2):
        entries.append(
            {
                "line": i,
                "time_text": row.get("time", ""),
                "when": parse_time(row.get("time", "")),
                "name": row.get("name", ""),
                "hardware_id": row.get("hardware_id", ""),
                "hw_key": row.get("hardware_id", "").casefold(),
                "status": " ".join(row.get("status", "").split()).upper(),
                "where": row.get("where", "").strip().lower(),
                "folders": split_paths(row.get("folders", "")),
                "skipped": split_paths(row.get("skipped", "")),
                "note": row.get("note", ""),
                "tested_copy": parse_time(row.get("tested_copy", "")),
                "tested_text": row.get("tested_copy", ""),
            }
        )
    return entries


def fmt(when):
    return when.strftime("%Y-%m-%d %H:%M") if when else "unknown time"


def fmt_hours(hours):
    return str(int(hours)) if float(hours).is_integer() else str(hours)


def check(computers, entries, now, hours):
    window_start = now - timedelta(hours=hours)
    notes = []
    by_hw = {}
    for computer in computers:
        by_hw.setdefault(computer["hw_key"], []).append(computer)

    duplicates = {hw for hw, group in by_hw.items() if len(group) > 1}
    listed = set(by_hw)
    unknown_ids = sorted({e["hardware_id"] for e in entries if e["hw_key"] and e["hw_key"] not in listed})
    if unknown_ids:
        notes.append(
            "The log has hardware IDs that are not on the needs list: %s."
            % ", ".join(unknown_ids)
        )

    copies_by_hw = {}
    failed_tests = {}
    problems = {hw: [] for hw in listed}

    for entry in entries:
        hw = entry["hw_key"]
        label = entry["hardware_id"] or "(blank hardware ID)"
        if not entry["hardware_id"]:
            notes.append("Log line %d has a blank hardware ID, so it was not matched to a computer." % entry["line"])
            continue
        if entry["when"] is None:
            msg = "Log line %d for %s has a bad or blank date (%s)." % (
                entry["line"],
                label,
                entry["time_text"] or "blank",
            )
            if hw in listed:
                problems[hw].append(msg)
            else:
                notes.append(msg)
            continue
        if entry["when"] > now:
            msg = "Log line %d for %s is dated %s, which is after the check time." % (
                entry["line"],
                label,
                fmt(entry["when"]),
            )
            if hw in listed:
                problems[hw].append(msg)
            else:
                notes.append(msg)
            continue
        if not entry["status"]:
            msg = "Log line %d for %s has a blank status." % (entry["line"], label)
            if hw in listed:
                problems[hw].append(msg)
            else:
                notes.append(msg)
            continue
        if entry["status"] not in KNOWN:
            msg = "Log line %d for %s has a status I don't know: %s." % (
                entry["line"],
                label,
                entry["status"],
            )
            if hw in listed:
                problems[hw].append(msg)
            else:
                notes.append(msg)
            continue
        if entry["status"].startswith("RESTORE TEST"):
            if entry["tested_copy"] is None:
                msg = "Log line %d for %s is a restore test that does not name a copy I can read." % (
                    entry["line"],
                    label,
                )
                if hw in listed:
                    problems[hw].append(msg)
                else:
                    notes.append(msg)
                continue
            copies_by_hw.setdefault(hw, [])
            continue
        if entry["status"] in ("COMPLETED", "COMPLETED WITH WARNINGS"):
            if not entry["where"]:
                msg = "Log line %d for %s finished but does not say where the copy went." % (entry["line"], label)
                if hw in listed:
                    problems[hw].append(msg)
                else:
                    notes.append(msg)
            if not entry["folders"]:
                msg = "Log line %d for %s finished but does not list any folders." % (entry["line"], label)
                if hw in listed:
                    problems[hw].append(msg)
                else:
                    notes.append(msg)
            copies_by_hw.setdefault(hw, []).append(entry)
        elif entry["status"] in ("FAILED", "RUNNING"):
            copies_by_hw.setdefault(hw, []).append(entry)

    for entry in entries:
        if entry["status"] not in ("RESTORE TEST PASSED", "RESTORE TEST FAILED"):
            continue
        if entry["when"] is None or entry["when"] > now or not entry["hardware_id"] or entry["tested_copy"] is None:
            continue
        hw = entry["hw_key"]
        matches = [
            copy
            for copy in copies_by_hw.get(hw, [])
            if copy["status"] in ("COMPLETED", "COMPLETED WITH WARNINGS") and copy["when"] == entry["tested_copy"]
        ]
        if not matches:
            msg = "Restore test on line %d for %s names copy %s, which is not in the log." % (
                entry["line"],
                entry["hardware_id"],
                fmt(entry["tested_copy"]),
            )
            if hw in listed:
                problems[hw].append(msg)
            else:
                notes.append(msg)
            continue
        if entry["status"] == "RESTORE TEST FAILED":
            failed_tests.setdefault(hw, set()).add(entry["tested_copy"])

    results = []
    for computer in computers:
        hw = computer["hw_key"]
        reasons = []
        if hw in duplicates:
            reasons.append("This hardware ID is listed more than once, so I can't tell which computer the log belongs to.")
        reasons.extend(problems.get(hw, []))
        copies = copies_by_hw.get(hw, [])
        failed = failed_tests.get(hw, set())
        folder_reasons = []
        for folder in computer["folders"]:
            if folder_is_safe(folder, copies, failed, window_start, now):
                continue
            folder_reasons.append(explain_folder(folder, copies, failed, window_start, now, hours))
        reasons.extend(folder_reasons)
        safe = not reasons
        results.append(
            {
                "name": computer["name"],
                "hardware_id": computer["hardware_id"],
                "safe": safe,
                "reasons": reasons,
            }
        )
    return results, notes


def qualifying_copies(folder, copies, failed, window_start, now):
    good = []
    for copy in copies:
        if copy["status"] not in ("COMPLETED", "COMPLETED WITH WARNINGS"):
            continue
        if copy["when"] < window_start or copy["when"] > now:
            continue
        if copy["where"] != "cloud":
            continue
        if copy["when"] in failed:
            continue
        if not copy_covers(copy["folders"], copy["skipped"], folder):
            continue
        good.append(copy)
    return good


def folder_is_safe(folder, copies, failed, window_start, now):
    return bool(qualifying_copies(folder, copies, failed, window_start, now))


def explain_folder(folder, copies, failed, window_start, now, hours):
    related = []
    for copy in copies:
        covers = copy_covers(copy["folders"], copy["skipped"], folder) or any(
            path_covers(item, folder) or path_covers(folder, item) for item in copy["folders"]
        )
        skipped_here = any(skip_spoils(item, folder) for item in copy["skipped"])
        if covers or skipped_here or not copy["folders"]:
            related.append(copy)
    related.sort(key=lambda item: item["when"] or datetime.min, reverse=True)

    in_window = [c for c in related if c["when"] and window_start <= c["when"] <= now]
    newest = in_window[0] if in_window else (related[0] if related else None)

    if newest is None:
        recent_other = [
            c
            for c in copies
            if c["status"] in ("COMPLETED", "COMPLETED WITH WARNINGS")
            and c["when"]
            and window_start <= c["when"] <= now
        ]
        if recent_other:
            copied = ", ".join(recent_other[0]["folders"]) or "nothing"
            return "%s: the copy from %s saved %s, not this folder." % (
                folder,
                fmt(recent_other[0]["when"]),
                copied,
            )
        if copies:
            return "%s: no usable copy of this folder is in the log." % folder
        return "%s: no backup of this folder is in the log." % folder

    if newest["status"] == "RUNNING" and newest["when"] >= window_start:
        older = [c for c in related if c is not newest]
        extra = ""
        if older:
            extra = " The last finished copy is from %s." % fmt(older[0]["when"])
        return "%s: a backup is still running (started %s).%s" % (folder, fmt(newest["when"]), extra)

    if newest["status"] == "FAILED" and newest["when"] >= window_start:
        why = " (%s)" % newest["note"] if newest["note"] else ""
        older_good = [
            c
            for c in related
            if c["status"] in ("COMPLETED", "COMPLETED WITH WARNINGS")
            and c["where"] == "cloud"
            and window_start <= c["when"] <= now
            and c["when"] not in failed
            and copy_covers(c["folders"], c["skipped"], folder)
        ]
        if older_good:
            return "%s: the newest job failed%s, and I could not confirm an older copy." % (folder, why)
        last_cloud = next(
            (
                c
                for c in related
                if c["status"] in ("COMPLETED", "COMPLETED WITH WARNINGS") and c["where"] == "cloud"
            ),
            None,
        )
        if last_cloud and last_cloud["when"] < window_start:
            return (
                "%s: the last job failed%s. The last cloud copy finished %s, more than %s hours ago."
                % (folder, why, fmt(last_cloud["when"]), fmt_hours(hours))
            )
        return "%s: the last job failed%s, and there is no usable cloud copy in the last %s hours." % (
            folder,
            why,
            fmt_hours(hours),
        )

    completed = [c for c in related if c["status"] in ("COMPLETED", "COMPLETED WITH WARNINGS")]
    recent_completed = [c for c in completed if window_start <= c["when"] <= now]
    if recent_completed:
        copy = recent_completed[0]
        if any(skip_spoils(item, folder) for item in copy["skipped"]) or not copy_covers(
            copy["folders"], copy["skipped"], folder
        ):
            if any(skip_spoils(item, folder) for item in copy["skipped"]):
                skipped = ", ".join(copy["skipped"])
                return "%s: the copy from %s skipped %s." % (folder, fmt(copy["when"]), skipped)
            copied = ", ".join(copy["folders"]) or "nothing"
            return "%s: the copy from %s saved %s, not this folder." % (folder, fmt(copy["when"]), copied)
        if copy["where"] != "cloud":
            older_cloud = next(
                (
                    c
                    for c in completed
                    if c["where"] == "cloud"
                    and window_start <= c["when"] <= now
                    and c["when"] not in failed
                    and copy_covers(c["folders"], c["skipped"], folder)
                ),
                None,
            )
            if older_cloud:
                return "%s: the newest copy is %s, and I could not confirm an older cloud copy." % (
                    folder,
                    copy["where"] or "somewhere unknown",
                )
            where = copy["where"] or "somewhere unknown"
            return "%s: the copy from %s is %s, not in the cloud." % (folder, fmt(copy["when"]), where)
        if copy["when"] in failed:
            return "%s: the cloud copy from %s failed its restore test, and no other copy in the last %s hours is usable." % (
                folder,
                fmt(copy["when"]),
                fmt_hours(hours),
            )

    last_cloud = next(
        (
            c
            for c in completed
            if c["where"] == "cloud" and copy_covers(c["folders"], c["skipped"], folder) and c["when"] not in failed
        ),
        None,
    )
    if last_cloud:
        return "%s: the last usable cloud copy finished %s, more than %s hours ago." % (
            folder,
            fmt(last_cloud["when"]),
            fmt_hours(hours),
        )
    if completed:
        copy = completed[0]
        return "%s: the last copy finished %s and is not a usable cloud copy of this folder." % (
            folder,
            fmt(copy["when"]),
        )
    return "%s: there is no finished cloud copy of this folder in the last %s hours." % (folder, fmt_hours(hours))


def render_text(results, notes, hours, now):
    unsafe = [row for row in results if not row["safe"]]
    lines = []
    if unsafe:
        lines.append("%d of %d computers are not safe." % (len(unsafe), len(results)))
    else:
        lines.append("All %d computers are safe." % len(results))
    lines.append("Checked as of %s, looking back %s hours." % (fmt(now), fmt_hours(hours)))
    for row in unsafe:
        lines.append("")
        lines.append("%s (%s)" % (row["name"], row["hardware_id"]))
        for reason in row["reasons"]:
            lines.append("  %s" % reason)
    if notes:
        lines.append("")
        lines.append("Also check:")
        for note in notes:
            lines.append("  %s" % note)
    return "\n".join(lines) + "\n"


def render_json(results, notes, hours, now):
    unsafe = [row for row in results if not row["safe"]]
    payload = {
        "now": fmt(now),
        "hours": hours,
        "safe": len(results) - len(unsafe),
        "not_safe_count": len(unsafe),
        "not_safe": [row["hardware_id"] for row in unsafe],
        "computers": results,
        "notes": notes,
    }
    return json.dumps(payload, indent=2) + "\n"


def parse_args(argv):
    parser = argparse.ArgumentParser(
        description="Say which computers do not have a backup you could restore from."
    )
    parser.add_argument("needs", help="CSV of computers: name, hardware_id, folders")
    parser.add_argument("log", help="CSV of backup log lines")
    parser.add_argument("--hours", type=float, default=26, help="how far back a copy may have finished (default 26)")
    parser.add_argument("--now", help="check as of this time, YYYY-MM-DD HH:MM (default: now)")
    parser.add_argument("--json", action="store_true", help="print JSON instead of plain English")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv if argv is not None else sys.argv[1:])
    if args.hours <= 0:
        sys.stderr.write("--hours must be greater than 0.\n")
        return 2
    if args.now:
        now = parse_time(args.now)
        if now is None:
            sys.stderr.write("Can't read --now. Use YYYY-MM-DD HH:MM.\n")
            return 2
    else:
        now = datetime.now().replace(second=0, microsecond=0)
    try:
        computers = load_needs(args.needs)
        entries = load_log(args.log)
    except FileError as exc:
        sys.stderr.write("%s\n" % exc)
        return 2
    results, notes = check(computers, entries, now, args.hours)
    text = render_json(results, notes, args.hours, now) if args.json else render_text(results, notes, args.hours, now)
    sys.stdout.write(text)
    if any(not row["safe"] for row in results):
        return 1
    # Extra hardware IDs in the log are reported above. They do not change the
    # result for computers on the needs list. A blank hardware ID could hide a
    # problem, so that still counts as not safe.
    if any("blank hardware ID" in note for note in notes):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
