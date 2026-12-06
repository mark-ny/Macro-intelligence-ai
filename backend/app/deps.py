"""Shared FastAPI dependencies."""
from hmac import compare_digest
from anyio import to_thread

from fastapi import Header, HTTPException

from app.config import get_settings
from app.database import get_supabase


async def verify_refresh_token(x_refresh_token: str = Header(default="")) -> None:
    """Guards every POST /*/refresh endpoint.

    Called by .github/workflows/scheduled-refresh.yml with a secret stored
    in the repo's GitHub Actions secrets — never commit the real value.
    Without this, anyone who finds your backend URL could trigger refreshes
    and burn through your FRED / data-provider rate limits.
    """
    settings = get_settings()
    if len(settings.refresh_token) < 32 or settings.refresh_token == "change-me" or not compare_digest(x_refresh_token.encode("utf-8"), settings.refresh_token.encode("utf-8")):
        raise HTTPException(status_code=401, detail="Missing or invalid X-Refresh-Token header")


async def verify_admin(authorization: str = Header(default="")) -> str:
    """Validate a Supabase access token with Auth, then check server-managed app metadata."""
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token or len(token)>8192:
        raise HTTPException(401,"Administrator session required")
    try:
        user = await to_thread.run_sync(lambda: get_supabase().auth.get_user(token).user)
    except Exception:
        raise HTTPException(401,"Invalid administrator session") from None
    if not user or (user.app_metadata or {}).get("macro_admin") is not True:
        raise HTTPException(403,"Administrator access required")

    return str(user.id)
