"""Verify the signed-in Grok Bot viewer on published write routes."""

from __future__ import annotations

import os
from typing import Any, Dict, Optional

import jwt
from fastapi import HTTPException, Request, WebSocket
from jwt import PyJWKClient

_JWK_CLIENT: Optional[PyJWKClient] = None


def published_identity_required() -> bool:
    return bool(os.environ.get("CURSOR_APP_ID", "").strip())


def _issuer() -> str:
    return os.environ.get("CURSOR_APP_IDENTITY_ISSUER", "").strip().rstrip("/")


def _client() -> PyJWKClient:
    global _JWK_CLIENT
    issuer = _issuer()
    if not issuer:
        raise HTTPException(status_code=401, detail="unauthorized")
    if _JWK_CLIENT is None:
        _JWK_CLIENT = PyJWKClient(f"{issuer}/keys")
    return _JWK_CLIENT


def _token_from_headers(headers: Any) -> str:
    raw = headers.get("x-cursor-identity-v2") or headers.get("x-cursor-identity") or ""
    return str(raw).strip()


def verify_viewer_token(token: str) -> Dict[str, Any]:
    app_id = os.environ.get("CURSOR_APP_ID", "").strip()
    issuer = _issuer()
    if not token or not app_id or not issuer:
        raise HTTPException(status_code=401, detail="unauthorized")
    try:
        signing_key = _client().get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            audience=app_id,
            issuer=issuer,
        )
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=401, detail="unauthorized") from None
    if not claims.get("sub"):
        raise HTTPException(status_code=401, detail="unauthorized")
    return claims


def require_viewer(request: Request) -> None:
    if not published_identity_required():
        return
    verify_viewer_token(_token_from_headers(request.headers))


async def require_viewer_ws(websocket: WebSocket) -> bool:
    if not published_identity_required():
        return True
    try:
        verify_viewer_token(_token_from_headers(websocket.headers))
        return True
    except HTTPException:
        await websocket.close(code=4401)
        return False
