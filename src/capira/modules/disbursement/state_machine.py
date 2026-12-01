"""State machine & deterministic idempotency key helpers for Module 4."""

import hashlib
import uuid

from capira.shared.exceptions import InvalidStateTransitionError
from capira.shared.stellar_client import NonRetryableStellarError, StellarError

PAYMENT_TRANSITIONS: dict[str, set[str]] = {
    "queued": {"submitted", "dead_letter"},
    "submitted": {"confirmed", "failed", "retry_scheduled", "dead_letter"},
    "failed": {"retry_scheduled", "dead_letter"},
    "retry_scheduled": {"submitted", "dead_letter"},
    "confirmed": set(),
    "dead_letter": set(),
}

NON_RETRYABLE_REASONS = {"trustline_closed", "not_authorized"}
RETRYABLE_REASONS = {"network_congestion", "sequence_number_conflict", "insufficient_fee"}


def compute_payment_idempotency_key(disbursement_run_id: uuid.UUID, holder_account_id: str) -> str:
    """Deterministic SHA-256 hash of (disbursement_run_id, holder_account_id)."""
    raw = f"{disbursement_run_id}:{holder_account_id}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def validate_payment_transition(current_state: str, target_state: str) -> None:
    allowed = PAYMENT_TRANSITIONS.get(current_state, set())
    if target_state not in allowed:
        raise InvalidStateTransitionError(
            f"Payment instruction transition '{current_state}' -> '{target_state}' is not permitted",
            details={"from_state": current_state, "to_state": target_state},
        )


def classify_non_retryable_reason(err: StellarError) -> str:
    if err.code in NON_RETRYABLE_REASONS:
        return err.code
    if isinstance(err, NonRetryableStellarError):
        return err.code[:48]
    return "max_retries_exceeded"
