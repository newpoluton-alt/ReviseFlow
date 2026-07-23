from __future__ import annotations


class ServiceError(Exception):
    def __init__(self, message: str, *, status_code: int = 400, code: str = "bad_request") -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code


class NotFoundError(ServiceError):
    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=404, code="not_found")


class ConflictError(ServiceError):
    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=409, code="conflict")
