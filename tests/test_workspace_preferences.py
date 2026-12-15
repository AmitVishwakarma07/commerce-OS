from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from commerceos.config import Settings, get_settings
from commerceos.db import get_session
from commerceos.main import app
from commerceos.models import Membership, Organization, User, new_id


@pytest.fixture
def owner_preferences_client(seeded_session: Session):
    organization = seeded_session.scalar(select(Organization).where(Organization.slug == "demo"))
    assert organization is not None

    def override_session():
        yield seeded_session

    app.dependency_overrides.clear()
    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_settings] = lambda: Settings(
        environment="development", app_base_url="http://localhost:5173"
    )
    with TestClient(app) as client:
        registered = client.post(
            "/api/v1/auth/register",
            json={
                "full_name": "Workspace Owner",
                "email": "workspace-owner@example.com",
                "password": "Market-Settings-2026!",
                "password_confirmation": "Market-Settings-2026!",
                "accept_terms": True,
            },
        )
        assert registered.status_code == 201
        user = seeded_session.scalar(
            select(User).where(User.email == "workspace-owner@example.com")
        )
        assert user is not None
        membership = Membership(
            user_subject=f"account:{user.id}", organization_id=organization.id, role="owner"
        )
        seeded_session.add(membership)
        seeded_session.commit()
        yield client, seeded_session, organization, membership
    app.dependency_overrides.clear()


def preferences_request(client: TestClient, organization: Organization, **payload):
    return client.put(
        "/api/v1/identity/preferences",
        headers={
            "X-Organization-ID": organization.id,
            "X-CSRF-Token": client.cookies["commerceos_csrf"],
        },
        json=payload,
    )


def test_owner_can_update_workspace_name_and_reporting_timezone(owner_preferences_client):
    client, session, organization, _membership = owner_preferences_client
    original_name = organization.name
    missing_csrf = client.put(
        "/api/v1/identity/preferences",
        headers={"X-Organization-ID": organization.id},
        json={"name": "  North   Star Shop ", "reporting_timezone": "Asia/Kolkata"},
    )
    assert missing_csrf.status_code == 403

    invalid_timezone = preferences_request(
        client, organization, name="North Star Shop", reporting_timezone="Moon/Base"
    )
    assert invalid_timezone.status_code == 422
    assert session.get(Organization, organization.id).name == original_name

    updated = preferences_request(
        client, organization, name="  North   Star Shop ", reporting_timezone="Asia/Kolkata"
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["name"] == "North Star Shop"
    assert updated.json()["reporting_timezone"] == "Asia/Kolkata"
    assert updated.json()["slug"] == "demo"
    assert session.get(Organization, organization.id).name == "North Star Shop"

    listed = client.get("/api/v1/identity/organizations")
    assert listed.status_code == 200
    assert listed.json()[0]["reporting_timezone"] == "Asia/Kolkata"

    other = Organization(
        id=new_id(),
        slug="preferences-other-tenant",
        name="Other Workspace",
        data_mode="live",
        created_at=datetime.now(UTC),
    )
    session.add(other)
    session.commit()
    cross_tenant = client.put(
        "/api/v1/identity/preferences",
        headers={
            "X-Organization-ID": other.id,
            "X-CSRF-Token": client.cookies["commerceos_csrf"],
        },
        json={"name": "Unauthorized Edit", "reporting_timezone": "UTC"},
    )
    assert cross_tenant.status_code == 403
    assert session.get(Organization, other.id).name != "Unauthorized Edit"


def test_only_workspace_owner_can_update_preferences(owner_preferences_client):
    client, session, organization, membership = owner_preferences_client
    membership.role = "admin"
    session.commit()

    denied = preferences_request(
        client, organization, name="Changed by admin", reporting_timezone="UTC"
    )
    assert denied.status_code == 403
    assert session.get(Organization, organization.id).name == organization.name


def test_preference_write_rejects_cross_origin_requests(owner_preferences_client):
    client, _session, organization, _membership = owner_preferences_client
    response = client.put(
        "/api/v1/identity/preferences",
        headers={
            "Origin": "https://attacker.example",
            "X-Organization-ID": organization.id,
            "X-CSRF-Token": client.cookies["commerceos_csrf"],
        },
        json={"name": "Another Name", "reporting_timezone": "UTC"},
    )
    assert response.status_code == 403
