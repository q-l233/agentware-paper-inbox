# Iterations and evidence

1. **Original entry:** one query, one broad text classifier and an idempotent
   SQLite queue, demonstrated against the live Crossref API.
2. **Reliability and quality:** separate topic gates, safe per-record date
   validation, one bounded retry for transient errors, and reading briefs
   persisted with the queue. Five new targeted workflow tests.
3. **Autonomy and judging:** optional bounded scheduler, instant-offline demo
   with no credentials, real measured audit evidence, automated duplicate
   handling and stop-marker tests. Total: 12 workflow tests, separate from
   the four official Research & Study Trap Pack probes.

On a small illustrative set of 20 manually labelled metadata titles, the old
classifier matched 9 labels and the new one matched 19. The old classifier had
eight false positives; the topic-gated revision had zero on this set. This is
a hand-authored regression set, not independent research data or an official
score. The model overweights clear English domain phrases; it misses indirect
or multilingual papers, and Crossref results depend on metadata availability.
See [examples](topic-eval.tsv) and [counts](topic-eval-results.json).
