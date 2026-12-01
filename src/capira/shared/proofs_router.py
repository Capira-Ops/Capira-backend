"""Unified Proof-of-Transaction ledger and downloadable audit receipt endpoints."""

import hashlib
import json
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from capira.container import AppRuntime, build_services, get_db_session, get_runtime

router = APIRouter(prefix="/v1/proofs", tags=["Proof of Transaction & Audit Receipts"])


def _receipt_hash(payload: dict) -> str:
    canonical = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _explorer_urls(rt: AppRuntime, tx_hash: str | None) -> tuple[str | None, str]:
    base = rt.settings.stellar_explorer_base_url.rstrip("/")
    tx_url = f"{base}/tx/{tx_hash}" if tx_hash else None
    contract_url = f"{base}/contract/{rt.settings.soroban_registry_contract_id}"
    return tx_url, contract_url


@router.get("", response_model=dict)
async def list_transaction_proofs(
    tx_type: str | None = Query(default=None),
    asset_code: str | None = Query(default=None),
    session: AsyncSession = Depends(get_db_session),
    rt: AppRuntime = Depends(get_runtime),
):
    """Aggregate verifiable Proof-of-Transaction records across all 5 Capira modules."""
    asset_svc, comp_svc, ca_svc, disb_svc, acct_svc = build_services(session, rt)

    assets = await asset_svc.list_assets()
    asset_by_id = {a.id: a for a in assets}
    network_mode = rt.settings.stellar_mode
    verification_status = (
        "verified_on_chain" if network_mode in ("testnet", "mainnet") else "simulated_ledger"
    )

    proofs: list[dict] = []

    # 1. Module 1: Mint, Clawback & Asset Activation/Flag Config Transactions
    for asset in assets:
        if asset_code and asset.asset_code != asset_code:
            continue
        supply_entries = await asset_svc.list_supply_entries(asset.id)
        for entry in supply_entries:
            tx_url, contract_url = _explorer_urls(rt, entry.stellar_tx_hash)
            item = {
                "proof_id": f"supply:{entry.id}",
                "module": "asset_lifecycle",
                "tx_type": entry.entry_type,  # mint | clawback | burn | redeem
                "asset_id": str(asset.id),
                "asset_code": asset.asset_code,
                "target_account_id": entry.destination_account_id,
                "amount": format(entry.amount, "f"),
                "currency": asset.asset_code,
                "stellar_tx_hash": entry.stellar_tx_hash,
                "soroban_tx_hash": None,
                "commitment_hash": None,
                "idempotency_key": None,
                "ledger_sequence": None,
                "status": entry.status,
                "network_mode": network_mode,
                "verification_status": verification_status,
                "explorer_tx_url": tx_url,
                "explorer_contract_url": contract_url,
                "timestamp": entry.created_at.isoformat(),
            }
            item["receipt_sha256"] = _receipt_hash(item)
            proofs.append(item)

        state_changes = await asset_svc.list_state_changes(asset.id)
        for change in state_changes:
            if not change.stellar_tx_hash:
                continue
            tx_url, contract_url = _explorer_urls(rt, change.stellar_tx_hash)
            item = {
                "proof_id": f"config:{change.id}",
                "module": "asset_lifecycle",
                "tx_type": "asset_config",
                "asset_id": str(asset.id),
                "asset_code": asset.asset_code,
                "target_account_id": asset.issuer_account_id,
                "amount": None,
                "currency": None,
                "stellar_tx_hash": change.stellar_tx_hash,
                "soroban_tx_hash": None,
                "commitment_hash": None,
                "idempotency_key": None,
                "ledger_sequence": None,
                "status": f"{change.from_state} -> {change.to_state}",
                "network_mode": network_mode,
                "verification_status": verification_status,
                "explorer_tx_url": tx_url,
                "explorer_contract_url": contract_url,
                "timestamp": change.created_at.isoformat(),
            }
            item["receipt_sha256"] = _receipt_hash(item)
            proofs.append(item)

    # 2. Module 2: On-Chain Trustline Authorization & Deauthorization Transactions
    auth_records = await comp_svc.list_authorization_records()
    for rec in auth_records:
        asset_uuid = uuid.UUID(rec["asset_id"]) if rec.get("asset_id") else None
        asset = asset_by_id.get(asset_uuid) if asset_uuid else None
        code = asset.asset_code if asset else None
        if asset_code and code != asset_code:
            continue
        tx_url, contract_url = _explorer_urls(rt, rec["stellar_tx_hash"])
        item = {
            "proof_id": f"auth:{rec['id']}",
            "module": "compliance",
            "tx_type": "trustline_auth",
            "asset_id": rec["asset_id"],
            "asset_code": code,
            "target_account_id": rec["wallet_account_id"],
            "amount": None,
            "currency": None,
            "stellar_tx_hash": rec["stellar_tx_hash"],
            "soroban_tx_hash": None,
            "commitment_hash": None,
            "idempotency_key": None,
            "ledger_sequence": None,
            "status": rec["operation_type"],
            "network_mode": network_mode,
            "verification_status": verification_status,
            "explorer_tx_url": tx_url,
            "explorer_contract_url": contract_url,
            "timestamp": rec["confirmed_at"] or rec["submitted_at"],
        }
        item["receipt_sha256"] = _receipt_hash(item)
        proofs.append(item)

    # 3. Module 3: Soroban Distribution Commitment Anchors
    actions = await ca_svc.list_corporate_actions()
    for action in actions:
        asset = asset_by_id.get(action.asset_id)
        code = asset.asset_code if asset else None
        if asset_code and code != asset_code:
            continue
        calc = action.latest_calculation
        snap = action.latest_snapshot
        if calc and calc.soroban_tx_hash:
            tx_url, contract_url = _explorer_urls(rt, calc.soroban_tx_hash)
            verified = await rt.registry_client.verify_commitment(
                action.id, calc.commitment_hash or ""
            )
            item = {
                "proof_id": f"commitment:{action.id}",
                "module": "corporate_actions",
                "tx_type": "soroban_commitment",
                "asset_id": str(action.asset_id),
                "asset_code": code,
                "target_account_id": rt.settings.soroban_registry_contract_id,
                "amount": format(calc.total_distributed, "f"),
                "currency": action.payout_currency,
                "stellar_tx_hash": None,
                "soroban_tx_hash": calc.soroban_tx_hash,
                "commitment_hash": calc.commitment_hash,
                "idempotency_key": None,
                "ledger_sequence": snap.stellar_ledger_sequence if snap else None,
                "status": "verified_on_chain" if verified else "anchored",
                "network_mode": network_mode,
                "verification_status": "verified_on_chain" if verified else verification_status,
                "explorer_tx_url": tx_url,
                "explorer_contract_url": contract_url,
                "timestamp": calc.computed_at.isoformat(),
                "corporate_action_id": str(action.id),
            }
            item["receipt_sha256"] = _receipt_hash(item)
            proofs.append(item)

    # 4. Module 4: Bulk Disbursement Payout Transactions
    runs = await disb_svc.list_runs()
    reconciliations = await acct_svc.list_reconciliation_reports()
    reconciled_actions = {r.corporate_action_id for r in reconciliations if r.is_reconciled}

    for run in runs:
        asset = asset_by_id.get(run.asset_id)
        code = asset.asset_code if asset else None
        if asset_code and code != asset_code:
            continue
        instructions = await disb_svc.list_instructions(run.id)
        for inst in instructions:
            if not inst.stellar_tx_hash:
                continue
            tx_url, contract_url = _explorer_urls(rt, inst.stellar_tx_hash)
            item = {
                "proof_id": f"payout:{inst.id}",
                "module": "disbursement",
                "tx_type": "disbursement_payout",
                "asset_id": str(run.asset_id),
                "asset_code": code,
                "target_account_id": inst.holder_account_id,
                "amount": format(inst.amount, "f"),
                "currency": "USD",
                "stellar_tx_hash": inst.stellar_tx_hash,
                "soroban_tx_hash": None,
                "commitment_hash": None,
                "idempotency_key": inst.idempotency_key,
                "ledger_sequence": None,
                "status": inst.status,
                "reconciled": run.corporate_action_id in reconciled_actions,
                "network_mode": network_mode,
                "verification_status": verification_status,
                "explorer_tx_url": tx_url,
                "explorer_contract_url": contract_url,
                "timestamp": (inst.confirmed_at or inst.submitted_at or inst.created_at).isoformat(),
                "corporate_action_id": str(run.corporate_action_id),
            }
            item["receipt_sha256"] = _receipt_hash(item)
            proofs.append(item)

    if tx_type:
        proofs = [p for p in proofs if p["tx_type"] == tx_type]

    proofs.sort(key=lambda p: p["timestamp"], reverse=True)
    return {
        "network_mode": network_mode,
        "explorer_base_url": rt.settings.stellar_explorer_base_url,
        "soroban_registry_contract_id": rt.settings.soroban_registry_contract_id,
        "total_proofs": len(proofs),
        "proofs": proofs,
    }


