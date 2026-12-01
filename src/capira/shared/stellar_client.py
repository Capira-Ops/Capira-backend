"""Stellar Ledger & RPC integration layer.

Provides a clean protocol (`StellarAdapter`) with:
- `SimulatedStellarAdapter`: deterministic in-memory Stellar ledger for local dev, demos, and
  automated tests (supports trustlines, authorization flags, balance snapshots by ledger sequence,
  clawbacks, and fault injection for retryable/non-retryable disbursement errors and compliance drift).
- `HorizonStellarAdapter`: live Horizon / Soroban RPC bridge using `stellar-sdk`.
"""

import hashlib
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol


class StellarError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class RetryableStellarError(StellarError):
    """network_congestion | sequence_number_conflict | insufficient_fee"""


class NonRetryableStellarError(StellarError):
    """trustline_closed | not_authorized"""


@dataclass(frozen=True)
class SnapshotBalance:
    holder_account_id: str
    balance: Decimal


@dataclass(frozen=True)
class LedgerSnapshotData:
    ledger_sequence: int
    rpc_node_source: str
    balances: list[SnapshotBalance]
    total_supply: Decimal


class StellarAdapter(Protocol):
    async def configure_asset_flags(
        self,
        *,
        asset_code: str,
        issuer_account_id: str,
        auth_required: bool,
        auth_revocable: bool,
        clawback_enabled: bool,
    ) -> str: ...

    async def mint_asset(
        self,
        *,
        asset_code: str,
        issuer_account_id: str,
        destination_account_id: str,
        amount: Decimal,
    ) -> str: ...

    async def execute_clawback(
        self,
        *,
        asset_code: str,
        issuer_account_id: str,
        target_account_id: str,
        amount: Decimal,
    ) -> str: ...

    async def set_trustline_authorization(
        self,
        *,
        asset_code: str,
        wallet_account_id: str,
        authorized: bool,
    ) -> str: ...

    async def get_trustline_authorization(
        self,
        *,
        asset_code: str,
        wallet_account_id: str,
    ) -> str: ...

    async def fetch_balances_snapshot(
        self,
        *,
        asset_code: str,
        rpc_node_source: str | None = None,
        target_ledger_sequence: int | None = None,
    ) -> LedgerSnapshotData: ...

    async def submit_payment(
        self,
        *,
        asset_code: str,
        destination: str,
        amount: Decimal,
        base_fee_stroops: int = 100,
        idempotency_key: str = "",
    ) -> str: ...


