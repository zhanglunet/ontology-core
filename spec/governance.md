# Governance: three gates

Field tests behind this spec: with clean data, agent-drafted ontologies passed all acceptance lines; with dirty data (duplicates, renames, mixed units, contradictory documents, orphan references), provenance and trap-handling fell below the line. Verdict: **fit for clean data; govern before production.**

Red line: **silent errors are zero-tolerance.** Wrong-and-flagged may warn; wrong-and-unflagged always blocks.

## Gate 1 — Entry (before drafting)

`tools/entry.py` runs these checks over the source files and their inventory (see `entry.md`).

- Source inventory complete; document read rate 100% (a partially read corpus must not pass). The tool shows that every file can be read in full, not that whoever drafts did read it.
- Units declared per numeric field; code tables and alias seeds provided up front.
- Document effective-date metadata present, so policy conflicts can be adjudicated by date.
- `data_scope` registered; permissions never widen downstream. The tool checks the registration only; that nothing widens is for review.

## Gate 2 — Cross-examination (deterministic programs, before load)

- Numeric unit anomalies (e.g. values 10,000x off from the declared unit) flagged, never silently converted.
- Deduplication accounting: entity counts reconciled against source counts.
- Enum/alias normalization coverage reported; unmapped values listed, not dropped.
- Date parsing across formats; future dates flagged.
- Link rate per relation, with denominators (see `ids.md` thresholds).
- Cycle detection (e.g. reporting loops) flagged in the draft, not discovered at query time.
- Policy numbers in documents extracted and conflicts surfaced for adjudication; the current value wins by effective date, history is kept.
- Declared types, units and uniqueness are checked under any column name (see `manifest.md`). Without a declaration, only well-known column names are.
- Unread files, malformed rows and data that no check recognizes are reported. Policy figures are only recognized for response hours and refund limits; `coverage.unchecked_documents` lists the documents with neither. Finding nothing to check blocks; it is not a pass.
- Tables described in `mappings.json` are checked against the model: IDs, fact envelope, enums and references (see `manifest.md`).
- Every quantitative claim in a draft ("all references resolved") recomputed from data before it is believed.

## Gate 3 — Acceptance (after load)

- Load status is honest: partial loads never report success. `tools/cross_examine.py --load-json` checks the platform's load record, `{"status": ..., "jobs": [{"status": ..., "error": ...}]}`. It passes only if the load's `status` is `succeeded`, no job has an `error`, and every job that gives a `status` says `succeeded`. A record that is incomplete or cannot be understood blocks.
- Probe questions (`probes.json`) answered correctly, including current policy values. `tools/accept.py` runs each probe's query over tables exported from the loaded ontology and compares the result with the declared answer. A probe that cannot run blocks (see `manifest.md`).
- Ontology version bound to the source snapshot; rollback possible.
- Drafting model pinned; model change re-runs all gates.

## Acceptance lines (starting point)

Entity recall, relation recall, provenance spot-checks, bounded human corrections, trap handling, **zero silent errors**, 100% document read rate, 100% policy-conflict adjudication, per-relation link-rate reporting.
