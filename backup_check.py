#!/usr/bin/env python3
"""Check which computers have a backup you could restore from.

A computer is safe only when every folder it needs has at least one copy that
finished inside the time window, is in the cloud, and has not failed a restore
test. If this script cannot tell, the computer is not safe.
"""
import argparse
import csv
import io
import json
import math
import re
import sys
import unicodedata
from datetime import datetime, timedelta

KNOWN = {
    "COMPLETED", "COMPLETED WITH WARNINGS", "FAILED", "RUNNING",
    "RESTORE TEST PASSED", "RESTORE TEST FAILED",
}
DONE = ("COMPLETED", "COMPLETED WITH WARNINGS")
NEEDS_COLS = ("name", "hardware_id", "folders")
LOG_COLS = ("time", "name", "hardware_id", "status", "where", "folders", "skipped", "note", "tested_copy")
TIME_FORMATS = ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S")
MAX_HOURS = 24 * 366 * 100
FAKE_IDS = {
    "n/a", "na", "none", "null", "unknown", "invalid", "not available", "not applicable",
    "not specified", "default string", "system serial number", "to be filled by o.e.m.",
}


class FileError(Exception):
    pass


def parse_time(text):
    text = (text or "").strip()
    for fmt in TIME_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            pass
    return None


def one_line(text):
    return " ".join((text or "").split())


def split_items(text, skipped=False):
    pattern = r"[;\r\n,\t|]+" if skipped else r"[;\r\n]+"
    return [part.strip() for part in re.split(pattern, text or "") if part.strip()]


def fake_hardware_id(value):
    text = (value or "").strip()
    if not text:
        return False
    if text.casefold() in FAKE_IDS:
        return True
    letters = [ch for ch in text if ch.isalnum()]
    if not letters or all(ch == "0" for ch in letters):
        return True
    return bool(re.fullmatch(r"[+-]?\d+\.\d+[eE][+-]?\d+", text))


def looks_like_several(item):
    item = expand_long_path(item).replace("\t", " ").strip()
    if not item:
        return False
    windows = bool(re.match(r"^[A-Za-z]:", item) or item.startswith(("\\\\", "//")))
    if windows:
        body = item[2:]
        if ":" in body or "\\\\" in body or "//" in body:
            return True
    for part in re.split(r"[\\/]", item):
        if part.endswith(" ") or (part and part[-1] in ",|&+"):
            return True
    if item.startswith("/") and (re.search(r'[,|;&+]["\']?/', item) or '"/' in item or "'/" in item):
        return True
    return False


def has_dot_part(path):
    return any(part in (".", "..") for part in re.split(r"[\\/]", expand_long_path(path)))


def skip_view(text):
    chars = []
    for ch in canon(text):
        if unicodedata.category(ch) == "Cf":
            continue
        chars.append(" " if ch.isspace() else ch)
    return "".join(chars).strip()


def cut_note(item):
    cut = len(item)
    for marker in (" (", " [", " - ", " – "):
        at = item.find(marker)
        if at != -1:
            cut = min(cut, at)
    start = 2 if re.match(r"^[A-Za-z]:", item) else 0
    at = item.find(":", start)
    if at != -1:
        cut = min(cut, at)
    return item[:cut].rstrip()


def canon(path):
    return unicodedata.normalize("NFC", (path or "").strip())


def expand_long_path(path):
    path = canon(path)
    for prefix in ("\\\\?\\", "//?/"):
        if path.startswith(prefix):
            rest = path[len(prefix):]
            if rest[:4].upper() == "UNC\\" or rest[:4].upper() == "UNC/":
                return "\\\\" + rest[4:]
            if re.match(r"^[A-Za-z]:[\\/]", rest):
                return rest
            return path
    return path


def path_kind(path):
    path = expand_long_path(path)
    if path.startswith(("\\\\?\\", "\\\\.\\", "//?/", "//./")) or "globalroot" in path.casefold():
        return None
    if path.startswith("\\\\") or path.startswith("//"):
        return "unc"
    if re.match(r"^[A-Za-z]:($|[\\/])", path):
        return "win"
    if path.startswith("/"):
        return "unix"
    return None


def unclean_path(path):
    path = expand_long_path(path)
    if "%" in path or path.startswith("~/") or path.startswith("~\\") or any(mark in path for mark in "*?[]"):
        return True
    parts = re.split(r"[\\/]", path)
    if "." in parts or ".." in parts or any(re.search(r"~\d", part) for part in parts):
        return True
    body = path[2:] if path.startswith("\\\\") or path.startswith("//") else path
    return "\\\\" in body or "//" in body


