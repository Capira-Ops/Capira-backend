"""Service layer for Module 3 — Corporate Actions & Dividend Snapshot Service."""

import uuid
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from capira.modules.asset_lifecycle.interface import AssetLifecycleInterface
from capira.modules.corporate_actions.calculator import (
    CalculatedPayment,
    HolderBalanceInput,
    build_commitment_hash,
    calculate_distribution,
)
from capira.modules.corporate_actions.interface import (
    DistributionCalcSummary,
    PaymentBatchItemDTO,
)
from capira.modules.corporate_actions.models import (
    CorporateActionEvent,
    DistributionCalculation,
    HolderBalanceRecord,
    LedgerSnapshot,
    PaymentArrayBatch,
)
from capira.modules.corporate_actions.repository import CorporateActionsRepository
from capira.modules.corporate_actions.schemas import (
    CalculateDistributionRequest,
    CorporateActionResponse,
    CreateCorporateActionRequest,
    DistributionCalculationResponse,
    HolderBalanceRecordResponse,
    LedgerSnapshotResponse,
    PaymentArrayBatchResponse,
    TriggerSnapshotRequest,
)
from capira.modules.corporate_actions.state_machine import validate_corporate_action_transition
from capira.modules.disbursement.interface import DisbursementTriggerInterface
from capira.shared.exceptions import (
    ExternalServiceError,
    InvalidStateTransitionError,
    NotFoundError,
    ValidationError,
)
from capira.shared.fx_oracle import FXOracleAdapter
from capira.shared.ids import uuid7
from capira.shared.registry_client import SorobanRegistryClient
from capira.shared.stellar_client import StellarAdapter, StellarError


