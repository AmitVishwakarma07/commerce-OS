"""Workspace membership and invitation management."""

import hashlib
import logging
import secrets
from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from commerceos.auth import Principal, require_admin
from commerceos.config import Settings, get_settings
from commerceos.db import get_session
from commerceos.models import Membership, Organization, User, WorkspaceInvitation, new_id
from commerceos.services.accounts import (
    email_delivery_configured,
    normalize_email,
    resolve_account_session,
    send_workspace_invitation_email,
    validate_csrf,
    validate_same_origin,
)

router = APIRouter(prefix="/api/v1/team", tags=["workspace team"])
INVITATION_DAYS = 7
logger = logging.getLogger(__name__)


class MemberResponse(BaseModel):
    user_subject: str
    full_name: str | None
    email: str | None
    role: str
    is_current: bool


class InvitationResponse(BaseModel):
    id: str
    email: str
    role: str
    created_by: str
    created_at: datetime
    expires_at: datetime


class InvitationCreatedResponse(InvitationResponse):
    message: str
    development_invitation_url: str | None = None


class InvitationPreviewResponse(BaseModel):
    workspace_name: str
    email: str
    role: str
    expires_at: datetime


class CreateInvitationRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    role: Literal["admin", "analyst", "viewer"]

    @field_validator("email")
    @classmethod
    def clean_email(cls, value: str) -> str:
        return normalize_email(value)


class ChangeRoleRequest(BaseModel):
    user_subject: str = Field(min_length=1, max_length=200)
    role: Literal["admin", "analyst", "viewer"]


class RemoveMemberRequest(BaseModel):
    user_subject: str = Field(min_length=1, max_length=200)


class AcceptInvitationRequest(BaseModel):
    token: str = Field(min_length=32, max_length=256)


class MessageResponse(BaseModel):
    message: str


def _now() -> datetime:
    return datetime.now(UTC)


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _can_manage_role(actor_role: str, target_role: str) -> bool:
    return actor_role == "owner" or (actor_role == "admin" and target_role in {"analyst", "viewer"})


def _require_manageable_role(actor_role: str, target_role: str) -> None:
    if not _can_manage_role(actor_role, target_role):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the workspace owner can manage administrators.",
        )


def _validate_mutation(request: Request, settings: Settings) -> None:
    validate_same_origin(request, settings)


@router.get("/members", response_model=list[MemberResponse])
def list_members(
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_admin),
) -> list[MemberResponse]:
    memberships = session.scalars(
        select(Membership)
        .where(Membership.organization_id == principal.organization_id)
        .order_by(Membership.role, Membership.user_subject)
    ).all()
    account_ids = [
        membership.user_subject.removeprefix("account:")
        for membership in memberships
        if membership.user_subject.startswith("account:")
    ]
    users = (
        {
            user.id: user
            for user in session.scalars(select(User).where(User.id.in_(account_ids))).all()
        }
        if account_ids
        else {}
    )
    result = []
    for membership in memberships:
        user = users.get(membership.user_subject.removeprefix("account:"))
        result.append(
            MemberResponse(
                user_subject=membership.user_subject,
                full_name=user.full_name if user else None,
                email=user.email if user else None,
                role=membership.role,
                is_current=membership.user_subject == principal.user_id,
            )
        )
    return result


@router.get("/invitations", response_model=list[InvitationResponse])
def list_invitations(
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_admin),
) -> list[InvitationResponse]:
    now = _now()
    query = select(WorkspaceInvitation).where(
        WorkspaceInvitation.organization_id == principal.organization_id,
        WorkspaceInvitation.accepted_at.is_(None),
        WorkspaceInvitation.revoked_at.is_(None),
        WorkspaceInvitation.expires_at > now,
    )
    if principal.role == "admin":
        query = query.where(WorkspaceInvitation.role.in_(("analyst", "viewer")))
    query = query.order_by(WorkspaceInvitation.created_at.desc())
    return [
        InvitationResponse(
            id=item.id,
            email=item.email,
            role=item.role,
            created_by=item.created_by,
            created_at=_utc(item.created_at),
            expires_at=_utc(item.expires_at),
        )
        for item in session.scalars(query)
    ]


