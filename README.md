# Capira Backend — RWA Tokenization & Yield Distribution Engine

FastAPI modular monolith implementing all five strictly bounded domains from `Capira_PRD_v1.0` and `Capira_Technical_PRD_v1.0`:

1. **Asset Lifecycle & Minting Controller** (`/v1/assets`) — supply cap enforcement, versioned Stellar auth flags, strict state machine (`draft → active ⇄ frozen → matured`), and multi-party clawback governance with per-approver attestations.
2. **Compliance & Ledger Guard** (`/v1/compliance`) — pluggable KYC/AML provider adapters (`sumsub`, `chainalysis`, `mock_kyc`), non-optimistic on-chain authorization transitions, asset freeze escalation, and 15-minute drift detection & reconciliation.
3. **Corporate Actions & Dividend Snapshot Service** (`/v1/corporate-actions`) — deterministic `Decimal` pro-rata math with `ROUND_DOWN` to 7 decimals, explicit `remainder_to_issuer` conservation, FX oracle integration, and SHA-256 Soroban commitment anchoring.
4. **Disbursement & Queueing Pipeline** (`/v1/disbursement-runs`) — idempotent chunked payout worker, disbursement-time compliance re-checks, fee-bump strategy, retryable vs non-retryable failure classification, and dead-letter escalation.
5. **Financial Accounting & Reporting Core** (`/v1/accounting`) — double-entry journal ledger, jurisdiction-based tax withholding, exact-match 3-way reconciliation (Modules 3 ↔ 4 ↔ 5 + Soroban commitment), performance reporting, and CSV audit export.

## Quickstart

```bash
uv venv && source .venv/bin/activate
uv pip install -e ".[dev]"
pytest -v
uvicorn capira.main:app --reload --port 8000
```