class CorporateActionsService:
    def __init__(
        self,
        session: AsyncSession,
        stellar_client: StellarAdapter,
        fx_oracle: FXOracleAdapter,
        registry_client: SorobanRegistryClient,
        asset_lifecycle: AssetLifecycleInterface,
        disbursement_trigger: DisbursementTriggerInterface | None = None,
    ):
        self.session = session
        self.repo = CorporateActionsRepository(session)
        self.stellar = stellar_client
        self.fx_oracle = fx_oracle
        self.registry = registry_client
        self.asset_lifecycle = asset_lifecycle
        self.disbursement_trigger = disbursement_trigger

    async def _enrich_action(self, action: CorporateActionEvent) -> CorporateActionResponse:
        snapshot = await self.repo.get_latest_snapshot(action.id)
        calc = await self.repo.get_latest_calculation(action.id)

        snap_resp = None
        if snapshot is not None:
            snap_resp = LedgerSnapshotResponse(
                id=snapshot.id,
                corporate_action_id=snapshot.corporate_action_id,
                stellar_ledger_sequence=snapshot.stellar_ledger_sequence,
                rpc_node_source=snapshot.rpc_node_source,
                snapshot_taken_at=snapshot.snapshot_taken_at,
                total_holder_count=snapshot.total_holder_count,
                total_supply_at_snapshot=snapshot.total_supply_at_snapshot,
                holder_balances=[
                    HolderBalanceRecordResponse.model_validate(hb)
                    for hb in snapshot.holder_balances
                ],
            )

        return CorporateActionResponse(
            id=action.id,
            asset_id=action.asset_id,
            action_type=action.action_type,
            declared_amount=action.declared_amount,
            declared_currency=action.declared_currency,
            payout_currency=action.payout_currency,
            scheduled_snapshot_at=action.scheduled_snapshot_at,
            status=action.status,
            created_at=action.created_at,
            latest_snapshot=snap_resp,
            latest_calculation=(
                DistributionCalculationResponse.model_validate(calc) if calc else None
            ),
        )

    async def create_corporate_action(
        self, req: CreateCorporateActionRequest
    ) -> CorporateActionResponse:
        asset = await self.asset_lifecycle.get_asset_summary(req.asset_id)
        if asset.status not in ("active", "frozen"):
            raise InvalidStateTransitionError(
                f"Cannot schedule corporate action for asset in status '{asset.status}'"
            )

        action = CorporateActionEvent(
            id=uuid7(),
            asset_id=req.asset_id,
            action_type=req.action_type,
            declared_amount=req.declared_amount,
            declared_currency=req.declared_currency.upper(),
            payout_currency=req.payout_currency.upper(),
            scheduled_snapshot_at=req.scheduled_snapshot_at,
            status="scheduled",
        )
        await self.repo.add_action(action)
        await self.session.commit()
        return await self._enrich_action(action)

    async def list_corporate_actions(
        self, *, asset_id: uuid.UUID | None = None
    ) -> list[CorporateActionResponse]:
        actions = await self.repo.list_actions(asset_id=asset_id)
        return [await self._enrich_action(a) for a in actions]

    async def get_corporate_action(self, action_id: uuid.UUID) -> CorporateActionResponse:
        action = await self.repo.get_action(action_id)
        if action is None:
            raise NotFoundError(f"Corporate action {action_id} not found")
        return await self._enrich_action(action)

    async def take_snapshot(
        self, action_id: uuid.UUID, req: TriggerSnapshotRequest | None = None
    ) -> LedgerSnapshotResponse:
        action = await self.repo.get_action(action_id)
        if action is None:
            raise NotFoundError(f"Corporate action {action_id} not found")

        # Idempotent if snapshot already succeeded
        existing_snapshot = await self.repo.get_latest_snapshot(action.id)
        if existing_snapshot is not None and action.status in (
            "snapshot_complete",
            "calculated",
            "finalized",
            "paid",
        ):
            return LedgerSnapshotResponse(
                id=existing_snapshot.id,
                corporate_action_id=existing_snapshot.corporate_action_id,
                stellar_ledger_sequence=existing_snapshot.stellar_ledger_sequence,
                rpc_node_source=existing_snapshot.rpc_node_source,
                snapshot_taken_at=existing_snapshot.snapshot_taken_at,
                total_holder_count=existing_snapshot.total_holder_count,
                total_supply_at_snapshot=existing_snapshot.total_supply_at_snapshot,
                holder_balances=[
                    HolderBalanceRecordResponse.model_validate(hb)
                    for hb in existing_snapshot.holder_balances
                ],
            )

        validate_corporate_action_transition(action.status, "snapshot_in_progress")
        action.status = "snapshot_in_progress"
        await self.session.flush()

        asset = await self.asset_lifecycle.get_asset_summary(action.asset_id)

        try:
            snap_data = await self.stellar.fetch_balances_snapshot(
                asset_code=asset.asset_code,
                rpc_node_source=req.rpc_node_source if req else None,
                target_ledger_sequence=req.target_ledger_sequence if req else None,
            )
        except StellarError as exc:
            validate_corporate_action_transition(action.status, "snapshot_failed")
            action.status = "snapshot_failed"
            await self.session.commit()
            raise ExternalServiceError(f"Snapshot RPC failure: {exc.message}") from exc

        if not snap_data.balances or snap_data.total_supply <= Decimal("0"):
            validate_corporate_action_transition(action.status, "snapshot_failed")
            action.status = "snapshot_failed"
            await self.session.commit()
            raise ValidationError(
                f"No positive holder balances found on-chain for asset {asset.asset_code}"
            )

        snapshot = LedgerSnapshot(
            id=uuid7(),
            corporate_action_id=action.id,
            stellar_ledger_sequence=snap_data.ledger_sequence,
            rpc_node_source=snap_data.rpc_node_source,
            snapshot_taken_at=datetime.now(timezone.utc),
            total_holder_count=len(snap_data.balances),
            total_supply_at_snapshot=snap_data.total_supply,
        )
        await self.repo.add_snapshot(snapshot)

        for bal in snap_data.balances:
            await self.repo.add_holder_balance(
                HolderBalanceRecord(
                    id=uuid7(),
                    snapshot_id=snapshot.id,
                    holder_account_id=bal.holder_account_id,
                    balance=bal.balance,
                )
            )

        validate_corporate_action_transition(action.status, "snapshot_complete")
        action.status = "snapshot_complete"
        await self.session.commit()

        loaded = await self.repo.get_latest_snapshot(action.id)
        assert loaded is not None
        return LedgerSnapshotResponse(
            id=loaded.id,
            corporate_action_id=loaded.corporate_action_id,
            stellar_ledger_sequence=loaded.stellar_ledger_sequence,
            rpc_node_source=loaded.rpc_node_source,
            snapshot_taken_at=loaded.snapshot_taken_at,
            total_holder_count=loaded.total_holder_count,
            total_supply_at_snapshot=loaded.total_supply_at_snapshot,
            holder_balances=[
                HolderBalanceRecordResponse.model_validate(hb) for hb in loaded.holder_balances
            ],
        )

    async def get_snapshot(self, action_id: uuid.UUID) -> LedgerSnapshotResponse:
        action = await self.repo.get_action(action_id)
        if action is None:
            raise NotFoundError(f"Corporate action {action_id} not found")
        snapshot = await self.repo.get_latest_snapshot(action_id)
        if snapshot is None:
            raise NotFoundError(f"No snapshot exists yet for corporate action {action_id}")
        return LedgerSnapshotResponse(
            id=snapshot.id,
            corporate_action_id=snapshot.corporate_action_id,
            stellar_ledger_sequence=snapshot.stellar_ledger_sequence,
            rpc_node_source=snapshot.rpc_node_source,
            snapshot_taken_at=snapshot.snapshot_taken_at,
            total_holder_count=snapshot.total_holder_count,
            total_supply_at_snapshot=snapshot.total_supply_at_snapshot,
            holder_balances=[
                HolderBalanceRecordResponse.model_validate(hb) for hb in snapshot.holder_balances
            ],
        )

    async def calculate(
        self, action_id: uuid.UUID, req: CalculateDistributionRequest | None = None
    ) -> tuple[DistributionCalculationResponse, list[PaymentArrayBatchResponse]]:
        action = await self.repo.get_action(action_id)
        if action is None:
            raise NotFoundError(f"Corporate action {action_id} not found")

        if action.status not in ("snapshot_complete", "calculated"):
            raise InvalidStateTransitionError(
                f"Cannot calculate distribution while corporate action is '{action.status}'"
            )

        snapshot = await self.repo.get_latest_snapshot(action.id)
        if snapshot is None:
            raise ValidationError("Snapshot must exist before running distribution calculation")

        fx_rate: Decimal | None = None
        fx_source: str | None = None
        if req and req.override_fx_rate is not None:
            fx_rate = req.override_fx_rate
            fx_source = "manual_override"
        elif action.declared_currency != action.payout_currency:
            quote = await self.fx_oracle.get_rate(action.declared_currency, action.payout_currency)
            fx_rate = quote.rate
            fx_source = quote.source

        holder_inputs = [
            HolderBalanceInput(account_id=hb.holder_account_id, balance=hb.balance)
            for hb in snapshot.holder_balances
        ]
        result = calculate_distribution(
            declared_amount=action.declared_amount,
            holder_balances=holder_inputs,
            total_supply=snapshot.total_supply_at_snapshot,
            fx_rate=fx_rate,
        )

        commitment_hex = build_commitment_hash(result.payments).hex()

        calc = DistributionCalculation(
            id=uuid7(),
            corporate_action_id=action.id,
            snapshot_id=snapshot.id,
            rounding_policy=req.rounding_policy if req else "remainder_to_issuer",
            fx_rate_used=fx_rate,
            fx_rate_source=fx_source,
            total_distributed=result.total_distributed,
            rounding_remainder=result.remainder,
            commitment_hash=commitment_hex,
            computed_at=datetime.now(timezone.utc),
        )
        await self.repo.add_calculation(calc)

        batches: list[PaymentArrayBatch] = []
        for payment in result.payments:
            batch = PaymentArrayBatch(
                id=uuid7(),
                distribution_calc_id=calc.id,
                holder_account_id=payment.holder_account_id,
                holder_balance=payment.holder_balance,
                pro_rata_amount=payment.pro_rata_amount,
                handed_off_to_disbursement=False,
            )
            await self.repo.add_payment_batch(batch)
            batches.append(batch)

        if action.status == "snapshot_complete":
            validate_corporate_action_transition(action.status, "calculated")
            action.status = "calculated"

        await self.session.commit()
        return (
            DistributionCalculationResponse.model_validate(calc),
            [PaymentArrayBatchResponse.model_validate(b) for b in batches],
        )

    async def revert_calculation(self, action_id: uuid.UUID) -> CorporateActionResponse:
        action = await self.repo.get_action(action_id)
        if action is None:
            raise NotFoundError(f"Corporate action {action_id} not found")
        validate_corporate_action_transition(action.status, "snapshot_complete")
        action.status = "snapshot_complete"
        await self.session.commit()
        return await self._enrich_action(action)

    async def finalize(self, action_id: uuid.UUID) -> dict:
        action = await self.repo.get_action(action_id)
        if action is None:
            raise NotFoundError(f"Corporate action {action_id} not found")

        validate_corporate_action_transition(action.status, "finalized")

        snapshot = await self.repo.get_latest_snapshot(action.id)
        calc = await self.repo.get_latest_calculation(action.id)
        if snapshot is None or calc is None:
            raise ValidationError("Both snapshot and calculation must exist before finalization")

        batches = await self.repo.list_payment_batches(calc.id)
        if not batches:
            raise ValidationError("No payment batches exist for this distribution calculation")

        # Recompute deterministic SHA-256 commitment hash and anchor on Soroban registry
        calc_payments = [
            CalculatedPayment(
                holder_account_id=b.holder_account_id,
                holder_balance=b.holder_balance,
                pro_rata_amount=b.pro_rata_amount,
            )
            for b in batches
        ]
        commitment_hex = build_commitment_hash(calc_payments).hex()
        asset = await self.asset_lifecycle.get_asset_summary(action.asset_id)

        on_chain = await self.registry.commit_distribution(
            asset_code=asset.asset_code,
            corporate_action_id=action.id,
            snapshot_ledger_sequence=snapshot.stellar_ledger_sequence,
            total_distributed_hash=commitment_hex,
        )
        calc.commitment_hash = commitment_hex
        calc.soroban_tx_hash = on_chain.tx_hash

        for batch in batches:
            batch.handed_off_to_disbursement = True

        action.status = "finalized"
        await self.session.commit()

        disbursement_run_id = None
        if self.disbursement_trigger is not None:
            disbursement_run_id = await self.disbursement_trigger.create_disbursement_run_from_calc(
                calc.id
            )

        return {
            "corporate_action_id": str(action.id),
            "distribution_calculation_id": str(calc.id),
            "payment_array_batch_count": len(batches),
            "commitment_hash": commitment_hex,
            "soroban_tx_hash": on_chain.tx_hash,
            "disbursement_run_id": str(disbursement_run_id) if disbursement_run_id else None,
            "status": "handed_off_to_disbursement",
        }

    async def get_commitment_verification(self, action_id: uuid.UUID) -> dict:
        action = await self.repo.get_action(action_id)
        if action is None:
            raise NotFoundError(f"Corporate action {action_id} not found")
        calc = await self.repo.get_latest_calculation(action_id)
        if calc is None or not calc.commitment_hash:
            raise NotFoundError(f"No commitment hash recorded for corporate action {action_id}")

        batches = await self.repo.list_payment_batches(calc.id)
        recomputed = build_commitment_hash(
            [
                CalculatedPayment(
                    holder_account_id=b.holder_account_id,
                    holder_balance=b.holder_balance,
                    pro_rata_amount=b.pro_rata_amount,
                )
                for b in batches
            ]
        ).hex()

        on_chain = await self.registry.get_commitment(action_id)
        verified_on_chain = await self.registry.verify_commitment(action_id, recomputed)

        return {
            "corporate_action_id": str(action_id),
            "stored_hash": calc.commitment_hash,
            "recomputed_hash": recomputed,
            "hashes_match": calc.commitment_hash == recomputed,
            "anchored_on_chain": on_chain is not None,
            "verified_on_chain": verified_on_chain,
            "soroban_contract_id": on_chain.contract_id if on_chain else None,
            "soroban_tx_hash": calc.soroban_tx_hash,
            "snapshot_ledger_sequence": on_chain.snapshot_ledger_sequence if on_chain else None,
        }

    # --- CorporateActionsInterface implementation for cross-module calls ---
    async def get_distribution_summary_by_calc_id(
        self, distribution_calc_id: uuid.UUID
    ) -> DistributionCalcSummary:
        calc = await self.repo.get_calculation_by_id(distribution_calc_id)
        if calc is None:
            raise NotFoundError(f"Distribution calculation {distribution_calc_id} not found")
        action = await self.repo.get_action(calc.corporate_action_id)
        if action is None:
            raise NotFoundError(f"Corporate action {calc.corporate_action_id} not found")
        batches = await self.repo.list_payment_batches(calc.id)
        return DistributionCalcSummary(
            id=calc.id,
            corporate_action_id=action.id,
            asset_id=action.asset_id,
            action_type=action.action_type,
            payout_currency=action.payout_currency,
            total_distributed=calc.total_distributed,
            rounding_remainder=calc.rounding_remainder,
            commitment_hash=calc.commitment_hash,
            batches=[
                PaymentBatchItemDTO(
                    holder_account_id=b.holder_account_id,
                    holder_balance=b.holder_balance,
                    pro_rata_amount=b.pro_rata_amount,
                )
                for b in batches
            ],
        )

    async def get_distribution_summary_by_action_id(
        self, corporate_action_id: uuid.UUID
    ) -> DistributionCalcSummary:
        calc = await self.repo.get_latest_calculation(corporate_action_id)
        if calc is None:
            raise NotFoundError(
                f"No distribution calculation found for corporate action {corporate_action_id}"
            )
        return await self.get_distribution_summary_by_calc_id(calc.id)

    async def mark_corporate_action_paid(self, corporate_action_id: uuid.UUID) -> None:
        action = await self.repo.get_action(corporate_action_id)
        if action is None:
            raise NotFoundError(f"Corporate action {corporate_action_id} not found")
        if action.status == "paid":
            return
        validate_corporate_action_transition(action.status, "paid")
        action.status = "paid"
        await self.session.commit()
