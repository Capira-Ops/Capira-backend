"""FastAPI application entrypoint for the Capira modular monolith."""

from contextlib import asynccontextmanager
from decimal import Decimal

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from capira.config import Settings, get_settings
from capira.container import AppRuntime, build_services, create_runtime, get_db_session, get_runtime
from capira.database import init_db
from capira.modules.accounting.router import router as accounting_router
from capira.modules.asset_lifecycle.router import router as asset_router
from capira.modules.compliance.router import router as compliance_router
from capira.modules.corporate_actions.router import router as corporate_actions_router
from capira.modules.disbursement.router import router as disbursement_router
from capira.shared.exceptions import CapiraError
from capira.shared.idempotency import IdempotencyMiddleware
from capira.shared.proofs_router import router as proofs_router


def create_app(settings: Settings | None = None, runtime: AppRuntime | None = None) -> FastAPI:
    cfg = settings or get_settings()
    app_runtime = runtime or create_runtime(cfg)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await init_db(app_runtime.engine)
        if cfg.stellar_mode == "simulated":
            await _hydrate_simulated_ledger(app_runtime)
        yield
        await app_runtime.engine.dispose()

    app = FastAPI(
        title=cfg.app_name,
        version=cfg.app_version,
        description=(
            "Institutional Real-World Asset (RWA) Tokenization & Yield Distribution Engine "
            "on Stellar — Modular Monolith"
        ),
        lifespan=lifespan,
    )
    app.state.runtime = app_runtime

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(
        IdempotencyMiddleware,
        session_factory=app_runtime.session_factory,
        ttl_hours=cfg.idempotency_ttl_hours,
    )

    @app.exception_handler(CapiraError)
    async def capira_exception_handler(_request: Request, exc: CapiraError):
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": exc.error_code,
                "message": exc.message,
                "details": exc.details,
            },
        )

    @app.get("/health", tags=["System"])
    async def health():
        return {
            "status": "ok",
            "service": cfg.app_name,
            "version": cfg.app_version,
            "stellar_mode": cfg.stellar_mode,
        }

    @app.get("/v1/overview", tags=["System"])
    async def system_overview(
        session: AsyncSession = Depends(get_db_session),
        rt: AppRuntime = Depends(get_runtime),
    ):
        asset_svc, comp_svc, ca_svc, disb_svc, acct_svc = build_services(session, rt)
        assets = await asset_svc.list_assets()
        clawbacks = await asset_svc.list_clawbacks()
        wallets = await comp_svc.list_wallets()
        unresolved_drift = await comp_svc.list_drift_events(resolved=False)
        actions = await ca_svc.list_corporate_actions()
        runs = await disb_svc.list_runs()
        reconciliations = await acct_svc.list_reconciliation_reports()
        journal = await acct_svc.list_journal_entries()

        total_supply = sum((a.current_supply for a in assets), Decimal("0"))
        total_cap = sum((a.supply_cap for a in assets), Decimal("0"))
        total_confirmed = sum(r.confirmed_count for r in runs)
        total_instructions = sum(r.total_instructions for r in runs)
        reconciled_count = sum(1 for r in reconciliations if r.is_reconciled)

        return {
            "kpis": {
                "total_assets": len(assets),
                "active_assets": sum(1 for a in assets if a.status == "active"),
                "frozen_assets": sum(1 for a in assets if a.status == "frozen"),
                "total_supply_minted": format(total_supply, "f"),
                "total_supply_cap": format(total_cap, "f"),
                "authorized_wallets": sum(1 for w in wallets if w.status == "authorized_on_chain"),
                "restricted_wallets": sum(1 for w in wallets if w.status == "restricted"),
                "unresolved_drift_events": len(unresolved_drift),
                "pending_clawbacks": sum(
                    1 for c in clawbacks if c.approval_status == "pending_approval"
                ),
                "corporate_actions_total": len(actions),
                "corporate_actions_paid": sum(1 for a in actions if a.status == "paid"),
                "disbursement_runs_total": len(runs),
                "payments_confirmed": total_confirmed,
                "payments_total": total_instructions,
                "journal_entries_count": len(journal),
                "reconciliations_total": len(reconciliations),
                "reconciliations_passed": reconciled_count,
            },
            "soroban_registry_contract_id": rt.settings.soroban_registry_contract_id,
            "stellar_mode": rt.settings.stellar_mode,
        }

    app.include_router(asset_router)
    app.include_router(compliance_router)
    app.include_router(corporate_actions_router)
    app.include_router(disbursement_router)
    app.include_router(accounting_router)
    app.include_router(proofs_router)

    @app.post("/v1/system/seed", tags=["System"])
    async def trigger_seed(
        session: AsyncSession = Depends(get_db_session),
        rt: AppRuntime = Depends(get_runtime),
    ):
        import uuid as _uuid
        from datetime import datetime, timedelta, timezone

        from capira.modules.asset_lifecycle.schemas import (
            CreateAssetRequest,
            InitiateClawbackRequest,
            MintAssetRequest,
        )
        from capira.modules.compliance.schemas import (
            CreateComplianceProviderRequest,
            VerifyWalletRequest,
        )
        from capira.modules.corporate_actions.schemas import CreateCorporateActionRequest

        asset_svc, comp_svc, ca_svc, disb_svc, acct_svc = build_services(session, rt)
        existing = await asset_svc.list_assets()
        if existing:
            return {"seeded": False, "message": f"Already seeded with {len(existing)} assets"}

        sumsub = await comp_svc.create_provider(
            CreateComplianceProviderRequest(
                provider_name="Sumsub Institutional KYC",
                adapter_type="sumsub",
                api_base_url="https://api.sumsub.com/v1",
            )
        )
        chainalysis = await comp_svc.create_provider(
            CreateComplianceProviderRequest(
                provider_name="Chainalysis KYT Guard",
                adapter_type="chainalysis",
                api_base_url="https://api.chainalysis.com/kyt/v2",
            )
        )

        note = await asset_svc.create_asset(
            CreateAssetRequest(
                asset_code="CAPNOTE26",
                instrument_type="corporate_note",
                supply_cap=Decimal("10000000"),
                auth_required=True,
                auth_revocable=True,
                clawback_enabled=True,
            )
        )
        await asset_svc.activate_asset(note.id)

        cp = await asset_svc.create_asset(
            CreateAssetRequest(
                asset_code="USCP90D",
                instrument_type="commercial_paper",
                supply_cap=Decimal("5000000"),
                auth_required=True,
                auth_revocable=True,
                clawback_enabled=False,
            )
        )
        await asset_svc.activate_asset(cp.id)

        holders = [
            ("GAINSTITUTIONALPHA00000000000000000000000000000000000001", "US", Decimal("4000000")),
            ("GAINSTITUTIONBETA000000000000000000000000000000000000002", "UK", Decimal("2500000")),
            ("GAINSTITUTIONGAMMA00000000000000000000000000000000000003", "SG", Decimal("1500000")),
            ("GAINSTITUTIONDELTA00000000000000000000000000000000000004", "CH", Decimal("1000000")),
        ]
        for wallet, jurisdiction, mint_amt in holders:
            await comp_svc.verify_wallet(
                wallet,
                VerifyWalletRequest(
                    asset_id=note.id,
                    provider_id=sumsub.id,
                    jurisdiction=jurisdiction,
                    auto_authorize_on_chain=True,
                ),
            )
            await asset_svc.mint_asset(
                note.id, MintAssetRequest(amount=mint_amt, destination_account_id=wallet)
            )

        await comp_svc.verify_wallet(
            holders[0][0],
            VerifyWalletRequest(
                asset_id=cp.id,
                provider_id=chainalysis.id,
                jurisdiction="US",
                auto_authorize_on_chain=True,
            ),
        )
        await asset_svc.mint_asset(
            cp.id, MintAssetRequest(amount=Decimal("2000000"), destination_account_id=holders[0][0])
        )

        q2_coupon = await ca_svc.create_corporate_action(
            CreateCorporateActionRequest(
                asset_id=note.id,
                action_type="coupon",
                declared_amount=Decimal("225000"),
                declared_currency="USD",
                payout_currency="USD",
                scheduled_snapshot_at=datetime.now(timezone.utc) - timedelta(days=1),
            )
        )
        await ca_svc.take_snapshot(q2_coupon.id)
        await ca_svc.calculate(q2_coupon.id)
        fin = await ca_svc.finalize(q2_coupon.id)
        if fin.get("disbursement_run_id"):
            await disb_svc.process_run(_uuid.UUID(fin["disbursement_run_id"]))
        await acct_svc.reconcile_corporate_action(q2_coupon.id)

        await ca_svc.create_corporate_action(
            CreateCorporateActionRequest(
                asset_id=note.id,
                action_type="dividend",
                declared_amount=Decimal("180000"),
                declared_currency="USD",
                payout_currency="EUR",
                scheduled_snapshot_at=datetime.now(timezone.utc) + timedelta(days=7),
            )
        )

        await asset_svc.initiate_clawback(
            note.id,
            InitiateClawbackRequest(
                target_account_id=holders[3][0],
                amount=Decimal("50000"),
                justification="Court order #2026-8841 — partial recovery pending dual-control sign-off",
                approvals_required=2,
            ),
        )
        return {"seeded": True, "message": "Institutional demo dataset created"}

    return app


