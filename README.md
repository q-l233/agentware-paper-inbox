# Paper Inbox

An unattended research-intake agent. On a schedule or one command, it searches the most relevant Crossref records for a topic and considers records dated in the last year, ranks new finds with a small explainable local text model, and files the results in a durable SQLite reading queue. The operator sees a live trace and gets a DOI-linked briefing. No accounts, API keys, third-party packages, or paid calls.

## Run

Python 3.10+ with its standard library and outbound HTTPS to api.crossref.org:

```sh
python3 paper_inbox.py --workspace ./state --topic agents --limit 8
python3 paper_inbox.py --workspace ./state --topic agents --limit 8
python3 -m unittest discover -v
```

The second run skips DOIs already in the queue. Use `--topic retrieval` for retrieval-augmented generation. The first command is also suitable for a trusted cron job; scheduling is not installed automatically. Inspect `state/audit.jsonl` for decisions and failures, and query `state/inbox.sqlite3` for the full accepted metadata. Press Ctrl-C to cancel, or create `state/STOP` to keep unattended scans stopped. Remove that marker when ready to resume.

The model is a deliberately small, uncalibrated Naive Bayes filter for a narrow English-language domain. It ranks metadata, not full text; a high score is not a claim about quality, truth, or peer review. Results can omit useful papers. A failed request prints an error and does not file phantom records. See [Agent details](AGENT.md) and [Safety](SAFETY.md).

[Watch the actual unattended run](paper-inbox-demo.mp4) · [Execution trace](live-crossref.jsonl) · [Timed console transcript](demo-terminal.json)
