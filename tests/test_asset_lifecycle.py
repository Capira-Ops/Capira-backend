"""Module 1 tests: state transitions, supply caps, and multi-party clawback governance."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import update

from capira.modules.asset_lifecycle.models import ClawbackEvent
from capira.shared.ids import uuid7


@pytest.mark.asyncio
async def test_asset_lifecycle_state_transitions_and_rejections(client):
    # Create asset in draft
    resp = await client.post(
        "/v1/assets",
        json={
            "asset_code": "CAPNOTE1",
            "instrument_type": "corporate_note",
            "supply_cap": "1000000",
            "auth_required": True,
            "auth_revocable": True,
            "clawback_enabled": True,
        },
    )
    assert resp.status_code == 201
    asset = resp.json()["asset"]
    asset_id = asset["id"]
    assert asset["status"] == "draft"

    # Reject invalid transition: draft -> frozen
    bad_freeze = await client.post(
        f"/v1/assets/{asset_id}/freeze", json={"reason": "Cannot freeze draft"}
    )
    assert bad_freeze.status_code == 422

    # Reject minting while in draft
    bad_mint = await client.post(
        f"/v1/assets/{asset_id}/mint",
        json={
            "amount": "1000",
            "destination_account_id": "GAAHOLDER0000000000000000000000000000000000000000000001",
        },
    )
    assert bad_mint.status_code == 422

    # Activate: draft -> active
    act = await client.post(f"/v1/assets/{asset_id}/activate")
    assert act.status_code == 200
    assert act.json()["asset"]["status"] == "active"

    # Freeze: active -> frozen
    frz = await client.post(
        f"/v1/assets/{asset_id}/freeze", json={"reason": "Regulatory hold"}
    )
    assert frz.status_code == 200
    assert frz.json()["asset"]["status"] == "frozen"

    # Technical PRD Section 10: attempting frozen -> matured directly MUST fail
    bad_mature = await client.post(
        f"/v1/assets/{asset_id}/mature", json={"reason": "Premature maturity"}
    )
    assert bad_mature.status_code == 422
    assert bad_mature.json()["error"] == "invalid_state_transition"

    # Unfreeze: frozen -> active
    unfrz = await client.post(
        f"/v1/assets/{asset_id}/unfreeze", json={"reason": "Hold cleared"}
    )
    assert unfrz.status_code == 200
    assert unfrz.json()["asset"]["status"] == "active"

    # Mature: active -> matured
    mat = await client.post(
        f"/v1/assets/{asset_id}/mature", json={"reason": "Scheduled maturity date reached"}
    )
    assert mat.status_code == 200
    assert mat.json()["asset"]["status"] == "matured"

    # Reject transition out of terminal matured state
    bad_reactivate = await client.post(f"/v1/assets/{asset_id}/activate")
    assert bad_reactivate.status_code == 422


@pytest.mark.asyncio
async def test_supply_cap_enforcement_and_mint_audit(client):
    create = await client.post(
        "/v1/assets",
        json={
            "asset_code": "USCP1",
            "instrument_type": "commercial_paper",
            "supply_cap": "5000",
            "auth_required": True,
            "auth_revocable": True,
        },
    )
    asset_id = create.json()["asset"]["id"]
    await client.post(f"/v1/assets/{asset_id}/activate")

    holder = "GAAHOLDER0000000000000000000000000000000000000000000001"
    m1 = await client.post(
        f"/v1/assets/{asset_id}/mint",
        json={"amount": "3000", "destination_account_id": holder},
    )
    assert m1.status_code == 202
    entry_id = m1.json()["supply_ledger_entry_id"]

    status_resp = await client.get(f"/v1/assets/{asset_id}/mint/{entry_id}")
    assert status_resp.status_code == 200
    assert status_resp.json()["status"] == "confirmed"

    # Exceeding cap (3000 + 2500 > 5000) must fail
    m2 = await client.post(
        f"/v1/assets/{asset_id}/mint",
        json={"amount": "2500", "destination_account_id": holder},
    )
    assert m2.status_code == 422


@pytest.mark.asyncio
async def test_clawback_multi_party_quorum_and_expiry(client, runtime):
    create = await client.post(
        "/v1/assets",
        json={
            "asset_code": "CLAWBOND1",
            "instrument_type": "bond",
            "supply_cap": "100000",
            "auth_required": True,
            "auth_revocable": True,
            "clawback_enabled": True,
        },
    )
    asset_id = create.json()["asset"]["id"]
    await client.post(f"/v1/assets/{asset_id}/activate")

    holder = "GAAHOLDER0000000000000000000000000000000000000000000009"
    await client.post(
        f"/v1/assets/{asset_id}/mint",
        json={"amount": "50000", "destination_account_id": holder},
    )

    cb = await client.post(
        f"/v1/assets/{asset_id}/clawback",
        json={
            "target_account_id": holder,
            "amount": "10000",
            "justification": "Sanctions enforcement order #441",
            "approvals_required": 2,
        },
    )
    assert cb.status_code == 201
    event_id = cb.json()["clawback_event_id"]

    approver_1 = str(uuid7())
    approver_2 = str(uuid7())

    # First approval -> stays pending_approval
    a1 = await client.post(
        f"/v1/assets/{asset_id}/clawback/{event_id}/approve",
        json={"approver_id": approver_1, "attestation_method": "hsm_signature"},
    )
    assert a1.status_code == 200
    assert a1.json()["approvals_received"] == 1
    assert a1.json()["clawback_event"]["approval_status"] == "pending_approval"

    # Duplicate approval by same approver MUST fail with 409 Conflict
    dup = await client.post(
        f"/v1/assets/{asset_id}/clawback/{event_id}/approve",
        json={"approver_id": approver_1},
    )
    assert dup.status_code == 409

    # Second distinct approver -> meets quorum and executes on-chain
    a2 = await client.post(
        f"/v1/assets/{asset_id}/clawback/{event_id}/approve",
        json={"approver_id": approver_2, "attestation_method": "hardware_key"},
    )
    assert a2.status_code == 200
    assert a2.json()["approvals_received"] == 2
    assert a2.json()["clawback_event"]["approval_status"] == "executed"
    assert a2.json()["clawback_event"]["stellar_tx_hash"] is not None

    # Supply reduced from 50000 -> 40000
    asset_after = (await client.get(f"/v1/assets/{asset_id}")).json()["asset"]
    assert asset_after["current_supply"] == "40000" or asset_after["current_supply"].startswith("40000")

    # Test expiry path: initiate a second clawback and backdate expires_at
    cb2 = await client.post(
        f"/v1/assets/{asset_id}/clawback",
        json={
            "target_account_id": holder,
            "amount": "5000",
            "justification": "Second court order",
            "approvals_required": 2,
        },
    )
    event_2_id = uuid.UUID(cb2.json()["clawback_event_id"])
    async with runtime.session_factory() as session:
        await session.execute(
            update(ClawbackEvent)
            .where(ClawbackEvent.id == event_2_id)
            .values(expires_at=datetime.now(timezone.utc) - timedelta(hours=1))
        )
        await session.commit()

    exp_resp = await client.post(
        f"/v1/assets/{asset_id}/clawback/{event_2_id}/approve",
        json={"approver_id": str(uuid7())},
    )
    assert exp_resp.status_code == 422
