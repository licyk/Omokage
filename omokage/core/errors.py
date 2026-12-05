"""Common HTTP and command-line error categories."""

from http import HTTPStatus


class DomainError(ValueError):
    def __init__(self, code: str, status: int, message: str) -> None:
        super().__init__(message)
        self.code, self.status = code, status


def exit_status(status: int) -> int:
    return {400: 2, 401: 4, 403: 4, 404: 2, 409: 3, 422: 2, 408: 5, 504: 5}.get(status, 1)


def problem(status: int, message: str, detail: object = None, code: str = "") -> dict:
    return {"code": code or HTTPStatus(status).name.lower(), "message": message, "detail": message if detail is None else detail, "exit_code": exit_status(status)}
