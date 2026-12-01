"""Service layer for Module 1 — Asset Lifecycle & Minting Controller."""

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from capira.config import Settings
from capira.modules.accounting.interface import AccountingInterface
from capira.modules.asset_lifecycle.interface import AssetSummary
from capira.modules.asset_lifecycle.models import (
    AssetConfigVersion,
    AuthorizationStateChange,
    ClawbackApproval,
    ClawbackEvent,
    SupplyLedgerEntry,
    TokenizedAsset,
)
from capira.modules.asset_lifecycle.repository import AssetLifecycleRepository
from capira.modules.asset_lifecycle.schemas import (
    ApproveClawbackRequest,
    AssetConfigVersionResponse,
    AssetTransitionRequest,
    ClawbackApprovalResponse,
    ClawbackEventResponse,
    CreateAssetRequest,
    CreateConfigVersionRequest,
    InitiateClawbackRequest,
    MintAssetRequest,
    RejectClawbackRequest,
    TokenizedAssetResponse,
)
from capira.modules.asset_lifecycle.state_machine import (
    validate_asset_transition,
    validate_clawback_transition,
)
from capira.shared.exceptions import (
    ConflictError,
    InvalidStateTransitionError,
    NotFoundError,
    ValidationError,
)
from capira.shared.ids import uuid7
from capira.shared.stellar_client import StellarAdapter

SYSTEM_OPERATOR_ID = uuid.UUID("00000000-0000-7000-8000-000000000001")


