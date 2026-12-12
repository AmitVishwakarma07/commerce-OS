from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from commerceos.auth import Principal, get_current_principal
from commerceos.config import Settings, get_settings
from commerceos.db import get_session
from commerceos.main import app
from commerceos.models import (
    Membership,
    Organization,
    User,
    WorkspaceInvitation,
    new_id,
)


@pytest.fixture
def team_client(seeded_session: Session):
    organization = seeded_session.scalar(select(Organization).where(Organization.slug == "demo"))
    assert organization is not None
    actor = {"user_id": "test-owner", "role": "owner"}
    seeded_session.add(
        Membership(user_subject=actor["user_id"], organization_id=organization.id, role="owner")
    )
    seeded_session.commit()

    def override_session():
        yield seeded_session

    def override_principal():
        return Principal(actor["user_id"], organization.id, actor["role"])

    app.dependency_overrides.clear()
    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_current_principal] = override_principal
    app.dependency_overrides[get_settings] = lambda: Settings(
        environment="development", app_base_url="http://localhost:5173"
    )
    with TestClient(app) as test_client:
        yield test_client, seeded_session, actor, organization
    app.dependency_overrides.clear()


def create_invitation(client: TestClient, email: str, role: str = "viewer") -> dict:
    response = client.post("/api/v1/team/invitations", json={"email": email, "role": role})
    assert response.status_code == 201, response.text
    return response.json()


def invitation_token(invitation: dict) -> str:
    return parse_qs(urlsplit(invitation["development_invitation_url"]).fragment)["token"][0]


def test_invitation_token_is_hashed_replaced_and_preview_is_minimal(team_client):
    client, session, _, organization = team_client
    first = create_invitation(client, " Buyer@Example.COM ", "analyst")
    token = invitation_token(first)
    stored = session.get(WorkspaceInvitation, first["id"])

    assert stored is not None
    assert stored.email == "buyer@example.com"
    assert stored.token_hash != token
    assert token not in stored.token_hash
    preview = client.post("/api/v1/team/invitations/preview", json={"token": token})
    assert preview.status_code == 200
    assert preview.json() == {
        "workspace_name": organization.name,
        "email": "buyer@example.com",
        "role": "analyst",
        "expires_at": first["expires_at"],
    }

    second = create_invitation(client, "buyer@example.com", "viewer")
    assert stored.revoked_at is not None
    assert (
        client.post("/api/v1/team/invitations/preview", json={"token": token}).status_code == 404
    )
    assert (
        client.post(
            "/api/v1/team/invitations/preview", json={"token": invitation_token(second)}
        ).status_code
        == 200
    )


def test_acceptance_requires_matching_verified_account_and_is_single_use(team_client):
    client, session, _, _organization = team_client
    invitation = create_invitation(client, "invited@example.com", "analyst")
    token = invitation_token(invitation)
    registered = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Invited Person",
            "email": "other@example.com",
            "password": "Coffee-Market-2026!",
            "password_confirmation": "Coffee-Market-2026!",
            "accept_terms": True,
        },
    )
    assert registered.status_code == 201
    missing_csrf = client.post("/api/v1/team/invitations/accept", json={"token": token})
    assert missing_csrf.status_code == 403
    mismatch = client.post(
        "/api/v1/team/invitations/accept",
        headers={"X-CSRF-Token": client.cookies["commerceos_csrf"]},
        json={"token": token},
    )
    assert mismatch.status_code == 403
    assert session.get(WorkspaceInvitation, invitation["id"]).accepted_at is None


def test_expired_and_revoked_invitations_cannot_be_previewed_or_accepted(team_client):
    client, session, _, _organization = team_client
    expired = create_invitation(client, "expired@example.com")
    expired_token = invitation_token(expired)
    row = session.get(WorkspaceInvitation, expired["id"])
    assert row is not None
    row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    session.commit()
    assert (
        client.post(
            "/api/v1/team/invitations/preview", json={"token": expired_token}
        ).status_code
        == 404
    )

    revoked = create_invitation(client, "revoked@example.com")
    revoked_token = invitation_token(revoked)
    result = client.post(f"/api/v1/team/invitations/{revoked['id']}/revoke")
    assert result.status_code == 200
    assert (
        client.post(
            "/api/v1/team/invitations/preview", json={"token": revoked_token}
        ).status_code
        == 404
    )


def test_production_does_not_create_invitations_without_secure_email_delivery(team_client):
    client, session, _, organization = team_client
    app.dependency_overrides[get_settings] = lambda: Settings(
        environment="production", app_base_url="https://commerce.example.com"
    )
    response = client.post(
        "/api/v1/team/invitations", json={"email": "new@example.com", "role": "viewer"}
    )
    assert response.status_code == 503
    assert (
        session.scalar(
            select(WorkspaceInvitation.id).where(
                WorkspaceInvitation.organization_id == organization.id,
                WorkspaceInvitation.email == "new@example.com",
            )
        )
        is None
    )


