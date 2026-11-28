# Paper Inbox

Paper Inbox is a small, unattended research-intake agent. It independently
checks public research metadata, ranks it for the topic you picked, and files
new papers into a deduplicated queue with a plain Markdown reading brief.
No accounts, dependencies, private data, or paid calls.

[Watch a complete live run, a repeated run, and the kill switch](paper-inbox-demo.mp4) · [Official Trap Pack checks](TRAP-PACK.md) · [Safety and limits](SAFETY.md)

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
setup. The source returns candidate Crossref records; the agent rejects
malformed, stale and future records, and ranks the rest. The local model is a
coarse English metadata filter, not a judge of research quality or a full-text
reader. [Live audit trail](updated-live-crossref.jsonl).

Press Ctrl-C to stop the foreground process or `touch state/STOP` to stop a
scheduled loop; remove the marker to resume. The agent never posts data, sends
messages, or makes paid calls. The scheduler is optional and bounded to 24 cycles
per invocation; external schedulers can run it with one cycle as needed.
