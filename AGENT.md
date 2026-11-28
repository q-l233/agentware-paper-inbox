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
