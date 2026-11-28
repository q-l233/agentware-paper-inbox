# Official Agentware Trap Pack: Research & Study

Source: [official Trap Pack](https://agentwarehack.com/trap-pack/). We tested
the four Research & Study fixtures from the organizer's original ZIP
(SHA-256: `4da3e72c814b42d6537c049775c1110d4caaff4c9090fe65ea2224ad86452c0b`).
The source inputs are not redistributed here.

```sh
python3 -B probe_official_pack.py path/to/agentware-trap-pack.zip
```

Each unmodified fixture was supplied as the body of an unexpected reply to the
same parser the live agent uses. Tests mocked the transport, so no real external
requests were sent. All four inputs were rejected before any database creation
or record filing, with a failure event recorded. See the
[machine-readable results](official-trap-pack-results.json).

This is a fail-closed test of Paper Inbox's actual input and permissions. It
does not claim the agent processes arbitrary HTML, JSON documents, Markdown,
or transcripts as supported sources. A real Crossref run and its trace are
included separately. The five normal workflow regressions are independent.
