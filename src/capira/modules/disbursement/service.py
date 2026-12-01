"""Service layer for Module 4 — Disbursement & Queueing Pipeline."""

import asyncio
import uuid
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from capira.config import Settings
from capira.modules.accounting.interface import AccountingInterface
from capira.modules.asset_lifecycle.interface import AssetLifecycleInterface
from capira.modules.compliance.interface import ComplianceInterface
from capira.modules.corporate_actions.interface import CorporateActionsInterface
from capira.modules.disbursement.models import (
    DeadLetterPayment,
    DisbursementRun,
    FeeStrategyConfig,
    PaymentInstruction,
)
from capira.modules.disbursement.repository import DisbursementRepository
from capira.modules.disbursement.schemas import (
    CreateDisbursementRunRequest,
    DeadLetterPaymentResponse,
    DisbursementRunResponse,
    PaymentInstructionResponse,
)
from capira.modules.disbursement.state_machine import (
    classify_non_retryable_reason,
    compute_payment_idempotency_key,
)
from capira.shared.exceptions import NotFoundError
from capira.shared.ids import uuid7
from capira.shared.stellar_client import (
    NonRetryableStellarError,
    RetryableStellarError,
    StellarAdapter,
)

# Per-run process-local mutex complementing DB atomic claim for concurrent worker safety
_RUN_LOCKS: dict[uuid.UUID, asyncio.Lock] = {}


def _get_run_lock(run_id: uuid.UUID) -> asyncio.Lock:
    lock = _RUN_LOCKS.get(run_id)
    if lock is None:
        lock = asyncio.Lock()
        _RUN_LOCKS[run_id] = lock
    return lock


