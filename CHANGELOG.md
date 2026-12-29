# Changelog

Version numbers are explained in `spec/versioning.md`.

## 0.4.0 - 2026-12-29

Adds a skill, so that an agent can lead you through the gates, and tightens gate 1 for dates. The core definitions are unchanged.

### Added

- A skill, `skills/ontology/`, that leads an agent through the gates, and `.claude-plugin/` to install it in Claude Code together with the tools. Nothing changes for repositories that only run the tools.

### Checks that can now fail or warn

- Gate 1 blocks a column declared as a date if none of its values can be read as one, and warns (`date_as_text`) about a date column declared as text without `notes`.

### Fixed

- Gate 1 no longer warns about empty columns without a name, or asks for the codes of columns that name a party, such as `甲方签约主体`.

### Upgrading from 0.3.0

Change the pin and run the checks. Only gate 1 can report something new: where it blocks on a date column, give the plain dates a column of their own, or declare the column as text and say in `notes` what it holds. Raise `core_version` to `0.4.0` when it suits you.

## 0.3.0 - 2026-12-28

Adds the first of the gates in `spec/governance.md` as a tool. The core definitions are unchanged.

### Added

- `tools/entry.py`, the entry gate (gate 1): checks source files against an inventory before anything is drafted (`spec/entry.md`). Nothing changes for repositories that do not run it. With `--counts-only` the report holds no names or cell values.

### Fixed

- Gate 2 no longer hides a table when a data directory holds, for example, both `memory.csv` and `memory.csv.json`.

### Upgrading from 0.2.0

Change the pin and run the checks; files written for 0.2.0 are accepted. Only a directory with such file names can get new findings. Raise `core_version` to `0.3.0` when it suits you.

To start using gate 1, write a `sources.json` for your source files and run `tools/entry.py`. The gate recognizes status, amount and currency columns by name, so read its report as a minimum, not as proof that the material is explained.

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
