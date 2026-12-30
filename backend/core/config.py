import os
import time
from typing import Any
import httpx
from dotenv import load_dotenv
from supabase import Client, create_client

load_dotenv()

SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip()
SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
CLERK_JWKS_URL = os.getenv("CLERK_JWKS_URL", "").strip()
CLERK_ISSUER = os.getenv("CLERK_ISSUER", "").strip()

if not SUPABASE_URL or not SUPABASE_SERVICE_ROLE_KEY:
    raise RuntimeError("Missing SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY in environment")

supabase: Client = create_client(SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY)

# Tune underlying postgrest httpx client timeouts so transient TLS handshakes don't immediately explode
try:
    _timeout = httpx.Timeout(connect=20.0, read=30.0, write=30.0, pool=20.0)
    supabase.postgrest.session.timeout = _timeout
except Exception:
    pass


def execute_with_retry(query_builder: Any, retries: int = 4, base_delay: float = 0.4) -> Any:
    last_exc: Exception | None = None
    for attempt in range(retries):
        try:
            return query_builder.execute()
        except (
            httpx.ConnectTimeout,
            httpx.ReadTimeout,
            httpx.ConnectError,
            httpx.ReadError,
            httpx.RemoteProtocolError,
            ssl.SSLError if "ssl" in globals() else OSError,
        ) as exc:
            last_exc = exc
            if attempt == retries - 1:
                raise
            time.sleep(base_delay * (2**attempt))
    if last_exc:
        raise last_exc
    raise RuntimeError("Supabase query failed without exception")


def ensure_user_in_db(clerk_user: dict[str, Any]) -> dict[str, Any]:
    clerk_id = str(clerk_user.get("sub") or clerk_user.get("user_id") or "").strip()
    if not clerk_id:
        raise ValueError("Missing Clerk subject (sub)")

    email = (
        clerk_user.get("email")
        or clerk_user.get("primary_email")
        or f"{clerk_id}@clerk.local"
    )
    full_name = (
        clerk_user.get("name")
        or clerk_user.get("full_name")
        or clerk_user.get("username")
        or "Trader"
    )

    existing = execute_with_retry(
        supabase.table("users")
        .select("*")
        .eq("clerk_id", clerk_id)
        .limit(1)
    )
    if existing.data:
        return existing.data[0]

    inserted = execute_with_retry(
        supabase.table("users").insert(
            {
                "clerk_id": clerk_id,
                "email": email,
                "full_name": full_name,
            }
        )
    )
    if inserted.data:
        return inserted.data[0]

    # Race-condition fallback if another request inserted concurrently
    retry_existing = execute_with_retry(
        supabase.table("users")
        .select("*")
        .eq("clerk_id", clerk_id)
        .limit(1)
    )
    if retry_existing.data:
        return retry_existing.data[0]

    raise RuntimeError("Failed to ensure user in database")