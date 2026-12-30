from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.db.supabase_client import execute_with_retry, get_supabase
from app.deps.auth import get_current_user

router = APIRouter(tags=["entities"])


class EntityCreate(BaseModel):
    name: str | None = None
    provider_name: str | None = None
    title: str | None = None
    category: str | None = "prop_firm"


class EntityUpdate(BaseModel):
    name: str | None = None
    provider_name: str | None = None
    title: str | None = None


def _table_for(resource: str) -> tuple[str, str]:
    mapping = {
        "accounts": ("trading_accounts", "name"),
        "competitions": ("competitions", "name"),
        "copy-streams": ("copy_streams", "provider_name"),
    }
    if resource not in mapping:
        raise HTTPException(status_code=404, detail="Unknown resource")
    return mapping[resource]


@router.get("/{resource}")
def list_entities(resource: str, current_user: dict = Depends(get_current_user)):
    table, _ = _table_for(resource)
    supabase = get_supabase()
    res = execute_with_retry(
        supabase.table(table).select("*").eq("user_id", current_user["id"])
    )
    return res.data or []


@router.post("/{resource}")
def create_entity(
    resource: str,
    payload: EntityCreate,
    current_user: dict = Depends(get_current_user),
):
    table, name_col = _table_for(resource)
    label = (payload.name or payload.provider_name or payload.title or "").strip()
    if not label:
        raise HTTPException(status_code=400, detail="Name is required")

    row: dict = {"user_id": current_user["id"], name_col: label}
    if resource == "accounts" and payload.category:
        row["category"] = payload.category

    supabase = get_supabase()
    res = execute_with_retry(supabase.table(table).insert(row))
    rows = res.data or []
    if not rows:
        raise HTTPException(status_code=500, detail="Failed to create record")
    return rows[0]


@router.patch("/{resource}/{item_id}")
def update_entity(
    resource: str,
    item_id: str,
    payload: EntityUpdate,
    current_user: dict = Depends(get_current_user),
):
    table, name_col = _table_for(resource)
    label = (payload.name or payload.provider_name or payload.title or "").strip()
    if not label:
        raise HTTPException(status_code=400, detail="Name is required")

    supabase = get_supabase()
    res = execute_with_retry(
        supabase.table(table)
        .update({name_col: label})
        .eq("id", item_id)
        .eq("user_id", current_user["id"])
    )
    rows = res.data or []
    if not rows:
        raise HTTPException(status_code=404, detail="Record not found")
    return rows[0]


@router.delete("/{resource}/{item_id}")
def delete_entity(
    resource: str,
    item_id: str,
    current_user: dict = Depends(get_current_user),
):
    table, _ = _table_for(resource)
    supabase = get_supabase()
    execute_with_retry(
        supabase.table(table).delete().eq("id", item_id).eq("user_id", current_user["id"])
    )
    return {"ok": True, "id": item_id}