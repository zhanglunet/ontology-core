# Identity registry

One JSON file that maps every name and account of a person, organization or project to one stable ID (see `ids.md`). `tools/identity.py` checks it, looks references up in it, and exports it for other tools.

**The real registry is private.** It belongs in the enterprise overlay (`enterprise-deployment.md`), never in a public repository. This repository only has a fictional one: `examples/fictional-identity/identity.json`. The tool's output can quote names and accounts, so keep that private too.

## Format

```json
{
  "core_version": "0.1.0",
  "entities": {
    "urn:onto:core:Person:example-001": {
      "names": ["Example Person", "E. Person"],
      "accounts": {"employee_no": ["0001"], "chat": ["chat-aaa", "chat-bbb"]},
      "evidence": "hr/example-001", "recorded_at": "2026-12-01", "version": 2,
      "data_scope": "governance_group"
    },
    "urn:onto:core:Person:example-002": {
      "redirect_to": ["urn:onto:core:Person:example-001"],
      "reason": "Second chat account of the same person.",
      "evidence": "review/2026-12-merge", "recorded_at": "2026-12-01", "version": 2,
      "data_scope": "governance_group"
    }
  },
  "homonyms": [
    {"name": "Sample Name",
     "ids": ["urn:onto:core:Person:example-003", "urn:onto:core:Person:example-004"]}
  ]
}
```

- **IDs** are in the `core` namespace. An entity that only one repository knows is registered there, not here. Two IDs may not differ only in case.
- **accounts**: system name to a list of values, always strings, so that `0001` keeps its zeros. An account belongs to exactly one entity of a type.
- **names** may be shared by different people. A shared name blocks until someone decides: merge the entries, or list the name under `homonyms` with everyone who holds it. A new holder blocks again.
- Every entry carries the fact envelope. `version` is a whole number that goes up with every change.
- Case and extra spaces do not count when spellings are compared.

## Merge and split

An ID never disappears. Replace its entry with a `redirect_to`:

- **Merge**: one target. Move the names and accounts to that entry.
- **Split**: several targets. A reference to the old ID is then ambiguous, because only a person can tell which one was meant.

## Checking

```bash
python3 tools/identity.py check identity.json
git show main:identity.json > /tmp/old.json
python3 tools/identity.py check identity.json --previous /tmp/old.json
```

Run the second form on every change; one file alone cannot show what was lost. It blocks when an ID was removed or an entry changed without a new `version`. It warns, for the reviewer to confirm, when:

- an account moved to another entity,
- a name or account no longer leads anywhere, or has become ambiguous,
- a redirect was undone or changed,
- an entry shares nothing with its earlier version, which looks like a reused ID.

## Looking up

```bash
python3 tools/identity.py resolve identity.json "E. Person" --type Person
python3 tools/identity.py resolve identity.json 0001 --type Person --system employee_no
```

| status | meaning | exit code |
|---|---|---|
| `resolved` | exactly one entity; redirects are followed | 0 |
| `ambiguous` | several `candidates`; goes to a person | 1 |
| `unresolved` | no such name or account; keep the raw text | 1 |
| `orphan` | an ID that is not registered | 1 |

Only `resolved` has an `id`. The tool never picks a candidate. Give `--system` when it is known: the same number can be different people in two systems.

From Python: `identity.load(path).resolve(reference, etype, system)`. `load` raises on an invalid registry.

## Exports

- `aliases identity.json --type Person --type Project` prints an `aliases.json` (`manifest.md`). A merged ID is listed as a spelling of the ID it now stands for. Ambiguous spellings and split IDs are left out and listed on stderr.
- `table identity.json --type Person` prints a CSV of live IDs without names or accounts. Map it as `core:Person` and gate 2 can tell linked references from orphans. Merged and split IDs are not in it, so facts that still use one are reported and can be relinked with `resolve`.
