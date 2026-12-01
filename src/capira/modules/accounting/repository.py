"""Repository layer for Module 5 — Financial Accounting & Reporting Core."""

import uuid
from decimal import Decimal

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from capira.modules.accounting.models import (
    JournalEntry,
    PerformanceReportSnapshot,
    ReconciliationReport,
    TaxWithholdingRecord,
)


class AccountingRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def add_journal_entry(self, entry: JournalEntry) -> JournalEntry:
        self.session.add(entry)
        await self.session.flush()
        return entry

    async def list_journal_entries(
        self,
        *,
        source_module: str | None = None,
        source_reference_id: uuid.UUID | None = None,
        asset_code: str | None = None,
    ) -> list[JournalEntry]:
        stmt = select(JournalEntry).order_by(desc(JournalEntry.posted_at))
        if source_module is not None:
            stmt = stmt.where(JournalEntry.source_module == source_module)
        if source_reference_id is not None:
            stmt = stmt.where(JournalEntry.source_reference_id == source_reference_id)
        if asset_code is not None:
            stmt = stmt.where(JournalEntry.debit_account.contains(asset_code))
        return list((await self.session.scalars(stmt)).all())

    async def sum_journal_entries(
        self, *, source_module: str, source_reference_id: uuid.UUID
    ) -> Decimal:
        stmt = select(JournalEntry.amount).where(
            JournalEntry.source_module == source_module,
            JournalEntry.source_reference_id == source_reference_id,
        )
        amounts = (await self.session.scalars(stmt)).all()
        return sum(amounts, Decimal("0"))

    async def add_tax_withholding(self, record: TaxWithholdingRecord) -> TaxWithholdingRecord:
        self.session.add(record)
        await self.session.flush()
        return record

    async def list_tax_withholdings(self) -> list[TaxWithholdingRecord]:
        stmt = select(TaxWithholdingRecord).order_by(desc(TaxWithholdingRecord.created_at))
        return list((await self.session.scalars(stmt)).all())

    async def add_reconciliation_report(
        self, report: ReconciliationReport
    ) -> ReconciliationReport:
        self.session.add(report)
        await self.session.flush()
        return report

    async def list_reconciliation_reports(
        self, *, corporate_action_id: uuid.UUID | None = None
    ) -> list[ReconciliationReport]:
        stmt = select(ReconciliationReport).order_by(desc(ReconciliationReport.generated_at))
        if corporate_action_id is not None:
            stmt = stmt.where(ReconciliationReport.corporate_action_id == corporate_action_id)
        return list((await self.session.scalars(stmt)).all())

    async def add_performance_snapshot(
        self, snap: PerformanceReportSnapshot
    ) -> PerformanceReportSnapshot:
        self.session.add(snap)
        await self.session.flush()
        return snap
