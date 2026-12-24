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

Rules: no entity may reuse a core name; relation targets must resolve to a core type (`core:X`), a domain type, or `*`.

## mappings.json / aliases.json / probes.json

- `mappings.json`: where each entity's facts come from (table, API, file). Real production mappings belong in a private overlay, not a public repo.
- `aliases.json`: rename history and legacy code values, so normalization is deterministic and reviewable.
- `probes.json`: questions the loaded ontology must answer, checked at the acceptance gate.