async def _hydrate_simulated_ledger(rt: AppRuntime) -> None:
    """Re-hydrates in-memory simulated Stellar & Soroban state from DB on server restart."""
    from sqlalchemy import select

    from capira.modules.asset_lifecycle.models import SupplyLedgerEntry, TokenizedAsset
    from capira.modules.compliance.models import WalletApprovalState
    from capira.modules.corporate_actions.models import (
        CorporateActionEvent,
        DistributionCalculation,
        LedgerSnapshot,
    )

    async with rt.session_factory() as session:
        assets = {a.id: a for a in (await session.scalars(select(TokenizedAsset))).all()}
        entries = (
            await session.scalars(
                select(SupplyLedgerEntry).order_by(SupplyLedgerEntry.created_at)
            )
        ).all()
        for entry in entries:
            asset = assets.get(entry.asset_id)
            if not asset or not entry.destination_account_id:
                continue
            key = (asset.asset_code, entry.destination_account_id)
            cur = rt.stellar_client.balances.get(key, Decimal("0"))
            if entry.entry_type == "mint":
                rt.stellar_client.balances[key] = cur + entry.amount
            elif entry.entry_type in ("burn", "redeem", "clawback"):
                rt.stellar_client.balances[key] = max(Decimal("0"), cur - entry.amount)

        wallets = (await session.scalars(select(WalletApprovalState))).all()
        for w in wallets:
            asset = assets.get(w.asset_id)
            if not asset:
                continue
            if w.status == "authorized_on_chain":
                rt.stellar_client.trustline_auth[(asset.asset_code, w.wallet_account_id)] = (
                    "authorized"
                )
            elif w.status == "restricted":
                rt.stellar_client.trustline_auth[(asset.asset_code, w.wallet_account_id)] = (
                    "unauthorized"
                )

        calcs = (
            await session.scalars(
                select(DistributionCalculation).where(
                    DistributionCalculation.soroban_tx_hash.is_not(None)
                )
            )
        ).all()
        for calc in calcs:
            action = await session.scalar(
                select(CorporateActionEvent).where(
                    CorporateActionEvent.id == calc.corporate_action_id
                )
            )
            snap = await session.scalar(
                select(LedgerSnapshot).where(LedgerSnapshot.id == calc.snapshot_id)
            )
            if action and snap and calc.commitment_hash and action.asset_id in assets:
                await rt.registry_client.commit_distribution(
                    asset_code=assets[action.asset_id].asset_code,
                    corporate_action_id=action.id,
                    snapshot_ledger_sequence=snap.stellar_ledger_sequence,
                    total_distributed_hash=calc.commitment_hash,
                )


app = create_app()
