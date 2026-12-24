# haql-rrc

**RRC filing QC for Texas oil and gas** — deterministic checks on production
exports *before* they are filed with the Railroad Commission, plus a
production filing-deadline and fine-exposure clock. Offline, no AI,
findings traceable to the row.

## What it checks

- **Rule engine over production rows** — column-role detection and per-rule
  checks (see `haql_rrc/rules.py`); each finding quotes the source row and a
  rule ID
- **Calendar / deadline math** — production report due dates, including
  month rollover, per-report deadline clock
- **Fine exposure** — weighted per-finding exposure using RRC penalty
  categories, with operator-supplied rates supported
- **Column mapping** — accepts messy exports by detecting column roles
  (e.g., plain `Disposition Code`, well/lease identity blocks)

## Quick start

```bash
pip install .

haql-rrc demo/               # built-in demo run → rrc-audit.json / rrc-audit.html
```

Batch-friendly: `--rule <id>` filters to specific rules,
`--text-column` suppresses free-text columns.

Outputs: `rrc-audit.json` (machine-readable) and a self-contained
`rrc-audit.html` report.

## Dependencies

Reuses the [`haql_qc`](../volve-qc) loader/schema (`Row`, `Severity`) from
the haql-qc package. Python ≥ 3.9, standard library only otherwise.

## Layout

- `haql_rrc/` — `cli.py`, `columnmap.py`, `calendar`/`resolve.py`,
  `rules.py`, `fines.py`, `htmlreport.py`, `demo.py`
- `demo/`, `fixtures/` — demo data and row fixtures
- `tests/` — unittest suite (calendar, map, rules, fines, report, CLI)

## Related

Standalone packaging page on [haql-lab](../haql-website/haql-rrc.html);
pairs with [haql-closeout](../haql-closeout) (month-end reconciliation).

## License

MIT. See [LICENSE](LICENSE).
