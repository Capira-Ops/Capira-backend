"""Service layer for Module 2 — Compliance & Ledger Guard."""

import uuid
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from capira.config import Settings
from capira.modules.asset_lifecycle.interface import AssetLifecycleInterface
from capira.modules.compliance.adapters import ComplianceAdapterRegistry
from capira.modules.compliance.interface import WalletComplianceCheck
from capira.modules.compliance.models import (
    ComplianceDriftEvent,
    ComplianceProvider,
    OnChainAuthorizationRecord,
    WalletApprovalState,
)
from capira.modules.compliance.repository import ComplianceRepository
from capira.modules.compliance.schemas import (
    ComplianceDriftEventResponse,
    ComplianceProviderResponse,
    CreateComplianceProviderRequest,
    ResolveDriftRequest,
    RestrictWalletRequest,
    VerifyWalletRequest,
    WalletApprovalResponse,
)
from capira.modules.compliance.state_machine import validate_wallet_transition
from capira.shared.exceptions import InvalidStateTransitionError, NotFoundError, ValidationError
from capira.shared.ids import uuid7
from capira.shared.stellar_client import StellarAdapter

EXPECTED_AUTHORIZED = "authorized"


class ComplianceService:
    def __init__(
        self,
        session: AsyncSession,
        stellar_client: StellarAdapter,
        adapter_registry: ComplianceAdapterRegistry,
        asset_lifecycle: AssetLifecycleInterface,
        settings: Settings,
    ):
        self.session = session
        self.repo = ComplianceRepository(session)
        self.stellar = stellar_client
        self.adapters = adapter_registry
        self.asset_lifecycle = asset_lifecycle
        self.settings = settings
        self.alerts: list[dict] = []

    @staticmethod
    def _to_drift_response(event: ComplianceDriftEvent) -> ComplianceDriftEventResponse:
        return ComplianceDriftEventResponse(
            id=event.id,
            wallet_approval_id=event.wallet_approval_id,
            wallet_account_id=(
                event.wallet_approval.wallet_account_id if event.wallet_approval else None
            ),
            asset_id=(event.wallet_approval.asset_id if event.wallet_approval else None),
            off_chain_status=event.off_chain_status,
            on_chain_status=event.on_chain_status,
            detected_at=event.detected_at,
            resolved_at=event.resolved_at,
            resolution=event.resolution,
        )

    async def create_provider(
        self, req: CreateComplianceProviderRequest
    ) -> ComplianceProviderResponse:
        provider = ComplianceProvider(
            id=uuid7(),
            provider_name=req.provider_name,
            adapter_type=req.adapter_type,
            api_base_url=req.api_base_url,
            is_active=True,
        )
        await self.repo.add_provider(provider)
        await self.session.commit()
        return ComplianceProviderResponse.model_validate(provider)

    async def list_providers(self) -> list[ComplianceProviderResponse]:
        providers = await self.repo.list_providers()
        return [ComplianceProviderResponse.model_validate(p) for p in providers]

    async def verify_wallet(
        self, wallet_account_id: str, req: VerifyWalletRequest
    ) -> WalletApprovalResponse:
        asset = await self.asset_lifecycle.get_asset_summary(req.asset_id)
        provider = await self.repo.get_provider(req.provider_id)
        if provider is None or not provider.is_active:
            raise NotFoundError(f"Active compliance provider {req.provider_id} not found")

        state = await self.repo.get_wallet_approval(wallet_account_id, req.asset_id)
        now = datetime.now(timezone.utc)

        if state is None:
            state = WalletApprovalState(
                id=uuid7(),
                wallet_account_id=wallet_account_id,
                asset_id=req.asset_id,
                provider_id=req.provider_id,
                status="pending",
                jurisdiction=req.jurisdiction.upper(),
                created_at=now,
                updated_at=now,
            )
            await self.repo.add_wallet_approval(state)
        else:
            if state.status in ("restricted", "rejected"):
                validate_wallet_transition(state.status, "pending")
                state.status = "pending"
                state.restriction_reason = None
            state.provider_id = req.provider_id
            state.jurisdiction = req.jurisdiction.upper()

        adapter = self.adapters.get(provider.adapter_type)
        result = await adapter.verify_wallet(
            wallet_account_id=wallet_account_id,
            asset_code=asset.asset_code,
            api_base_url=provider.api_base_url,
        )

        state.provider_reference_id = result.provider_reference_id
        state.last_verified_at = now
        state.updated_at = now

        if result.passed:
            validate_wallet_transition(state.status, "verified")
            state.status = "verified"
            state.restriction_reason = None

            if req.auto_authorize_on_chain:
                await self._authorize_wallet_on_chain(state, asset.asset_code)
        else:
            validate_wallet_transition(state.status, "rejected")
            state.status = "rejected"
            state.restriction_reason = result.reason or "KYC verification failed"

        await self.session.commit()
        return WalletApprovalResponse.model_validate(state)

    async def _authorize_wallet_on_chain(
        self, state: WalletApprovalState, asset_code: str
    ) -> OnChainAuthorizationRecord:
        """Strictly transitions verified -> authorized_on_chain ONLY after confirmed_at is set."""
        tx_hash = await self.stellar.set_trustline_authorization(
            asset_code=asset_code,
            wallet_account_id=state.wallet_account_id,
            authorized=True,
        )
        now = datetime.now(timezone.utc)
        record = OnChainAuthorizationRecord(
            id=uuid7(),
            wallet_approval_id=state.id,
            stellar_tx_hash=tx_hash,
            operation_type="authorize",
            submitted_at=now,
            confirmed_at=now,
        )
        await self.repo.add_auth_record(record)

        # Hard invariant (Tech PRD Section 4.3): never set authorized_on_chain optimistically
        if record.confirmed_at is not None:
            validate_wallet_transition(state.status, "authorized_on_chain")
            state.status = "authorized_on_chain"
            state.updated_at = now
        return record

    async def confirm_on_chain_authorization(
        self, wallet_account_id: str, asset_id: uuid.UUID
    ) -> WalletApprovalResponse:
        state = await self.repo.get_wallet_approval(wallet_account_id, asset_id)
        if state is None:
            raise NotFoundError(
                f"Wallet approval record not found for {wallet_account_id} and asset {asset_id}"
            )
        if state.status != "verified":
            raise InvalidStateTransitionError(
                f"On-chain authorization requires status 'verified', current status is '{state.status}'"
            )
        asset = await self.asset_lifecycle.get_asset_summary(asset_id)
        await self._authorize_wallet_on_chain(state, asset.asset_code)
        await self.session.commit()
        return WalletApprovalResponse.model_validate(state)

    async def get_wallet_status(
        self, wallet_account_id: str, asset_id: uuid.UUID
    ) -> WalletApprovalResponse:
        state = await self.repo.get_wallet_approval(wallet_account_id, asset_id)
        if state is None:
            raise NotFoundError(
                f"Wallet approval state not found for {wallet_account_id} on asset {asset_id}"
            )
        return WalletApprovalResponse.model_validate(state)

    async def list_wallets(
        self, *, asset_id: uuid.UUID | None = None, status: str | None = None
    ) -> list[WalletApprovalResponse]:
        wallets = await self.repo.list_wallet_approvals(asset_id=asset_id, status=status)
        return [WalletApprovalResponse.model_validate(w) for w in wallets]

    async def list_authorization_records(
        self, *, wallet_account_id: str | None = None
    ) -> list[dict]:
        records = await self.repo.list_auth_records(wallet_account_id=wallet_account_id)
        return [
            {
                "id": str(r.id),
                "wallet_approval_id": str(r.wallet_approval_id),
                "wallet_account_id": (
                    r.wallet_approval.wallet_account_id if r.wallet_approval else None
                ),
                "asset_id": str(r.wallet_approval.asset_id) if r.wallet_approval else None,
                "stellar_tx_hash": r.stellar_tx_hash,
                "operation_type": r.operation_type,
                "submitted_at": r.submitted_at.isoformat(),
                "confirmed_at": r.confirmed_at.isoformat() if r.confirmed_at else None,
            }
            for r in records
        ]

    async def restrict_wallet(
        self, wallet_account_id: str, req: RestrictWalletRequest
    ) -> tuple[WalletApprovalResponse, bool]:
        state = await self.repo.get_wallet_approval(wallet_account_id, req.asset_id)
        if state is None:
            raise NotFoundError(
                f"Wallet approval state not found for {wallet_account_id} on asset {req.asset_id}"
            )

        asset = await self.asset_lifecycle.get_asset_summary(req.asset_id)
        validate_wallet_transition(state.status, "restricted")

        tx_hash = await self.stellar.set_trustline_authorization(
            asset_code=asset.asset_code,
            wallet_account_id=wallet_account_id,
            authorized=False,
        )
        now = datetime.now(timezone.utc)
        await self.repo.add_auth_record(
            OnChainAuthorizationRecord(
                id=uuid7(),
                wallet_approval_id=state.id,
                stellar_tx_hash=tx_hash,
                operation_type="deauthorize",
                submitted_at=now,
                confirmed_at=now,
            )
        )

        state.status = "restricted"
        state.restriction_reason = req.reason
        state.updated_at = now
        await self.session.commit()

        # Cascade freeze to Module 1 if critical severity or restriction threshold exceeded
        restricted_count = await self.repo.count_restricted_for_asset(req.asset_id)
        cascaded_freeze = False
        if (
            req.severity == "critical"
            or restricted_count >= self.settings.compliance_freeze_severity_threshold
        ):
            await self.asset_lifecycle.freeze_asset_from_compliance(
                asset_id=req.asset_id,
                reason=f"Compliance restriction threshold triggered ({req.reason})",
            )
            cascaded_freeze = True

        return WalletApprovalResponse.model_validate(state), cascaded_freeze

    async def run_drift_detection(self) -> list[ComplianceDriftEventResponse]:
        """Scheduled 15-min reconciliation job (Technical PRD Section 4.4)."""
        authorized_wallets = await self.repo.list_wallet_approvals(status="authorized_on_chain")
        detected: list[ComplianceDriftEvent] = []

        for wallet_approval in authorized_wallets:
            asset = await self.asset_lifecycle.get_asset_summary(wallet_approval.asset_id)
            on_chain_state = await self.stellar.get_trustline_authorization(
                asset_code=asset.asset_code,
                wallet_account_id=wallet_approval.wallet_account_id,
            )
            if on_chain_state != EXPECTED_AUTHORIZED:
                drift = ComplianceDriftEvent(
                    id=uuid7(),
                    wallet_approval_id=wallet_approval.id,
                    off_chain_status=wallet_approval.status,
                    on_chain_status=on_chain_state,
                    detected_at=datetime.now(timezone.utc),
                )
                await self.repo.add_drift_event(drift)
                drift.wallet_approval = wallet_approval
                detected.append(drift)
                self.alerts.append(
                    {
                        "type": "compliance_drift",
                        "wallet_account_id": wallet_approval.wallet_account_id,
                        "asset_id": str(wallet_approval.asset_id),
                        "off_chain_status": wallet_approval.status,
                        "on_chain_status": on_chain_state,
                    }
                )

        await self.session.commit()
        return [self._to_drift_response(e) for e in detected]

    async def list_drift_events(
        self, *, resolved: bool | None = None
    ) -> list[ComplianceDriftEventResponse]:
        events = await self.repo.list_drift_events(resolved=resolved)
        return [self._to_drift_response(e) for e in events]

    async def resolve_drift_event(
        self, event_id: uuid.UUID, req: ResolveDriftRequest
    ) -> ComplianceDriftEventResponse:
        event = await self.repo.get_drift_event(event_id)
        if event is None:
            raise NotFoundError(f"Drift event {event_id} not found")
        if event.resolved_at is not None:
            raise ValidationError("Drift event is already resolved")

        wallet_approval = event.wallet_approval
        asset = await self.asset_lifecycle.get_asset_summary(wallet_approval.asset_id)
        now = datetime.now(timezone.utc)

        if req.resolution == "reconciled_on_chain":
            tx_hash = await self.stellar.set_trustline_authorization(
                asset_code=asset.asset_code,
                wallet_account_id=wallet_approval.wallet_account_id,
                authorized=True,
            )
            await self.repo.add_auth_record(
                OnChainAuthorizationRecord(
                    id=uuid7(),
                    wallet_approval_id=wallet_approval.id,
                    stellar_tx_hash=tx_hash,
                    operation_type="authorize",
                    submitted_at=now,
                    confirmed_at=now,
                )
            )
        elif req.resolution == "reconciled_off_chain":
            if wallet_approval.status == "authorized_on_chain":
                validate_wallet_transition(wallet_approval.status, "restricted")
                wallet_approval.status = "restricted"
                wallet_approval.restriction_reason = (
                    f"Reconciled off-chain to match on-chain state '{event.on_chain_status}'"
                )
                wallet_approval.updated_at = now

        event.resolution = req.resolution
        event.resolved_at = now
        await self.session.commit()
        return self._to_drift_response(event)

    # --- ComplianceInterface implementation for cross-module calls ---
    async def check_wallet_authorization(
        self, *, wallet_account_id: str, asset_id: uuid.UUID
    ) -> WalletComplianceCheck:
        state = await self.repo.get_wallet_approval(wallet_account_id, asset_id)
        if state is None:
            return WalletComplianceCheck(
                wallet_account_id=wallet_account_id,
                asset_id=asset_id,
                is_authorized=False,
                status="unregistered",
                jurisdiction="US",
                restriction_reason="Wallet not registered in compliance guard",
            )
        return WalletComplianceCheck(
            wallet_account_id=wallet_account_id,
            asset_id=asset_id,
            is_authorized=(state.status == "authorized_on_chain"),
            status=state.status,
            jurisdiction=state.jurisdiction,
            restriction_reason=state.restriction_reason,
        )

    async def handle_disbursement_escalation(
        self, *, wallet_account_id: str, asset_id: uuid.UUID, reason: str
    ) -> None:
        self.alerts.append(
            {
                "type": "disbursement_dead_letter_escalation",
                "wallet_account_id": wallet_account_id,
                "asset_id": str(asset_id),
                "reason": reason,
            }
        )