class SimulatedStellarAdapter:
    """Deterministic in-memory Stellar ledger engine for dev & comprehensive testing."""

    def __init__(self, rpc_url: str = "https://soroban-testnet.stellar.org"):
        self.rpc_url = rpc_url
        self._ledger_seq: int = 52_100_000
        self._tx_counter: int = 0
        # asset_code -> flags dict
        self.asset_flags: dict[str, dict[str, bool]] = {}
        # (asset_code, wallet) -> 'authorized' | 'unauthorized' | 'no_trustline'
        self.trustline_auth: dict[tuple[str, str], str] = {}
        # (asset_code, wallet) -> Decimal balance
        self.balances: dict[tuple[str, str], Decimal] = {}
        # Fault injection hooks for testing failure modes
        self.payment_failures: dict[str, list[StellarError]] = {}
        self.rpc_unavailable: bool = False
        self.submitted_payments: list[dict] = []

    def _next_tx_hash(self, salt: str) -> str:
        self._tx_counter += 1
        self._ledger_seq += 1
        raw = f"stellar-tx:{self._ledger_seq}:{self._tx_counter}:{salt}".encode()
        return hashlib.sha256(raw).hexdigest()

    async def configure_asset_flags(
        self,
        *,
        asset_code: str,
        issuer_account_id: str,
        auth_required: bool,
        auth_revocable: bool,
        clawback_enabled: bool,
    ) -> str:
        self.asset_flags[asset_code] = {
            "auth_required": auth_required,
            "auth_revocable": auth_revocable,
            "clawback_enabled": clawback_enabled,
        }
        return self._next_tx_hash(f"set_options:{asset_code}:{issuer_account_id}")

    async def mint_asset(
        self,
        *,
        asset_code: str,
        issuer_account_id: str,
        destination_account_id: str,
        amount: Decimal,
    ) -> str:
        key = (asset_code, destination_account_id)
        current = self.balances.get(key, Decimal("0"))
        self.balances[key] = current + amount
        # Ensure trustline exists when minted in simulator
        if key not in self.trustline_auth:
            self.trustline_auth[key] = "authorized"
        return self._next_tx_hash(f"mint:{asset_code}:{destination_account_id}:{amount}")

    async def execute_clawback(
        self,
        *,
        asset_code: str,
        issuer_account_id: str,
        target_account_id: str,
        amount: Decimal,
    ) -> str:
        key = (asset_code, target_account_id)
        current = self.balances.get(key, Decimal("0"))
        if current < amount:
            raise NonRetryableStellarError(
                "insufficient_balance",
                f"Target account {target_account_id} holds {current}, cannot claw back {amount}",
            )
        self.balances[key] = current - amount
        return self._next_tx_hash(f"clawback:{asset_code}:{target_account_id}:{amount}")

    async def set_trustline_authorization(
        self,
        *,
        asset_code: str,
        wallet_account_id: str,
        authorized: bool,
    ) -> str:
        key = (asset_code, wallet_account_id)
        self.trustline_auth[key] = "authorized" if authorized else "unauthorized"
        return self._next_tx_hash(f"set_trustline_flags:{asset_code}:{wallet_account_id}:{authorized}")

    async def get_trustline_authorization(
        self,
        *,
        asset_code: str,
        wallet_account_id: str,
    ) -> str:
        return self.trustline_auth.get((asset_code, wallet_account_id), "no_trustline")

    def simulate_on_chain_drift(
        self,
        *,
        asset_code: str,
        wallet_account_id: str,
        on_chain_state: str,
    ) -> None:
        """Test/demo helper to simulate out-of-band on-chain state divergence."""
        self.trustline_auth[(asset_code, wallet_account_id)] = on_chain_state

    def inject_payment_failure(self, destination: str, error: StellarError) -> None:
        """Test helper to queue a retryable or non-retryable failure for a wallet."""
        self.payment_failures.setdefault(destination, []).append(error)

    async def fetch_balances_snapshot(
        self,
        *,
        asset_code: str,
        rpc_node_source: str | None = None,
        target_ledger_sequence: int | None = None,
    ) -> LedgerSnapshotData:
        if self.rpc_unavailable:
            raise RetryableStellarError("rpc_unreachable", "Configured Stellar RPC node is unreachable")

        seq = target_ledger_sequence or self._ledger_seq
        node = rpc_node_source or self.rpc_url
        holder_rows: list[SnapshotBalance] = []
        total = Decimal("0")

        for (code, account_id), bal in sorted(self.balances.items(), key=lambda kv: kv[0][1]):
            if code == asset_code and bal > Decimal("0"):
                holder_rows.append(SnapshotBalance(holder_account_id=account_id, balance=bal))
                total += bal

        return LedgerSnapshotData(
            ledger_sequence=seq,
            rpc_node_source=node,
            balances=holder_rows,
            total_supply=total,
        )

    async def submit_payment(
        self,
        *,
        asset_code: str,
        destination: str,
        amount: Decimal,
        base_fee_stroops: int = 100,
        idempotency_key: str = "",
    ) -> str:
        queued_errors = self.payment_failures.get(destination)
        if queued_errors:
            err = queued_errors.pop(0)
            raise err

        tx_hash = self._next_tx_hash(
            f"payment:{asset_code}:{destination}:{amount}:{base_fee_stroops}:{idempotency_key}"
        )
        self.submitted_payments.append(
            {
                "asset_code": asset_code,
                "destination": destination,
                "amount": amount,
                "base_fee_stroops": base_fee_stroops,
                "idempotency_key": idempotency_key,
                "tx_hash": tx_hash,
            }
        )
        return tx_hash


