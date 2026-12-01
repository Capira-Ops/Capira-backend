"""State machine for Corporate Action Events (Technical PRD Section 5.3)."""

from capira.shared.exceptions import InvalidStateTransitionError

CORPORATE_ACTION_TRANSITIONS: dict[str, set[str]] = {
    "scheduled": {"snapshot_in_progress"},
    "snapshot_in_progress": {"snapshot_complete", "snapshot_failed"},
    "snapshot_failed": {"snapshot_in_progress"},
    "snapshot_complete": {"calculated"},
    "calculated": {"snapshot_complete", "finalized"},  # reversible before finalization
    "finalized": {"paid"},
    "paid": set(),
}


def validate_corporate_action_transition(current_state: str, target_state: str) -> None:
    allowed = CORPORATE_ACTION_TRANSITIONS.get(current_state, set())
    if target_state not in allowed:
        raise InvalidStateTransitionError(
            f"Corporate action transition '{current_state}' -> '{target_state}' is not permitted",
            details={"from_state": current_state, "to_state": target_state, "allowed": sorted(allowed)},
        )
