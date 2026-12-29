# Contributing

- Core changes are constitutional: adding entities/relations is a minor version; changing meaning or removing concepts is a major version with a migration path and redirects. Core PRs need review from at least two consuming repositories.
- Changes to `core/`, `spec/` or `tools/` that a consuming repository would notice get a line under "Unreleased" in `CHANGELOG.md`. Releases follow `spec/versioning.md`.
- Domain ontologies live in their own repositories (`ontology/` directory); this repo holds only the shared core, specs, validator, and fictional examples.
- No real names, company-internal mappings, production schemas, or identity lists in this repo. Examples are fictional.
- `site/` is the public website, one static page without a build step. Merging to `main` publishes it to <https://ontology-core.pages.dev> through Cloudflare Pages. `tests/test_site.py` fails when the page no longer matches the version, the core entities, the example files or the demo result; update the page in the same pull request.
- Run before submitting:

```bash
python3 tools/validate.py examples/fictional-meeting/ontology
python3 tools/entry.py examples/fictional-entry/data --inventory examples/fictional-entry/sources.json
python3 tools/accept.py examples/fictional-meeting/data --ontology examples/fictional-meeting/ontology
python3 tools/identity.py check examples/fictional-identity/identity.json
python3 -m unittest discover -s tests
```
