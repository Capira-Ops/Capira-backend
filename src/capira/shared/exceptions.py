"""Domain exception hierarchy mapped to clean HTTP error responses."""


class CapiraError(Exception):
    status_code: int = 400
    error_code: str = "capira_error"

    def __init__(self, message: str, *, details: dict | None = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}


class NotFoundError(CapiraError):
    status_code = 404
    error_code = "not_found"


class ConflictError(CapiraError):
    status_code = 409
    error_code = "conflict"


class InvalidStateTransitionError(CapiraError):
    status_code = 422
    error_code = "invalid_state_transition"


class ValidationError(CapiraError):
    status_code = 422
    error_code = "validation_error"


class ComplianceBlockedError(CapiraError):
    status_code = 403
    error_code = "compliance_blocked"


class ExternalServiceError(CapiraError):
    status_code = 503
    error_code = "external_service_error"
