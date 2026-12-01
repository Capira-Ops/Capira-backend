"""Idempotency-Key middleware tests (Technical PRD Section 2)."""

import pytest


@pytest.mark.asyncio
async def test_idempotency_key_replay_and_conflict(client):
    payload = {
        "asset_code": "IDEMNOTE1",
        "instrument_type": "corporate_note",
        "supply_cap": "500000",
        "auth_required": True,
        "auth_revocable": True,
    }
    headers = {"Idempotency-Key": "idem-create-asset-001"}

    first = await client.post("/v1/assets", json=payload, headers=headers)
    assert first.status_code == 201
    asset_id = first.json()["asset"]["id"]

    # Identical replay returns exact same response with replay header
    replay = await client.post("/v1/assets", json=payload, headers=headers)
    assert replay.status_code == 201
    assert replay.headers.get("X-Idempotency-Replayed") == "true"
    assert replay.json()["asset"]["id"] == asset_id

    # Different payload with same key returns 409 Conflict
    conflict_payload = {**payload, "asset_code": "DIFFERENT1"}
    conflict = await client.post("/v1/assets", json=conflict_payload, headers=headers)
    assert conflict.status_code == 409
    assert conflict.json()["error"] == "idempotency_key_conflict"
