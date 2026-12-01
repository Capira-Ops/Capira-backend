"""Dependency injection container wiring the 5 strictly bounded modules."""

from collections.abc import AsyncGenerator
from dataclasses import dataclass

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from capira.config import Settings, get_settings
from capira.database import build_engine, build_session_factory
from capira.modules.accounting.service import AccountingService
from capira.modules.asset_lifecycle.service import AssetLifecycleService
from capira.modules.compliance.adapters import ComplianceAdapterRegistry
from capira.modules.compliance.service import ComplianceService
from capira.modules.corporate_actions.service import CorporateActionsService
from capira.modules.disbursement.service import DisbursementService
from capira.shared.fx_oracle import ConfigurableFXOracleAdapter
from capira.shared.registry_client import SimulatedSorobanRegistryClient
from capira.shared.stellar_client import (
    HorizonStellarAdapter,
    SimulatedStellarAdapter,
    StellarAdapter,
)


@dataclass
class AppRuntime:
    settings: Settings
    engine: AsyncEngine
    session_factory: async_sessionmaker[AsyncSession]
    stellar_client: StellarAdapter
    fx_oracle: ConfigurableFXOracleAdapter
    registry_client: SimulatedSorobanRegistryClient
    compliance_adapters: ComplianceAdapterRegistry


def create_runtime(settings: Settings | None = None) -> AppRuntime:
    cfg = settings or get_settings()
    engine = build_engine(cfg.database_url, echo=cfg.db_echo)
    session_factory = build_session_factory(engine)
    stellar_client: StellarAdapter
    if cfg.stellar_mode in ("testnet", "mainnet") and cfg.stellar_issuer_secret_key:
        stellar_client = HorizonStellarAdapter(
            horizon_url=cfg.stellar_horizon_url,
            network_passphrase=cfg.stellar_network_passphrase,
            issuer_secret_key=cfg.stellar_issuer_secret_key,
        )
    else:
        stellar_client = SimulatedStellarAdapter(rpc_url=cfg.rpc_url_list[0])
    fx_oracle = ConfigurableFXOracleAdapter()
    registry_client = SimulatedSorobanRegistryClient(contract_id=cfg.soroban_registry_contract_id)
    compliance_adapters = ComplianceAdapterRegistry()
    return AppRuntime(
        settings=cfg,
        engine=engine,
        session_factory=session_factory,
        stellar_client=stellar_client,
        fx_oracle=fx_oracle,
        registry_client=registry_client,
        compliance_adapters=compliance_adapters,
    )


def get_runtime(request: Request) -> AppRuntime:
    return request.app.state.runtime


async def get_db_session(
    runtime: AppRuntime = Depends(get_runtime),
) -> AsyncGenerator[AsyncSession, None]:
    async with runtime.session_factory() as session:
        yield session


def build_services(
    session: AsyncSession, runtime: AppRuntime
) -> tuple[
    AssetLifecycleService,
    ComplianceService,
    CorporateActionsService,
    DisbursementService,
    AccountingService,
]:
    """Assemble all 5 module services connected strictly through cross-module interfaces."""
    accounting_base = AccountingService(
        session=session,
        settings=runtime.settings,
        registry_client=runtime.registry_client,
    )
    asset_service = AssetLifecycleService(
        session=session,
        stellar_client=runtime.stellar_client,
        settings=runtime.settings,
        accounting=accounting_base,
    )
    compliance_service = ComplianceService(
        session=session,
        stellar_client=runtime.stellar_client,
        adapter_registry=runtime.compliance_adapters,
        asset_lifecycle=asset_service,
        settings=runtime.settings,
    )
    corporate_actions_service = CorporateActionsService(
        session=session,
        stellar_client=runtime.stellar_client,
        fx_oracle=runtime.fx_oracle,
        registry_client=runtime.registry_client,
        asset_lifecycle=asset_service,
    )
    disbursement_service = DisbursementService(
        session=session,
        stellar_client=runtime.stellar_client,
        asset_lifecycle=asset_service,
        compliance=compliance_service,
        corporate_actions=corporate_actions_service,
        accounting=accounting_base,
        settings=runtime.settings,
    )
    # Wire cross-module callbacks via interfaces
    corporate_actions_service.disbursement_trigger = disbursement_service
    accounting_base.asset_lifecycle = asset_service
    accounting_base.corporate_actions = corporate_actions_service
    accounting_base.disbursement = disbursement_service
    return (
        asset_service,
        compliance_service,
        corporate_actions_service,
        disbursement_service,
        accounting_base,
    )


async def get_asset_lifecycle_service(
    session: AsyncSession = Depends(get_db_session),
    runtime: AppRuntime = Depends(get_runtime),
) -> AssetLifecycleService:
    return build_services(session, runtime)[0]


async def get_compliance_service(
    session: AsyncSession = Depends(get_db_session),
    runtime: AppRuntime = Depends(get_runtime),
) -> ComplianceService:
    return build_services(session, runtime)[1]


async def get_corporate_actions_service(
    session: AsyncSession = Depends(get_db_session),
    runtime: AppRuntime = Depends(get_runtime),
) -> CorporateActionsService:
    return build_services(session, runtime)[2]


async def get_disbursement_service(
    session: AsyncSession = Depends(get_db_session),
    runtime: AppRuntime = Depends(get_runtime),
) -> DisbursementService:
    return build_services(session, runtime)[3]


async def get_accounting_service(
    session: AsyncSession = Depends(get_db_session),
    runtime: AppRuntime = Depends(get_runtime),
) -> AccountingService:
    return build_services(session, runtime)[4]
