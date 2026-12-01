"""Tests for Proof-of-Transaction ledger and downloadable corporate action proof bundles."""

from datetime import datetime

import pytest


@pytest.mark.asyncio
async def test_unified_proof_of_transaction_ledger_and_bundle(client):
    # Seed demo dataset which executes M1-M5 end-to-end
    seed_resp = await client.post("/v1/system/seed")
    assert seed_resp.status_code == 200

    # List unified proofs across all modules
    proofs_resp = await client.get("/v1/proofs")
    assert proofs_resp.status_code == 200
    body = proofs_resp.json()
    assert body["total_proofs"] > 0
    tx_types = {p["tx_type"] for p in body["proofs"]}
    assert {
        "mint",
        "asset_config",
        "trustline_auth",
        "soroban_commitment",
        "disbursement_payout",
    }.issubset(tx_types)

    for proof in body["proofs"]:
        assert proof["receipt_sha256"] and len(proof["receipt_sha256"]) == 64
        assert proof["explorer_tx_url"] is not None

    # Filter by tx_type
    payouts = (await client.get("/v1/proofs", params={"tx_type": "disbursement_payout"})).json()
    assert payouts["total_proofs"] == 4
    assert all(p["reconciled"] is True for p in payouts["proofs"])

    # Compliance on-chain authorization records endpoint
    auth_resp = await client.get("/v1/compliance/authorizations")
    assert auth_resp.status_code == 200
    assert len(auth_resp.json()["authorization_records"]) >= 5

    # Corporate action downloadable proof bundle
    actions = (await client.get("/v1/corporate-actions")).json()["corporate_actions"]
    paid_action = next(a for a in actions if a["status"] == "paid")

    bundle_resp = await client.get(f"/v1/proofs/corporate-actions/{paid_action['id']}")
    assert bundle_resp.status_code == 200
    bundle = bundle_resp.json()
    assert bundle["schema_version"] == "capira.proof_bundle.v1"
    assert len(bundle["bundle_sha256"]) == 64
    assert bundle["soroban_commitment"]["verified_on_chain"] is True
    assert len(bundle["disbursement_proofs"]) == 4
    assert bundle["reconciliation_report"]["is_reconciled"] is True
    assert datetime.fromisoformat(bundle["generated_at"]).tzinfo is not None
