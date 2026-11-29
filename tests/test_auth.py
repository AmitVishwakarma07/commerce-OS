from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from commerceos import auth
from commerceos.api.identity import list_my_organizations
from commerceos.config import Settings, get_settings
from commerceos.db import get_session
from commerceos.main import app
from commerceos.models import Membership, Organization


@pytest.fixture
def oidc_keys():
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return private_key, private_key.public_key()


@pytest.fixture
def oidc_settings():
    return Settings(
        environment="production",
        auth_issuer="https://issuer.example/",
        auth_audience="commerceos-api",
        auth_jwks_url="https://issuer.example/.well-known/jwks.json",
    )


def make_token(private_key, **claim_overrides):
    claims = {
        "iss": "https://issuer.example/",
        "aud": "commerceos-api",
        "sub": "oidc|user-123",
        "exp": datetime.now(UTC) + timedelta(minutes=10),
        **claim_overrides,
    }
    return jwt.encode(claims, private_key, algorithm="RS256", headers={"kid": "local-test"})


class FakeJwksClient:
    def __init__(self, key):
        self.key = key

    def get_signing_key_from_jwt(self, token):
        return SimpleNamespace(key=self.key)


def test_oidc_headers_are_resolved_through_fastapi(
    seeded_session: Session, oidc_keys, oidc_settings, monkeypatch
):
    private_key, public_key = oidc_keys
    monkeypatch.setattr(auth, "_get_jwks_client", lambda _url: FakeJwksClient(public_key))
    organization = seeded_session.scalar(select(Organization).where(Organization.slug == "demo"))
    assert organization is not None
    seeded_session.add(
        Membership(
            user_subject="oidc|user-123",
            organization_id=organization.id,
            role="analyst",
        )
    )
    second_organization = Organization(
        id="identity-test-organization",
        slug="identity-test-organization",
        name="Second Tenant",
        created_at=datetime.now(UTC),
    )
    seeded_session.add(second_organization)
    seeded_session.add(
        Membership(
            user_subject="oidc|user-123",
            organization_id=second_organization.id,
            role="owner",
        )
    )
    seeded_session.flush()

    def override_session():
        yield seeded_session

    app.dependency_overrides.clear()
    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_settings] = lambda: oidc_settings
    token = make_token(private_key)
    try:
        with TestClient(app) as client:
            organizations = client.get(
                "/api/v1/identity/organizations",
                headers={"Authorization": f"Bearer {token}"},
            )
            response = client.get(
                "/api/v1/analytics/coverage",
                headers={
                    "Authorization": f"Bearer {token}",
                    "X-Organization-ID": organization.id,
                },
            )
    finally:
        app.dependency_overrides.clear()

    assert organizations.status_code == 200
    assert organizations.json() == [
        {
            "organization_id": organization.id,
            "slug": "demo",
            "name": organization.name,
            "role": "analyst",
            "data_mode": "demo",
            "reporting_timezone": "Asia/Kolkata",
            "business_type": None,
            "industry": None,
            "country_code": None,
            "website_url": None,
            "business_size": None,
        },
        {
            "organization_id": second_organization.id,
            "slug": "identity-test-organization",
            "name": "Second Tenant",
            "role": "owner",
            "data_mode": "live",
            "reporting_timezone": None,
            "business_type": None,
            "industry": None,
            "country_code": None,
            "website_url": None,
            "business_size": None,
        },
    ]
    assert response.status_code == 200
    assert response.json()["currencies"] == ["INR"]


def test_local_identity_lists_only_configured_development_organization(
    seeded_session: Session,
):
    settings = Settings(
        environment="development",
        development_organization="demo",
        development_user="local-owner",
    )

    organizations = list_my_organizations(seeded_session, settings.development_user, settings)

    assert [organization.slug for organization in organizations] == ["demo"]


def test_oidc_identity_uses_database_membership_not_token_roles(
    seeded_session: Session, oidc_keys, oidc_settings, monkeypatch
):
    private_key, public_key = oidc_keys
    monkeypatch.setattr(auth, "_get_jwks_client", lambda _url: FakeJwksClient(public_key))
    organization = seeded_session.scalar(select(Organization).where(Organization.slug == "demo"))
    assert organization is not None
    seeded_session.add(
        Membership(
            user_subject="oidc|user-123",
            organization_id=organization.id,
            role="analyst",
        )
    )
    seeded_session.flush()

    token = make_token(private_key, role="owner", organization_id="different-tenant")
    principal = auth.resolve_current_principal(
        seeded_session, oidc_settings, f"Bearer {token}", organization.id
    )

    assert principal.user_id == "oidc|user-123"
    assert principal.organization_id == organization.id
    assert principal.role == "analyst"


