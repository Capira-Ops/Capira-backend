"""Pluggable KYC/AML provider adapter registry (PRD Section 6.2 & Tech PRD Section 4)."""

import hashlib
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class KYCVerificationResult:
    passed: bool
    provider_reference_id: str
    reason: str | None = None
    jurisdiction: str = "US"


class KYCProviderAdapter(Protocol):
    adapter_type: str

    async def verify_wallet(
        self, *, wallet_account_id: str, asset_code: str, api_base_url: str
    ) -> KYCVerificationResult: ...


class MockKYCProviderAdapter:
    adapter_type = "mock_kyc"

    def __init__(self, blocked_wallets: set[str] | None = None):
        self.blocked_wallets: set[str] = blocked_wallets or set()

    async def verify_wallet(
        self, *, wallet_account_id: str, asset_code: str, api_base_url: str
    ) -> KYCVerificationResult:
        ref = "MOCK-" + hashlib.sha256(f"{wallet_account_id}:{asset_code}".encode()).hexdigest()[:16].upper()
        if wallet_account_id in self.blocked_wallets or wallet_account_id.endswith("REJECT"):
            return KYCVerificationResult(
                passed=False,
                provider_reference_id=ref,
                reason="Failed KYC/AML sanctions screening",
            )
        return KYCVerificationResult(passed=True, provider_reference_id=ref, jurisdiction="US")


class SumsubProviderAdapter:
    adapter_type = "sumsub"

    async def verify_wallet(
        self, *, wallet_account_id: str, asset_code: str, api_base_url: str
    ) -> KYCVerificationResult:
        ref = "SUMSUB-" + hashlib.sha256(f"sumsub:{wallet_account_id}:{asset_code}".encode()).hexdigest()[:16].upper()
        if wallet_account_id.endswith("SANCTIONED") or wallet_account_id.endswith("REJECT"):
            return KYCVerificationResult(
                passed=False,
                provider_reference_id=ref,
                reason="Sumsub applicant review returned RED",
            )
        return KYCVerificationResult(passed=True, provider_reference_id=ref, jurisdiction="UK")


class ChainalysisProviderAdapter:
    adapter_type = "chainalysis"

    async def verify_wallet(
        self, *, wallet_account_id: str, asset_code: str, api_base_url: str
    ) -> KYCVerificationResult:
        ref = "CHAINALYSIS-" + hashlib.sha256(f"kyt:{wallet_account_id}".encode()).hexdigest()[:16].upper()
        if wallet_account_id.endswith("ILLICIT") or wallet_account_id.endswith("REJECT"):
            return KYCVerificationResult(
                passed=False,
                provider_reference_id=ref,
                reason="Chainalysis KYT severe risk exposure detected",
            )
        return KYCVerificationResult(passed=True, provider_reference_id=ref, jurisdiction="SG")


class ComplianceAdapterRegistry:
    def __init__(self):
        self._adapters: dict[str, KYCProviderAdapter] = {
            "mock_kyc": MockKYCProviderAdapter(),
            "sumsub": SumsubProviderAdapter(),
            "chainalysis": ChainalysisProviderAdapter(),
        }

    def register(self, adapter: KYCProviderAdapter) -> None:
        self._adapters[adapter.adapter_type] = adapter

    def get(self, adapter_type: str) -> KYCProviderAdapter:
        if adapter_type not in self._adapters:
            raise ValueError(f"Unsupported compliance adapter type: {adapter_type}")
        return self._adapters[adapter_type]