def is_windows_path(path):
    return path_kind(path) in ("win", "unc")


def unc_server(path):
    path = expand_long_path(path).replace("/", "\\")
    parts = [part for part in path.split("\\") if part]
    return parts[0].casefold() if parts else ""


def comparable(left, right):
    kind = path_kind(left)
    if kind is None or kind != path_kind(right):
        return False
    return kind != "unc" or unc_server(left) == unc_server(right)


def norm_path(path, fold=False):
    path = expand_long_path(path)
    if not path:
        return ""
    if is_windows_path(path):
        path = path.replace("/", "\\").casefold()
        if len(path) == 2 and path[1] == ":":
            return path + "\\"
        return path.rstrip("\\") if len(path) > 3 else path
    path = path.casefold() if fold else path
    return path if path == "/" else path.rstrip("/")


def path_covers(copied, needed, fold=False):
    if not comparable(copied, needed):
        return False
    copied, needed = norm_path(copied, fold), norm_path(needed, fold)
    if not copied or not needed:
        return False
    if copied == needed:
        return True
    sep = "\\" if is_windows_path(copied) or is_windows_path(needed) else "/"
    prefix = copied if copied.endswith(sep) else copied + sep
    return needed.startswith(prefix)


def wildcard_base(path):
    path = expand_long_path(path)
    cut = min([path.find(mark) for mark in "*?[" if mark in path] or [-1])
    if cut < 0:
        return None
    prefix = path[:cut]
    sep = "\\" if "\\" in prefix else "/" if "/" in prefix else ""
    if not sep:
        return ""
    folder = prefix.rsplit(sep, 1)[0]
    if re.match(r"^[A-Za-z]:$", folder):
        return folder + "\\"
    return folder


def skip_covers(copied, needed):
    copied, needed = skip_view(copied), skip_view(needed)
    if path_kind(copied) is None and path_kind(needed) is None:
        return copied.casefold() == needed.casefold()
    return path_covers(copied, needed, fold=True)


def skip_blocks(skipped, needed):
    """True when this skip means the copy is not proof for the needed folder."""
    if looks_like_several(skipped) or has_dot_part(skipped):
        return True
    skipped, needed = skip_view(skipped), skip_view(needed)
    if not skipped or not needed:
        return True
    cut = cut_note(skipped)
    if cut and (skip_covers(cut, needed) or skip_covers(needed, cut)):
        return True
    base = wildcard_base(skipped)
    candidate = base if base is not None else skipped
    if base is not None and not candidate:
        return True
    if not comparable(candidate, needed) and not (
        path_kind(candidate) is None and path_kind(needed) is None
    ):
        return True
    if path_kind(needed) is None:
        return True
    if unclean_path(candidate) or (base is None and unclean_path(skipped)):
        return True
    return path_covers(candidate, needed, fold=True) or path_covers(needed, candidate, fold=True)


def item_covers(copied, needed):
    if path_kind(copied) is None and path_kind(needed) is None:
        return canon(copied).casefold() == canon(needed).casefold()
    return path_covers(copied, needed)


def copy_covers(copy, needed):
    if copy["status"] == "COMPLETED WITH WARNINGS" and not copy["skipped"]:
        return False
    if any(skip_blocks(item, needed) for item in copy["skipped"]):
        return False
    return any(item_covers(folder, needed) for folder in copy["folders"])


def csv_problem(path, exc, line):
    message = str(exc).lower()
    if "field larger" in message or "larger than field limit" in message:
        return "%s line %d has a cell that is too long to read." % (path, line)
    return "%s has a quotation mark opened or closed in the wrong place near line %d." % (path, line)


