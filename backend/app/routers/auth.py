from fastapi import APIRouter, Depends
from app.auth_clerk import CurrentUser, get_current_user

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/me")
async def me(user: CurrentUser = Depends(get_current_user)):
    return {
        "authenticated": True,
        "user_id": user.id,
        "clerk_user_id": user.clerk_user_id,
        "email": user.email,
        "full_name": user.full_name,
    }