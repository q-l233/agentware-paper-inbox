# Agent
Track: Research & Study. Trigger: CLI or existing local scheduler. Pipeline:
plan a query from an explicit topic choice, fetch public metadata, validate and
deduplicate by DOI, classify with the included multinomial Naive Bayes model,
rank by the log-likelihood margin, file relevant unseen records, return a reading
queue and close the audit record. Classifier evidence is the strongest positive
tokens (not hidden reasoning). The language model used as a development assistant
was OpenAI Codex via ChatGPT; inference in the submitted app uses no hosted LLM.
The included model examples were written for this project. No private corpus or
prior Agent Mesh project code is shipped.

The revised runner adds a deterministic topic gate over the local model, a
bounded optional scheduler, a labelled offline fixture mode, and persisted
Markdown briefs. The entry-point defaults to one live scan. Replay mode is
explicit and never reaches the network.

The live agent persistently chooses among the first page of a 365-day search,
the first page of a 45-day search, and the second page of the 365-day search.
An all-duplicate or title-concentrated wide scan schedules the narrow scan.
Only if the narrow scan yields no new filings does it schedule the second
wide page before returning to page one. An unsuccessful request does not
advance that choice. The offset is either zero or the current result limit.
A changed limit resets that topic to page one; archived DOIs are preserved.
The agent never increases its normal query count. On POSIX the live CLI's
request timer watches for the workspace STOP marker and the fetch budget,
without replacing an already active timer or enabling a timer for fixture runs.
A transactional outbox checks for pending briefs at the next scan before
contacting Crossref. Operator STOP applies to recovery too.

The classifier additionally checks distinct semantic cue families for
tool-use research and context-sensitive RAG abbreviations. It reports those
cues as match evidence, not an assessment of scientific claims. It still
uses no hosted inference, external classifier or additional data query.
