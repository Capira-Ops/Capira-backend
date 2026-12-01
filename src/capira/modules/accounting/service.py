"""Service layer for Module 5 — Financial Accounting & Reporting Core."""

import csv
import io
import uuid
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from capira.config import Settings
from capira.modules.accounting.models import (
    JournalEntry,
    PerformanceReportSnapshot,
    ReconciliationReport,
    TaxWithholdingRecord,
)
from capira.modules.accounting.repository import AccountingRepository
from capira.modules.accounting.schemas import (
    JournalEntryResponse,
    PerformanceReportResponse,
    ReconciliationReportResponse,
    TaxWithholdingResponse,
)
from capira.modules.accounting.tax_engine import compute_tax_withholding
from capira.modules.asset_lifecycle.interface import AssetLifecycleInterface
from capira.modules.corporate_actions.interface import CorporateActionsInterface
from capira.modules.disbursement.interface import DisbursementQueryInterface
from capira.shared.exceptions import ValidationError
from capira.shared.ids import uuid7
from capira.shared.registry_client import SorobanRegistryClient


class AccountingService:
    def __init__(
        self,
        session: AsyncSession,
        settings: Settings,
        asset_lifecycle: AssetLifecycleInterface | None = None,
        corporate_actions: CorporateActionsInterface | None = None,
        disbursement: DisbursementQueryInterface | None = None,
        registry_client: SorobanRegistryClient | None = None,
    ):
        self.session = session
        self.repo = AccountingRepository(session)
        self.settings = settings
        self.asset_lifecycle = asset_lifecycle
        self.corporate_actions = corporate_actions
        self.disbursement = disbursement
        self.registry = registry_client
        self.finance_alerts: list[dict] = []

    async def record_journal_entry(
        self,
        *,
        entry_type: str,
        source_reference_id: uuid.UUID,
        source_module: str,
        debit_account: str,
        credit_account: str,
        amount: Decimal,
        currency: str = "USD",
    ) -> uuid.UUID:
        if amount <= Decimal("0"):
            raise ValidationError("Journal entry amount must be strictly greater than zero")

        entry = JournalEntry(
            id=uuid7(),
            entry_type=entry_type,
            source_reference_id=source_reference_id,
            source_module=source_module,
            debit_account=debit_account,
            credit_account=credit_account,
            amount=amount,
            currency=currency.upper(),
            posted_at=datetime.now(timezone.utc),
        )
        await self.repo.add_journal_entry(entry)
        await self.session.commit()
        return entry.id

    async def record_dividend_payment(
        self,
        *,
        corporate_action_id: uuid.UUID,
        payment_instruction_id: uuid.UUID,
        asset_code: str,
        gross_amount: Decimal,
        currency: str = "USD",
        jurisdiction: str = "US",
    ) -> uuid.UUID:
        if gross_amount <= Decimal("0"):
            raise ValidationError("Dividend payment journal amount must be strictly positive")

        wh = compute_tax_withholding(gross_amount, jurisdiction)
        tax_record = TaxWithholdingRecord(
            id=uuid7(),
            payment_instruction_id=payment_instruction_id,
            jurisdiction=wh.jurisdiction,
            withholding_rate=wh.withholding_rate,
            gross_amount=wh.gross_amount,
            withheld_amount=wh.withheld_amount,
            net_amount=wh.net_amount,
        )
        await self.repo.add_tax_withholding(tax_record)

        entry = JournalEntry(
            id=uuid7(),
            entry_type="dividend_distribution",
            source_reference_id=corporate_action_id,
            source_module="corporate_actions",
            debit_account=f"expense:distribution_reserve:{asset_code}",
            credit_account=f"cash:holder_disbursement:{asset_code}",
            amount=gross_amount,
            currency=currency.upper(),
            posted_at=datetime.now(timezone.utc),
        )
        await self.repo.add_journal_entry(entry)
        await self.session.commit()
        return entry.id

    async def list_journal_entries(
        self,
        *,
        source_module: str | None = None,
        source_reference_id: uuid.UUID | None = None,
        asset_code: str | None = None,
    ) -> list[JournalEntryResponse]:
        entries = await self.repo.list_journal_entries(
            source_module=source_module,
            source_reference_id=source_reference_id,
            asset_code=asset_code,
        )
        return [JournalEntryResponse.model_validate(e) for e in entries]

    async def list_tax_withholdings(self) -> list[TaxWithholdingResponse]:
        records = await self.repo.list_tax_withholdings()
        return [TaxWithholdingResponse.model_validate(r) for r in records]

    async def reconcile_corporate_action(
        self, corporate_action_id: uuid.UUID
    ) -> ReconciliationReportResponse:
        """Exact-match 3-way reconciliation across Modules 3, 4, and 5 (Tech PRD Section 7.3)."""
        if self.corporate_actions is None or self.disbursement is None:
            raise ValidationError("Reconciliation requires Module 3 and Module 4 service interfaces")

        distribution = await self.corporate_actions.get_distribution_summary_by_action_id(
            corporate_action_id
        )
        disbursement_confirmed_sum = await self.disbursement.sum_confirmed_payments_for_action(
            corporate_action_id
        )
        journal_sum = await self.repo.sum_journal_entries(
            source_module="corporate_actions",
            source_reference_id=corporate_action_id,
        )

        epsilon = Decimal(self.settings.reconciliation_epsilon)
        dist_vs_disb = distribution.total_distributed - disbursement_confirmed_sum
        dist_vs_journal = distribution.total_distributed - journal_sum
        disb_vs_journal = disbursement_confirmed_sum - journal_sum

        is_reconciled = (
            abs(dist_vs_disb) <= epsilon
            and abs(dist_vs_journal) <= epsilon
            and abs(disb_vs_journal) <= epsilon
        )

        # Report primary discrepancy (M3 vs M4, or M3 vs M5 if M3==M4)
        discrepancy = dist_vs_disb if dist_vs_disb != Decimal("0") else dist_vs_journal

        soroban_verified = False
        if self.registry is not None and distribution.commitment_hash:
            soroban_verified = await self.registry.verify_commitment(
                corporate_action_id, distribution.commitment_hash
            )

        if not is_reconciled:
            self.finance_alerts.append(
                {
                    "type": "reconciliation_discrepancy",
                    "corporate_action_id": str(corporate_action_id),
                    "distribution_total": str(distribution.total_distributed),
                    "disbursement_total": str(disbursement_confirmed_sum),
                    "journal_total": str(journal_sum),
                    "discrepancy_amount": str(discrepancy),
                }
            )

        report = ReconciliationReport(
            id=uuid7(),
            corporate_action_id=corporate_action_id,
            distribution_total=distribution.total_distributed,
            disbursement_total=disbursement_confirmed_sum,
            journal_total=journal_sum,
            is_reconciled=is_reconciled,
            discrepancy_amount=discrepancy,
            soroban_commitment_verified=soroban_verified,
            generated_at=datetime.now(timezone.utc),
        )
        await self.repo.add_reconciliation_report(report)
        await self.session.commit()
        return ReconciliationReportResponse.model_validate(report)

    async def list_reconciliation_reports(
        self, *, corporate_action_id: uuid.UUID | None = None
    ) -> list[ReconciliationReportResponse]:
        reports = await self.repo.list_reconciliation_reports(
            corporate_action_id=corporate_action_id
        )
        return [ReconciliationReportResponse.model_validate(r) for r in reports]

    async def generate_performance_report(
        self, asset_id: uuid.UUID
    ) -> PerformanceReportResponse:
        if self.asset_lifecycle is None:
            raise ValidationError("Asset lifecycle interface is required for performance reports")
        asset = await self.asset_lifecycle.get_asset_summary(asset_id)
        entries = await self.repo.list_journal_entries(
            source_module="corporate_actions", asset_code=asset.asset_code
        )
        cumulative_yield = sum((e.amount for e in entries), Decimal("0"))
        unique_actions = {e.source_reference_id for e in entries}

        snap = PerformanceReportSnapshot(
            id=uuid7(),
            asset_id=asset.id,
            asset_code=asset.asset_code,
            outstanding_supply=asset.current_supply,
            cumulative_yield_distributed=cumulative_yield,
            total_distributions_count=len(unique_actions),
            generated_at=datetime.now(timezone.utc),
        )
        await self.repo.add_performance_snapshot(snap)
        await self.session.commit()
        return PerformanceReportResponse.model_validate(snap)

    async def export_journal_csv(self, *, asset_id: uuid.UUID | None = None) -> str:
        asset_code = None
        if asset_id is not None and self.asset_lifecycle is not None:
            asset = await self.asset_lifecycle.get_asset_summary(asset_id)
            asset_code = asset.asset_code

        entries = await self.repo.list_journal_entries(asset_code=asset_code)
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(
            [
                "id",
                "posted_at",
                "entry_type",
                "source_module",
                "source_reference_id",
                "debit_account",
                "credit_account",
                "amount",
                "currency",
            ]
        )
        for e in entries:
            writer.writerow(
                [
                    str(e.id),
                    e.posted_at.isoformat(),
                    e.entry_type,
                    e.source_module,
                    str(e.source_reference_id),
                    e.debit_account,
                    e.credit_account,
                    format(e.amount, "f"),
                    e.currency,
                ]
            )
        return buf.getvalue()