class HorizonStellarAdapter:
    """Live Stellar Horizon / Soroban RPC adapter using `stellar-sdk`.

    Activated when `STELLAR_MODE=testnet` (or `mainnet`) and `STELLAR_ISSUER_SECRET_KEY` is set.
    """

    def __init__(
        self,
        *,
        horizon_url: str,
        network_passphrase: str,
        issuer_secret_key: str,
    ):
        from stellar_sdk import Keypair, Server

        self.horizon_url = horizon_url
        self.network_passphrase = network_passphrase
        self.keypair = Keypair.from_secret(issuer_secret_key)
        self.server = Server(horizon_url=horizon_url)

    def _build_and_submit(self, build_ops_fn, base_fee_stroops: int = 100) -> str:
        from stellar_sdk import TransactionBuilder
        from stellar_sdk.exceptions import BadRequestError
        from stellar_sdk.exceptions import ConnectionError as StellarConnErr

        try:
            source_account = self.server.load_account(self.keypair.public_key)
            tx_builder = TransactionBuilder(
                source_account=source_account,
                network_passphrase=self.network_passphrase,
                base_fee=base_fee_stroops,
            )
            build_ops_fn(tx_builder)
            tx = tx_builder.set_timeout(30).build()
            tx.sign(self.keypair)
            response = self.server.submit_transaction(tx)
            return str(response["hash"])
        except StellarConnErr as exc:
            raise RetryableStellarError("network_congestion", str(exc)) from exc
        except BadRequestError as exc:
            extras = getattr(exc, "extras", {}) or {}
            codes = extras.get("result_codes", {})
            op_codes = codes.get("operations", [])
            tx_code = codes.get("transaction", "")
            if "op_no_trust" in op_codes:
                raise NonRetryableStellarError("trustline_closed", str(exc)) from exc
            if "op_not_authorized" in op_codes:
                raise NonRetryableStellarError("not_authorized", str(exc)) from exc
            if tx_code == "tx_bad_seq":
                raise RetryableStellarError("sequence_number_conflict", str(exc)) from exc
            if tx_code == "tx_insufficient_fee":
                raise RetryableStellarError("insufficient_fee", str(exc)) from exc
            raise NonRetryableStellarError(tx_code or "stellar_tx_failed", str(exc)) from exc

    async def configure_asset_flags(
        self,
        *,
        asset_code: str,
        issuer_account_id: str,
        auth_required: bool,
        auth_revocable: bool,
        clawback_enabled: bool,
    ) -> str:
        import asyncio

        from stellar_sdk import AuthorizationFlag

        flags = AuthorizationFlag(0)
        if auth_required:
            flags |= AuthorizationFlag.AUTHORIZATION_REQUIRED
        if auth_revocable:
            flags |= AuthorizationFlag.AUTHORIZATION_REVOCABLE
        if clawback_enabled:
            flags |= AuthorizationFlag.AUTHORIZATION_CLAWBACK_ENABLED

        return await asyncio.to_thread(
            self._build_and_submit,
            lambda tb: tb.append_set_options_op(set_flags=flags),
        )

    async def mint_asset(
        self,
        *,
        asset_code: str,
        issuer_account_id: str,
        destination_account_id: str,
        amount: Decimal,
    ) -> str:
        import asyncio

        from stellar_sdk import Asset

        asset = Asset(asset_code, issuer_account_id)
        amt_str = format(amount.quantize(Decimal("0.0000001")), "f")
        return await asyncio.to_thread(
            self._build_and_submit,
            lambda tb: tb.append_payment_op(
                destination=destination_account_id, asset=asset, amount=amt_str
            ),
        )

    async def execute_clawback(
        self,
        *,
        asset_code: str,
        issuer_account_id: str,
        target_account_id: str,
        amount: Decimal,
    ) -> str:
        import asyncio

        from stellar_sdk import Asset

        asset = Asset(asset_code, issuer_account_id)
        amt_str = format(amount.quantize(Decimal("0.0000001")), "f")
        return await asyncio.to_thread(
            self._build_and_submit,
            lambda tb: tb.append_clawback_op(
                asset=asset, from_=target_account_id, amount=amt_str
            ),
        )

    async def set_trustline_authorization(
        self,
        *,
        asset_code: str,
        wallet_account_id: str,
        authorized: bool,
    ) -> str:
        import asyncio

        from stellar_sdk import Asset, TrustLineFlags

        asset = Asset(asset_code, self.keypair.public_key)
        set_f = TrustLineFlags.AUTHORIZED_FLAG if authorized else None
        clear_f = None if authorized else TrustLineFlags.AUTHORIZED_FLAG
        return await asyncio.to_thread(
            self._build_and_submit,
            lambda tb: tb.append_set_trust_line_flags_op(
                trustor=wallet_account_id,
                asset=asset,
                set_flags=set_f,
                clear_flags=clear_f,
            ),
        )

    async def get_trustline_authorization(
        self,
        *,
        asset_code: str,
        wallet_account_id: str,
    ) -> str:
        import asyncio

        def _fetch() -> str:
            acct = self.server.accounts().account_id(wallet_account_id).call()
            for bal in acct.get("balances", []):
                if bal.get("asset_code") == asset_code:
                    return "authorized" if bal.get("is_authorized") else "unauthorized"
            return "no_trustline"

        return await asyncio.to_thread(_fetch)

    async def fetch_balances_snapshot(
        self,
        *,
        asset_code: str,
        rpc_node_source: str | None = None,
        target_ledger_sequence: int | None = None,
    ) -> LedgerSnapshotData:
        import asyncio

        from stellar_sdk import Asset

        def _fetch() -> LedgerSnapshotData:
            latest_ledger = self.server.ledgers().order(desc=True).limit(1).call()
            seq = target_ledger_sequence or int(latest_ledger["_embedded"]["records"][0]["sequence"])
            asset = Asset(asset_code, self.keypair.public_key)
            records = (
                self.server.accounts().for_asset(asset).limit(200).call()["_embedded"]["records"]
            )
            balances: list[SnapshotBalance] = []
            total = Decimal("0")
            for acct in records:
                for b in acct.get("balances", []):
                    if (
                        b.get("asset_code") == asset_code
                        and b.get("asset_issuer") == self.keypair.public_key
                    ):
                        val = Decimal(b["balance"])
                        if val > Decimal("0"):
                            balances.append(
                                SnapshotBalance(holder_account_id=acct["id"], balance=val)
                            )
                            total += val
            return LedgerSnapshotData(
                ledger_sequence=seq,
                rpc_node_source=rpc_node_source or self.horizon_url,
                balances=sorted(balances, key=lambda x: x.holder_account_id),
                total_supply=total,
            )

        return await asyncio.to_thread(_fetch)

    async def submit_payment(
        self,
        *,
        asset_code: str,
        destination: str,
        amount: Decimal,
        base_fee_stroops: int = 100,
        idempotency_key: str = "",
    ) -> str:
        import asyncio

        from stellar_sdk import Asset

        asset = Asset(asset_code, self.keypair.public_key)
        amt_str = format(amount.quantize(Decimal("0.0000001")), "f")
        memo_hash = bytes.fromhex(idempotency_key[:64]) if len(idempotency_key) == 64 else None

        def _ops(tb):
            tb.append_payment_op(destination=destination, asset=asset, amount=amt_str)
            if memo_hash:
                tb.add_hash_memo(memo_hash)

        return await asyncio.to_thread(self._build_and_submit, _ops, base_fee_stroops)