@pytest.mark.parametrize(
    "claim_overrides",
    [
        {"iss": "https://attacker.example/"},
        {"aud": "another-api"},
        {"exp": datetime.now(UTC) - timedelta(minutes=1)},
    ],
)
def test_oidc_rejects_wrong_issuer_audience_or_expired_token(
    seeded_session: Session, oidc_keys, oidc_settings, monkeypatch, claim_overrides
):
    private_key, public_key = oidc_keys
    monkeypatch.setattr(auth, "_get_jwks_client", lambda _url: FakeJwksClient(public_key))
    token = make_token(private_key, **claim_overrides)

    with pytest.raises(HTTPException) as error:
        auth.resolve_current_principal(seeded_session, oidc_settings, f"Bearer {token}", "any-org")

    assert error.value.status_code == 401
    assert error.value.headers["WWW-Authenticate"] == "Bearer"


def test_oidc_rejects_invalid_signature(
    seeded_session: Session, oidc_keys, oidc_settings, monkeypatch
):
    _signing_key, trusted_key = oidc_keys
    attacker_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setattr(auth, "_get_jwks_client", lambda _url: FakeJwksClient(trusted_key))
    token = make_token(attacker_key)

    with pytest.raises(HTTPException) as error:
        auth.resolve_current_principal(seeded_session, oidc_settings, f"Bearer {token}", "any-org")

    assert error.value.status_code == 401


def test_oidc_requires_membership_for_selected_organization(
    seeded_session: Session, oidc_keys, oidc_settings, monkeypatch
):
    private_key, public_key = oidc_keys
    monkeypatch.setattr(auth, "_get_jwks_client", lambda _url: FakeJwksClient(public_key))
    token = make_token(private_key)

    with pytest.raises(HTTPException) as error:
        auth.resolve_current_principal(seeded_session, oidc_settings, f"Bearer {token}", "other-org")

    assert error.value.status_code == 403


def test_non_development_auth_requires_bearer_token(seeded_session: Session, oidc_settings):
    with pytest.raises(HTTPException) as error:
        auth.resolve_current_principal(seeded_session, oidc_settings)

    assert error.value.status_code == 401


def test_oidc_requires_organization_header_after_authentication(
    seeded_session: Session, oidc_keys, oidc_settings, monkeypatch
):
    private_key, public_key = oidc_keys
    monkeypatch.setattr(auth, "_get_jwks_client", lambda _url: FakeJwksClient(public_key))
    token = make_token(private_key)

    with pytest.raises(HTTPException) as error:
        auth.resolve_current_principal(seeded_session, oidc_settings, f"Bearer {token}")

    assert error.value.status_code == 400


def test_oidc_auth_without_configuration_is_unavailable(seeded_session: Session):
    settings = Settings(environment="production")
    token = "not-verified"

    with pytest.raises(HTTPException) as error:
        auth.resolve_current_principal(seeded_session, settings, f"Bearer {token}", "any-org")

    assert error.value.status_code == 503


def test_oidc_refuses_insecure_issuer_configuration(
    seeded_session: Session, oidc_keys, monkeypatch
):
    private_key, public_key = oidc_keys
    monkeypatch.setattr(auth, "_get_jwks_client", lambda _url: FakeJwksClient(public_key))
    settings = Settings(
        environment="production",
        auth_issuer="http://issuer.example/",
        auth_audience="commerceos-api",
        auth_jwks_url="https://issuer.example/keys",
    )
    token = make_token(private_key)

    with pytest.raises(HTTPException) as error:
        auth.resolve_current_principal(seeded_session, settings, f"Bearer {token}", "any-org")

    assert error.value.status_code == 503


def test_oidc_jwks_outage_is_reported_as_service_unavailable(
    seeded_session: Session, oidc_keys, oidc_settings, monkeypatch
):
    from jwt.exceptions import PyJWKClientConnectionError

    private_key, _public_key = oidc_keys

    class UnavailableJwksClient:
        def get_signing_key_from_jwt(self, _token):
            raise PyJWKClientConnectionError("unavailable")

    monkeypatch.setattr(auth, "_get_jwks_client", lambda _url: UnavailableJwksClient())
    token = make_token(private_key)

    with pytest.raises(HTTPException) as error:
        auth.resolve_current_principal(seeded_session, oidc_settings, f"Bearer {token}", "any-org")

    assert error.value.status_code == 503
