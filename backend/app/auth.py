from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import jwt
from fastapi import HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient
from jwt.exceptions import PyJWKClientConnectionError

from app.config import Settings

bearer_scheme = HTTPBearer(auto_error=False)


@lru_cache(maxsize=16)
def _jwks_client(url: str) -> PyJWKClient:
    return PyJWKClient(url, cache_keys=True)


@dataclass(frozen=True)
class Actor:
    subject: str
    display_name: str | None = None


async def get_actor(
    request: Request,
) -> Actor:
    credentials: HTTPAuthorizationCredentials | None = await bearer_scheme(request)
    settings: Settings = request.app.state.settings
    if not settings.auth_required:
        return Actor(subject=settings.development_actor, display_name="Development user")

    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=401, detail="Bearer authentication is required")
    if not settings.oidc_issuer or not settings.oidc_audience or not settings.oidc_jwks_url:
        raise HTTPException(status_code=503, detail="OIDC authentication is not configured")

    try:
        key_client = _jwks_client(settings.oidc_jwks_url)
        signing_key = key_client.get_signing_key_from_jwt(credentials.credentials)
        claims = jwt.decode(
            credentials.credentials,
            signing_key.key,
            algorithms=["RS256", "ES256"],
            audience=settings.oidc_audience,
            issuer=settings.oidc_issuer,
            options={"require": ["exp", "iat", "iss", "sub", "aud"]},
        )
    except PyJWKClientConnectionError as exc:
        raise HTTPException(
            status_code=503,
            detail="OIDC signing keys are temporarily unavailable",
        ) from exc
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=401, detail="Invalid bearer token") from exc

    return Actor(
        subject=str(claims["sub"]),
        display_name=claims.get("name") or claims.get("preferred_username"),
    )
