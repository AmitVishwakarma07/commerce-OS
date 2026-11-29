from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from commerceos.config import Settings, get_settings
from commerceos.db import get_session
from commerceos.main import app
from commerceos.models import (
    AccountSession,
    EmailVerificationToken,
    Membership,
    Organization,
    PasswordResetToken,
    Store,
    User,
    new_id,
)
from commerceos.services import accounts as account_service
from commerceos.services.accounts import verify_password

PASSWORD = "Better-Coffee-2045!"
CSV_HEADERS = {"Content-Type": "application/json"}


@pytest.fixture
def account_client(seeded_session: Session):
    def override_session():
        yield seeded_session

    app.dependency_overrides.clear()
    app.dependency_overrides[get_session] = override_session
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def register(client: TestClient, email: str = "ada@example.com"):
    return client.post(
        "/api/v1/auth/register",
        headers=CSV_HEADERS,
        json={
            "full_name": "  Ada   Lovelace ",
            "email": email,
            "password": PASSWORD,
            "password_confirmation": PASSWORD,
            "accept_terms": True,
        },
    )


def test_registration_hashes_password_normalizes_email_and_creates_revocable_session(
    account_client: TestClient, seeded_session: Session
):
    response = register(account_client, " Ada@Example.COM ")

    assert response.status_code == 201
    assert response.json()["full_name"] == "Ada Lovelace"
    assert response.json()["email"] == "ada@example.com"
    assert "commerceos_session" in account_client.cookies
    assert "commerceos_csrf" in account_client.cookies
    assert "httponly" in response.headers["set-cookie"].casefold()

    user = seeded_session.scalar(select(User).where(User.email == "ada@example.com"))
    assert user is not None
    assert user.password_hash != PASSWORD
    assert verify_password(PASSWORD, user.password_hash)
    account_session = seeded_session.scalar(
        select(AccountSession).where(AccountSession.user_id == user.id)
    )
    assert account_session is not None
    assert account_session.token_hash != account_client.cookies["commerceos_session"]

    identity = account_client.get("/api/v1/auth/session")
    assert identity.status_code == 200
    assert identity.json()["user"]["id"] == user.id
    assert account_client.get("/api/v1/identity/organizations").json() == []

    duplicate = register(account_client, "ADA@example.com")
    assert duplicate.status_code == 409


def test_registration_accepts_vite_origin_through_local_api_proxy(account_client: TestClient):
    app.dependency_overrides[get_settings] = lambda: Settings(
        environment="development",
        app_base_url="http://127.0.0.1:8080",
    )

    response = account_client.post(
        "/api/v1/auth/register",
        headers={
            **CSV_HEADERS,
            "Origin": "http://localhost:5173",
            "Host": "127.0.0.1:8000",
        },
        json={
            "full_name": "Ada Lovelace",
            "email": "vite-user@example.com",
            "password": PASSWORD,
            "password_confirmation": PASSWORD,
            "accept_terms": True,
        },
    )

    assert response.status_code == 201


def test_production_origin_matches_public_frontend_not_upstream_api_host(
    account_client: TestClient,
):
    app.dependency_overrides[get_settings] = lambda: Settings(
        environment="production",
        app_base_url="https://commerce.example.com",
        session_secret="test-session-secret-longer-than-32-characters",
    )
    blocked = account_client.post(
        "/api/v1/auth/login",
        headers={"Origin": "http://localhost:5173"},
        json={"email": "ada@example.com", "password": PASSWORD},
    )
    proxied = account_client.post(
        "/api/v1/auth/login",
        headers={"Origin": "https://commerce.example.com", "Host": "api.internal:8000"},
        json={"email": "ada@example.com", "password": PASSWORD},
    )

    assert blocked.status_code == 403
    assert proxied.status_code == 401


@pytest.mark.parametrize(
    "payload,expected_status",
    [
        (
            {
                "full_name": "Test User",
                "email": "bad-email",
                "password": PASSWORD,
                "password_confirmation": PASSWORD,
                "accept_terms": True,
            },
            422,
        ),
        (
            {
                "full_name": "Test User",
                "email": "valid@example.com",
                "password": "weak",
                "password_confirmation": "weak",
                "accept_terms": True,
            },
            422,
        ),
        (
            {
                "full_name": "Test User",
                "email": "valid@example.com",
                "password": PASSWORD,
                "password_confirmation": "Different-Password-443!",
                "accept_terms": True,
            },
            422,
        ),
        (
            {
                "full_name": "Test User",
                "email": "valid@example.com",
                "password": PASSWORD,
                "password_confirmation": PASSWORD,
                "accept_terms": False,
            },
            422,
        ),
    ],
)
def test_registration_rejects_invalid_fields(account_client, payload, expected_status):
    response = account_client.post("/api/v1/auth/register", json=payload)
    assert response.status_code == expected_status


