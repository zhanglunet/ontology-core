# Source inventory and entry gate

Gate 1 runs before anything is drafted. It asks whether the source material is complete and explained; whether the data in it is right is for gate 2.

```bash
python3 tools/entry.py <data-dir> --inventory <sources.json>
```

`<data-dir>` is the flat directory that gate 2 reads later: tables as CSV, JSON or JSONL, documents as Markdown, all in UTF-8. Convert other formats first and name the original in `origin`. The inventory stays outside that directory. For real sources it belongs in a private overlay.

## sources.json

```json
{
  "data_scopes": {"company": "visible to all employees"},
  "sources": {
    "orders.csv": {
      "origin": "order system, exported 2026-06-01",
      "data_scope": "company",
      "rows": 3,
      "columns": {
        "order_no": {"type": "string", "unique": true},
        "amount": {"type": "number", "unit": "元"},
        "status": {"enum": ["open", "paid"], "code_table": "order_status"}
      }
    },
    "refund-policy.md": {
      "origin": "policy library",
      "data_scope": "company",
      "effective_from": "2026-01-01"
    }
  },
  "not_included": {"orders before 2024": "the old system is switched off"},
  "aliases": {"Old Name Ltd": "New Name Ltd"},
  "code_tables": {"order_status": {"1": "open", "2": "paid"}}
}
```

- `data_scopes`: every scope in use, with who may see it. A source may only name one of these.
- `sources`: one entry per file, by file name.
  - `origin`: the system or person it comes from.
  - `rows` (tables): the count at the source, not in the export. It is what reveals a truncated export. Without it the gate warns.
  - `columns` (tables): what each column holds, with the attribute keys of `model.json` (see `manifest.md`), so that a declaration can be carried over. `code_table` names a table below for legacy codes; without an `enum`, the values it leads to are the current ones.
  - `effective_from` (documents): the day from which the document applies, as `YYYY-MM-DD`.
- `not_included` (optional): sources known to exist but not provided, with the reason.
- `aliases`, `code_tables`: the seeds of `aliases.json`, in its format. Write `{}` if there are none; left out, nobody can tell whether they were forgotten.
- `notes`: allowed at the top level and in each source.

## Findings

The report has the same form as gate 2. Exit code 1 means that something blocks.

| Blocks | Warns |
|---|---|
| a file that is not listed, or listed but absent | known gaps in `not_included`; hidden files |
| a file that cannot be read in full, or a document without text | a table without rows, or without `rows` |
| a row count that differs from `rows` | legacy codes that must be translated before gate 2 |
| no `origin`; a `data_scope` that is missing or not registered | a column that nothing describes |
| a column with numbers and no declaration; a number without `unit` | some values of a declared date that cannot be read |
| a status-like column without `enum` or `code_table`, even if it has a `type` (a boolean or a number with a unit is fine); a code that neither explains | a document that is not in effect yet |
| values that do not fit the declared type; a declared column that is absent | documents that disagree and whose dates do not settle it |
| an amount column declared as text although it holds numbers | amounts such as `35.5万` in any other column declared as text |
| a currency column that differs from the unit of an amount in the same table | a column declared as text that holds at most five values, used again and again, unless its name ends in `id`, `no`, `编号`, `名称`, `姓名`, `主体` or `name`: they may be codes. An `enum`, a `code_table` or `notes` on the column settles it |
| a total row (`合计`, `Total`) among the records | a date column (`签约日期`, `order_date`) declared as text, unless its `notes` say what it holds |
| a declared date of which no value can be read | |
| no `effective_from` | |

Status-like, amount, currency and date columns are recognized by the last word of their name, such as `合同状态` or `order_status`. If one table holds amounts in several currencies, split them, or give a unit that points to the currency column, such as `见币种`.

Where documents disagree on a policy figure that gate 2 recognizes, `policy_by_date` names the value in effect. `number_as_text` lists columns that hold only numbers but are declared as text.

`unique` and `future` are accepted but not checked here; gate 2 does that once they are in `model.json`.

`coverage.files` gives the SHA-256 and row count of every file read. Keep the report with the draft: it says which snapshot the draft is based on.

## Sharing a report

The report quotes cells, file names and column names. For material that must stay on one machine, run the gate there with `--counts-only` and share that output instead. It holds only the kind and severity of each finding, the position of the file (in name order, hidden files left out) and of the column, and counts. It leaves out hashes and the text of errors. Positions count from 1.
