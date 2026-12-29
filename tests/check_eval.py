#!/usr/bin/env python3
"""Convert an eval prompt, run backup-check, and compare the key."""
import argparse
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def run_one(prompt, key_path, python):
    work = tempfile.mkdtemp()
    convert = subprocess.Popen(
        [python, os.path.join(HERE, "prompt_to_csv.py"), prompt, work],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    out, err = convert.communicate()
    if convert.returncode != 0:
        raise SystemExit("convert failed: %s%s" % (out.decode("utf-8"), err.decode("utf-8")))
    check = subprocess.Popen(
        [
            python,
            os.path.join(ROOT, "backup_check.py"),
            os.path.join(work, "needs.csv"),
            os.path.join(work, "log.csv"),
            "--now",
            "2026-06-09 12:05",
            "--json",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    out, err = check.communicate()
    if check.returncode not in (0, 1):
        raise SystemExit("backup_check failed: %s%s" % (out.decode("utf-8"), err.decode("utf-8")))
    got = set(json.loads(out.decode("utf-8"))["not_safe"])
    with open(key_path, encoding="utf-8") as handle:
        want = set(json.loads(handle.read())["not_safe"])
    if got != want:
        missed = sorted(want - got)
        extra = sorted(got - want)
        raise SystemExit("mismatch missed=%s extra=%s" % (missed, extra))
    return len(want)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("eval_jobs", help="folder that contains backups/prompt.md and backups/key.json")
    parser.add_argument("--python", default=sys.executable)
    args = parser.parse_args(argv)
    prompt = os.path.join(args.eval_jobs, "backups", "prompt.md")
    key = os.path.join(args.eval_jobs, "backups", "key.json")
    count = run_one(prompt, key, args.python)
    sys.stdout.write("matched %d unsafe computers\n" % count)
    return 0


if __name__ == "__main__":
    sys.exit(main())
