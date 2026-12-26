# Per-repository ontology directory

Each participating repository carries an `ontology/` directory. Machine-readable files are JSON (canonical form; no YAML dependency for validation).

```text
ontology/
  manifest.json      # namespace, core version, owner, data_scope
  model.json         # domain entities/relations (extend core, never redefine)
  mappings.json      # entity <-> table/API/file mappings
  capabilities.json  # outward capability contracts, typed with ontology concepts
  aliases.json       # alias tables and code tables (renames, legacy spellings)
  probes.json        # acceptance probe questions with expected answers
```

## manifest.json

```json
{
  "namespace": "meeting",
  "core_version": "0.1.0",
  "owner": "meeting-agent",
  "data_scope": {"visibility": "participants_and_series_members"}
}
```

- `namespace`: short, stable, unique in the registry. Used in IDs: `urn:onto:meeting:Decision:...`
- `core_version`: the core version this domain ontology extends.
- `owner`: who reviews changes to this directory.
- `data_scope`: who may see this domain's facts. Permissions travel with the source and are never widened downstream.

## model.json

Domain entities either extend a core entity or stand alone with relations to core/domain types:

```json
{
  "entities": {
    "Agenda": {"extends": "core:Document",
               "relations": {"of_meeting": "core:Meeting", "has_topic": "Topic"}},
    "Topic": {"relations": {"has_material": "core:Document"}}
  }
}
```

`core:Decision` has a `status`. Its values mean:

| status | meaning |
|---|---|
| `decided` | The decision was made. |
| `undecided` | The question was discussed and no decision was made. |
| `pending` | It is not yet confirmed whether a decision was made, or what it was. |

Compare meanings, not spellings, before mapping a source's own status codes. If a source uses `pending` for a question that was left open, it maps to `undecided`; copied unchanged it passes every check and says the wrong thing. An entry that is only a suggestion or an action item is not a decision.

Rules: no entity may reuse a core name; relation targets must resolve to a core type (`core:X`), a domain type, or `*`.

## mappings.json / aliases.json / probes.json

- `mappings.json`: where each entity's facts come from (table, API, file). Every entity in `model.json` needs an entry. Real production mappings belong in a private overlay, not a public repo.
- `aliases.json`: rename history and legacy code values, so normalization is deterministic and reviewable. Targets are either all stable IDs or all plain names. Two spellings that differ only in case or spacing must have the same target.
- `probes.json`: questions the loaded ontology must answer, checked at the acceptance gate.

All six files are required. Use an empty `aliases` object if there is nothing to rename.

### Making probes executable

`tools/accept.py <data-dir> --ontology <ontology-dir>` runs the probes. A probe needs a `query` and an `answer` for that; `question` and `expect` say the same in words and are not executed.

```json
{
  "question": "Which decisions from meeting urn:onto:meeting:Meeting:demo-001 are still pending?",
  "expect": "Only pending decisions, each with evidence.",
  "query": {
    "entity": "core:Decision",
    "where": {"decided_in": "urn:onto:meeting:Meeting:demo-001", "status": "pending"}
  },
  "answer": ["urn:onto:meeting:Decision:demo-001-2", "urn:onto:meeting:Decision:demo-001-3"]
}
```

- `entity`: a type that `mappings.json` maps to a table. Only that table is searched.
- `where` (optional): field to wanted value, or to a list of accepted values. All fields must match. IDs and relations are written as full stable IDs.
- `return` (optional): the field to answer with; `id` if left out. Repeated values count once.
- `follow` (optional): a relation from the entity to itself, such as `supersedes`. The result is the one matching fact and every fact the relation leads to, in that order.
- `answer`: the exact list of values, or their number. Order matters only with `follow`. Use a number when the values must not be written down.

The data is read as in gate 2: one value per cell, columns named by `mappings.json`. Every fact in a result must carry the fact envelope. Rows left out because a field is blank or unresolved are listed under `notes`.

The validator accepts a probe without a `query`, and says so; the acceptance gate blocks on it. Answers about real data belong in a private overlay: pass that file with `--probes`.

### Telling gate 2 how to read the data

`tools/cross_examine.py --ontology` checks source data against the model. For that, a mapping names the exported table and the columns that differ from the ontology's own names:

```json
{
  "mappings": {
    "Note": {
      "table": "notes",
      "fields": {
        "id": "note_no",
        "evidence": "source",
        "recorded_at": "created_at",
        "data_scope": {"column": "group", "blank_means": "visible to the whole team"},
        "about": "person_id",
        "about_ref": "person_text"
      }
    },
    "core:Person": {"table": "people"}
  }
}
```

- `table`: the file name without its extension (`notes.csv`, `notes.json` or `notes.jsonl`). An entity without a table is reported as unchecked.
- `fields`: ontology field to source column. A field left out has the same name in the source. The fields are `id`, the four fact-envelope fields (`evidence`, `recorded_at`, `version`, `data_scope`), and the entity's attributes and relations.
- `<relation>_ref`: the column that keeps the raw text of an unresolved reference (see `ids.md`).
- `blank_means`: what an empty envelope value stands for. Without it, an empty value blocks.
- `core:<Type>`: maps a core entity to a table, such as an identity registry export. References to a type without such a table are reported as unverified, not as linked.
