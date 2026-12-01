"""Explicit, validated state machines for Asset Lifecycle and Clawback Governance."""

from capira.shared.exceptions import InvalidStateTransitionError

ASSET_TRANSITIONS: dict[str, set[str]] = {
    "draft": {"active"},
    "active": {"frozen", "matured"},
    "frozen": {"active"},
    "matured": set(),
}

CLAWBACK_TRANSITIONS: dict[str, set[str]] = {
    "pending_approval": {"approved", "rejected", "expired"},
    "approved": {"executed"},
    "rejected": set(),
    "executed": set(),
    "expired": set(),
}


def validate_asset_transition(current_state: str, target_state: str) -> None:
    allowed = ASSET_TRANSITIONS.get(current_state, set())
    if target_state not in allowed:
        raise InvalidStateTransitionError(
            f"Asset transition '{current_state}' -> '{target_state}' is not permitted",
            details={"from_state": current_state, "to_state": target_state, "allowed": sorted(allowed)},
        )


def validate_clawback_transition(current_state: str, target_state: str) -> None:
    allowed = CLAWBACK_TRANSITIONS.get(current_state, set())
    if target_state not in allowed:
        raise InvalidStateTransitionError(
            f"Clawback transition '{current_state}' -> '{target_state}' is not permitted",
            details={"from_state": current_state, "to_state": target_state, "allowed": sorted(allowed)},
        )
