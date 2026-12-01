"""Module 2 tests: KYC providers, non-optimistic auth, drift detection, and freeze cascade."""

import pytest


async def _create_active_asset(client, code: str = "COMPNOTE1") -> str:
    resp = await client.post(
        "/v1/assets",
        json={
            "asset_code": code,
            "instrument_type": "corporate_note",
            "supply_cap": "1000000",
            "auth_required": True,
            "auth_revocable": True,
        },
    )
    asset_id = resp.json()["asset"]["id"]
    await client.post(f"/v1/assets/{asset_id}/activate")
    return asset_id


@pytest.mark.asyncio
async def test_compliance_verification_and_non_optimistic_auth(client):
    asset_id = await _create_active_asset(client, "COMPNOTE1")
    prov = await client.post(
        "/v1/compliance/providers",
        json={
            "provider_name": "Sumsub Institutional",
            "adapter_type": "sumsub",
            "api_base_url": "https://api.sumsub.com",
        },
    )
    assert prov.status_code == 201
    provider_id = prov.json()["provider"]["id"]

    wallet = "GBINVESTOR0000000000000000000000000000000000000000000001"
    # Verify WITHOUT auto_authorize_on_chain -> must stop at 'verified' (never optimistic)
    v = await client.post(
        f"/v1/compliance/wallets/{wallet}/verify",
        json={
            "asset_id": asset_id,
            "provider_id": provider_id,
            "jurisdiction": "UK",
            "auto_authorize_on_chain": False,
        },
    )
    assert v.status_code == 202
    assert v.json()["status"] == "verified"

    # Explicit on-chain confirmation transitions verified -> authorized_on_chain
    auth = await client.post(
        f"/v1/compliance/wallets/{wallet}/authorize",
        params={"asset_id": asset_id},
    )
    assert auth.status_code == 200
    assert auth.json()["wallet_approval"]["status"] == "authorized_on_chain"

    # Rejected KYC wallet
    bad_wallet = "GBINVESTOR0000000000000000000000000000000000000000REJECT"
    rej = await client.post(
        f"/v1/compliance/wallets/{bad_wallet}/verify",
        json={"asset_id": asset_id, "provider_id": provider_id},
    )
    assert rej.status_code == 202
    assert rej.json()["status"] == "rejected"


@pytest.mark.asyncio
async def test_compliance_drift_detection_and_resolution(client, runtime):
    """Technical PRD Section 10: test drift-detection against simulated on-chain/off-chain mismatch."""
    asset_id = await _create_active_asset(client, "DRIFTNOTE")
    prov = await client.post(
        "/v1/compliance/providers",
        json={
            "provider_name": "Chainalysis KYT",
            "adapter_type": "chainalysis",
            "api_base_url": "https://api.chainalysis.com",
        },
    )
    provider_id = prov.json()["provider"]["id"]

    wallet_ok = "GBWALLETOK0000000000000000000000000000000000000000000001"
    wallet_drifted = "GBWALLETDRIFT0000000000000000000000000000000000000000002"

    for w in (wallet_ok, wallet_drifted):
        await client.post(
            f"/v1/compliance/wallets/{w}/verify",
            json={"asset_id": asset_id, "provider_id": provider_id, "auto_authorize_on_chain": True},
        )

    # Clean scan -> 0 drift events
    clean_scan = await client.post("/v1/compliance/drift/scan")
    assert clean_scan.status_code == 200
    assert clean_scan.json()["detected_count"] == 0

    # Simulate out-of-band on-chain revocation causing off-chain/on-chain mismatch
    runtime.stellar_client.simulate_on_chain_drift(
        asset_code="DRIFTNOTE",
        wallet_account_id=wallet_drifted,
        on_chain_state="unauthorized",
    )

    drift_scan = await client.post("/v1/compliance/drift/scan")
    assert drift_scan.status_code == 200
    assert drift_scan.json()["detected_count"] == 1
    drift_event = drift_scan.json()["drift_events"][0]
    assert drift_event["wallet_account_id"] == wallet_drifted
    assert drift_event["off_chain_status"] == "authorized_on_chain"
    assert drift_event["on_chain_status"] == "unauthorized"

    # Unresolved drift endpoint lists it
    unresolved = await client.get("/v1/compliance/drift", params={"resolved": "false"})
    assert len(unresolved.json()["drift_events"]) == 1

    # Resolve by reconciling on-chain state back to authorized
    resolved = await client.post(
        f"/v1/compliance/drift/{drift_event['id']}/resolve",
        json={"resolution": "reconciled_on_chain"},
    )
    assert resolved.status_code == 200
    assert resolved.json()["drift_event"]["resolution"] == "reconciled_on_chain"

    # Subsequent scan should find 0 drift
    post_scan = await client.post("/v1/compliance/drift/scan")
    assert post_scan.json()["detected_count"] == 0


@pytest.mark.asyncio
async def test_critical_restriction_cascades_asset_freeze(client):
    asset_id = await _create_active_asset(client, "FREEZETEST")
    prov = await client.post(
        "/v1/compliance/providers",
        json={
            "provider_name": "Mock KYC",
            "adapter_type": "mock_kyc",
            "api_base_url": "https://mock.local",
        },
    )
    provider_id = prov.json()["provider"]["id"]
    wallet = "GBRISK00000000000000000000000000000000000000000000000001"
    await client.post(
        f"/v1/compliance/wallets/{wallet}/verify",
        json={"asset_id": asset_id, "provider_id": provider_id, "auto_authorize_on_chain": True},
    )

    res = await client.post(
        f"/v1/compliance/wallets/{wallet}/restrict",
        json={"asset_id": asset_id, "reason": "OFAC sanctions match", "severity": "critical"},
    )
    assert res.status_code == 200
    assert res.json()["status"] == "restricted"
    assert res.json()["cascaded_asset_freeze"] is True

    asset = (await client.get(f"/v1/assets/{asset_id}")).json()["asset"]
    assert asset["status"] == "frozen"