def read_table(path, required):
    try:
        with open(path, "rb") as handle:
            raw = handle.read()
    except OSError as exc:
        raise FileError("Can't read %s: %s" % (path, exc))
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff") or b"\x00" in raw:
        raise FileError("%s is not a UTF-8 CSV file. Save it as UTF-8 and try again." % path)
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise FileError("%s is not UTF-8. Save it as UTF-8 CSV and try again." % path)
    reader = csv.reader(io.StringIO(text), strict=True)
    try:
        headers = next(reader)
    except StopIteration:
        raise FileError("%s has no header row." % path)
    except csv.Error as exc:
        raise FileError(csv_problem(path, exc, reader.line_num or 1))
    keys = [(heading or "").strip().lower() for heading in headers]
    used = [key for key in keys if key in required]
    if len(used) != len(set(used)):
        dup = next(key for key in used if used.count(key) > 1)
        raise FileError("%s has two columns with the same heading: %s." % (path, dup))
    missing = [col for col in required if col not in keys]
    if missing:
        raise FileError("%s is missing column(s): %s" % (path, ", ".join(missing)))
    rows = []
    try:
        for cells in reader:
            line = reader.line_num
            if not any((cell or "").strip() for cell in cells):
                continue
            if len(cells) != len(headers):
                raise FileError("%s line %d has %d cells, but the header has %d." % (path, line, len(cells), len(headers)))
            row = {}
            for i, key in enumerate(keys):
                if key in required and key not in row:
                    row[key] = (cells[i] or "").strip()
            row["_line"] = line
            rows.append(row)
    except csv.Error as exc:
        raise FileError(csv_problem(path, exc, reader.line_num or 1))
    return rows


def load_needs(path):
    rows = read_table(path, NEEDS_COLS)
    if not rows:
        raise FileError("%s has no computers." % path)
    computers = []
    for row in rows:
        raw_id = row.get("hardware_id", "")
        fake = fake_hardware_id(raw_id)
        hardware_id = "" if fake else raw_id
        folders = split_items(row.get("folders", ""))
        computers.append({
            "name": row.get("name", ""),
            "hardware_id": hardware_id,
            "raw_id": raw_id,
            "fake_id": fake,
            "hw_key": hardware_id.casefold(),
            "folders": folders,
            "line": row["_line"],
        })
    return computers


def load_log(path):
    entries = []
    for row in read_table(path, LOG_COLS):
        entries.append({
            "line": row["_line"],
            "time_text": row.get("time", ""),
            "when": parse_time(row.get("time", "")),
            "name": row.get("name", ""),
            "hardware_id": "" if fake_hardware_id(row.get("hardware_id", "")) else row.get("hardware_id", ""),
            "raw_id": row.get("hardware_id", ""),
            "hw_key": ("" if fake_hardware_id(row.get("hardware_id", "")) else row.get("hardware_id", "")).casefold(),
            "status": " ".join(row.get("status", "").split()).upper(),
            "where": row.get("where", "").strip().lower(),
            "folders": split_items(row.get("folders", "")),
            "skipped": split_items(row.get("skipped", ""), skipped=True),
            "note": one_line(row.get("note", "")),
            "tested_copy": parse_time(row.get("tested_copy", "")),
        })
    return entries


def fmt(when):
    return when.strftime("%Y-%m-%d %H:%M") if when else "unknown time"


def fmt_hours(hours):
    return str(int(hours)) if float(hours).is_integer() else str(hours)


def in_window(when, window_start, now):
    return when is not None and window_start <= when <= now


