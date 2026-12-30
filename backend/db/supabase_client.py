import os
import time
import httpx
from supabase import Client, create_client

_supabase_client: Client | None = None


def get_supabase() -> Client:
    global _supabase_client
    if _supabase_client is None:
        url = os.environ["SUPABASE_URL"]
        key = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
        _supabase_client = create_client(url, key)
    return _supabase_client


def execute_with_retry(query_builder, retries: int = 3, base_delay: float = 0.25):
    """Execute a Supabase/PostgREST query builder with retry on transient ReadError/WinError 10054."""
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