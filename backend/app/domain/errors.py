class DomainError(Exception):
    """A business-rule violation. `code` is stable for clients; `message` is safe to show to users."""

    def __init__(self, code: str, message: str, status: int = 409):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


class NotFound(DomainError):
    def __init__(self, what: str, ident: object):
        super().__init__("not_found", f"{what} {ident} was not found", 404)
