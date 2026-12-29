#!/usr/bin/env python3
"""Turn a backups prompt.md from the public eval into needs.csv and log.csv."""
import argparse
import csv
import os
import re
import sys

STATUS = re.compile(
    r"^(RESTORE TEST PASSED|RESTORE TEST FAILED|COMPLETED WITH WARNINGS|COMPLETED|FAILED|RUNNING)\s+(.*)$"
)
ROW = re.compile(r"^\| ([^|]+) \| ([0-9A-Fa-f]{4}) \| ([^|]+) \|$")
LOG = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2})\s+(\S+)\s+([0-9A-Fa-f]{4})\s+(.*)$")


def folders_from_needs(text):
    return "; ".join(part.strip() for part in text.split(" and ") if part.strip())


def parse_prompt(text):
    computers = []
    for line in text.splitlines():
        match = ROW.match(line.strip())
        if match:
            computers.append(
                {
                    "name": match.group(1).strip(),
                    "hardware_id": match.group(2).strip(),
                    "folders": folders_from_needs(match.group(3).strip()),
                }
            )
    if "```" not in text:
        raise SystemExit("prompt.md has no backup log block")
    log_block = text.split("```")[1]
    entries = []
    for line in log_block.splitlines():
        line = line.rstrip()
        if not line:
            continue
        match = LOG.match(line)
        if not match:
            raise SystemExit("Can't read log line: %s" % line)
        rest = match.group(4).strip()
        status_match = STATUS.match(rest)
        if not status_match:
            raise SystemExit("Can't read status on log line: %s" % line)
        status, tail = status_match.group(1), status_match.group(2).strip()
        entry = {
            "time": match.group(1),
            "name": match.group(2),
            "hardware_id": match.group(3),
            "status": status,
            "where": "",
            "folders": "",
            "skipped": "",
            "note": "",
            "tested_copy": "",
        }
        if status.startswith("RESTORE TEST"):
            entry["tested_copy"] = tail[8:].strip() if tail.lower().startswith("copy of ") else tail
        else:
            dest = re.match(
                r"^(cloud|local)\s+(.+?)\s+(\d[\d,]* files.*|connection timed out|disk is full|\d+% done)$",
                tail,
            )
            if not dest:
                raise SystemExit("Can't read destination and folders: %s" % line)
            entry["where"] = dest.group(1)
            entry["folders"] = dest.group(2)
            note = dest.group(3)
            if ", skipped: " in note:
                note, skipped = note.split(", skipped: ", 1)
                entry["skipped"] = "; ".join(item.strip() for item in skipped.split(";") if item.strip())
            entry["note"] = note
        entries.append(entry)
    return computers, entries


def write_csv(path, fieldnames, rows):
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Convert a backups prompt.md into the two CSV files.")
    parser.add_argument("prompt", help="path to prompt.md")
    parser.add_argument("outdir", help="folder for needs.csv and log.csv")
    args = parser.parse_args(argv)
    with open(args.prompt, encoding="utf-8") as handle:
        computers, entries = parse_prompt(handle.read())
    if not os.path.isdir(args.outdir):
        os.makedirs(args.outdir)
    write_csv(os.path.join(args.outdir, "needs.csv"), ["name", "hardware_id", "folders"], computers)
    write_csv(
        os.path.join(args.outdir, "log.csv"),
        ["time", "name", "hardware_id", "status", "where", "folders", "skipped", "note", "tested_copy"],
        entries,
    )
    sys.stdout.write("Wrote %d computers and %d log lines.\n" % (len(computers), len(entries)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
