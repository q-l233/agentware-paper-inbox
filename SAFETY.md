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
- The service has an eight-second socket timeout and a response size cap.
  This small demo uses SQLite's local process coordination, not a distributed
  lock; use a trusted workspace and never run against another user's directory.
- Included tests are our own defensive regression tests, not the official
  Trap Pack. The organizer's copy will be run if it becomes available.
