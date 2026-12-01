"""Module 4 tests: concurrent idempotency, retries + fee bump, dead-letters & compliance re-check."""

import asyncio
import uuid
from datetime import datetime, timezone

import pytest

from capira.container import build_services
from capira.shared.stellar_client import NonRetryableStellarError, RetryableStellarError


async def _setup_finalized_distribution(client, holder_wallets: list[tuple[str, str]]):
    asset_id = (
        await client.post(
            "/v1/assets",
            json={
                "asset_code": "DISBTEST",
                "instrument_type": "corporate_note",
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
                "provider_name": "Mock KYC",
                "adapter_type": "mock_kyc",
                "api_base_url": "https://mock.local",
            },
        )
    ).json()["provider"]["id"]

    for wallet, amount in holder_wallets:
        await client.post(
            f"/v1/compliance/wallets/{wallet}/verify",
            json={"asset_id": asset_id, "provider_id": provider_id, "auto_authorize_on_chain": True},
        )
        await client.post(
            f"/v1/assets/{asset_id}/mint",
            json={"amount": amount, "destination_account_id": wallet},
        )

    ca_id = (
        await client.post(
            "/v1/corporate-actions",
            json={
                "asset_id": asset_id,
                "action_type": "dividend",
                "declared_amount": "10000",
                "declared_currency": "USD",
                "payout_currency": "USD",
                "scheduled_snapshot_at": datetime.now(timezone.utc).isoformat(),
            },
        )
    ).json()["corporate_action_event"]["id"]

    await client.post(f"/v1/corporate-actions/{ca_id}/snapshot")
    calc = (await client.post(f"/v1/corporate-actions/{ca_id}/calculate")).json()
    fin = (await client.post(f"/v1/corporate-actions/{ca_id}/finalize")).json()
    return asset_id, ca_id, calc["distribution_calculation_id"], fin["disbursement_run_id"]


@pytest.mark.asyncio
async def test_concurrent_disbursement_run_idempotency(client, runtime):
    """Technical PRD Section 10: submit the same disbursement_run_id processing twice concurrently."""
    holders = [
        ("GDISBHOLDER000000000000000000000000000000000000000000001", "5000"),
        ("GDISBHOLDER000000000000000000000000000000000000000000002", "3000"),
        ("GDISBHOLDER000000000000000000000000000000000000000000003", "2000"),
    ]
    _, _, calc_id, run_id_str = await _setup_finalized_distribution(client, holders)

    # Re-POSTing same distribution_calc_id must return existing run, never create duplicate
    dup_run = await client.post("/v1/disbursement-runs", json={"distribution_calc_id": calc_id})
    assert dup_run.json()["disbursement_run_id"] == run_id_str

    run_id = uuid.UUID(run_id_str)

    async def worker_call():
        async with runtime.session_factory() as session:
            _, _, _, disb_svc, _ = build_services(session, runtime)
            return await disb_svc.process_run(run_id)

    r1, r2 = await asyncio.gather(worker_call(), worker_call())
    assert r1.status == "completed"
    assert r2.status == "completed"
    assert r1.confirmed_count == 3
    # Exactly 3 Stellar payments submitted — ZERO double payments!
    assert len(runtime.stellar_client.submitted_payments) == 3


@pytest.mark.asyncio
async def test_retryable_fee_bump_non_retryable_dead_letter_and_mid_run_revocation(client, runtime):
    w_retry = "GDISBRETRY0000000000000000000000000000000000000000000001"
    w_closed = "GDISBCLOSED000000000000000000000000000000000000000000002"
    w_revoked = "GDISBREVOKED00000000000000000000000000000000000000000003"
    holders = [(w_retry, "5000"), (w_closed, "3000"), (w_revoked, "2000")]

    asset_id, _, _, run_id = await _setup_finalized_distribution(client, holders)

    # Revoke w_revoked AFTER snapshot/finalization but BEFORE disbursement (Tech PRD Section 8 step 5-6)
    await client.post(
        f"/v1/compliance/wallets/{w_revoked}/restrict",
        json={"asset_id": asset_id, "reason": "Mid-run AML escalation", "severity": "low"},
    )

    # Inject transient insufficient_fee on w_retry and permanent trustline_closed on w_closed
    runtime.stellar_client.inject_payment_failure(
        w_retry, RetryableStellarError("insufficient_fee", "Fee too low during surge")
    )
    runtime.stellar_client.inject_payment_failure(
        w_closed, NonRetryableStellarError("trustline_closed", "Holder closed trustline")
    )

    proc = await client.post(f"/v1/disbursement-runs/{run_id}/process")
    assert proc.status_code == 200
    run_data = proc.json()["disbursement_run"]
    assert run_data["status"] == "in_progress"
    assert run_data["fee_strategy"]["base_fee_stroops"] == 150  # Fee bumped 100 * 1.50!

    # Dead letters immediately capture w_closed (trustline_closed) and w_revoked (not_authorized)
    dead_letters = (await client.get(f"/v1/disbursement-runs/{run_id}/dead-letters")).json()[
        "dead_letters"
    ]
    reasons = {d["holder_account_id"]: d["failure_reason"] for d in dead_letters}
    assert reasons[w_closed] == "trustline_closed"
    assert reasons[w_revoked] == "not_authorized"

    # Retry failed (w_retry is retry_scheduled -> succeeds on retry)
    retry_resp = await client.post(f"/v1/disbursement-runs/{run_id}/retry-failed")
    assert retry_resp.status_code == 202
    assert retry_resp.json()["retried_count"] == 1

    final_run = (await client.get(f"/v1/disbursement-runs/{run_id}")).json()
    assert final_run["status"] == "completed_with_dead_letters"
    assert final_run["confirmed_count"] == 1
    assert final_run["failed_count"] == 2