def test_login_rejects_bad_credentials_then_creates_remembered_session(
    account_client: TestClient,
):
    assert register(account_client).status_code == 201
    account_client.post("/api/v1/auth/logout")

    failure = account_client.post(
        "/api/v1/auth/login",
        json={"email": "ada@example.com", "password": "Incorrect-password-445!"},
    )
    assert failure.status_code == 401
    assert failure.json()["detail"] == "Email or password is incorrect."

    success = account_client.post(
        "/api/v1/auth/login",
        json={"email": "ADA@example.com", "password": PASSWORD, "remember_me": True},
    )
    assert success.status_code == 200
    assert "Max-Age=2592000" in success.headers["set-cookie"]
    assert account_client.get("/api/v1/auth/session").status_code == 200


def test_logout_requires_csrf_and_invalidates_server_session(
    account_client: TestClient, seeded_session: Session
):
    assert register(account_client).status_code == 201
    session_token = account_client.cookies["commerceos_session"]

    denied = account_client.post("/api/v1/auth/logout", headers={"Origin": "http://attacker.invalid"})
    assert denied.status_code == 403
    denied_csrf = account_client.post("/api/v1/auth/logout")
    assert denied_csrf.status_code == 403

    allowed = account_client.post(
        "/api/v1/auth/logout",
        headers={"X-CSRF-Token": account_client.cookies["commerceos_csrf"]},
    )
    assert allowed.status_code == 204
    assert account_client.get("/api/v1/auth/session").status_code == 401

    session_record = seeded_session.scalar(
        select(AccountSession).where(AccountSession.token_hash.is_not(None))
    )
    assert session_record is not None
    assert session_record.token_hash != session_token
    assert session_record.revoked_at is not None


def _reset_token(response) -> str:
    link = response.json()["development_reset_url"]
    assert link
    return parse_qs(urlsplit(link).query)["token"][0]


def test_password_reset_is_development_only_single_use_and_revokes_sessions(
    account_client: TestClient, seeded_session: Session
):
    assert register(account_client).status_code == 201
    account_client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": account_client.cookies["commerceos_csrf"]})
    requested = account_client.post(
        "/api/v1/auth/forgot-password", json={"email": " ADA@example.com "}
    )
    assert requested.status_code == 202
    token = _reset_token(requested)

    reset = account_client.post(
        "/api/v1/auth/reset-password",
        json={
            "token": token,
            "password": "Safer-Password-5544!",
            "password_confirmation": "Safer-Password-5544!",
        },
    )
    assert reset.status_code == 200
    assert account_client.get("/api/v1/auth/session").status_code == 401
    user = seeded_session.scalar(select(User).where(User.email == "ada@example.com"))
    assert user is not None and verify_password("Safer-Password-5544!", user.password_hash)
    assert seeded_session.scalar(
        select(AccountSession).where(AccountSession.user_id == user.id, AccountSession.revoked_at.is_(None))
    ) is None

    reused = account_client.post(
        "/api/v1/auth/reset-password",
        json={
            "token": token,
            "password": "Another-Password-5544!",
            "password_confirmation": "Another-Password-5544!",
        },
    )
    assert reused.status_code == 422

    login = account_client.post(
        "/api/v1/auth/login",
        json={"email": "ada@example.com", "password": "Safer-Password-5544!"},
    )
    assert login.status_code == 200


def test_expired_password_reset_token_is_rejected(account_client, seeded_session: Session):
    assert register(account_client).status_code == 201
    account_client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": account_client.cookies["commerceos_csrf"]})
    requested = account_client.post(
        "/api/v1/auth/forgot-password", json={"email": "ada@example.com"}
    )
    token = _reset_token(requested)
    reset_record = seeded_session.scalar(
        select(PasswordResetToken).where(PasswordResetToken.token_hash.is_not(None))
    )
    assert reset_record is not None
    reset_record.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    seeded_session.commit()

    response = account_client.post(
        "/api/v1/auth/reset-password",
        json={"token": token, "password": PASSWORD, "password_confirmation": PASSWORD},
    )
    assert response.status_code == 422


def test_production_password_recovery_never_returns_reset_token(
    account_client: TestClient, seeded_session: Session
):
    user = User(
        id=new_id(),
        full_name="Ada Lovelace",
        email="ada@example.com",
        password_hash="unused-test-hash",
        terms_accepted_at=datetime.now(UTC),
        created_at=datetime.now(UTC),
    )
    seeded_session.add(user)
    seeded_session.commit()
    production_settings = Settings(
        environment="production",
        session_secret="local-test-secret-with-at-least-32-characters",
        app_base_url="https://commerce.example",
    )
    account_client.app.dependency_overrides[get_settings] = lambda: production_settings
    response = account_client.post(
        "/api/v1/auth/forgot-password", json={"email": "ada@example.com"}
    )

    assert response.status_code == 202
    assert response.json()["development_reset_url"] is None
    assert "token" not in response.text


