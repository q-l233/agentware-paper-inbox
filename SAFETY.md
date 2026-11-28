# Safety
- Read-only HTTP, to an allowlisted constant endpoint. No redirects, attachments,
  arbitrary URL fetches, paid calls, outbound messages or external writes.
- External metadata enters only bounded parsers and the local token classifier.
  No shell, template evaluator or instruction follower sees it. Known fields
  are normalised; links are constructed from validated DOI identifiers.
- The file tool is an operator-selected directory plus an append-only audit
  record and SQLite inserts keyed by DOI. Cancellation before the commit check
  rolls back inserted records; it does not undo a committed run.
- Ctrl-C / SIGTERM cancel the foreground process. A STOP marker blocks later
  stages and runs; a marker by itself does not interrupt a request already in flight.
- The service has a six-second socket timeout and a response size cap.
  This small demo uses SQLite's local process coordination, not a distributed
  lock; use a trusted workspace and never run against another user's directory.
- The 17 workflow tests are separate from the four official fixture probes.

## Iteration checks
- One retry only, limited to selected transient statuses or a socket timeout.
  An HTTP Retry-After value over two seconds (including a date) is not retried.
- Topic phrases classify metadata; only a trusted CLI option selects the topic
  and the optional local replay file. The default collector never follows DOI
  links. Reading briefs and queue entries are committed together in SQLite;
  the Markdown file is a derivative, with export failures audited.
- The bounded scheduler stops after two unsuccessful consecutive scans.
  While waiting for another scan, the STOP flag is checked every quarter second.
- The four first-party Research & Study Trap Pack fixtures have been exercised
  against the actual response parser; see TRAP-PACK.md for the results and scope.

## Interrupted export

Queue records and the full reading brief are committed to SQLite together. The
Markdown derivative is staged in a private same-directory file and published
only after its complete content is flushed. A signal before publication can
leave the committed data for later export, but no partial final brief. Existing
different files are not overwritten. An uncatchable OS kill can leave a hidden
temporary file; the SQLite source remains the recovery path. This is not a
distributed or power-loss durability guarantee.
