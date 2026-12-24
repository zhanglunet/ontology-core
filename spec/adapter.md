# Platform publish adapter

An enterprise ontology platform (hosting, query, inference, actions, publishing to agent runtimes and chat) is the **runtime**, not the source of truth.

```text
repos (ontology/ dirs) --PR review + CI gates--> publish adapter --one-way sync--> platform runtime
        ^                                                                               |
        +-------------------- feedback as issues / PRs ---------------------------------+
```

- **Git is the source of truth.** Models change in repositories, reviewed as PRs, checked by the three gates in CI.
- **One-way publish.** After gates pass, the adapter converts model + mappings into the platform's import format/API and pushes. Nobody edits the model in the platform UI; two-sided editing guarantees drift.
- **Feedback returns as issues/PRs.** Violations and probe failures found on the platform are fixed in the repo and republished.
- **Data does not move.** The platform reads through connectors or read-only views; permission checks happen at the source under `data_scope`. No direct production-database access for model building; use desensitized samples or read-only views with a registered scope.
- **Identity mapping** (platform SSO account <-> `Person` ID) lives in a private overlay, never in a public repo.

## Adapter capability checklist

Before committing to a platform, verify each item; a UI-only platform without import/export forces manual rebuilding per repository and federation cannot land.

1. Model import/export (API or file)
2. Version management and rollback
3. Permission model / data_scope enforcement
4. Inference (推演)
5. Actions / functions
6. Natural-language query over the ontology (问数)
7. Evaluation / probe runs (测评)
8. Publish to agent runtimes
9. Chat integration
10. SSO identity integration
