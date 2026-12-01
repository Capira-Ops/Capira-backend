"""Wallet Approval state machine (Technical PRD Section 4.3)."""

from capira.shared.exceptions import InvalidStateTransitionError

WALLET_TRANSITIONS: dict[str, set[str]] = {
    "pending": {"verified", "rejected"},
    "verified": {"authorized_on_chain", "restricted"},
    "authorized_on_chain": {"restricted"},
    "restricted": {"pending", "verified"},  # Requires re-verification, never a direct status flip
    "rejected": {"pending"},
}


def validate_wallet_transition(current_state: str, target_state: str) -> None:
    allowed = WALLET_TRANSITIONS.get(current_state, set())
    if target_state not in allowed:
        raise InvalidStateTransitionError(
            f"Wallet approval transition '{current_state}' -> '{target_state}' is not permitted",
            details={"from_state": current_state, "to_state": target_state, "allowed": sorted(allowed)},
        )