def check(computers, entries, now, hours):
    window_start = now - timedelta(hours=hours)
    notes, untrusted = [], []
    by_hw = {}
    for computer in computers:
        if computer["hw_key"]:
            by_hw.setdefault(computer["hw_key"], []).append(computer)
    duplicates = {hw for hw, group in by_hw.items() if len(group) > 1}
    listed = set(by_hw)
    unknown_ids = sorted({e["hardware_id"] for e in entries if e["hw_key"] and e["hw_key"] not in listed})
    if unknown_ids:
        notes.append("The log has hardware IDs that are not on the needs list: %s." % ", ".join(unknown_ids))
    copies_by_hw, failed_tests, problems = {}, {}, {hw: [] for hw in listed}

    def issue(hw, message, tied=True):
        if not tied:
            untrusted.append(message)
        elif hw in listed:
            problems[hw].append(message)
        else:
            notes.append(message)

    for entry in entries:
        hw, label, line = entry["hw_key"], entry["hardware_id"] or "(blank hardware ID)", entry["line"]
        dated = entry["when"] is not None
        old = dated and entry["when"] < window_start
        if not entry["hardware_id"]:
            if not old:
                shown = entry.get("raw_id") or ""
                if shown:
                    issue(hw, "Log line %d has hardware ID %s, which isn't a real ID, so it was not matched to a computer." % (line, shown), tied=False)
                else:
                    issue(hw, "Log line %d has a blank hardware ID, so it was not matched to a computer." % line, tied=False)
            continue
        if not dated:
            issue(hw, "Log line %d for %s has a bad or blank date (%s)." % (line, label, entry["time_text"] or "blank"))
            continue
        if entry["when"] > now:
            issue(hw, "Log line %d for %s is dated %s, which is after the check time." % (line, label, fmt(entry["when"])))
            continue
        if old:
            if entry["status"] in DONE + ("FAILED", "RUNNING"):
                entry = dict(entry)
                entry["folders"] = [item for item in entry["folders"] if not looks_like_several(item) and not has_dot_part(item)]
                copies_by_hw.setdefault(hw, []).append(entry)
            continue
        bad = [item for item in entry["folders"] if looks_like_several(item)]
        if bad:
            issue(hw, "Log line %d: %s looks like more than one folder. Separate folders with a semicolon." % (line, bad[0]))
            entry = dict(entry)
            entry["folders"] = [item for item in entry["folders"] if item not in bad]
        dotted = [item for item in entry["folders"] if has_dot_part(item)]
        if dotted:
            entry = dict(entry)
            entry["folders"] = [item for item in entry["folders"] if item not in dotted]
        if not entry["status"]:
            issue(hw, "Log line %d for %s has a blank status." % (line, label))
            continue
        if entry["status"] not in KNOWN:
            issue(hw, "Log line %d for %s has a status I don't know: %s." % (line, label, entry["status"]))
            continue
        if entry["status"].startswith("RESTORE TEST"):
            if entry["tested_copy"] is None:
                issue(hw, "Log line %d for %s is a restore test that does not name a copy I can read." % (line, label))
            continue
        if entry["status"] in DONE:
            if not entry["where"]:
                issue(hw, "Log line %d for %s finished but does not say where the copy went." % (line, label))
            if not entry["folders"]:
                issue(hw, "Log line %d for %s finished but does not list any folders." % (line, label))
        copies_by_hw.setdefault(hw, []).append(entry)

    for entry in entries:
        if entry["status"] not in ("RESTORE TEST PASSED", "RESTORE TEST FAILED"):
            continue
        if entry["when"] is None or entry["when"] > now or not entry["hardware_id"] or entry["tested_copy"] is None:
            continue
        hw = entry["hw_key"]
        matches = [copy for copy in copies_by_hw.get(hw, []) if copy["status"] in DONE and copy["when"] == entry["tested_copy"]]
        if not matches:
            if in_window(entry["when"], window_start, now):
                issue(hw, "Restore test on line %d for %s names copy %s, which is not in the log." % (
                    entry["line"], entry["hardware_id"], fmt(entry["tested_copy"])))
        elif entry["status"] == "RESTORE TEST FAILED":
            failed_tests.setdefault(hw, set()).add(entry["tested_copy"])

    names_by_hw = {}
    for entry in entries:
        if not in_window(entry["when"], window_start, now) or not entry["hw_key"] or not entry["name"]:
            continue
        names_by_hw.setdefault(entry["hw_key"], [])
        if entry["name"].casefold() not in [name.casefold() for name in names_by_hw[entry["hw_key"]]]:
            names_by_hw[entry["hw_key"]].append(entry["name"])
    listed_names = {}
    for computer in computers:
        if computer["hw_key"] and computer["name"]:
            listed_names.setdefault(computer["hw_key"], computer["name"])
    for hw, names in names_by_hw.items():
        if hw in listed_names and len(names) == 1 and names[0].casefold() != listed_names[hw].casefold():
            shown = next(computer["hardware_id"] for computer in computers if computer["hw_key"] == hw)
            notes.append("Hardware ID %s is named %s in the log and %s on the needs list." % (
                shown, names[0], listed_names[hw]))

    results = []
    for computer in computers:
        reasons = missing_needs(computer)
        hw = computer["hw_key"]
        if computer.get("fake_id"):
            reasons.append("Hardware ID %s isn't a real ID." % computer.get("raw_id"))
        for folder in computer["folders"]:
            if looks_like_several(folder):
                reasons.append("%s looks like more than one folder. Separate folders with a semicolon." % folder)
            elif has_dot_part(folder):
                reasons.append("%s isn't a plain path." % folder)
        if hw in duplicates:
            reasons.append("This hardware ID is listed more than once, so I can't tell which computer the log belongs to.")
        if hw and len(names_by_hw.get(hw, [])) > 1:
            reasons.append("Hardware ID %s appears under two names in the log: %s." % (
                computer["hardware_id"], " and ".join(names_by_hw[hw])))
        reasons.extend(problems.get(hw, []))
        copies, failed = copies_by_hw.get(hw, []), failed_tests.get(hw, set())
        for folder in computer["folders"]:
            if looks_like_several(folder) or has_dot_part(folder):
                continue
            if not folder_is_safe(folder, copies, failed, window_start, now):
                reasons.append(explain_folder(folder, copies, failed, window_start, now, hours))
        results.append({
            "name": computer["name"] or "(no name)",
            "hardware_id": computer["hardware_id"] or "(no hardware ID)",
            "safe": not reasons,
            "reasons": reasons,
        })
    return results, notes, untrusted


