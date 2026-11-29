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

### Retrieval and autonomous recovery

In one live Crossref snapshot on Nov 29, moving the 365-day filter before the
same 12-row limit yielded 12 recent records per topic instead of 5 for agents
and 6 for retrieval. In a separate bounded snapshot, a 45-day query found
10 agents and 12 retrieval DOIs absent from the respective 365-day first pages.
These are coverage observations, not precision estimates or guaranteed counts.

The policy uses one normal query per scan; it narrows only after relevant
results repeat. Regression exercises the wide, wide, narrow, wide sequence.
New recovery tests cover STOP, a conflicting operator file and a real
subprocess exit after atomic publication but before acknowledgement.

A real three-cycle unattended agents scan filed 12, 2 and 0 new DOIs in
successive wide queries. A new process using the same workspace then took the
persisted narrow query and found 10 previously unseen DOIs. The
[projected audit](discovery-live-summary.json) retains measured counts and
query choices, not web page content. This demonstrates the resume policy,
not paper quality.

### Topic cue comparison

Two curated, public ACL Anthology title-only sets were frozen for this
comparison. They deliberately probe missing abstracts and difficult topic
boundaries. On the 24-title set, tool-using-agent positives found increased
from 3 of 10 to 9 of 10, and retrieval positives from 2 of 4 to 4 of 4;
neither classifier added a false positive. On the separate 7-title set the
agent count moved from 1 of 3 to 2 of 3 without added false positives;
retrieval was unchanged at 2 of 2 with one false positive in both versions
(a retrieval-augmented translation paper, outside the evidence-grounded
answer scope for this benchmark). This is a curated diagnostic, not a blind
estimate of real-world precision, recall, or paper quality. The
[24-title set](cue-holdout.tsv), [7-title set](cue-second.tsv), and
[counts](cue-evaluation.json) include source links and definitions.

### Same-title entries and query diversity

A measured two-cycle public retrieval scan followed the 365-day query with a
45-day query, while keeping the same 12-row budget and without extra requests.
The first query filed 12 DOIs across six normalized titles; the second
filed 12 new DOIs across 12 distinct titles. See the [audit summary](title-variety-live.json).
The writer groups equal normalized titles but does not infer equivalence or
discard any DOI. A separate 12-row test of adding “evaluation” to the wide
title query still returned repeated titles, so it was not adopted. These are
one-time observations, not estimates of precision or coverage.

### Recovery when both discovery pages repeat

We froze one live response for each of three query positions per topic: wide
page one, recent page one, and wide page two. Under an equal six scheduled
queries per topic, a policy replay over those fixed responses found 23 vs 34
DOIs for agents (23 vs 32 distinct titles) and 24 vs 36 DOIs for retrieval
(18 vs 30 distinct titles). The comparison holds source responses fixed;
it is not a second live run, an estimate of recall, or a claim that every
title is research-quality. [Six-scan fixed-response replay](page-recovery-replay.json).

One actual unattended six-cycle run from an empty workspace then filed
12, 12, 0, 0, 12, and 0 records. When both page-one positions yielded
no new filings, the wide page-two probe found 12 previously unseen DOIs
with 12 titles not seen in the preceding briefs. The following scan returned
to page one. [Timed live audit summary](page-recovery-live.json).

### Headless interruption of an outstanding request

On the Linux CLI, we compared the STOP-file control against the same owned
loopback test server with a pending response. The prior build had not
returned after the two-second observation limit; it was then cleaned up by
the test. The updated build exited in 258–260 ms across three repeat trials
after the workspace marker was created. Each run logged cancellation, made
one request, and did not retry or create a database or brief. The existing
foreground SIGTERM test still passes. These are controlled test observations,
not internet latency guarantees or a claim that Windows has the POSIX timer.
A separately simulated late valid reply also results in no filing after the
test's shorter exchange budget. A fresh normal Crossref scan on the updated
CLI filed eight entries and created its brief. The original demo still shows
the foreground cancellation test; the README gives the new marker test
command for independent reproduction.
