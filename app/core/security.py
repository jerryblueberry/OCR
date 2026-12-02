from fastapi import Header, HTTPException, status

from app.core.config import settings


async def require_internal_api_key(
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    authorization: str | None = Header(default=None),
) -> None:
    provided = x_api_key
    if not provided and authorization and authorization.startswith("Bearer "):
        provided = authorization.removeprefix("Bearer ").strip()

    if not provided or provided != settings.INTERNAL_API_KEY:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing internal API key",
        )
