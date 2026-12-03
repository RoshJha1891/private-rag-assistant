import time
from dataclasses import dataclass
from typing import Optional

import jwt
from jwt import PyJWKClient
import requests
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from backend.config import (
    REQUIRE_AUTH,
    SUPABASE_ANON_KEY,
    SUPABASE_JWT_SECRET,
    SUPABASE_URL,
)

security_scheme = HTTPBearer(auto_error=False)
_jwk_client: Optional[PyJWKClient] = None
_token_cache: dict[str, tuple[str, Optional[str], float]] = {}
_TOKEN_CACHE_TTL_SECONDS = 300


@dataclass(frozen=True)
class AuthenticatedUser:
    """Represents the authenticated caller or local fallback workspace."""
    user_id: str
    email: Optional[str] = None
    is_authenticated: bool = False


def is_auth_enforced() -> bool:
    """Auth is enforced when explicitly required or when Supabase is configured."""
    return bool(REQUIRE_AUTH or (SUPABASE_URL and SUPABASE_ANON_KEY))


def _get_jwk_client() -> Optional[PyJWKClient]:
    global _jwk_client
    if not SUPABASE_URL:
        return None
    if _jwk_client is None:
        jwks_url = f"{SUPABASE_URL.rstrip('/')}/auth/v1/.well-known/jwks.json"
        _jwk_client = PyJWKClient(jwks_url, cache_keys=True)
    return _jwk_client


def verify_supabase_token(token: str) -> AuthenticatedUser:
    """
    Verify a Supabase JWT via:
    1. Configured HS256 secret (SUPABASE_JWT_SECRET)
    2. Supabase JWKS endpoint (RS256/ES256)
    3. Supabase /auth/v1/user introspection fallback
    """
    cached = _token_cache.get(token)
    if cached and cached[2] > time.time():
        return AuthenticatedUser(user_id=cached[0], email=cached[1], is_authenticated=True)

    # 1. Try symmetric HS256 secret if configured
    if SUPABASE_JWT_SECRET:
        try:
            payload = jwt.decode(
                token,
                SUPABASE_JWT_SECRET,
                algorithms=["HS256"],
                options={"verify_aud": False},
            )
            user_id = payload.get("sub")
            if user_id:
                email = payload.get("email")
                _token_cache[token] = (user_id, email, time.time() + _TOKEN_CACHE_TTL_SECONDS)
                return AuthenticatedUser(user_id=user_id, email=email, is_authenticated=True)
        except jwt.PyJWTError:
            pass

    # 2. Try Supabase JWKS (asymmetric keys)
    jwk_client = _get_jwk_client()
    if jwk_client is not None:
        try:
            signing_key = jwk_client.get_signing_key_from_jwt(token)
            payload = jwt.decode(
                token,
                signing_key.key,
                algorithms=["RS256", "ES256"],
                options={"verify_aud": False},
            )
            user_id = payload.get("sub")
            if user_id:
                email = payload.get("email")
                _token_cache[token] = (user_id, email, time.time() + _TOKEN_CACHE_TTL_SECONDS)
                return AuthenticatedUser(user_id=user_id, email=email, is_authenticated=True)
        except Exception:
            pass

    # 3. Fallback to Supabase /auth/v1/user validation
    if SUPABASE_URL and SUPABASE_ANON_KEY:
        try:
            resp = requests.get(
                f"{SUPABASE_URL.rstrip('/')}/auth/v1/user",
                headers={
                    "Authorization": f"Bearer {token}",
                    "apikey": SUPABASE_ANON_KEY,
                },
                timeout=10,
            )
            if resp.status_code == 200:
                user_data = resp.json()
                user_id = user_data.get("id")
                if user_id:
                    email = user_data.get("email")
                    _token_cache[token] = (user_id, email, time.time() + _TOKEN_CACHE_TTL_SECONDS)
                    return AuthenticatedUser(user_id=user_id, email=email, is_authenticated=True)
        except requests.RequestException:
            pass

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired authentication token.",
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security_scheme),
) -> AuthenticatedUser:
    """
    FastAPI dependency resolving the current user.
    - When Supabase auth / REQUIRE_AUTH is enabled, requires a valid Bearer JWT.
    - Otherwise falls back to a shared 'local' workspace (while still honoring a valid Bearer token if sent).
    """
    if credentials and credentials.credentials:
        return verify_supabase_token(credentials.credentials)

    if is_auth_enforced():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Please sign in.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return AuthenticatedUser(user_id="local", email=None, is_authenticated=False)
