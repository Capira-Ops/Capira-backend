"""Seeds realistic institutional RWA data across all 5 Capira modules for local demos."""

import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from capira.container import build_services, create_runtime
from capira.database import init_db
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


async def seed_demo_data() -> None:
    runtime = create_runtime()
    await init_db(runtime.engine)
    try:
        async with runtime.session_factory() as session:
            asset_svc, comp_svc, ca_svc, disb_svc, acct_svc = build_services(session, runtime)

            existing = await asset_svc.list_assets()
            if existing:
                print(f"Database already seeded ({len(existing)} assets). Skipping.")
                return

            # 1. Compliance Providers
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

            # 2. Tokenized RWA Instruments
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

            # 3. Institutional Holder Wallets (verified & authorized on-chain)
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

            # 4. Complete end-to-end Q2 Coupon Corporate Action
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
            run_id = fin["disbursement_run_id"]
            if run_id:
                import uuid as _uuid

                await disb_svc.process_run(_uuid.UUID(run_id))
            await acct_svc.reconcile_corporate_action(q2_coupon.id)

            # 5. Scheduled Q3 Dividend ready for live interactive workflow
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

            # 6. Pending multi-party clawback awaiting quorum approval
            await asset_svc.initiate_clawback(
                note.id,
                InitiateClawbackRequest(
                    target_account_id=holders[3][0],
                    amount=Decimal("50000"),
                    justification="Court order #2026-8841 — partial recovery pending dual-control sign-off",
                    approvals_required=2,
                ),
            )

            print("Seeded Capira demo dataset successfully.")
    finally:
        await runtime.engine.dispose()


if __name__ == "__main__":
    asyncio.run(seed_demo_data())
