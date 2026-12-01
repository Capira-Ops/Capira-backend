# Contributing to Capira Backend

Thank you for contributing to **Capira** — *Capital, in cadence* — an institutional Real-World Asset (RWA) Tokenization & Yield Distribution Engine on Stellar.

---

## 1. Understanding the Product & Architecture

Issuing a token on Stellar is only the first step. Capira automates everything *after* issuance across **five strictly bounded modules** inside a Python/FastAPI modular monolith:

```mermaid
flowchart LR
    M1["Module 1<br/>Asset Lifecycle & Minting"] <--> M2["Module 2<br/>Compliance & Ledger Guard"]
    M1 --> M3["Module 3<br/>Corporate Actions & Snapshots"]
    M3 -->|"SHA-256 Commitment"| SOR["Capira-contract<br/>Soroban Registry"]
    M3 -->|"PaymentArrayBatch"| M4["Module 4<br/>Disbursement Pipeline"]
    M4 -->|"Re-check Auth"| M2
    M4 -->|"Confirmed Payouts"| M5["Module 5<br/>Accounting & 3-Way Recon"]
    M5 -->|"Verify Hash"| SOR
    M4 -->|"Mark Paid"| M3
```

### End-to-End 8-Step Dividend Lifecycle Flow
1. **Configure & Mint (Module 1)** — Create a draft RWA instrument (`corporate_note`, `commercial_paper`, `bond`), set supply caps & Stellar flags (`AUTH_REQUIRED`, `AUTH_REVOCABLE`, `CLAWBACK_ENABLED`), activate, and mint to holders.
2. **KYC/AML & Trustline Auth (Module 2)** — Verify wallets via pluggable adapters (`sumsub`, `chainalysis`, `mock_kyc`). Transitions to `authorized_on_chain` **only after** on-chain confirmation; a 15-minute drift job reconciles off-chain vs. on-chain state.
3. **Schedule & Snapshot (Module 3)** — Schedule a dividend/coupon/redemption and capture holder balances at a specific Stellar ledger sequence (`snapshot_complete` or `snapshot_failed`).
4. **Deterministic Pro-Rata Calculation (Module 3)** — Compute fractional payouts using pure `Decimal` (`ROUND_DOWN` to 7 decimals), excluding zero-balance holders before the loop and enforcing exact conservation: `sum(payments) + remainder == target_amount`.
5. **Finalize & Soroban Anchor (Module 3 → Soroban)** — Build a deterministic SHA-256 hash of the sorted payment array, anchor it on `CapiraRegistryContract`, and hand off `PaymentArrayBatch` to Module 4.
6. **Idempotent Bulk Disbursement (Module 4)** — Re-check every holder's compliance status right before payout, submit chunked payments guarded by `sha256(run_id:holder)` idempotency keys, apply fee-bumps on congestion, and route non-retryable failures (`trustline_closed`, `not_authorized`) to Dead-Letter Escalation.
7. **Double-Entry Journal & Tax Withholding (Module 5)** — Record balanced double-entry postings (`amount > 0`) and jurisdiction-specific tax withholding (`net = gross - withheld`) for every confirmed payout.
8. **Exact 3-Way Reconciliation & Proof of Transaction (Module 5 + `/v1/proofs`)** — Verify exact agreement (`discrepancy == 0`) across Module 3 distribution total, Module 4 confirmed payouts, Module 5 journal entries, and the Soroban on-chain hash.

---

## 2. Hard Engineering Invariants (Read Before Coding)

Every PR is reviewed against these non-negotiable rules:
1. **Zero floats for value**: Always use `Decimal` in Python and `ExactNumeric(38, 18)` in SQLAlchemy. Floats are rejected.
2. **Strict module boundaries**: Never query another module's SQLAlchemy models directly. Cross-module calls must go through `interface.py` wired in `src/capira/container.py`.
3. **UUIDv7 primary keys & UTC timestamps**: Use `capira.shared.ids.uuid7` and `timezone.utc`.
4. **Explicit state machines**: Never collapse asset/wallet/corporate-action/payment transitions into generic update endpoints. Every transition requires validation + rejection-path tests.
5. **Hard idempotency**: State-mutating API routes support `Idempotency-Key` (24h TTL), and disbursement workers must never double-pay under concurrent execution.

---

## 3. Local Development Setup

```bash
# 1. Create Python 3.12 virtual environment
uv venv --python 3.12 .venv
source .venv/bin/activate

# 2. Install editable package + dev/test tools
uv pip install -e ".[dev]"

# 3. Run linter and full test suite
ruff check src tests
pytest -v

# 4. Run API locally (Swagger docs at http://localhost:8000/docs)
uvicorn capira.main:app --reload --port 8000
```

---

## 4. Branching, Commits & Pull Request Workflow

1. Fork the repo and branch off `main`: `git checkout -b feat/your-issue-slug` (or `fix/...`).
2. Use Conventional Commits:
   - `feat(compliance): add elliptic KYT adapter`
   - `fix(disbursement): handle sequence conflict backoff`
   - `test(accounting): cover multi-currency reconciliation`
3. Ensure `ruff check src tests` and `pytest -v` pass cleanly.
4. Reference the linked GitHub / Drips Wave issue (`Closes #123`) in your PR description.

---

## 5. Copyright & Licensing

By contributing to Capira, you agree that your contributions are licensed under the **MIT License** (see [LICENSE](./LICENSE) and [NOTICE](./NOTICE)).
