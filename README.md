# Capira Backend — RWA Tokenization & Yield Distribution Engine

*Capital, in cadence.* Institutional lifecycle orchestration for Stellar-based Real-World Assets (corporate notes, commercial paper, and high-yield bonds).

[![License: MIT](https://img.shields.io/badge/License-MIT-indigo.svg)](./LICENSE)

## Related Repositories

| Repository | Stack | Responsibility |
|---|---|---|
| **Capira-backend** *(this repo)* | Python 3.12 · FastAPI · SQLAlchemy 2 · PostgreSQL · Celery/Redis | 5-module modular monolith, Proof-of-Transaction API, Horizon/Soroban adapters |
| [Capira-contract](https://github.com/Capira-Ops/Capira-contract) | Rust · Soroban SDK 29 | Immutable on-chain `CapiraRegistryContract` anchoring SHA-256 distribution commitments |
| [Capira-frontend](https://github.com/Truphile/Capira-frontend) | Next.js 15 · TypeScript · Tailwind CSS | Institutional operations dashboard & Proof-of-Transaction receipt console |

---

## Product Architecture & Flow

Capira enforces strict boundaries between five domains so a disbursement failure can never silently corrupt the accounting ledger, and compliance drift is continuously caught:

```mermaid
sequenceDiagram
    participant Op as Issuer / Operator
    participant M1 as M1: Asset Lifecycle
    participant M2 as M2: Compliance Guard
    participant M3 as M3: Corporate Actions
    participant SC as Soroban Registry
    participant M4 as M4: Disbursement Queue
    participant M5 as M5: Accounting Core

    Op->>M1: Create, Activate & Mint RWA Tokens
    Op->>M2: Verify KYC/AML & Authorize Stellar Trustlines
    Op->>M3: Schedule Dividend/Coupon & Take Ledger Snapshot
    Op->>M3: Calculate Deterministic Pro-Rata Distribution (Decimal)
    Op->>M3: Finalize Distribution
    M3->>SC: commit_distribution(action_id, sha256_hash)
    M3->>M4: Create Idempotent Disbursement Run
    M4->>M2: Re-check Wallet Authorization Before Payout
    M4->>M4: Submit Stellar Payments (Idempotency Key + Fee Bump)
    M4->>M5: Post Balanced Double-Entry Journal + Tax Withholding
    M4->>M3: Mark Corporate Action Paid
    Op->>M5: Run Exact 3-Way Reconciliation (M3 == M4 == M5 + Soroban)
```

### Bounded Domains
1. **Module 1 — Asset Lifecycle & Minting (`/v1/assets`)**: Supply cap enforcement, versioned Stellar flags (`AUTH_REQUIRED`, `AUTH_REVOCABLE`, `CLAWBACK_ENABLED`), strict state machine (`draft → active ⇄ frozen → matured`), and multi-party clawback quorum (`clawback_approvals`).
2. **Module 2 — Compliance & Ledger Guard (`/v1/compliance`)**: Pluggable KYC/AML provider adapters (`sumsub`, `chainalysis`, `mock_kyc`), non-optimistic on-chain authorization transitions, asset freeze escalation, and 15-minute drift detection.
3. **Module 3 — Corporate Actions & Dividend Snapshots (`/v1/corporate-actions`)**: Deterministic `Decimal` pro-rata math (`ROUND_DOWN` to 7 decimals), exact `remainder_to_issuer` conservation, FX oracle integration with fallback cache, and SHA-256 Soroban commitment anchoring.
4. **Module 4 — Disbursement & Queueing Pipeline (`/v1/disbursement-runs`)**: Atomic idempotent payout execution, disbursement-time compliance re-checks, fee-bump strategy, retryable vs. non-retryable classification, and dead-letter escalation.
5. **Module 5 — Financial Accounting & Reporting (`/v1/accounting`)**: Double-entry journal ledger, jurisdiction-based tax withholding, exact-match 3-way reconciliation (M3 ↔ M4 ↔ M5 + Soroban), performance reporting, and CSV export.
6. **Proof of Transaction (`/v1/proofs`)**: Unified verifiable transaction proof ledger (`mint`, `asset_config`, `trustline_auth`, `soroban_commitment`, `disbursement_payout`, `clawback`) and downloadable `capira.proof_bundle.v1` JSON audit archives.

---

## Quickstart

```bash
uv venv --python 3.12 .venv && source .venv/bin/activate
uv pip install -e ".[dev]"
pytest -v
uvicorn capira.main:app --reload --port 8000
```

Interactive OpenAPI docs: `http://localhost:8000/docs`

---

## Contributing & Governance

- Read [CONTRIBUTING.md](./CONTRIBUTING.md) for the contributor workflow, architectural invariants, and testing standards.
- Review [CODE_OF_CONDUCT.md](./CODE_OF_CONDUCT.md) and [SECURITY.md](./SECURITY.md).

## Copyright & License

Copyright (c) 2026 Capira Ops (Capira Contributors). Licensed under the **MIT License** — see [LICENSE](./LICENSE) and [NOTICE](./NOTICE).
