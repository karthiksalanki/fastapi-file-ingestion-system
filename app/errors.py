"""Domain errors. Each carries the HTTP status and code the API returns."""


class AppError(Exception):
    status_code = 500
    code = "internal_error"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class NotFoundError(AppError):
    status_code = 404
    code = "not_found"


class ConflictError(AppError):
    status_code = 409
    code = "conflict"


class StorageError(AppError):
    status_code = 502
    code = "storage_error"


class RenderError(AppError):
    status_code = 502
    code = "render_error"