class AssetLifecycleService:
    def __init__(
        self,
        session: AsyncSession,
        stellar_client: StellarAdapter,
        settings: Settings,
        accounting: AccountingInterface | None = None,
    ):
        self.session = session
        self.repo = AssetLifecycleRepository(session)
        self.stellar = stellar_client
        self.settings = settings
        self.accounting = accounting

    @staticmethod
    def _to_asset_response(asset: TokenizedAsset) -> TokenizedAssetResponse:
        latest = asset.config_versions[0] if asset.config_versions else None
        return TokenizedAssetResponse(
            id=asset.id,
            asset_code=asset.asset_code,
            issuer_account_id=asset.issuer_account_id,
            instrument_type=asset.instrument_type,
            supply_cap=asset.supply_cap,
            current_supply=asset.current_supply,
            status=asset.status,
            created_at=asset.created_at,
            updated_at=asset.updated_at,
            latest_config=AssetConfigVersionResponse.model_validate(latest) if latest else None,
        )

    @staticmethod
    def _to_clawback_response(event: ClawbackEvent) -> ClawbackEventResponse:
        return ClawbackEventResponse(
            id=event.id,
            asset_id=event.asset_id,
            target_account_id=event.target_account_id,
            amount=event.amount,
            justification=event.justification,
            approval_status=event.approval_status,
            approvals_required=event.approvals_required,
            approvals_received=event.approvals_received,
            stellar_tx_hash=event.stellar_tx_hash,
            expires_at=event.expires_at,
            created_at=event.created_at,
            executed_at=event.executed_at,
            approvals=[ClawbackApprovalResponse.model_validate(a) for a in event.approvals],
        )

    async def get_asset_summary(self, asset_id: uuid.UUID) -> AssetSummary:
        asset = await self.repo.get_asset_by_id(asset_id)
        if asset is None:
            raise NotFoundError(f"Asset {asset_id} not found")
        return AssetSummary(
            id=asset.id,
            asset_code=asset.asset_code,
            issuer_account_id=asset.issuer_account_id,
            instrument_type=asset.instrument_type,
            supply_cap=asset.supply_cap,
            current_supply=asset.current_supply,
            status=asset.status,
        )

    async def create_asset(self, req: CreateAssetRequest) -> TokenizedAssetResponse:
        existing = await self.repo.get_asset_by_code(req.asset_code)
        if existing is not None:
            raise ConflictError(f"Asset with code '{req.asset_code}' already exists")

        now = datetime.now(timezone.utc)
        asset = TokenizedAsset(
            id=uuid7(),
            asset_code=req.asset_code,
            issuer_account_id=req.issuer_account_id or self.settings.stellar_issuer_public_key,
            instrument_type=req.instrument_type,
            supply_cap=req.supply_cap,
            current_supply=Decimal("0"),
            status="draft",
            created_at=now,
            updated_at=now,
        )
        await self.repo.add_asset(asset)

        config = AssetConfigVersion(
            id=uuid7(),
            asset_id=asset.id,
            version_number=1,
            auth_required=req.auth_required,
            auth_revocable=req.auth_revocable,
            clawback_enabled=req.clawback_enabled,
            effective_from=now,
            approved_by=req.approved_by or SYSTEM_OPERATOR_ID,
            created_at=now,
        )
        await self.repo.add_config_version(config)
        await self.session.commit()

        loaded = await self.repo.get_asset_by_id(asset.id)
        assert loaded is not None
        return self._to_asset_response(loaded)

    async def list_assets(self) -> list[TokenizedAssetResponse]:
        assets = await self.repo.list_assets()
        return [self._to_asset_response(a) for a in assets]

    async def get_asset(self, asset_id: uuid.UUID) -> TokenizedAssetResponse:
        asset = await self.repo.get_asset_by_id(asset_id)
        if asset is None:
            raise NotFoundError(f"Asset {asset_id} not found")
        return self._to_asset_response(asset)

    async def create_config_version(
        self, asset_id: uuid.UUID, req: CreateConfigVersionRequest
    ) -> AssetConfigVersionResponse:
        asset = await self.repo.get_asset_by_id(asset_id)
        if asset is None:
            raise NotFoundError(f"Asset {asset_id} not found")
        if asset.status == "matured":
            raise InvalidStateTransitionError("Cannot modify configuration of a matured asset")

        latest = await self.repo.get_latest_config(asset_id)
        next_version = (latest.version_number + 1) if latest else 1
        now = datetime.now(timezone.utc)
        config = AssetConfigVersion(
            id=uuid7(),
            asset_id=asset.id,
            version_number=next_version,
            auth_required=req.auth_required,
            auth_revocable=req.auth_revocable,
            clawback_enabled=req.clawback_enabled,
            effective_from=now,
            approved_by=req.approved_by,
            created_at=now,
        )
        await self.repo.add_config_version(config)

        if asset.status == "active":
            await self.stellar.configure_asset_flags(
                asset_code=asset.asset_code,
                issuer_account_id=asset.issuer_account_id,
                auth_required=config.auth_required,
                auth_revocable=config.auth_revocable,
                clawback_enabled=config.clawback_enabled,
            )

        await self.session.commit()
        return AssetConfigVersionResponse.model_validate(config)

    async def activate_asset(
        self, asset_id: uuid.UUID, req: AssetTransitionRequest | None = None
    ) -> TokenizedAssetResponse:
        asset = await self.repo.get_asset_by_id(asset_id)
        if asset is None:
            raise NotFoundError(f"Asset {asset_id} not found")

        validate_asset_transition(asset.status, "active")

        latest_config = await self.repo.get_latest_config(asset.id)
        if latest_config is None:
            raise ValidationError("Asset requires at least one configuration version before activation")

        tx_hash = await self.stellar.configure_asset_flags(
            asset_code=asset.asset_code,
            issuer_account_id=asset.issuer_account_id,
            auth_required=latest_config.auth_required,
            auth_revocable=latest_config.auth_revocable,
            clawback_enabled=latest_config.clawback_enabled,
        )

        old_status = asset.status
        asset.status = "active"
        asset.updated_at = datetime.now(timezone.utc)

        await self.repo.add_state_change(
            AuthorizationStateChange(
                id=uuid7(),
                asset_id=asset.id,
                from_state=old_status,
                to_state="active",
                reason=(req.reason if req else "Initial Stellar asset activation"),
                requested_by=(req.requested_by if req and req.requested_by else SYSTEM_OPERATOR_ID),
                approved_by=(req.approved_by if req and req.approved_by else SYSTEM_OPERATOR_ID),
                stellar_tx_hash=tx_hash,
            )
        )
        await self.session.commit()
        loaded = await self.repo.get_asset_by_id(asset.id)
        assert loaded is not None
        return self._to_asset_response(loaded)

    async def transition_asset_status(
        self, asset_id: uuid.UUID, target_status: str, req: AssetTransitionRequest
    ) -> TokenizedAssetResponse:
        asset = await self.repo.get_asset_by_id(asset_id)
        if asset is None:
            raise NotFoundError(f"Asset {asset_id} not found")

        validate_asset_transition(asset.status, target_status)
        old_status = asset.status
        asset.status = target_status
        asset.updated_at = datetime.now(timezone.utc)

        await self.repo.add_state_change(
            AuthorizationStateChange(
                id=uuid7(),
                asset_id=asset.id,
                from_state=old_status,
                to_state=target_status,
                reason=req.reason,
                requested_by=req.requested_by or SYSTEM_OPERATOR_ID,
                approved_by=req.approved_by or SYSTEM_OPERATOR_ID,
                stellar_tx_hash=None,
            )
        )
        await self.session.commit()
        loaded = await self.repo.get_asset_by_id(asset.id)
        assert loaded is not None
        return self._to_asset_response(loaded)

    async def freeze_asset_from_compliance(
        self, *, asset_id: uuid.UUID, reason: str
    ) -> AssetSummary:
        asset = await self.repo.get_asset_by_id(asset_id)
        if asset is None:
            raise NotFoundError(f"Asset {asset_id} not found")
        if asset.status == "active":
            await self.transition_asset_status(
                asset_id,
                "frozen",
                AssetTransitionRequest(reason=f"[Compliance Escalation] {reason}"),
            )
        return await self.get_asset_summary(asset_id)

    async def mint_asset(
        self, asset_id: uuid.UUID, req: MintAssetRequest
    ) -> SupplyLedgerEntry:
        asset = await self.repo.get_asset_by_id(asset_id)
        if asset is None:
            raise NotFoundError(f"Asset {asset_id} not found")

        if asset.status != "active":
            raise InvalidStateTransitionError(
                f"Minting requires asset status 'active', current status is '{asset.status}'"
            )

        if asset.current_supply + req.amount > asset.supply_cap:
            raise ValidationError(
                f"Mint amount {req.amount} exceeds remaining supply cap "
                f"({asset.supply_cap - asset.current_supply})",
                details={
                    "supply_cap": str(asset.supply_cap),
                    "current_supply": str(asset.current_supply),
                    "requested_amount": str(req.amount),
                },
            )

        tx_hash = await self.stellar.mint_asset(
            asset_code=asset.asset_code,
            issuer_account_id=asset.issuer_account_id,
            destination_account_id=req.destination_account_id,
            amount=req.amount,
        )

        entry = SupplyLedgerEntry(
            id=uuid7(),
            asset_id=asset.id,
            entry_type="mint",
            amount=req.amount,
            destination_account_id=req.destination_account_id,
            status="confirmed",
            stellar_tx_hash=tx_hash,
        )
        await self.repo.add_supply_entry(entry)
        asset.current_supply = asset.current_supply + req.amount
        asset.updated_at = datetime.now(timezone.utc)
        await self.session.commit()

        if self.accounting is not None:
            await self.accounting.record_journal_entry(
                entry_type="mint",
                source_reference_id=entry.id,
                source_module="asset_lifecycle",
                debit_account=f"treasury:issued_tokens:{asset.asset_code}",
                credit_account=f"liability:holder_principal:{asset.asset_code}",
                amount=req.amount,
                currency="USD",
            )

        return entry

    async def get_mint_entry(self, asset_id: uuid.UUID, entry_id: uuid.UUID) -> SupplyLedgerEntry:
        entry = await self.repo.get_supply_entry(asset_id, entry_id)
        if entry is None:
            raise NotFoundError(f"Supply ledger entry {entry_id} not found for asset {asset_id}")
        return entry

    async def list_supply_entries(self, asset_id: uuid.UUID) -> list[SupplyLedgerEntry]:
        asset = await self.repo.get_asset_by_id(asset_id)
        if asset is None:
            raise NotFoundError(f"Asset {asset_id} not found")
        return await self.repo.list_supply_entries(asset_id)

    async def list_state_changes(self, asset_id: uuid.UUID) -> list[AuthorizationStateChange]:
        asset = await self.repo.get_asset_by_id(asset_id)
        if asset is None:
            raise NotFoundError(f"Asset {asset_id} not found")
        return await self.repo.list_state_changes(asset_id)

    async def initiate_clawback(
        self, asset_id: uuid.UUID, req: InitiateClawbackRequest
    ) -> ClawbackEventResponse:
        asset = await self.repo.get_asset_by_id(asset_id)
        if asset is None:
            raise NotFoundError(f"Asset {asset_id} not found")

        if asset.status not in ("active", "frozen"):
            raise InvalidStateTransitionError(
                f"Clawback cannot be initiated while asset is '{asset.status}'"
            )

        latest_config = await self.repo.get_latest_config(asset.id)
        if latest_config is None or not latest_config.clawback_enabled:
            raise ValidationError(
                "Clawback is not enabled in the active configuration for this asset"
            )

        now = datetime.now(timezone.utc)
        event = ClawbackEvent(
            id=uuid7(),
            asset_id=asset.id,
            target_account_id=req.target_account_id,
            amount=req.amount,
            justification=req.justification,
            approval_status="pending_approval",
            approvals_required=req.approvals_required,
            approvals_received=0,
            expires_at=now + timedelta(hours=self.settings.clawback_approval_window_hours),
            created_at=now,
        )
        await self.repo.add_clawback_event(event)
        await self.session.commit()
        loaded = await self.repo.get_clawback_event(asset.id, event.id)
        assert loaded is not None
        return self._to_clawback_response(loaded)

    async def approve_clawback(
        self, asset_id: uuid.UUID, event_id: uuid.UUID, req: ApproveClawbackRequest
    ) -> ClawbackEventResponse:
        asset = await self.repo.get_asset_by_id(asset_id)
        if asset is None:
            raise NotFoundError(f"Asset {asset_id} not found")

        event = await self.repo.get_clawback_event(asset_id, event_id)
        if event is None:
            raise NotFoundError(f"Clawback event {event_id} not found")

        now = datetime.now(timezone.utc)
        expires_at = event.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)

        if event.approval_status == "pending_approval" and now > expires_at:
            validate_clawback_transition(event.approval_status, "expired")
            event.approval_status = "expired"
            await self.session.commit()
            raise InvalidStateTransitionError(
                "Clawback approval window has expired; resubmit a new clawback request"
            )

        if event.approval_status != "pending_approval":
            raise InvalidStateTransitionError(
                f"Cannot approve clawback in status '{event.approval_status}'"
            )

        existing_approval = await self.repo.get_clawback_approval(event.id, req.approver_id)
        if existing_approval is not None:
            raise ConflictError(f"Approver {req.approver_id} has already voted on this clawback")

        approval = ClawbackApproval(
            id=uuid7(),
            clawback_event_id=event.id,
            approver_id=req.approver_id,
            decision="approve",
            attestation_method=req.attestation_method,
            signature=req.signature,
            approved_at=now,
        )
        await self.repo.add_clawback_approval(approval)
        event.approvals_received += 1

        if event.approvals_received >= event.approvals_required:
            validate_clawback_transition(event.approval_status, "approved")
            event.approval_status = "approved"

            tx_hash = await self.stellar.execute_clawback(
                asset_code=asset.asset_code,
                issuer_account_id=asset.issuer_account_id,
                target_account_id=event.target_account_id,
                amount=event.amount,
            )
            validate_clawback_transition(event.approval_status, "executed")
            event.approval_status = "executed"
            event.stellar_tx_hash = tx_hash
            event.executed_at = datetime.now(timezone.utc)

            if asset.current_supply >= event.amount:
                asset.current_supply = asset.current_supply - event.amount
            else:
                asset.current_supply = Decimal("0")
            asset.updated_at = datetime.now(timezone.utc)

            await self.repo.add_supply_entry(
                SupplyLedgerEntry(
                    id=uuid7(),
                    asset_id=asset.id,
                    entry_type="clawback",
                    amount=event.amount,
                    destination_account_id=event.target_account_id,
                    status="confirmed",
                    stellar_tx_hash=tx_hash,
                )
            )
            await self.session.commit()

            if self.accounting is not None:
                await self.accounting.record_journal_entry(
                    entry_type="clawback",
                    source_reference_id=event.id,
                    source_module="asset_lifecycle",
                    debit_account=f"liability:holder_principal:{asset.asset_code}",
                    credit_account=f"treasury:clawback_recovery:{asset.asset_code}",
                    amount=event.amount,
                    currency="USD",
                )
        else:
            await self.session.commit()

        loaded = await self.repo.get_clawback_event(asset.id, event.id)
        assert loaded is not None
        return self._to_clawback_response(loaded)

    async def reject_clawback(
        self, asset_id: uuid.UUID, event_id: uuid.UUID, req: RejectClawbackRequest
    ) -> ClawbackEventResponse:
        event = await self.repo.get_clawback_event(asset_id, event_id)
        if event is None:
            raise NotFoundError(f"Clawback event {event_id} not found")

        validate_clawback_transition(event.approval_status, "rejected")

        existing = await self.repo.get_clawback_approval(event.id, req.approver_id)
        if existing is not None:
            raise ConflictError(f"Approver {req.approver_id} has already voted on this clawback")

        await self.repo.add_clawback_approval(
            ClawbackApproval(
                id=uuid7(),
                clawback_event_id=event.id,
                approver_id=req.approver_id,
                decision="reject",
                attestation_method="mfa_session",
                signature=req.reason,
            )
        )
        event.approval_status = "rejected"
        await self.session.commit()

        loaded = await self.repo.get_clawback_event(asset_id, event_id)
        assert loaded is not None
        return self._to_clawback_response(loaded)

    async def list_clawbacks(self, asset_id: uuid.UUID | None = None) -> list[ClawbackEventResponse]:
        events = await self.repo.list_clawback_events(asset_id)
        return [self._to_clawback_response(e) for e in events]
