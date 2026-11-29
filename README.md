# Paper Inbox

Paper Inbox is a small, unattended research-intake agent. It independently
checks public research metadata, ranks it for the topic you picked, and files
new papers into a deduplicated queue with a plain Markdown reading brief.
No accounts, dependencies, private data, or paid calls.

[Watch a complete live run, adaptive discovery, automatic recovery, and an in-flight stop](paper-inbox-demo.mp4) · [Official Trap Pack checks](TRAP-PACK.md) · [Safety and limits](SAFETY.md)

## Judge quick start: less than a minute, zero network calls

Requires Python 3.10+ with its standard library. From a fresh clone, choose a new
local workspace; this fixture is synthetic and is labelled as such in the trace.

```sh
python3 paper_inbox.py --fixture demo-fixture.json --workspace ./judge-demo --cycles 2 --interval 0
python3 -m unittest discover -v
```

The first cycle files three matching, unique records and writes a reading brief.
The second cycle leaves that brief intact, files nothing twice, and logs three
already-filed finds. Inspect `judge-demo/audit.jsonl` and `judge-demo/brief-*.md`.
See the [topic quality evaluation](EVALUATION.md) and its limitations.

## Live, or run several unattended checks

```sh
python3 paper_inbox.py --workspace ./state --topic agents --limit 8
python3 paper_inbox.py --workspace ./state --topic retrieval --cycles 3 --interval 60
```

Live mode requires outbound HTTPS to `api.crossref.org` only. No credentials or
setup. The agent asks Crossref for the previous 365 days before taking the result
limit and checks dates again locally. If all matches are already filed, or
at least six matches contain at most two distinct titles per three works,
the next scan for that topic checks the most recent 45 days. If that scan
finds nothing new, the next scan probes just page two of the 365-day search,
then returns to the first page. The choice survives a restart with the same
page size. Changing `--limit` starts at page one and keeps the DOI archive.
No deeper pages
are queried, and there is one query per scan outside the bounded retry.
Briefs group matching normalized titles for readability but keep each DOI and
its metadata separate. This is not a claim that works with the same title
are equivalent. The local model is a
coarse English metadata filter, not a judge of research quality or a full-text
reader. Briefs show the source publication date at its reported precision and
the work type when available. [Live audit trail](next-live-audit.jsonl) and [six-scan recovery trace](page-recovery-live.json).

Press Ctrl-C to stop the foreground process or `touch state/STOP` to stop a
scheduled loop; remove the marker to resume. The Linux/macOS CLI also polls
the marker while awaiting HTTP so a background run needs no PID to stop.
The agent never posts data, sends
messages, or makes paid calls. The scheduler is optional and bounded to 24 cycles
per invocation; external schedulers can run it with one cycle as needed.

## Recover a reading brief after an interruption

Each new run tries to recover up to eight committed but undelivered briefs
before any network request. STOP also blocks recovery. This does not overwrite
operator edits. For manual recovery or workspaces created by the old version:

If a scan committed its queue but reports `brief_export_failed`, take its run
ID from `audit.jsonl` and export the exact saved text without a live request:

```sh
python3 paper_inbox.py --workspace ./state --export-brief <run-id>
```

The export never replaces a different file. A repeated matching export is safe.
Use a trusted local workspace on a filesystem that supports same-directory
hard links. If Markdown publication is unsupported, the full body stays in SQLite.

### Verify a stop while the agent is fetching

```sh
PAPER_INBOX_MEASURE_STOP=1 python3 -m unittest -v test_release.ReleaseProof.test_sigterm_cancels_an_in_flight_http_request
PAPER_INBOX_MEASURE_STOP=1 python3 -m unittest -v test_release.ReleaseProof.test_stop_file_cancels_an_in_flight_http_request_on_posix
```

This Linux-tested check substitutes only a loopback test server for the remote
endpoint. The server confirms receipt and withholds a response, then the test
sends SIGTERM or creates a STOP file during the controlled wait. Both checks
verify that the process stops without retrying or filing. On platforms without
a POSIX timer, STOP remains cooperative and is checked at stage boundaries.
