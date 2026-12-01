"""Module 5 tests: reconciliation discrepancy matrix (M3 vs M4, M4 vs M5, both), tax & CSV export."""

import uuid
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import delete, update

from capira.modules.accounting.models import JournalEntry
from capira.modules.accounting.tax_engine import compute_tax_withholding
from capira.modules.disbursement.models import PaymentInstruction


async def _run_full_paid_action(client):
    asset_id = (
        await client.post(
            "/v1/assets",
            json={
                "asset_code": "ACCTNOTE",
                "instrument_type": "bond",
                "supply_cap": "1000000",
                "auth_required": True,
                "auth_revocable": True,
            },
        )
    ).json()["asset"]["id"]
    await client.post(f"/v1/assets/{asset_id}/activate")

    provider_id = (
        await client.post(
            "/v1/compliance/providers",
            json={
                "provider_name": "Sumsub",
                "adapter_type": "sumsub",
                "api_base_url": "https://api.sumsub.com",
            },
        )
    ).json()["provider"]["id"]

    holders = [
        ("GACCTHOLDER000000000000000000000000000000000000000000001", "US", "6000"),
        ("GACCTHOLDER000000000000000000000000000000000000000000002", "SG", "4000"),
    ]
    for w, jur, amt in holders:
        await client.post(
            f"/v1/compliance/wallets/{w}/verify",
            json={
                "asset_id": asset_id,
                "provider_id": provider_id,
                "jurisdiction": jur,
                "auto_authorize_on_chain": True,
            },
        )
        await client.post(
            f"/v1/assets/{asset_id}/mint",
            json={"amount": amt, "destination_account_id": w},
        )

    ca_id = (
        await client.post(
            "/v1/corporate-actions",
            json={
                "asset_id": asset_id,
                "action_type": "coupon",
                "declared_amount": "10000",
                "declared_currency": "USD",
                "payout_currency": "USD",
                "scheduled_snapshot_at": datetime.now(timezone.utc).isoformat(),
            },
        )
    ).json()["corporate_action_event"]["id"]

    await client.post(f"/v1/corporate-actions/{ca_id}/snapshot")
    await client.post(f"/v1/corporate-actions/{ca_id}/calculate")
    fin = (await client.post(f"/v1/corporate-actions/{ca_id}/finalize")).json()
    await client.post(f"/v1/disbursement-runs/{fin['disbursement_run_id']}/process")
    return asset_id, ca_id, fin["disbursement_run_id"]


def test_tax_withholding_exact_math_by_jurisdiction():
    for jur, expected_rate in [
        ("US", Decimal("0.1500")),
        ("UK", Decimal("0.1000")),
        ("CH", Decimal("0.3500")),
        ("SG", Decimal("0.0000")),
    ]:
        res = compute_tax_withholding(Decimal("12345.6789012"), jur)
        assert res.withholding_rate == expected_rate
        assert res.net_amount == res.gross_amount - res.withheld_amount


@pytest.mark.asyncio
async def test_reconciliation_matrix_and_csv_export(client, runtime):
    """Technical PRD Section 10: Reconciliation test matrix across M3, M4, and M5."""
    asset_id, ca_id, run_id = await _run_full_paid_action(client)

    # Case 1: Clean 3-way exact match + Soroban commitment verified
    ok = await client.post("/v1/accounting/reconcile", json={"corporate_action_id": ca_id})
    assert ok.status_code == 200
    r_ok = ok.json()["reconciliation_report"]
    assert r_ok["is_reconciled"] is True
    assert Decimal(r_ok["discrepancy_amount"]) == Decimal("0")
    assert r_ok["soroban_commitment_verified"] is True

    # Verify CSV export and performance report
    csv_resp = await client.get("/v1/accounting/export", params={"asset_id": asset_id, "format": "csv"})
    assert csv_resp.status_code == 200
    assert "debit_account,credit_account,amount,currency" in csv_resp.text
    assert "ACCTNOTE" in csv_resp.text

    perf = await client.get("/v1/accounting/performance", params={"asset_id": asset_id})
    assert perf.status_code == 200
    assert Decimal(perf.json()["performance_report"]["cumulative_yield_distributed"]) == Decimal("10000")

    # Case 2: Module 4 vs Module 5 mismatch (missing journal entry while M3 == M4)
    async with runtime.session_factory() as session:
        await session.execute(
            delete(JournalEntry).where(
                JournalEntry.source_reference_id == uuid.UUID(ca_id),
                JournalEntry.amount == Decimal("4000.0000000"),
            )
        )
        await session.commit()

    m4_m5 = await client.post("/v1/accounting/reconcile", json={"corporate_action_id": ca_id})
    r_m4_m5 = m4_m5.json()["reconciliation_report"]
    assert r_m4_m5["is_reconciled"] is False
    assert Decimal(r_m4_m5["distribution_total"]) == Decimal("10000")
    assert Decimal(r_m4_m5["disbursement_total"]) == Decimal("10000")
    assert Decimal(r_m4_m5["journal_total"]) == Decimal("6000")

    # Case 3: Both M3 vs M4 AND M4 vs M5 mismatched simultaneously
    async with runtime.session_factory() as session:
        await session.execute(
            update(PaymentInstruction)
            .where(
                PaymentInstruction.disbursement_run_id == uuid.UUID(run_id),
                PaymentInstruction.amount == Decimal("6000.0000000"),
            )
            .values(amount=Decimal("5500.0000000"))
        )
        await session.commit()

    both = await client.post("/v1/accounting/reconcile", json={"corporate_action_id": ca_id})
    r_both = both.json()["reconciliation_report"]
    assert r_both["is_reconciled"] is False
    assert Decimal(r_both["distribution_total"]) == Decimal("10000")
    assert Decimal(r_both["disbursement_total"]) == Decimal("9500")
    assert Decimal(r_both["journal_total"]) == Decimal("6000")
    assert Decimal(r_both["discrepancy_amount"]) == Decimal("500")

    # Case 4: M3 vs M4 mismatch only (restore journal to match M3=10000 while M4=9500)
    async with runtime.session_factory() as session:
        session.add(
            JournalEntry(
                entry_type="dividend_distribution",
                source_reference_id=uuid.UUID(ca_id),
                source_module="corporate_actions",
                debit_account="expense:distribution_reserve:ACCTNOTE",
                credit_account="cash:holder_disbursement:ACCTNOTE",
                amount=Decimal("4000.0000000"),
                currency="USD",
            )
        )
        await session.commit()

    m3_m4 = await client.post("/v1/accounting/reconcile", json={"corporate_action_id": ca_id})
    r_m3_m4 = m3_m4.json()["reconciliation_report"]
    assert r_m3_m4["is_reconciled"] is False
    assert Decimal(r_m3_m4["distribution_total"]) == Decimal("10000")
    assert Decimal(r_m3_m4["disbursement_total"]) == Decimal("9500")
    assert Decimal(r_m3_m4["journal_total"]) == Decimal("10000")