def test_login_rate_limit_blocks_repeated_unknown_email_attempts(account_client: TestClient):
    response = None
    for _ in range(10):
        response = account_client.post(
            "/api/v1/auth/login",
            json={"email": "unknown@example.com", "password": PASSWORD},
        )
        assert response.status_code == 401
    limited = account_client.post(
        "/api/v1/auth/login",
        json={"email": "unknown@example.com", "password": PASSWORD},
    )
    assert limited.status_code == 429
    assert limited.headers["retry-after"]


def test_account_session_is_tenant_scoped_and_write_routes_require_csrf(
    account_client: TestClient, seeded_session: Session
):
    assert register(account_client).status_code == 201
    user = seeded_session.scalar(select(User).where(User.email == "ada@example.com"))
    organization = seeded_session.scalar(select(Organization).where(Organization.slug == "demo"))
    assert user is not None and organization is not None
    seeded_session.add(
        Membership(
            user_subject=f"account:{user.id}",
            organization_id=organization.id,
            role="owner",
        )
    )
    seeded_session.commit()

    read = account_client.get(
        "/api/v1/analytics/coverage", headers={"X-Organization-ID": organization.id}
    )
    assert read.status_code == 200

    route = "/api/v1/assistant/tools/not-a-tool/invoke"
    write_without_csrf = account_client.post(
        route,
        headers={"X-Organization-ID": organization.id},
        json={"arguments": {}},
    )
    assert write_without_csrf.status_code == 403

    write_with_csrf = account_client.post(
        route,
        headers={
            "X-Organization-ID": organization.id,
            "X-CSRF-Token": account_client.cookies["commerceos_csrf"],
        },
        json={"arguments": {}},
    )
    assert write_with_csrf.status_code == 404


def test_onboarding_creates_a_separate_live_workspace_and_first_store(
    account_client: TestClient, seeded_session: Session
):
    assert register(account_client).status_code == 201
    payload = {
        "name": "Ada's Shop",
        "slug": "adas-shop",
        "store_name": "Main Store",
        "timezone": "Asia/Kolkata",
        "currency": "inr",
        "business_type": "retailer",
        "industry": "Specialty apparel",
        "country_code": "in",
        "website_url": "https://ada.example",
        "business_size": "small",
    }
    route = "/api/v1/identity/organizations"
    denied = account_client.post(route, json=payload)
    assert denied.status_code == 403

    response = account_client.post(
        route,
        headers={"X-CSRF-Token": account_client.cookies["commerceos_csrf"]},
        json=payload,
    )

    assert response.status_code == 201
    assert response.json()["data_mode"] == "live"
    assert response.json()["role"] == "owner"
    assert response.json()["country_code"] == "IN"
    assert response.json()["website_url"] == "https://ada.example/"
    assert response.json()["reporting_timezone"] == "Asia/Kolkata"
    organization_id = response.json()["organization_id"]
    assert seeded_session.scalar(
        select(Store).where(Store.organization_id == organization_id)
    ).name == "Main Store"
    memberships = account_client.get("/api/v1/identity/organizations").json()
    assert len(memberships) == 1
    assert memberships[0]["slug"] == "adas-shop"
    assert memberships[0]["data_mode"] == "live"

    duplicate = account_client.post(
        route,
        headers={"X-CSRF-Token": account_client.cookies["commerceos_csrf"]},
        json=payload,
    )
    assert duplicate.status_code == 409


def test_email_verification_is_required_when_delivery_is_configured(
    account_client: TestClient,
    seeded_session: Session,
    monkeypatch: pytest.MonkeyPatch,
):
    delivered_links: list[str] = []
    monkeypatch.setattr(
        account_service,
        "_send_account_verification_email",
        lambda _settings, _email, link: delivered_links.append(link),
    )
    production_settings = Settings(
        environment="production",
        session_secret="local-test-secret-with-at-least-32-characters",
        app_base_url="https://commerce.example",
        smtp_host="smtp.example",
        smtp_from_email="accounts@commerce.example",
    )
    account_client.app.dependency_overrides[get_settings] = lambda: production_settings
    response = register(account_client)

    assert response.status_code == 201
    assert response.json()["verification_required"] is True
    assert "commerceos_session" not in account_client.cookies
    assert delivered_links
    token = parse_qs(urlsplit(delivered_links[0]).query)["token"][0]
    user = seeded_session.scalar(select(User).where(User.email == "ada@example.com"))
    assert user is not None and user.email_verified_at is None
    verification = seeded_session.scalar(
        select(EmailVerificationToken).where(EmailVerificationToken.user_id == user.id)
    )
    assert verification is not None

    unverified_login = account_client.post(
        "/api/v1/auth/login", json={"email": user.email, "password": PASSWORD}
    )
    assert unverified_login.status_code == 401
    verified = account_client.post("/api/v1/auth/verify-email", json={"token": token})
    assert verified.status_code == 200
    assert user.email_verified_at is not None
    reused = account_client.post("/api/v1/auth/verify-email", json={"token": token})
    assert reused.status_code == 422