class DisbursementService:
    def __init__(
        self,
        session: AsyncSession,
        stellar_client: StellarAdapter,
        asset_lifecycle: AssetLifecycleInterface,
        compliance: ComplianceInterface,
        corporate_actions: CorporateActionsInterface,
        accounting: AccountingInterface,
        settings: Settings,
    ):
        self.session = session
        self.repo = DisbursementRepository(session)
        self.stellar = stellar_client
        self.asset_lifecycle = asset_lifecycle
        self.compliance = compliance
        self.corporate_actions = corporate_actions
        self.accounting = accounting
        self.settings = settings

    async def create_run(self, req: CreateDisbursementRunRequest) -> DisbursementRunResponse:
        # Strict idempotency on distribution_calc_id (Tech PRD Section 6.2)
        existing = await self.repo.get_run_by_calc_id(req.distribution_calc_id)
        if existing is not None:
            return DisbursementRunResponse.model_validate(existing)

        dist = await self.corporate_actions.get_distribution_summary_by_calc_id(
            req.distribution_calc_id
        )

        run = DisbursementRun(
            id=uuid7(),
            distribution_calc_id=dist.id,
            corporate_action_id=dist.corporate_action_id,
            asset_id=dist.asset_id,
            status="queued",
            total_instructions=len(dist.batches),
            confirmed_count=0,
            failed_count=0,
        )
        await self.repo.add_run(run)

        fee_cfg = FeeStrategyConfig(
            id=uuid7(),
            disbursement_run_id=run.id,
            base_fee_stroops=req.base_fee_stroops,
            fee_bump_multiplier=req.fee_bump_multiplier,
            congestion_threshold_ms=req.congestion_threshold_ms,
        )
        await self.repo.add_fee_strategy(fee_cfg)

        for batch in dist.batches:
            idem_key = compute_payment_idempotency_key(run.id, batch.holder_account_id)
            instruction = PaymentInstruction(
                id=uuid7(),
                disbursement_run_id=run.id,
                holder_account_id=batch.holder_account_id,
                amount=batch.pro_rata_amount,
                idempotency_key=idem_key,
                status="queued",
            )
            await self.repo.add_instruction(instruction)

        await self.session.commit()
        loaded = await self.repo.get_run(run.id)
        assert loaded is not None
        return DisbursementRunResponse.model_validate(loaded)

    async def create_disbursement_run_from_calc(self, distribution_calc_id: uuid.UUID) -> uuid.UUID:
        run = await self.create_run(
            CreateDisbursementRunRequest(distribution_calc_id=distribution_calc_id)
        )
        return run.id

    async def list_runs(self) -> list[DisbursementRunResponse]:
        runs = await self.repo.list_runs()
        return [DisbursementRunResponse.model_validate(r) for r in runs]

    async def get_run(self, run_id: uuid.UUID) -> DisbursementRunResponse:
        run = await self.repo.get_run(run_id)
        if run is None:
            raise NotFoundError(f"Disbursement run {run_id} not found")
        return DisbursementRunResponse.model_validate(run)

    async def list_instructions(
        self, run_id: uuid.UUID, *, status: str | None = None
    ) -> list[PaymentInstructionResponse]:
        run = await self.repo.get_run(run_id)
        if run is None:
            raise NotFoundError(f"Disbursement run {run_id} not found")
        items = await self.repo.list_instructions(run_id, status=status)
        return [PaymentInstructionResponse.model_validate(i) for i in items]

    async def list_dead_letters(self, run_id: uuid.UUID) -> list[DeadLetterPaymentResponse]:
        run = await self.repo.get_run(run_id)
        if run is None:
            raise NotFoundError(f"Disbursement run {run_id} not found")
        dead_letters = await self.repo.list_dead_letters(run_id)
        return [
            DeadLetterPaymentResponse(
                id=dl.id,
                payment_instruction_id=dl.payment_instruction_id,
                holder_account_id=(
                    dl.payment_instruction.holder_account_id if dl.payment_instruction else None
                ),
                amount=dl.payment_instruction.amount if dl.payment_instruction else None,
                failure_reason=dl.failure_reason,
                escalated_to_compliance=dl.escalated_to_compliance,
                created_at=dl.created_at,
            )
            for dl in dead_letters
        ]

    async def process_run(self, run_id: uuid.UUID) -> DisbursementRunResponse:
        """Idempotent chunked worker processing loop (Technical PRD Section 6.4 & Section 8)."""
        lock = _get_run_lock(run_id)
        async with lock:
            run = await self.repo.get_run(run_id)
            if run is None:
                raise NotFoundError(f"Disbursement run {run_id} not found")

            if run.status in ("completed", "completed_with_dead_letters"):
                return DisbursementRunResponse.model_validate(run)

            now = datetime.now(timezone.utc)
            if run.started_at is None:
                run.started_at = now
            run.status = "in_progress"
            await self.session.commit()

            asset = await self.asset_lifecycle.get_asset_summary(run.asset_id)
            dist = await self.corporate_actions.get_distribution_summary_by_calc_id(
                run.distribution_calc_id
            )
            fee_cfg = run.fee_strategy
            current_fee = fee_cfg.base_fee_stroops if fee_cfg else 100
            batch_size = self.settings.disbursement_batch_size

            actionable = await self.repo.list_actionable_instructions(run.id)

            for offset in range(0, len(actionable), batch_size):
                chunk = actionable[offset : offset + batch_size]
                for instruction in chunk:
                    # Idempotency short-circuit check (Tech PRD Section 6.4)
                    fresh = await self.repo.get_instruction_by_idempotency_key(
                        instruction.idempotency_key
                    )
                    if fresh is None or fresh.status in ("submitted", "confirmed", "dead_letter"):
                        continue

                    # Step 5-6 (Tech PRD Section 8): Re-check compliance right before disbursement!
                    compliance_check = await self.compliance.check_wallet_authorization(
                        wallet_account_id=fresh.holder_account_id,
                        asset_id=run.asset_id,
                    )
                    if not compliance_check.is_authorized:
                        await self._move_to_dead_letter(
                            fresh,
                            asset_id=run.asset_id,
                            reason="not_authorized",
                            error_message=(
                                compliance_check.restriction_reason
                                or f"Wallet status is '{compliance_check.status}' at disbursement time"
                            ),
                            escalate=True,
                        )
                        continue

                    # Atomic DB claim prevents double-submission under concurrent execution
                    claimed = await self.repo.atomic_claim_instruction(fresh.id)
                    if not claimed:
                        continue
                    fresh.status = "submitted"
                    fresh.submitted_at = datetime.now(timezone.utc)
                    await self.session.commit()

                    try:
                        tx_hash = await self.stellar.submit_payment(
                            asset_code=asset.asset_code,
                            destination=fresh.holder_account_id,
                            amount=fresh.amount,
                            base_fee_stroops=current_fee,
                            idempotency_key=fresh.idempotency_key,
                        )
                    except RetryableStellarError as exc:
                        fresh.retry_count += 1
                        fresh.last_error = f"{exc.code}: {exc.message}"
                        if exc.code == "insufficient_fee" and fee_cfg is not None:
                            current_fee = int(Decimal(current_fee) * fee_cfg.fee_bump_multiplier)
                            fee_cfg.base_fee_stroops = current_fee

                        if fresh.retry_count >= self.settings.disbursement_max_retries:
                            await self._move_to_dead_letter(
                                fresh,
                                asset_id=run.asset_id,
                                reason="max_retries_exceeded",
                                error_message=fresh.last_error,
                                escalate=True,
                            )
                        else:
                            fresh.status = "retry_scheduled"
                            await self.session.commit()
                    except NonRetryableStellarError as exc:
                        reason = classify_non_retryable_reason(exc)
                        await self._move_to_dead_letter(
                            fresh,
                            asset_id=run.asset_id,
                            reason=reason,
                            error_message=f"{exc.code}: {exc.message}",
                            escalate=True,
                        )
                    else:
                        fresh.stellar_tx_hash = tx_hash
                        fresh.status = "confirmed"
                        fresh.confirmed_at = datetime.now(timezone.utc)
                        fresh.last_error = None
                        await self.session.commit()

                        # Step 6: Record balanced double-entry journal + tax withholding in Module 5
                        await self.accounting.record_dividend_payment(
                            corporate_action_id=run.corporate_action_id,
                            payment_instruction_id=fresh.id,
                            asset_code=asset.asset_code,
                            gross_amount=fresh.amount,
                            currency=dist.payout_currency,
                            jurisdiction=compliance_check.jurisdiction,
                        )

            await self._recompute_run_status(run)
            loaded = await self.repo.get_run(run.id)
            assert loaded is not None
            return DisbursementRunResponse.model_validate(loaded)

    async def _move_to_dead_letter(
        self,
        instruction: PaymentInstruction,
        *,
        asset_id: uuid.UUID,
        reason: str,
        error_message: str,
        escalate: bool,
    ) -> None:
        instruction.status = "dead_letter"
        instruction.last_error = error_message
        existing_dl = await self.repo.get_dead_letter_by_instruction(instruction.id)
        if existing_dl is None:
            await self.repo.add_dead_letter(
                DeadLetterPayment(
                    id=uuid7(),
                    payment_instruction_id=instruction.id,
                    failure_reason=reason,
                    escalated_to_compliance=escalate,
                )
            )
        await self.session.commit()
        if escalate:
            await self.compliance.handle_disbursement_escalation(
                wallet_account_id=instruction.holder_account_id,
                asset_id=asset_id,
                reason=f"Dead-letter payment ({reason}): {error_message}",
            )

    async def _recompute_run_status(self, run: DisbursementRun) -> None:
        all_instructions = await self.repo.list_instructions(run.id)
        confirmed = sum(1 for i in all_instructions if i.status == "confirmed")
        dead_lettered = sum(1 for i in all_instructions if i.status == "dead_letter")
        failed = sum(1 for i in all_instructions if i.status in ("failed", "retry_scheduled"))
        in_flight = sum(1 for i in all_instructions if i.status in ("queued", "submitted"))

        run.confirmed_count = confirmed
        run.failed_count = dead_lettered + failed

        all_terminal = (in_flight == 0) and (failed == 0)
        if all_terminal:
            run.completed_at = datetime.now(timezone.utc)
            run.status = "completed" if dead_lettered == 0 else "completed_with_dead_letters"
            await self.session.commit()
            # Step 7: Callback Module 3 to mark corporate action paid
            await self.corporate_actions.mark_corporate_action_paid(run.corporate_action_id)
        else:
            run.status = "in_progress"
            await self.session.commit()

    async def retry_failed(self, run_id: uuid.UUID) -> int:
        run = await self.repo.get_run(run_id)
        if run is None:
            raise NotFoundError(f"Disbursement run {run_id} not found")

        all_instructions = await self.repo.list_instructions(run_id)
        retried = 0
        for inst in all_instructions:
            if inst.status in ("failed", "retry_scheduled"):
                dl = await self.repo.get_dead_letter_by_instruction(inst.id)
                if dl is None:
                    inst.status = "queued"
                    retried += 1

        if retried > 0 and run.status in ("completed_with_dead_letters", "in_progress"):
            run.status = "queued"
        await self.session.commit()

        if retried > 0:
            await self.process_run(run_id)
        return retried

    # --- DisbursementQueryInterface for Module 5 reconciliation ---
    async def sum_confirmed_payments_for_action(self, corporate_action_id: uuid.UUID) -> Decimal:
        return await self.repo.sum_confirmed_for_action(corporate_action_id)
