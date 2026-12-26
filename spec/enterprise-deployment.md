# Enterprise (intranet) deployment: keeping the company dictionary

The public core is the published dictionary: grammar and common words. An
enterprise keeps its own **internal supplement**: company concepts, the
identity registry, alias/code tables, permission details, and real mappings.
This spec describes how to store and run that supplement without forking the
core and without leaking internal data into public repositories.

## Three layers

### 1. Core layer — pinned, read-only

- Mirror ontology-core inside the intranet and pin a version (e.g. `v0.2.0`, see
  `versioning.md`).
- Upstream upgrades go through review like any dependency upgrade.
- Never edit the core locally. A locally edited core forks the dictionary:
  repositories stop agreeing on what concepts mean.

### 2. Enterprise overlay — the company dictionary (private, intranet Git)

The overlay is the asset worth protecting. It lives in a private intranet
repository and contains:

- **Enterprise extensions**: company-specific entities/relations, extending
  the core under the same rules as any domain ontology.
- **Identity registry**: chat ID / employee number / work email -> `Person`
  ID, in the format of `identity.md`. The most sensitive and most valuable
  table in the system.
- **Alias and code tables**: rename history, legacy status spellings,
  same-name disambiguation.
- **data_scope details**: who may see what; sensitive-group lists.
- **Real mappings**: entity -> table/API per repository.
- **Live registry**: namespace endpoints and owners.

Access is tiered: the identity registry is writable only by the governance
group; each team edits only its own mappings. Every change is a reviewed PR
with the same three gates in CI as public repositories.

### 3. Runtime layer — publish to the enterprise platform

After review, the publish adapter (see `adapter.md`) syncs one way to the
enterprise ontology platform, which serves query, inference, actions, and
publishing to agent runtimes. Consumers (e.g. an intranet AI coworker) do
not read dictionary files directly; they query a read-only ontology service
or the platform, and write through typed capability contracts with review
gates. Unresolvable references are flagged for human adjudication, never
fabricated.

## Sync discipline

- Public -> intranet: one-way inflow, upgrades reviewed and pinned.
- Intranet -> public: **never** flows back as-is. A genuinely generic
  improvement is first desensitized into a fictional example, then proposed
  as a PR to the public core.
- Backup is Git history plus platform snapshots; ontology versions bind to
  source snapshots and can roll back.

## One-codebase, two deployments

The same pattern as an agent that runs both publicly and on the intranet:
one codebase, two deployment modes, private overlay for everything
company-specific. Public mode uses fictional examples and desensitized
tasks; intranet mode connects to the enterprise overlay and platform, data
never leaves the intranet, and the governance pieces (identity, approval,
audit, permission checks) are shared unchanged.
