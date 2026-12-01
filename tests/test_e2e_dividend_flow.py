"""End-to-End Integration Test: Full Dividend Distribution Lifecycle (Tech PRD Section 8 steps 1-8)."""

from datetime import datetime, timezone
from decimal import Decimal

import pytest


@pytest.mark.asyncio
async def test_full_cross_module_dividend_distribution_lifecycle(client):
    # Setup: Module 1 Asset + Module 2 KYC/AML Authorization + Minting
    asset_resp = await client.post(
        "/v1/assets",
        json={
            "asset_code": "CAPE2E26",
            "instrument_type": "corporate_note",
            "supply_cap": "1000000",
            "auth_required": True,
            "auth_revocable": True,
            "clawback_enabled": True,
        },
        headers={"Idempotency-Key": "e2e-create-asset"},
    )
    assert asset_resp.status_code == 201
    asset_id = asset_resp.json()["asset"]["id"]
    await client.post(f"/v1/assets/{asset_id}/activate")

    provider_id = (
        await client.post(
            "/v1/compliance/providers",
            json={
                "provider_name": "Sumsub Institutional KYC",
                "adapter_type": "sumsub",
                "api_base_url": "https://api.sumsub.com/v1",
            },
        )
    ).json()["provider"]["id"]

    holders = [
        ("GE2EHOLDER0000000000000000000000000000000000000000000001", "US", "500000"),
        ("GE2EHOLDER0000000000000000000000000000000000000000000002", "UK", "300000"),
        ("GE2EHOLDER0000000000000000000000000000000000000000000003", "SG", "200000"),
    ]
    for wallet, jur, amount in holders:
        v = await client.post(
            f"/v1/compliance/wallets/{wallet}/verify",
            json={
                "asset_id": asset_id,
                "provider_id": provider_id,
                "jurisdiction": jur,
                "auto_authorize_on_chain": True,
            },
        )
        assert v.json()["status"] == "authorized_on_chain"
        m = await client.post(
            f"/v1/assets/{asset_id}/mint",
            json={"amount": amount, "destination_account_id": wallet},
        )
        assert m.status_code == 202

    # Step 1: Schedule corporate action
    step1 = await client.post(
        "/v1/corporate-actions",
        json={
            "asset_id": asset_id,
            "action_type": "dividend",
            "declared_amount": "100000",
            "declared_currency": "USD",
            "payout_currency": "USD",
            "scheduled_snapshot_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    assert step1.status_code == 201
    action_id = step1.json()["corporate_action_event"]["id"]
    assert step1.json()["corporate_action_event"]["status"] == "scheduled"

    # Step 2: Take ledger balance snapshot
    step2 = await client.post(f"/v1/corporate-actions/{action_id}/snapshot")
    assert step2.status_code == 202
    assert step2.json()["snapshot"]["total_holder_count"] == 3
    assert Decimal(step2.json()["snapshot"]["total_supply_at_snapshot"]) == Decimal("1000000")

    # Step 3: Deterministic fractional distribution calculation
    step3 = await client.post(f"/v1/corporate-actions/{action_id}/calculate")
    assert step3.status_code == 200
    assert Decimal(step3.json()["total_distributed"]) == Decimal("100000")
    assert Decimal(step3.json()["rounding_remainder"]) == Decimal("0")

    # Step 4: Finalize -> anchors Soroban commitment & creates Module 4 disbursement run
    step4 = await client.post(f"/v1/corporate-actions/{action_id}/finalize")
    assert step4.status_code == 202
    assert step4.json()["payment_array_batch_count"] == 3
    assert step4.json()["commitment_hash"] is not None
    assert step4.json()["soroban_tx_hash"] is not None
    run_id = step4.json()["disbursement_run_id"]
    assert run_id is not None

    # Verify Soroban on-chain commitment endpoint
    commit_check = await client.get(f"/v1/corporate-actions/{action_id}/commitment")
    assert commit_check.status_code == 200
    assert commit_check.json()["verified_on_chain"] is True
    assert commit_check.json()["hashes_match"] is True

    # Step 5-7: Process disbursement run (re-checks compliance, submits payments, posts journals, marks paid)
    step5_7 = await client.post(f"/v1/disbursement-runs/{run_id}/process")
    assert step5_7.status_code == 200
    assert step5_7.json()["disbursement_run"]["status"] == "completed"
    assert step5_7.json()["disbursement_run"]["confirmed_count"] == 3
    assert step5_7.json()["disbursement_run"]["failed_count"] == 0

    # Module 3 corporate action transitioned to 'paid' via callback
    ca_final = (await client.get(f"/v1/corporate-actions/{action_id}")).json()[
        "corporate_action_event"
    ]
    assert ca_final["status"] == "paid"

    # Module 5 journal entries & tax withholding records exist
    journal = (
        await client.get(
            "/v1/accounting/journal",
            params={"source_module": "corporate_actions", "source_reference_id": action_id},
        )
    ).json()["entries"]
    assert len(journal) == 3

    tax_records = (await client.get("/v1/accounting/tax-withholding")).json()["records"]
    assert len(tax_records) == 3

    # Step 8: Exact 3-way reconciliation across Modules 3, 4, and 5
    step8 = await client.post("/v1/accounting/reconcile", json={"corporate_action_id": action_id})
    assert step8.status_code == 200
    report = step8.json()["reconciliation_report"]
    assert report["is_reconciled"] is True
    assert Decimal(report["distribution_total"]) == Decimal("100000")
    assert Decimal(report["disbursement_total"]) == Decimal("100000")
    assert Decimal(report["journal_total"]) == Decimal("100000")
    assert Decimal(report["discrepancy_amount"]) == Decimal("0")
    assert report["soroban_commitment_verified"] is True

    # Overview KPI endpoint reflects the full system state
    overview = (await client.get("/v1/overview")).json()
    assert overview["kpis"]["total_assets"] == 1
    assert overview["kpis"]["corporate_actions_paid"] == 1
    assert overview["kpis"]["reconciliations_passed"] == 1