def test_invitation_acceptance_creates_only_the_invited_tenant_membership(team_client):
    client, session, _, organization = team_client
    invitation = create_invitation(client, "invited@example.com", "analyst")
    token = invitation_token(invitation)
    registered = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Invited Person",
            "email": "invited@example.com",
            "password": "Coffee-Market-2026!",
            "password_confirmation": "Coffee-Market-2026!",
            "accept_terms": True,
        },
    )
    assert registered.status_code == 201
    accepted = client.post(
        "/api/v1/team/invitations/accept",
        headers={"X-CSRF-Token": client.cookies["commerceos_csrf"]},
        json={"token": token},
    )
    assert accepted.status_code == 200, accepted.text
    user = session.scalar(select(User).where(User.email == "invited@example.com"))
    assert user is not None
    member = session.get(Membership, (f"account:{user.id}", organization.id))
    assert member is not None and member.role == "analyst"
    organizations = client.get("/api/v1/identity/organizations")
    assert organizations.status_code == 200
    assert organizations.json()[0]["organization_id"] == organization.id
    assert organizations.json()[0]["role"] == "analyst"

    duplicate = client.post(
        "/api/v1/team/invitations/accept",
        headers={"X-CSRF-Token": client.cookies["commerceos_csrf"]},
        json={"token": token},
    )
    assert duplicate.status_code == 404


def test_role_permissions_preserve_owner_and_limit_admins(team_client):
    client, session, actor, organization = team_client
    owner = Membership(user_subject="other-owner", organization_id=organization.id, role="owner")
    admin = Membership(user_subject="other-admin", organization_id=organization.id, role="admin")
    analyst = Membership(
        user_subject="analyst-member", organization_id=organization.id, role="analyst"
    )
    viewer = Membership(
        user_subject="viewer-member", organization_id=organization.id, role="viewer"
    )
    session.add_all([owner, admin, analyst, viewer])
    session.commit()

    cannot_change_owner = client.post(
        "/api/v1/team/members/role", json={"user_subject": "other-owner", "role": "viewer"}
    )
    assert cannot_change_owner.status_code == 409
    cannot_change_self = client.post(
        "/api/v1/team/members/role", json={"user_subject": "test-owner", "role": "viewer"}
    )
    assert cannot_change_self.status_code == 409

    actor["role"] = "admin"
    cannot_promote = client.post(
        "/api/v1/team/members/role", json={"user_subject": "analyst-member", "role": "admin"}
    )
    assert cannot_promote.status_code == 403
    cannot_change_admin = client.post(
        "/api/v1/team/members/role", json={"user_subject": "other-admin", "role": "viewer"}
    )
    assert cannot_change_admin.status_code == 403
    cannot_remove_admin = client.post(
        "/api/v1/team/members/remove", json={"user_subject": "other-admin"}
    )
    assert cannot_remove_admin.status_code == 403
    assert (
        client.post(
            "/api/v1/team/invitations", json={"email": "new@example.com", "role": "admin"}
        ).status_code
        == 403
    )

    allowed = client.post(
        "/api/v1/team/members/role", json={"user_subject": "analyst-member", "role": "viewer"}
    )
    assert allowed.status_code == 200
    assert session.get(Membership, ("analyst-member", organization.id)).role == "viewer"
    removed = client.post("/api/v1/team/members/remove", json={"user_subject": "viewer-member"})
    assert removed.status_code == 200
    assert session.get(Membership, ("viewer-member", organization.id)) is None


def test_team_listing_and_invitation_queries_are_scoped_to_selected_workspace(team_client):
    client, session, actor, _organization = team_client
    other = Organization(
        id=new_id(),
        slug="other-org",
        name="Other Workspace",
        data_mode="live",
        created_at=datetime.now(UTC),
    )
    session.add(other)
    session.flush()
    session.add(Membership(user_subject="foreign-user", organization_id=other.id, role="viewer"))
    session.add(
        WorkspaceInvitation(
            id=new_id(),
            organization_id=other.id,
            email="foreign@example.com",
            role="viewer",
            token_hash="b" * 64,
            created_by="other-owner",
            created_at=datetime.now(UTC),
            expires_at=datetime.now(UTC) + timedelta(days=7),
        )
    )
    session.commit()

    members = client.get("/api/v1/team/members")
    invitations = client.get("/api/v1/team/invitations")
    assert members.status_code == 200
    assert all(member["user_subject"] != "foreign-user" for member in members.json())
    assert invitations.status_code == 200
    assert all(invite["email"] != "foreign@example.com" for invite in invitations.json())

    actor["role"] = "viewer"
    assert client.get("/api/v1/team/members").status_code == 403