def missing_needs(computer):
    missing = []
    if not computer["name"]:
        missing.append("name")
    if not computer["hardware_id"]:
        missing.append("hardware ID")
    if not computer["folders"]:
        missing.append("folders")
    if not missing:
        return []
    if len(missing) == 1:
        joined = missing[0]
    elif len(missing) == 2:
        joined = "%s and %s" % (missing[0], missing[1])
    else:
        joined = "%s, and %s" % (", ".join(missing[:-1]), missing[-1])
    return ["Needs line %d is missing %s." % (computer["line"], joined)]


def folder_is_safe(folder, copies, failed, window_start, now):
    for copy in copies:
        if copy["status"] in DONE and in_window(copy["when"], window_start, now) and copy["where"] == "cloud":
            if copy["when"] not in failed and copy_covers(copy, folder):
                return True
    return False


def skip_overlaps(skipped, folder):
    skipped, folder = canon(skipped), canon(folder)
    base = wildcard_base(skipped)
    candidate = base if base is not None else skipped
    if not candidate or not comparable(candidate, folder):
        return False
    if unclean_path(candidate) or (base is None and unclean_path(skipped)):
        return False
    return path_covers(candidate, folder, fold=True) or path_covers(folder, candidate, fold=True)


def line_about(copy, folder):
    if any(item_covers(item, folder) or item_covers(folder, item) for item in copy["folders"]):
        return True
    return any(skip_overlaps(item, folder) for item in copy["skipped"])


def why_not_good(copy, folder, failed, window_start, now, hours):
    """Why this finished copy is not proof for the folder, or None if it is."""
    bits = []
    if copy["status"] == "COMPLETED WITH WARNINGS" and not copy["skipped"]:
        bits.append("finished with warnings, but the log does not say what was skipped")
    blocked = [item for item in copy["skipped"] if skip_blocks(item, folder)]
    if blocked:
        bits.append("skipped %s" % ", ".join(blocked))
    elif not any(item_covers(item, folder) for item in copy["folders"]):
        bits.append("saved %s, not this folder" % (", ".join(copy["folders"]) or "nothing"))
    where = one_line(copy["where"])
    if where == "local":
        bits.append("is local, not in the cloud")
    elif where != "cloud":
        bits.append("says where is %s, which is neither cloud nor local" % (where or "blank"))
    if copy["when"] in failed:
        bits.append("failed its restore test")
    if copy["when"] < window_start:
        bits.append("finished more than %s hours ago" % fmt_hours(hours))
    return ", and ".join(bits) if bits else None


def last_finished_note(folder, copies, failed, window_start, now, hours):
    finished = [copy for copy in copies if copy["status"] in DONE and line_about(copy, folder)]
    finished.sort(key=lambda copy: copy["when"], reverse=True)
    if not finished:
        return " There is no finished copy of this folder."
    last = finished[0]
    why = why_not_good(last, folder, failed, window_start, now, hours)
    if why:
        return " The last finished copy, from %s, %s." % (fmt(last["when"]), why)
    return " The last finished copy is from %s." % fmt(last["when"])


