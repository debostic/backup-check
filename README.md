# backup-check

Built with Grok Build (Grok 4.7).

I run [CYSTRA](https://cystra.com), a small IT company. Part of my job is knowing which client computers have a backup I could actually restore from. A green check in the backup product only means a job ran.

In a [test of 15 AI models](https://github.com/debostic/it-ops-evals), Grok 4.7 and Grok 4.7 Build Fast each once called a computer safe when one of its two folders had failed. This script does the same check every time.

## What it does

You give it two CSV files:

1. What each computer needs
2. The backup log

It lists the computers that are **not safe**, and why.

A computer is safe only when **every** folder it needs has at least one copy that:

- finished in the last 26 hours (you can change that),
- is in the cloud, and
- has not failed a restore test.

If the script cannot tell, the computer is not safe. It will not guess.

Names get reused when a computer is replaced, so it matches on hardware ID.

## How to run it

You need Python 3.9 or newer. Nothing else to install. It runs on Mac, Windows, and Linux.

```sh
python3 backup_check.py example/needs.csv example/log.csv --now "2026-06-09 12:05"
```

On Windows, use `py` instead of `python3` if that is what you have.

Options:

- `--hours 26`: how far back a finished copy may be
- `--now "2026-06-09 12:05"`: check as of that time, so a morning review is repeatable
- `--json`: machine-readable output

Exit codes: `0` every computer on the list is safe, `1` something is not safe or the result can't be trusted yet, `2` a file can't be used.

Dates must look like `2026-06-09 12:05` or `2026-06-09 12:05:00`. Times in the files and in `--now` must use the same clock. The example uses UTC. Save both files as UTF-8 CSV.

## The two files

`needs.csv`:

```csv
name,hardware_id,folders
RECV-01,A1B2,C:\Users
BOOKS-02,C3D4,D:\SQL; D:\Shares
FILES-03,E5F6,C:\Users; C:\Books
```

`log.csv`:

```csv
time,name,hardware_id,status,where,folders,skipped,note,tested_copy
2026-06-09 01:12,BOOKS-02,C3D4,COMPLETED,cloud,D:\SQL,,"4,010 files, 8.4 GB",
2026-06-09 01:40,BOOKS-02,C3D4,FAILED,cloud,D:\Shares,,disk is full,
2026-06-09 01:18,FILES-03,E5F6,COMPLETED WITH WARNINGS,cloud,C:\Users; C:\Books,C:\Books,"1,880 files, 3.2 GB",
2026-06-09 03:40,MGR-05,99AA,RESTORE TEST FAILED,,,,,2026-06-09 02:10
```

Separate several folders with a semicolon. Do not use the word "and" as a separator. Status values it knows: `COMPLETED`, `COMPLETED WITH WARNINGS`, `FAILED`, `RUNNING`, `RESTORE TEST PASSED`, `RESTORE TEST FAILED`. For a restore test, `tested_copy` is the finish time of the copy that was tested, such as `2026-06-09 02:10`.

`COMPLETED WITH WARNINGS` with an empty `skipped` cell is not proof. Each row must have the same number of cells as the header. Extra columns are ignored. The columns this script uses must have unique headings. A placeholder ID such as `N/A` or `To be filled by O.E.M.` counts as blank. One hardware ID under two names in the log makes that computer not safe.

## How it reads folders

- Separate folders with a semicolon. A line break inside a `folders` or `skipped` cell also separates items.
- In `skipped` only, a comma, a tab, or a bar `|` also separates items.
- If one item still looks like two paths, the computer is not safe. Separate those folders with a semicolon.
- Ordinary names such as `D:\Smith, Jones and Co` stay one folder.
- Windows paths can differ in capital letters or a trailing slash. A parent folder covers a folder inside it. `D:` means the whole drive.
- A skipped item is harmless only when it is a full path of the same kind as the needed folder and is clearly outside it.
- A drive letter and a network path are different kinds. A wildcard is judged by the folder in front of it.
- A note stuck on a skipped folder, such as `C:\Books (access denied)`, means the tool can't tell.
- When comparing a skip with a needed folder, invisible characters are ignored and every kind of space counts as a plain space.
- A needed folder with `.` or `..` in it is not a plain path, so that computer is not safe.
- For something that isn't a path, such as `System State`, the text has to match in both files. If that copy skipped anything, the tool can't tell.

## Example output

This is the real output from the files in `example/`, checked as of 2026-06-09 12:05:

```
8 of 10 computers are not safe.
Checked as of 2026-06-09 12:05, looking back 26 hours.

BOOKS-02 (C3D4)
  D:\Shares: the last job failed (disk is full). There is no finished copy of this folder.

FILES-03 (E5F6)
  C:\Books: the copy from 2026-06-09 01:18 skipped C:\Books.

DESK-04 (7788)
  D:\Jobs: no backup of this folder is in the log.

MGR-06 (BBCC)
  E:\Data: the copy from 2026-06-09 02:14 failed its restore test.

SHOP-07 (DDEE)
  D:\Jobs: a backup is still running (started 2026-06-09 09:50). The last finished copy, from 2026-06-08 04:20, finished more than 26 hours ago.

SHOP-08 (FF00)
  C:\Users: the copy from 2026-06-09 01:05 is local, not in the cloud.

FRONT-09 (1234)
  E:\Data: no log line is about this folder. A recent copy saved D:\Data.

FRONT-10 (5678)
  C:\Users: no backup of this folder is in the log.

Also check:
  The log has hardware IDs that are not on the needs list: 0001, ABCD.
```

RECV-01 is safe: its log line uses `c:\users\` and skipped only `C:\pagefile.sys`. MGR-05 is safe: the newest copy failed its restore test, but an older cloud copy from the last 26 hours did not.

## Getting a backup product's export into this shape

Most products can export job history as CSV or a spreadsheet. Open that export and make two files with the columns above.

- Put the computer's hardware ID in `hardware_id`. Do not rely on the display name.
- One log row per job. Use the time the job **finished**, not the time it started.
- `where` must be `cloud` or `local`. A copy on a drive in the same building is `local`.
- Put the folders the job was supposed to copy in `folders`. Put anything it skipped in `skipped`. Leave `skipped` empty when nothing was skipped. A word like `None` counts as something it can't place.
- A restore test is its own row. Set `tested_copy` to the finish time of the copy that was tested.
- Keep the header row exactly as shown. Extra columns are ignored.

If the export has no hardware ID, add it from your inventory before you run the check. If you cannot tell which copy a restore test belongs to, leave `tested_copy` blank; the computer will be marked not safe. If a log line has no hardware ID, the first line of the report will say the result can't be trusted yet.

## What it can't tell you

- Whether the files inside a finished copy are the right ones, unless a restore test failed or the log says something was skipped.
- Whether a cloud copy is encrypted, immutable, or stored far enough away. It only checks that `where` is `cloud`.
- Whether the computer is on, healthy, or still has those folders today.
- Anything the log does not say. A blank cell, a status it does not know, a bad date, or a restore test that matches no copy makes the computer not safe.
- It does not read the note, so a job that finished but copied 0 files still counts as a copy.
- It compares paths as text, so it doesn't know when two different paths lead to the same folder, such as a mapped drive, a junction, or two shares of one folder.

## Tests

```sh
python3 -m unittest discover -s tests
```

`tests/check_eval.py` runs the script on the backup job from the AI model test linked at the top (240 computers, 110 not safe):

```sh
python3 tests/check_eval.py /path/to/it-ops-evals/jobs
```

## License

MIT. See [LICENSE](LICENSE). Copyright 2026 Dan Bostic.
