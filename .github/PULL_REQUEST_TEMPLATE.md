## Summary
<!-- Briefly describe what this PR implements or fixes and why. -->

Closes #

## Module(s) Touched
- [ ] Module 1 — Asset Lifecycle & Minting
- [ ] Module 2 — Compliance & Ledger Guard
- [ ] Module 3 — Corporate Actions & Snapshots
- [ ] Module 4 — Disbursement & Queueing Pipeline
- [ ] Module 5 — Financial Accounting & Reporting
- [ ] Shared / Infrastructure / Proofs

## Invariants & Testing Checklist
- [ ] No floating-point arithmetic used for monetary/token values (`Decimal` / `ExactNumeric` only)
- [ ] Module boundaries respected (cross-module calls use `interface.py`, no cross-schema table queries)
- [ ] Unit / property / integration tests added or updated
- [ ] `ruff check src tests` passes with 0 errors
- [ ] `pytest -v` passes completely
- [ ] Contribution complies with the repository MIT [LICENSE](../LICENSE)
