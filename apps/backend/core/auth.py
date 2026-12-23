"""Authentication and identity resolution dependencies."""

from datetime import datetime, timedelta, timezone
from functools import lru_cache
import os
from typing import Annotated, Any

from fastapi import Depends, Header, HTTPException, Request, status
import jwt
from jwt import PyJWKClient
from pydantic import BaseModel

from core.settings import Settings, settings

# Default deterministic owner ID for local development and single-user mode
DEFAULT_OWNER_ID = "owner_local_default"


def _resolve_settings(request: Request | None) -> Settings:
    if request is not None:
        app_settings = getattr(request.app.state, "settings", None)
        if isinstance(app_settings, Settings):
            return app_settings
    return settings


@lru_cache(maxsize=8)
def _get_cf_jwk_client(certs_url: str) -> PyJWKClient:
    return PyJWKClient(certs_url, cache_jwk_set=True, lifespan=3600)


def _get_cf_signing_key(token: str, team_domain: str) -> Any:
    certs_url = f"{team_domain}/cdn-cgi/access/certs"
    return _get_cf_jwk_client(certs_url).get_signing_key_from_jwt(token).key


def _verify_cloudflare_access_token(token: str, app_settings: Settings) -> str:
    team_domain = app_settings.normalized_cf_access_team_domain()
    audience = app_settings.cf_access_audience.strip()
    if not team_domain or not audience:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Cloudflare Access authentication is not configured",
        )
    try:
        signing_key = _get_cf_signing_key(token, team_domain)
        payload = jwt.decode(
            token,
            key=signing_key,
            algorithms=["RS256"],
            audience=audience,
            issuer=team_domain,
            options={"verify_aud": True, "verify_iss": True, "verify_exp": True},
        )
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Cloudflare Access token has expired",
        )
    except jwt.InvalidTokenError as err:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid Cloudflare Access token: {err}",
        )
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unable to verify Cloudflare Access token",
        )

    sub = payload.get("sub")
    if sub and str(sub).strip():
        return str(sub).strip()
    email = payload.get("email")
    if email and str(email).strip():
        return str(email).strip().lower()
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Cloudflare Access token missing required identity claim",
    )


def create_access_token(
    subject: str,
    expires_delta: timedelta | None = None,
    extra_claims: dict[str, Any] | None = None,
    secret: str | None = None,
    algorithm: str | None = None,
    audience: str | None = None,
    issuer: str | None = None,
) -> str:
    """Generate a signed JWT token with sub and expiration."""
    now = datetime.now(timezone.utc)
    delta = expires_delta if expires_delta is not None else timedelta(hours=1)
    payload: dict[str, Any] = {
        "sub": str(subject),
        "iat": int(now.timestamp()),
        "exp": int((now + delta).timestamp()),
    }
    aud = audience if audience is not None else settings.jwt_audience
    iss = issuer if issuer is not None else settings.jwt_issuer
    if aud:
        payload["aud"] = aud
    if iss:
        payload["iss"] = iss
    if extra_claims:
        payload.update(extra_claims)

    key = secret or settings.jwt_secret
    alg = algorithm or settings.jwt_algorithm
    return jwt.encode(payload, key=key, algorithm=alg)


def get_current_owner_id(
    request: Request,
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
    cf_access_jwt_assertion: Annotated[str | None, Header(alias="Cf-Access-Jwt-Assertion")] = None,
    x_owner_id: Annotated[str | None, Header(alias="X-Owner-Id")] = None,
) -> str:
    """Resolve the current active owner identifier.

    - In AUTH_MODE="cloudflare_access", strictly validates Cf-Access-Jwt-Assertion
      against Cloudflare Access JWKS and extracts sub (or email).
    - If Authorization: Bearer <token> is provided, validates the JWT and extracts sub.
    - If no Authorization header is provided:
        - In AUTH_MODE="jwt", raises 401 Unauthorized.
        - In AUTH_MODE="local", allows overriding via X-Owner-Id (for isolation tests)
          or defaults to DEFAULT_OWNER_ID.
    """
    app_settings = _resolve_settings(request)
    active_auth_mode = app_settings.auth_mode

    if active_auth_mode not in {"local", "jwt", "cloudflare_access"}:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication mode is not configured",
        )

    if active_auth_mode == "cloudflare_access":
        if not cf_access_jwt_assertion or not cf_access_jwt_assertion.strip():
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Missing required Cf-Access-Jwt-Assertion header",
            )
        return _verify_cloudflare_access_token(cf_access_jwt_assertion.strip(), app_settings)

    if authorization and authorization.strip():
        parts = authorization.strip().split()
        if len(parts) != 2 or parts[0].lower() != "bearer":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid Authorization header format. Expected 'Bearer <token>'",
                headers={"WWW-Authenticate": "Bearer"},
            )
        token = parts[1]
        try:
            decode_options = {
                "verify_aud": bool(app_settings.jwt_audience),
                "verify_iss": bool(app_settings.jwt_issuer),
            }
            payload = jwt.decode(
                token,
                key=app_settings.jwt_secret,
                algorithms=[app_settings.jwt_algorithm],
                audience=app_settings.jwt_audience,
                issuer=app_settings.jwt_issuer,
                options=decode_options,  # pyright: ignore[reportArgumentType]
            )
        except jwt.ExpiredSignatureError:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication token has expired",
                headers={"WWW-Authenticate": "Bearer"},
            )
        except jwt.InvalidTokenError as err:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=f"Invalid authentication token: {err}",
                headers={"WWW-Authenticate": "Bearer"},
            )

        sub = payload.get("sub")
        if not sub or not str(sub).strip():
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication token missing required 'sub' claim",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return str(sub).strip()

    # No Authorization header provided
    if active_auth_mode == "jwt":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing required Authorization bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if x_owner_id and x_owner_id.strip():
        return x_owner_id.strip()
    return os.getenv("DEFAULT_OWNER_ID", DEFAULT_OWNER_ID)


class UserProfile(BaseModel):
    owner_id: str
    auth_mode: str
    authenticated: bool


def get_current_user_profile(
    request: Request,
    owner_id: Annotated[str, Depends(get_current_owner_id)],
) -> UserProfile:
    """Return identity and authentication state of the current caller."""
    app_settings = _resolve_settings(request)
    active_auth_mode = app_settings.auth_mode
    is_authenticated = active_auth_mode in {"jwt", "cloudflare_access"} or owner_id != DEFAULT_OWNER_ID
    return UserProfile(
        owner_id=owner_id,
        auth_mode=active_auth_mode,
        authenticated=is_authenticated,
    )
