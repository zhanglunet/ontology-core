# Stable IDs and identity resolution

## ID format

```text
urn:onto:<namespace>:<Type>:<local-id>
urn:onto:meeting:Decision:20261222-003
urn:onto:core:Person:p-000123
```

- IDs are published once and never reused or redefined. Merges and splits keep redirect records.
- Cross-repository references use IDs, never names. Names change (renamed departments), collide (same-name customers), and drift (suffix variants); IDs do not.

## Identity resolution

The same real-world entity often has several identifiers (e.g. a person: chat ID, employee number, work email). An identity registry maps all of them to one `Person` ID. The same applies to customers and projects. Its format and tool are described in `identity.md`.

- Resolution is deterministic and rule-based; conflicts go to a human adjudication list.
- This is deliberately **not** left to an agent's judgment: field tests with dirty data show normalization and adjudication are exactly where drafting agents fail silently.
- Unresolved references keep their raw value (`*_ref`) and are reported with a link rate and denominator (linked / should-link). Never fabricate a link, never silently drop the raw value.

- An ID that is well formed but missing from the registry is an orphan. If there is no registry to check against, the reference is unverified. Neither counts as linked.
- Rows that carry neither an ID nor a raw value are outside the denominator, so their number is reported next to the rate.

## Link-rate thresholds

| Link rate | Verdict |
|---|---|
| < 50% | block |
| 50%–80% | warn, human adjudication |
| > 80% | report |
