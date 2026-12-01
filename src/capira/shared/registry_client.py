"""Soroban Registry Client matching CapiraRegistryContract (Technical PRD Section 9)."""

import hashlib
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol


@dataclass(frozen=True)
class OnChainCommitment:
    asset_code: str
    corporate_action_id: uuid.UUID
    snapshot_ledger_sequence: int
    total_distributed_hash: str  # 64-char hex (BytesN<32>)
    committed_at: int
    contract_id: str
    tx_hash: str


class SorobanRegistryClient(Protocol):
    async def commit_distribution(
        self,
        *,
        asset_code: str,
        corporate_action_id: uuid.UUID,
        snapshot_ledger_sequence: int,
        total_distributed_hash: str,
    ) -> OnChainCommitment: ...

    async def get_commitment(self, corporate_action_id: uuid.UUID) -> OnChainCommitment | None: ...

    async def verify_commitment(
        self, corporate_action_id: uuid.UUID, provided_hash: str
    ) -> bool: ...


class SimulatedSorobanRegistryClient:
    """In-memory mirror of CapiraRegistryContract for local dev & integration tests."""

    def __init__(self, contract_id: str):
        self.contract_id = contract_id
        self._commitments: dict[uuid.UUID, OnChainCommitment] = {}

    async def commit_distribution(
        self,
        *,
        asset_code: str,
        corporate_action_id: uuid.UUID,
        snapshot_ledger_sequence: int,
        total_distributed_hash: str,
    ) -> OnChainCommitment:
        if corporate_action_id in self._commitments:
            return self._commitments[corporate_action_id]

        committed_at = int(datetime.now(timezone.utc).timestamp())
        tx_hash = hashlib.sha256(
            f"soroban:{self.contract_id}:{corporate_action_id}:{total_distributed_hash}".encode()
        ).hexdigest()

        commitment = OnChainCommitment(
            asset_code=asset_code,
            corporate_action_id=corporate_action_id,
            snapshot_ledger_sequence=snapshot_ledger_sequence,
            total_distributed_hash=total_distributed_hash,
            committed_at=committed_at,
            contract_id=self.contract_id,
            tx_hash=tx_hash,
        )
        self._commitments[corporate_action_id] = commitment
        return commitment

    async def get_commitment(self, corporate_action_id: uuid.UUID) -> OnChainCommitment | None:
        return self._commitments.get(corporate_action_id)

    async def verify_commitment(self, corporate_action_id: uuid.UUID, provided_hash: str) -> bool:
        existing = self._commitments.get(corporate_action_id)
        if existing is None:
            return False
        return existing.total_distributed_hash == provided_hash
