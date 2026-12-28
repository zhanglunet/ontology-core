# Changelog

Version numbers are explained in `spec/versioning.md`.

## Unreleased

### Added

- `tools/entry.py`, the entry gate (gate 1): checks source files against an inventory before anything is drafted (`spec/entry.md`). Nothing changes for repositories that do not run it. With `--counts-only` the report holds no names or cell values.

## 0.2.0 - 2026-12-26

The first tagged release.

### Added

- `model.json` attributes can declare `type`, `unit`, `unique` and `future`; gate 2 checks them under any column name (`spec/manifest.md`).
- A relation accepts types that extend its target.
- The three values of `core:Decision` `status` have written meanings. Compare them with your own codes: a question that was left open is `undecided`, not `pending`.
- `coverage.unchecked_documents` in the gate 2 report.
- A file written for an older minor version of the core is accepted.

### Checks that can now fail or warn

- `validate.py` blocks: circular `extends`; an inherited attribute or relation that is redefined; code tables that lead to undeclared values; unknown keys in an attribute; numbers without a `unit` (use `"none"` if there is none).
- Gate 2 blocks: load records that are incomplete, cannot be understood, or contain a job that did not succeed; amounts more than 1000 times above the median.
- Gate 2 warns: `column_unchecked` for columns of a mapped table that no check looked at, `unparseable_number` for amounts it cannot read.

### Upgrading from 0.1.0

Change the pin and run the checks. If they do not block, nothing else has to change; raise `core_version` to `0.2.0`. To clear `column_unchecked`, give the column a `type`, `enum` or `unique`.

## 0.1.0

Everything before 0.2.0. It was never tagged and its content changed over time, so the number alone does not say which commit is meant.
