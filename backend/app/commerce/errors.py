"""One error type for cart, checkout and order rules. `code` is stable for clients."""

from typing import Any


class CommerceError(Exception):
    def __init__(self, code: str, message: str, status: int = 409, **details: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.details = details

    def body(self) -> dict[str, Any]:
        return {"code": self.code, "detail": self.message, **self.details}
