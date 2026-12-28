from dataclasses import dataclass
import time
import httpx
import jwt
from jwt import PyJWKClient
from fastapi import Header, HTTPException, status
from app.config import settings
from app.db import sb_insert, sb_patch, sb_select


@dataclass
class CurrentUser:
    id: str
    clerk_user_id: str
    email: str | None
    full_name: str | None


_jwks_client: PyJWKClient | None = None
_jwks_issuer: str | None = None
_last_profile_sync: dict[str, float] = {}


def _get_jwks_client(issuer: str) -> PyJWKClient:
    global _jwks_client, _jwks_issuer
    jwks_url = f"{issuer.rstrip('/')}/.well-known/jwks.json"
    if _jwks_client is None or _jwks_issuer != issuer:
        _jwks_client = PyJWKClient(jwks_url, cache_keys=True)
        _jwks_issuer = issuer
    return _jwks_client


def _decode_clerk_jwt(token: str) -> dict:
    try:
        unverified = jwt.decode(token, options={"verify_signature": False})
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Malformed token") from exc

    issuer = unverified.get("iss")
    if not issuer:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing token issuer")

    try:
        signing_key = _get_jwks_client(issuer).get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            issuer=issuer,
            options={"verify_aud": False},
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired Clerk token") from exc

    sub = claims.get("sub")
    if not sub or not str(sub).startswith("user_"):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid subject claim")
    return claims


async def _fetch_clerk_profile(clerk_user_id: str) -> dict | None:
    if not settings.clerk_secret_key:
        return None
    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.get(
            f"https://api.clerk.com/v1/users/{clerk_user_id}",
            headers={"Authorization": f"Bearer {settings.clerk_secret_key}"},
        )
        if r.status_code == 404:
            return None
        if r.status_code >= 400:
            return None
        return r.json()


async def get_current_user(
    authorization: str | None = Header(default=None, alias="Authorization"),
    x_clerk_user_id: str | None = Header(default=None, alias="X-Clerk-User-Id"),
) -> CurrentUser:
    claims: dict | None = None
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()
        claims = _decode_clerk_jwt(token)
        clerk_user_id = str(claims["sub"])
    elif getattr(settings, "allow_dev_header_auth", False) and x_clerk_user_id:
        # Local dev only; disable in production
        if not x_clerk_user_id.startswith("user_"):
            raise HTTPException(status_code=401, detail="Invalid X-Clerk-User-Id")
        clerk_user_id = x_clerk_user_id
    else:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Authorization Bearer token",
        )

    rows = await sb_select(
        "users",
        {
            "clerk_user_id": f"eq.{clerk_user_id}",
            "select": "id,clerk_user_id,email,full_name",
            "limit": "1",
        },
    )

    now = time.time()
    email = claims.get("email") if claims else None
    full_name = claims.get("name") if claims else None

    if rows:
        row = rows[0]
        # Throttled background touch + optional profile refresh every 15m
        if now - _last_profile_sync.get(clerk_user_id, 0) > 900:
            _last_profile_sync[clerk_user_id] = now
            profile = await _fetch_clerk_profile(clerk_user_id)
            patch: dict = {"last_seen_at": "now()"}
            if profile:
                emails = profile.get("email_addresses") or []
                primary_id = profile.get("primary_email_address_id")
                primary = next((e for e in emails if e.get("id") == primary_id), None) or (
                    emails[0] if emails else None
                )
                if primary and primary.get("email_address"):
                    email = primary["email_address"]
                    patch["email"] = email
                parts = [profile.get("first_name") or "", profile.get("last_name") or ""]
                name = " ".join(p for p in parts if p).strip() or profile.get("username")
                if name:
                    full_name = name
                    patch["full_name"] = name
                if profile.get("image_url"):
                    patch["avatar_url"] = profile["image_url"]
            await sb_patch("users", {"id": f"eq.{row['id']}"}, patch)

        return CurrentUser(
            id=row["id"],
            clerk_user_id=row["clerk_user_id"],
            email=email or row.get("email"),
            full_name=full_name or row.get("full_name"),
        )

    # User authenticated via Clerk but missing in public.users -> verify & provision JIT
    profile = await _fetch_clerk_profile(clerk_user_id)
    if settings.clerk_secret_key and profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Clerk user not found",
        )

    avatar_url = None
    if profile:
        emails = profile.get("email_addresses") or []
        primary_id = profile.get("primary_email_address_id")
        primary = next((e for e in emails if e.get("id") == primary_id), None) or (
            emails[0] if emails else None
        )
        email = primary.get("email_address") if primary else email
        parts = [profile.get("first_name") or "", profile.get("last_name") or ""]
        full_name = " ".join(p for p in parts if p).strip() or profile.get("username") or full_name
        avatar_url = profile.get("image_url")

    created = await sb_insert(
        "users",
        {
            "clerk_user_id": clerk_user_id,
            "email": email,
            "full_name": full_name,
            "avatar_url": avatar_url,
        },
        upsert=True,
        on_conflict="clerk_user_id",
    )
    row = created[0]
    _last_profile_sync[clerk_user_id] = now
    return CurrentUser(
        id=row["id"],
        clerk_user_id=row["clerk_user_id"],
        email=row.get("email"),
        full_name=row.get("full_name"),
    )