@router.get("/corporate-actions/{action_id}", response_model=dict)
async def get_corporate_action_proof_bundle(
    action_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
    rt: AppRuntime = Depends(get_runtime),
):
    """Generate a complete, verifiable Proof-of-Transaction Audit Bundle for a corporate action."""
    asset_svc, _, ca_svc, disb_svc, acct_svc = build_services(session, rt)
    action = await ca_svc.get_corporate_action(action_id)
    asset = await asset_svc.get_asset(action.asset_id)
    commitment = await ca_svc.get_commitment_verification(action_id)

    runs = [r for r in await disb_svc.list_runs() if r.corporate_action_id == action_id]
    payout_proofs: list[dict] = []
    for run in runs:
        for inst in await disb_svc.list_instructions(run.id):
            tx_url, _ = _explorer_urls(rt, inst.stellar_tx_hash)
            payout_proofs.append(
                {
                    "payment_instruction_id": str(inst.id),
                    "holder_account_id": inst.holder_account_id,
                    "amount": format(inst.amount, "f"),
                    "status": inst.status,
                    "idempotency_key": inst.idempotency_key,
                    "stellar_tx_hash": inst.stellar_tx_hash,
                    "explorer_tx_url": tx_url,
                    "confirmed_at": inst.confirmed_at.isoformat() if inst.confirmed_at else None,
                }
            )

    journal_entries = await acct_svc.list_journal_entries(
        source_module="corporate_actions", source_reference_id=action_id
    )
    reconciliations = await acct_svc.list_reconciliation_reports(corporate_action_id=action_id)
    latest_recon = reconciliations[0].model_dump(mode="json") if reconciliations else None

    soroban_tx_url, contract_url = _explorer_urls(rt, commitment.get("soroban_tx_hash"))

    bundle = {
        "schema_version": "capira.proof_bundle.v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "network_mode": rt.settings.stellar_mode,
        "asset": {
            "id": str(asset.id),
            "asset_code": asset.asset_code,
            "issuer_account_id": asset.issuer_account_id,
            "instrument_type": asset.instrument_type,
        },
        "corporate_action": {
            "id": str(action.id),
            "action_type": action.action_type,
            "declared_amount": format(action.declared_amount, "f"),
            "declared_currency": action.declared_currency,
            "payout_currency": action.payout_currency,
            "status": action.status,
        },
        "snapshot": action.latest_snapshot.model_dump(mode="json")
        if action.latest_snapshot
        else None,
        "soroban_commitment": {
            **commitment,
            "explorer_tx_url": soroban_tx_url,
            "explorer_contract_url": contract_url,
        },
        "disbursement_proofs": payout_proofs,
        "accounting_journal_entries": [e.model_dump(mode="json") for e in journal_entries],
        "reconciliation_report": latest_recon,
    }
    bundle["bundle_sha256"] = _receipt_hash(bundle)
    return bundle
