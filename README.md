# ontology-core

A federated ontology core for multi-repository systems: **one shared core + per-repo domain ontologies + stable-ID linking + capability contracts**.

统一本体的开源总仓：一份核心本体 + 每仓领域本体 + 编号关联 + 契约调用。联邦式统一，不复制、不集中搬数据、不另造平台。

## Why federated

Copying an ontology into ten repositories creates ten ontologies that drift apart. Centralizing all data into one store breaks permission boundaries. Federation keeps semantics unified while data and permissions stay with each repository:

- **Core** (this repo): 12 shared entities, ID rules, manifest format, validator, adapter interface. Generic only — no real names, no internal mappings, fictional examples.
- **Domain** (each repo): an `ontology/` directory extending the core, never redefining it.
- **Runtime** (your platform): hosting, query, inference, actions. Git is the source of truth; a publish adapter syncs one way from repos to the platform, and platform feedback returns as issues/PRs.

## Core entities

`Person`, `Organization`, `Project`, `Task`, `Document`, `Meeting`, `Decision`, `Contract`, `Agent`, `Capability`, `Evidence`, `Permission`

Every fact carries four things: **evidence, time, version, permission (data_scope)**. A claim without evidence is not a fact and does not enter the ontology.

## Layout

```text
core/core.json          # core entities, relations, fact envelope
spec/manifest.md        # per-repo ontology/ directory format
spec/ids.md             # stable IDs and identity resolution
spec/identity.md        # identity registry format and rules
spec/capabilities.md    # capability contracts (typed inputs/outputs)
spec/governance.md      # three gates: entry, cross-examination, acceptance
spec/versioning.md      # version numbers, releases and upgrading
spec/adapter.md         # platform publish adapter interface
spec/enterprise-deployment.md  # intranet overlay: the company dictionary
tools/validate.py       # stdlib-only validator (no dependencies)
tools/cross_examine.py  # gate-2 cross-examination over source data
tools/identity.py       # identity registry: check, resolve, export
tools/accept.py         # gate-3 acceptance: runs the probe questions
examples/               # fictional worked examples
tests/                  # validator tests
```

## Quick start

```bash
python3 tools/validate.py examples/fictional-meeting/ontology
python3 tools/cross_examine.py <data-dir> --ontology <ontology-dir>
python3 tools/accept.py <data-dir> --ontology <ontology-dir>
python3 tools/identity.py check examples/fictional-identity/identity.json
python3 -m unittest discover -s tests
```

## Governance in one line

Agents may draft; deterministic rules and humans adjudicate normalization, unit conversion, and conflicts. **Silent errors are zero-tolerance**: wrong-and-flagged may warn, wrong-and-unflagged always blocks. See `spec/governance.md`.

## License

MIT
