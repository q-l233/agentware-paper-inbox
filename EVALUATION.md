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

4. **Interruption and recovery:** the regression first reproduced a partial
   final file after a simulated short write. All 17 workflow tests now pass,
   including exact SQLite recovery, non-overwrite, cancel-before-publication,
   and a real pending loopback HTTP request interrupted by SIGTERM. One measured
   local run exited in 18.4 ms after the signal; no retries or papers were filed.
   This is a local check, not a production latency guarantee.

### Small public-paper check

Twelve manually selected ACL Anthology titles, separate from training phrases
and synthetic fixtures, were labelled by paper topic before running the frozen
title-only classifier. This is a small, deliberately grouped diagnostic, not a
blind benchmark, population estimate, freshness test or official score.

- agents: 1 of 3 target titles found; 0 false positives among 9 non-target titles.
- retrieval: 5 of 5 target titles found; 0 false positives among 7 non-target titles.

The agent phrase gate can miss tool-use work when the title lacks a matching
phrase; do not use it as a comprehensive literature search.
See [paper links and labels](public-paper-eval.tsv) and [counts](public-paper-eval-results.json).
