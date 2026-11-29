from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated, Any

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from commerceos.config import Settings, get_settings
from commerceos.db import get_session
from commerceos.models import Membership, Organization
from commerceos.services.accounts import resolve_account_session, validate_csrf


@dataclass(frozen=True)
class Principal:
    user_id: str
    organization_id: str
    role: str


@lru_cache(maxsize=4)
def _get_jwks_client(jwks_url: str) -> Any:
    """Cache a bounded JWKS client per configured issuer endpoint."""
    from jwt import PyJWKClient

    return PyJWKClient(jwks_url, timeout=5, cache_jwk_set=True, lifespan=300)


def _validate_oidc_settings(settings: Settings) -> None:
    if not settings.auth_issuer or not settings.auth_audience or not settings.auth_jwks_url:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="OIDC authentication is not configured.",
        )
    if not settings.auth_issuer.startswith("https://") or not settings.auth_jwks_url.startswith(
        "https://"
    ):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="OIDC issuer and JWKS URL must use HTTPS.",
        )


def _verify_oidc_token(token: str, settings: Settings) -> str:
    try:
        import jwt
        from jwt.exceptions import (
            InvalidTokenError,
            PyJWKClientConnectionError,
            PyJWKClientError,
        )
    except ImportError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="JWT verification is unavailable.",
        ) from error

    try:
        signing_key = _get_jwks_client(settings.auth_jwks_url).get_signing_key_from_jwt(token).key
    except PyJWKClientConnectionError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="OIDC signing keys are temporarily unavailable.",
        ) from error
    except PyJWKClientError as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid bearer token.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from error

    try:
        claims = jwt.decode(
            token,
            signing_key,
            algorithms=["RS256"],
            audience=settings.auth_audience,
            issuer=settings.auth_issuer,
            options={"require": ["exp", "iss", "aud", "sub"]},
        )
    except InvalidTokenError as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid bearer token.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from error

    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject or len(subject) > 200:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid bearer token subject.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return subject


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Bearer authentication is required.",
        headers={"WWW-Authenticate": "Bearer"},
    )


def _authenticated_subject(settings: Settings, authorization: str | None) -> str:
    if settings.environment == "development":
        return settings.development_user
    _validate_oidc_settings(settings)
    if not authorization or not authorization.lower().startswith("bearer "):
        raise _unauthorized()
    token = authorization[7:].strip()
    if not token:
        raise _unauthorized()
    return _verify_oidc_token(token, settings)


def get_authenticated_subject(
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    authorization: Annotated[str | None, Header()] = None,
) -> str:
    """Authenticate a user without selecting a tenant, for membership discovery."""
    account = resolve_account_session(session, request)
    if account is not None:
        return f"account:{account[1].id}"
    return _authenticated_subject(settings, authorization)


def resolve_current_principal(
    session: Session,
    settings: Settings,
    authorization: str | None = None,
    organization_id: str | None = None,
    request: Request | None = None,
) -> Principal:
    account = resolve_account_session(session, request) if request is not None else None
    if account is not None:
        account_session, user = account
        assert request is not None
        if request.method.upper() not in {"GET", "HEAD", "OPTIONS"}:
            validate_csrf(request, account_session)
        subject = f"account:{user.id}"
    elif settings.environment == "development":
        row = session.execute(
            select(Membership, Organization)
            .join(Organization, Organization.id == Membership.organization_id)
            .where(
                Membership.user_subject == settings.development_user,
                Organization.slug == settings.development_organization,
            )
        ).first()
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Development membership is missing; run the synthetic data seed.",
            )

        membership, organization = row
        return Principal(membership.user_subject, organization.id, membership.role)
    else:
        subject = _authenticated_subject(settings, authorization)

    if not organization_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="X-Organization-ID header is required.",
        )

    membership = session.execute(
        select(Membership, Organization)
        .join(Organization, Organization.id == Membership.organization_id)
        .where(
            Membership.user_subject == subject,
            Organization.id == organization_id,
        )
    ).first()
    if membership is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No membership grants access to this organization.",
        )

    membership, organization = membership
    return Principal(membership.user_subject, organization.id, membership.role)


def get_current_principal(
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    authorization: Annotated[str | None, Header()] = None,
    organization_id: Annotated[str | None, Header(alias="X-Organization-ID")] = None,
) -> Principal:
    return resolve_current_principal(session, settings, authorization, organization_id, request)


def require_analyst(principal: Principal = Depends(get_current_principal)) -> Principal:
    if principal.role not in {"owner", "admin", "analyst", "viewer"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient role.")
    return principal


def require_admin(principal: Principal = Depends(get_current_principal)) -> Principal:
    if principal.role not in {"owner", "admin"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Administrator role required.")
    return principal


def require_owner(principal: Principal = Depends(get_current_principal)) -> Principal:
    if principal.role != "owner":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Owner role required.")
    return principal