@router.post(
    "/invitations",
    response_model=InvitationCreatedResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_invitation(
    body: CreateInvitationRequest,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    principal: Principal = Depends(require_admin),
) -> InvitationCreatedResponse:
    _validate_mutation(request, settings)
    if body.role == "admin" and principal.role != "owner":
        raise HTTPException(
            status_code=403, detail="Only the workspace owner can invite administrators."
        )
    organization = session.get(Organization, principal.organization_id)
    if organization is None:
        raise HTTPException(status_code=404, detail="Workspace not found.")
    if settings.environment != "development" and (
        not email_delivery_configured(settings)
        or not settings.app_base_url.startswith("https://")
        or not settings.smtp_starttls
    ):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Configure an HTTPS app URL and STARTTLS email delivery before sending workspace invitations.",
        )

    existing_user = session.scalar(select(User).where(User.email == body.email))
    if (
        existing_user is not None
        and session.get(Membership, (f"account:{existing_user.id}", principal.organization_id))
        is not None
    ):
        raise HTTPException(status_code=409, detail="This person is already a workspace member.")

    now = _now()
    # A newer invite invalidates earlier links for the same workspace and email.
    prior_query = select(WorkspaceInvitation).where(
        WorkspaceInvitation.organization_id == principal.organization_id,
        WorkspaceInvitation.email == body.email,
        WorkspaceInvitation.accepted_at.is_(None),
        WorkspaceInvitation.revoked_at.is_(None),
    )
    if principal.role == "admin":
        prior_query = prior_query.where(WorkspaceInvitation.role.in_(("analyst", "viewer")))
    prior = session.scalars(prior_query).all()
    for invitation in prior:
        invitation.revoked_at = now
        invitation.revoked_by = principal.user_id

    raw_token = secrets.token_urlsafe(40)
    invitation = WorkspaceInvitation(
        id=new_id(),
        organization_id=principal.organization_id,
        email=body.email,
        role=body.role,
        token_hash=_token_hash(raw_token),
        created_by=principal.user_id,
        created_at=now,
        expires_at=now + timedelta(days=INVITATION_DAYS),
    )
    session.add(invitation)
    invitation_url = (
        f"{settings.app_base_url.rstrip('/')}/accept-invitation#{urlencode({'token': raw_token})}"
    )
    if email_delivery_configured(settings):
        try:
            send_workspace_invitation_email(
                settings, body.email, organization.name, body.role, invitation_url
            )
        except Exception as error:
            session.rollback()
            logger.exception("Workspace invitation email delivery failed.")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Could not send the invitation email. Try again later.",
            ) from error
    elif settings.environment == "development":
        session.flush()
    else:
        session.rollback()
        raise HTTPException(status_code=503, detail="Email delivery is unavailable.")

    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(status_code=409, detail="Could not create this invitation.") from None
    response = InvitationCreatedResponse(
        id=invitation.id,
        email=invitation.email,
        role=invitation.role,
        created_by=invitation.created_by,
        created_at=_utc(invitation.created_at),
        expires_at=_utc(invitation.expires_at),
        message="Invitation sent."
        if email_delivery_configured(settings)
        else "Invitation created.",
        development_invitation_url=(
            invitation_url
            if settings.environment == "development" and not email_delivery_configured(settings)
            else None
        ),
    )
    return response


@router.post("/members/role", response_model=MemberResponse)
def change_member_role(
    body: ChangeRoleRequest,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    principal: Principal = Depends(require_admin),
) -> MemberResponse:
    _validate_mutation(request, settings)
    if body.user_subject == principal.user_id:
        raise HTTPException(status_code=409, detail="You cannot change your own workspace role.")
    member = session.scalar(
        select(Membership)
        .where(
            Membership.user_subject == body.user_subject,
            Membership.organization_id == principal.organization_id,
        )
        .with_for_update()
    )
    if member is None:
        raise HTTPException(status_code=404, detail="Workspace member not found.")
    if member.role == "owner":
        raise HTTPException(
            status_code=409, detail="The workspace owner role cannot be changed here."
        )
    _require_manageable_role(principal.role, member.role)
    if body.role == "admin" and principal.role != "owner":
        raise HTTPException(
            status_code=403, detail="Only the workspace owner can assign administrators."
        )
    member.role = body.role
    session.commit()
    user = None
    if body.user_subject.startswith("account:"):
        user = session.get(User, body.user_subject.removeprefix("account:"))
    return MemberResponse(
        user_subject=member.user_subject,
        full_name=user.full_name if user else None,
        email=user.email if user else None,
        role=member.role,
        is_current=member.user_subject == principal.user_id,
    )


