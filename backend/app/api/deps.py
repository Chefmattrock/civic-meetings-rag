import hmac
import uuid
from dataclasses import dataclass

import jwt
from fastapi import Header, HTTPException

from app.config import get_settings

_jwks_client: jwt.PyJWKClient | None = None


@dataclass(frozen=True)
class Identity:
    """Who is calling.

    ``key`` is what rows are stored under (``chats.user_key``). ``verified_email`` is True
    only when the key is an email taken from a verified Cloudflare Access JWT; anything
    that grants privileges (the query-limit bypass, a reply-to address) must check it
    rather than inspect the key's text.
    """

    key: str
    verified_email: bool


def _team_domain_host(raw: str) -> str:
    """Accepts either a bare team name ("your-team") or the full domain
    Cloudflare's dashboard often shows instead ("your-team.cloudflareaccess.com",
    optionally with a scheme/trailing slash) and normalizes to just the host."""
    host = raw.strip().removeprefix("https://").removeprefix("http://").rstrip("/")
    if not host.endswith(".cloudflareaccess.com"):
        host = f"{host}.cloudflareaccess.com"
    return host


def _get_jwks_client() -> jwt.PyJWKClient:
    global _jwks_client
    if _jwks_client is None:
        settings = get_settings()
        host = _team_domain_host(settings.cf_access_team_domain)
        certs_url = f"https://{host}/cdn-cgi/access/certs"
        _jwks_client = jwt.PyJWKClient(certs_url, cache_keys=True, lifespan=3600)
    return _jwks_client


def _verify_cf_access_jwt(token: str) -> str:
    settings = get_settings()
    signing_key = _get_jwks_client().get_signing_key_from_jwt(token)
    claims = jwt.decode(token, signing_key.key, algorithms=["RS256"], audience=settings.cf_access_aud)
    email = claims.get("email")
    if not isinstance(email, str) or not email:
        raise HTTPException(status_code=401, detail="Access token missing email claim")
    return email


def get_current_identity(
    cf_jwt: str | None = Header(default=None, alias="Cf-Access-Jwt-Assertion"),
    x_anonymous_user_id: str | None = Header(default=None),
) -> Identity:
    settings = get_settings()
    if settings.cf_access_enabled:
        # Access mode: the only identity is the email in a verified Cloudflare Access JWT.
        # The anonymous header is ignored, and a half-configured setup (only one of the two
        # settings) fails closed because verification cannot succeed.
        if not cf_jwt:
            raise HTTPException(status_code=401, detail="Missing Cloudflare Access token")
        try:
            return Identity(key=_verify_cf_access_jwt(cf_jwt), verified_email=True)
        except jwt.PyJWTError:
            raise HTTPException(status_code=401, detail="Invalid Cloudflare Access token") from None

    # Anonymous mode: the identity is a per-browser UUID and nothing else. An email or any
    # other string is refused, so a caller cannot claim a verified user's rows or bypass.
    if not x_anonymous_user_id:
        raise HTTPException(status_code=400, detail="X-Anonymous-User-Id header is required")
    try:
        anonymous_id = uuid.UUID(x_anonymous_user_id)
    except ValueError:
        raise HTTPException(
            status_code=400, detail="X-Anonymous-User-Id must be a UUID"
        ) from None
    return Identity(key=str(anonymous_id), verified_email=False)


def require_admin_token(x_admin_token: str | None = Header(default=None)) -> None:
    """Router-level guard for the admin API. The router is only mounted when a token is
    configured; an empty configured token is also refused here as a second line of defence."""
    expected = get_settings().admin_api_token
    if (
        not expected
        or not x_admin_token
        or not hmac.compare_digest(x_admin_token.encode(), expected.encode())
    ):
        raise HTTPException(status_code=401, detail="Invalid or missing admin token")
