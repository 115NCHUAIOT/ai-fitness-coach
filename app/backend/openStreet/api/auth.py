"""Shared Bearer credential for the independently deployed outdoor API."""

from hmac import compare_digest
from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from backend.openStreet.services.routes import LookupProblem


def outdoor_token_dependency(token: str):
    security = HTTPBearer(scheme_name="OutdoorsBearer", auto_error=False)
    expected = token.encode("utf-8")

    def verify(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(security)]):
        if (
            credentials is None
            or credentials.scheme.lower() != "bearer"
            or not compare_digest(credentials.credentials.encode("utf-8"), expected)
        ):
            raise LookupProblem("UNAUTHORIZED", "請提供有效的戶外服務 Token。", 401)

    return verify
