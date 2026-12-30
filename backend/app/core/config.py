import os
import time
from typing import Any

import httpx
import jwt
from dotenv import load_dotenv
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient
from supabase import Client, create_client

load_dotenv()

SUPABASE_URL = os.getenv("SUPABASE_URL", "")
SUPABASE_SECRET_KEY = os.getenv("SUPABASE_SECRET_KEY", "")
SUPABASE_JWKS_URL = os.getenv("SUPABASE_JWKS_URL", "")
CLERK_JWKS_URL = os.getenv("CLERK_JWKS_URL", SUPABASE_JWKS_URL)

if not SUPABASE_URL or not SUPABASE_SECRET_KEY:
    raise RuntimeError("Missing SUPABASE_URL or SUPABASE_SECRET_KEY in .env")

supabase: Client = create_client(SUPABASE_URL, SUPABASE_SECRET_KEY)

ALLOWED_ORIGINS = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]
EXTENSION_ORIGIN_REGEX = r"^chrome-extension://.*$"

bearer_scheme = HTTPBearer(auto_error=False)
_jwks_client: PyJWKClient | None = None


def execute_with_retry(query_builder: Any, retries: int = 3, base_delay: float = 0.25) -> Any:
    """Retry Supabase/PostgREST calls on transient Windows socket resets."""
    last_exc: Exception | None = None
    for attempt in range(retries):
        try:
            return query_builder.execute()
        except (httpx.ReadError, httpx.ConnectError, httpx.RemoteProtocolError) as exc:
            last_exc = exc
            if attempt == retries - 1:
                raise
            time.sleep(base_delay * (2**attempt))
    if last_exc:
        raise last_exc


def _get_jwks_client() -> PyJWKClient:
    global _jwks_client
    if not CLERK_JWKS_URL:
        raise HTTPException(status_code=500, detail="Missing CLERK_JWKS_URL / SUPABASE_JWKS_URL")
    if _jwks_client is None:
        _jwks_client = PyJWKClient(CLERK_JWKS_URL)
    return _jwks_client


def get_current_clerk_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> dict[str, Any]:
    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=401, detail="Missing Bearer token")
    try:
        signing_key = _get_jwks_client().get_signing_key_from_jwt(credentials.credentials)
        payload = jwt.decode(
            credentials.credentials,
            signing_key.key,
            algorithms=["RS256", "ES256"],
            options={"verify_aud": False},
        )
    except Exception as exc:
        raise HTTPException(status_code=401, detail=f"Invalid Clerk token: {exc}") from exc

    if not payload.get("sub"):
        raise HTTPException(status_code=401, detail="Token missing sub claim")
    return payload


def ensure_user_in_db(clerk_user: dict[str, Any]) -> dict[str, Any]:
    clerk_user_id = clerk_user["sub"]
    existing = execute_with_retry(
        supabase.table("users")
        .select("*")
        .eq("clerk_user_id", clerk_user_id)
        .limit(1)
    )
    if existing.data:
        return existing.data[0]

    payload: dict[str, Any] = {"clerk_user_id": clerk_user_id}
    for col, key in (("email", "email"), ("full_name", "name"), ("avatar_url", "picture")):
        if clerk_user.get(key):
            payload[col] = clerk_user[key]

    res = execute_with_retry(supabase.table("users").insert(payload))
    if not res.data:
        raise HTTPException(status_code=500, detail="Failed to insert user into public.users")
    return res.data[0]