def explain_folder(folder, copies, failed, window_start, now, hours):
    about = [copy for copy in copies if line_about(copy, folder)]
    about.sort(key=lambda copy: copy["when"] or datetime.min, reverse=True)
    recent = [copy for copy in about if in_window(copy["when"], window_start, now)]
    if not about:
        recent_done = [copy for copy in copies if copy["status"] in DONE and in_window(copy["when"], window_start, now)]
        recent_done.sort(key=lambda copy: copy["when"], reverse=True)
        if recent_done:
            saved = ", ".join(recent_done[0]["folders"]) or "nothing"
            return "%s: no log line is about this folder. A recent copy saved %s." % (folder, saved)
        return "%s: no backup of this folder is in the log." % folder
    newest = recent[0] if recent else about[0]
    if newest["status"] == "RUNNING":
        return "%s: a backup is still running (started %s).%s" % (
            folder, fmt(newest["when"]), last_finished_note(folder, copies, failed, window_start, now, hours))
    if newest["status"] == "FAILED":
        why = " (%s)" % one_line(newest["note"]) if newest["note"] else ""
        return "%s: the last job failed%s.%s" % (
            folder, why, last_finished_note(folder, copies, failed, window_start, now, hours))
    why = why_not_good(newest, folder, failed, window_start, now, hours)
    if why:
        return "%s: the copy from %s %s." % (folder, fmt(newest["when"]), why)
    return "%s: there is no finished cloud copy of this folder in the last %s hours." % (folder, fmt_hours(hours))


def render_text(results, notes, untrusted, hours, now):
    unsafe = [row for row in results if not row["safe"]]
    lines = []
    if unsafe and len(results) == 1:
        count = "1 computer is not safe."
    elif unsafe:
        count = "%d of %d computers are not safe." % (len(unsafe), len(results))
    elif len(results) == 1:
        count = "1 computer is safe."
    else:
        count = "All %d computers are safe." % len(results)
    if untrusted:
        lines.append("The result can't be trusted yet: %s" % untrusted[0])
        lines.append("No computer is marked unsafe so far." if not unsafe else count)
    else:
        lines.append(count)
    lines.append("Checked as of %s, looking back %s hours." % (fmt(now), fmt_hours(hours)))
    for row in unsafe:
        lines.append("")
        lines.append("%s (%s)" % (row["name"], row["hardware_id"]))
        for reason in row["reasons"]:
            lines.append("  %s" % reason)
    extra = untrusted[1:] + notes
    if extra:
        lines.append("")
        lines.append("Also check:")
        for note in extra:
            lines.append("  %s" % note)
    return "\n".join(lines) + "\n"


def render_json(results, notes, untrusted, hours, now):
    unsafe = [row for row in results if not row["safe"]]
    return json.dumps({
        "now": fmt(now),
        "hours": hours,
        "trusted": not untrusted,
        "untrusted_reasons": untrusted,
        "safe": len(results) - len(unsafe),
        "not_safe_count": len(unsafe),
        "not_safe": [row["hardware_id"] for row in unsafe],
        "computers": results,
        "notes": notes,
    }, indent=2) + "\n"


def emit(text, stream):
    try:
        stream.write(text)
    except UnicodeEncodeError:
        encoding = getattr(stream, "encoding", None) or "utf-8"
        stream.buffer.write(text.encode(encoding, "replace"))


def parse_args(argv):
    parser = argparse.ArgumentParser(description="Say which computers do not have a backup you could restore from.")
    parser.add_argument("needs", help="CSV of computers: name, hardware_id, folders")
    parser.add_argument("log", help="CSV of backup log lines")
    parser.add_argument("--hours", type=float, default=26.0, help="how far back a copy may have finished (default 26)")
    parser.add_argument("--now", help="check as of this time, YYYY-MM-DD HH:MM (default: now)")
    parser.add_argument("--json", action="store_true", help="print JSON instead of plain English")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv if argv is not None else sys.argv[1:])
    if not math.isfinite(args.hours) or args.hours <= 0 or args.hours > MAX_HOURS:
        emit("--hours must be a number greater than 0 and no more than %s.\n" % MAX_HOURS, sys.stderr)
        return 2
    if args.now:
        now = parse_time(args.now)
        if now is None:
            emit("Can't read --now. Use YYYY-MM-DD HH:MM.\n", sys.stderr)
            return 2
    else:
        now = datetime.now().replace(second=0, microsecond=0)
    try:
        computers = load_needs(args.needs)
        entries = load_log(args.log)
        results, notes, untrusted = check(computers, entries, now, args.hours)
    except FileError as exc:
        emit("%s\n" % exc, sys.stderr)
        return 2
    except OverflowError:
        emit("--hours is too large to use as a time window.\n", sys.stderr)
        return 2
    text = render_json(results, notes, untrusted, args.hours, now) if args.json else render_text(
        results, notes, untrusted, args.hours, now)
    emit(text, sys.stdout)
    if untrusted or any(not row["safe"] for row in results):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
