"""Module 3 tests: Hypothesis property-based tests on calculate_distribution() + workflow tests."""

import random
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from capira.modules.corporate_actions.calculator import (
    HolderBalanceInput,
    build_commitment_hash,
    calculate_distribution,
)


# --- Technical PRD Section 10: Property-based tests on calculate_distribution() ---
@settings(max_examples=100)
@given(
    declared_amount=st.decimals(
        min_value=Decimal("1"),
        max_value=Decimal("1000000000"),
        places=2,
        allow_nan=False,
        allow_infinity=False,
    ),
    balances=st.lists(
        st.decimals(
            min_value=Decimal("0"),
            max_value=Decimal("10000000"),
            places=4,
            allow_nan=False,
            allow_infinity=False,
        ),
        min_size=1,
        max_size=40,
    ).filter(lambda xs: any(x > Decimal("0") for x in xs)),
    fx_rate=st.one_of(
        st.none(),
        st.decimals(
            min_value=Decimal("0.01"),
            max_value=Decimal("2000"),
            places=4,
            allow_nan=False,
            allow_infinity=False,
        ),
    ),
)
def test_property_distribution_conservation_determinism_and_zero_exclusion(
    declared_amount: Decimal,
    balances: list[Decimal],
    fx_rate: Decimal | None,
):
    holders = [
        HolderBalanceInput(account_id=f"GHOLDER{idx:049d}", balance=bal)
        for idx, bal in enumerate(balances)
    ]

    result = calculate_distribution(
        declared_amount=declared_amount,
        holder_balances=holders,
        fx_rate=fx_rate,
    )

    # 1. Exact Conservation Property: sum(payments) + remainder == target_amount
    payment_sum = sum((p.pro_rata_amount for p in result.payments), Decimal("0"))
    assert payment_sum == result.total_distributed
    assert payment_sum + result.remainder == result.target_amount
    assert result.remainder >= Decimal("0")

    # 2. Zero-balance exclusion: no zero-balance holder is ever included
    positive_count = sum(1 for b in balances if b > Decimal("0"))
    assert len(result.payments) == positive_count
    assert all(p.holder_balance > Decimal("0") for p in result.payments)
    assert all(p.pro_rata_amount >= Decimal("0") for p in result.payments)

    # 3. Strict Determinism regardless of input order
    shuffled = list(holders)
    random.Random(42).shuffle(shuffled)
    result_shuffled = calculate_distribution(
        declared_amount=declared_amount,
        holder_balances=shuffled,
        fx_rate=fx_rate,
    )
    assert result.payments == result_shuffled.payments
    assert result.total_distributed == result_shuffled.total_distributed
    assert result.remainder == result_shuffled.remainder
    assert build_commitment_hash(result.payments) == build_commitment_hash(result_shuffled.payments)


@pytest.mark.asyncio
async def test_snapshot_failure_retry_and_calculation_revert(client, runtime):
    asset_resp = await client.post(
        "/v1/assets",
        json={
            "asset_code": "SNAPTEST",
            "instrument_type": "corporate_note",
            "supply_cap": "100000",
            "auth_required": True,
            "auth_revocable": True,
        },
    )
    asset_id = asset_resp.json()["asset"]["id"]
    await client.post(f"/v1/assets/{asset_id}/activate")
    await client.post(
        f"/v1/assets/{asset_id}/mint",
        json={
            "amount": "10000",
            "destination_account_id": "GAAHOLDER0000000000000000000000000000000000000000000001",
        },
    )

    ca_resp = await client.post(
        "/v1/corporate-actions",
        json={
            "asset_id": asset_id,
            "action_type": "dividend",
            "declared_amount": "1000",
            "declared_currency": "USD",
            "payout_currency": "EUR",
            "scheduled_snapshot_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    action_id = ca_resp.json()["corporate_action_event"]["id"]

    # Simulate RPC failure -> transitions to snapshot_failed
    runtime.stellar_client.rpc_unavailable = True
    failed_snap = await client.post(f"/v1/corporate-actions/{action_id}/snapshot")
    assert failed_snap.status_code == 503

    action_state = (await client.get(f"/v1/corporate-actions/{action_id}")).json()[
        "corporate_action_event"
    ]
    assert action_state["status"] == "snapshot_failed"

    # Recover RPC and retry snapshot -> snapshot_complete
    runtime.stellar_client.rpc_unavailable = False
    ok_snap = await client.post(f"/v1/corporate-actions/{action_id}/snapshot")
    assert ok_snap.status_code == 202
    assert ok_snap.json()["status"] == "snapshot_complete"

    # Calculate with multi-currency FX oracle (USD -> EUR)
    calc = await client.post(f"/v1/corporate-actions/{action_id}/calculate")
    assert calc.status_code == 200
    assert Decimal(calc.json()["calculation"]["fx_rate_used"]) == Decimal("0.9215000000")

    # Reversible before finalization: calculated -> snapshot_complete
    rev = await client.post(f"/v1/corporate-actions/{action_id}/revert-calculation")
    assert rev.status_code == 200
    assert rev.json()["corporate_action_event"]["status"] == "snapshot_complete"