@router.post("/members/remove", response_model=MessageResponse)
def remove_member(
    body: RemoveMemberRequest,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    principal: Principal = Depends(require_admin),
) -> MessageResponse:
    _validate_mutation(request, settings)
    if body.user_subject == principal.user_id:
        raise HTTPException(
            status_code=409, detail="You cannot remove yourself from the workspace."
        )
    member = session.scalar(
        select(Membership)
        .where(
            Membership.user_subject == body.user_subject,
            Membership.organization_id == principal.organization_id,
        )
        .with_for_update()
    )
    if member is None:
        raise HTTPException(status_code=404, detail="Workspace member not found.")
    if member.role == "owner":
        raise HTTPException(status_code=409, detail="The workspace owner cannot be removed.")
    _require_manageable_role(principal.role, member.role)
    session.delete(member)
    session.commit()
    return MessageResponse(message="Workspace access removed.")


@router.post("/invitations/{invitation_id}/revoke", response_model=MessageResponse)
def revoke_invitation(
    invitation_id: str,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    principal: Principal = Depends(require_admin),
) -> MessageResponse:
    _validate_mutation(request, settings)
    invitation = session.scalar(
        select(WorkspaceInvitation)
        .where(
            WorkspaceInvitation.id == invitation_id,
            WorkspaceInvitation.organization_id == principal.organization_id,
        )
        .with_for_update()
    )
    if invitation is None:
        raise HTTPException(status_code=404, detail="Invitation not found.")
    _require_manageable_role(principal.role, invitation.role)
    if invitation.accepted_at is not None:
        raise HTTPException(status_code=409, detail="This invitation has already been accepted.")
    if invitation.revoked_at is not None:
        raise HTTPException(status_code=409, detail="This invitation has already been revoked.")
    invitation.revoked_at = _now()
    invitation.revoked_by = principal.user_id
    session.commit()
    return MessageResponse(message="Invitation revoked.")


@router.post("/invitations/preview", response_model=InvitationPreviewResponse)
def preview_invitation(
    body: AcceptInvitationRequest,
    session: Session = Depends(get_session),
) -> InvitationPreviewResponse:
    invitation = session.scalar(
        select(WorkspaceInvitation).where(
            WorkspaceInvitation.token_hash == _token_hash(body.token)
        )
    )
    now = _now()
    if (
        invitation is None
        or invitation.accepted_at is not None
        or invitation.revoked_at is not None
        or _utc(invitation.expires_at) <= now
    ):
        raise HTTPException(status_code=404, detail="Invitation is invalid or expired.")
    organization = session.get(Organization, invitation.organization_id)
    if organization is None:
        raise HTTPException(status_code=404, detail="Invitation is invalid or expired.")
    return InvitationPreviewResponse(
        workspace_name=organization.name,
        email=invitation.email,
        role=invitation.role,
        expires_at=_utc(invitation.expires_at),
    )


@router.post("/invitations/accept", response_model=MessageResponse)
def accept_invitation(
    body: AcceptInvitationRequest,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> MessageResponse:
    validate_same_origin(request, settings)
    account = resolve_account_session(session, request)
    if account is None:
        raise HTTPException(
            status_code=401,
            detail="Sign in with a verified CommerceOS account to accept this invitation.",
        )
    account_session, user = account
    validate_csrf(request, account_session)
    if not user.is_active or user.email_verified_at is None:
        raise HTTPException(status_code=403, detail="A verified, active account is required.")
    invitation = session.scalar(
        select(WorkspaceInvitation)
        .where(WorkspaceInvitation.token_hash == _token_hash(body.token))
        .with_for_update()
    )
    now = _now()
    if (
        invitation is None
        or invitation.accepted_at is not None
        or invitation.revoked_at is not None
        or _utc(invitation.expires_at) <= now
    ):
        raise HTTPException(status_code=404, detail="Invitation is invalid or expired.")
    if invitation.email != user.email:
        raise HTTPException(
            status_code=403, detail="Sign in with the email address that received this invitation."
        )
    subject = f"account:{user.id}"
    if session.get(Membership, (subject, invitation.organization_id)) is not None:
        raise HTTPException(status_code=409, detail="You are already a member of this workspace.")
    session.add(
        Membership(
            user_subject=subject,
            organization_id=invitation.organization_id,
            role=invitation.role,
        )
    )
    invitation.accepted_at = now
    invitation.accepted_by = subject
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(
            status_code=409, detail="This invitation has already been accepted."
        ) from None
    return MessageResponse(message="Invitation accepted. Your workspace is ready.")
