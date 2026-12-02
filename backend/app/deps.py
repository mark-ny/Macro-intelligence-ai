"""Shared FastAPI dependencies."""
from hmac import compare_digest

from fastapi import Header, HTTPException

from app.config import get_settings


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
