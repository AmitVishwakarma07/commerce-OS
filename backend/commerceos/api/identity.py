from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from commerceos.auth import get_authenticated_subject
from commerceos.config import Settings, get_settings
from commerceos.db import get_session
from commerceos.models import Membership, Organization

router = APIRouter(prefix="/api/v1/identity", tags=["identity"])


class OrganizationMembershipResponse(BaseModel):
    organization_id: str
    slug: str
    name: str
    role: str


@router.get("/organizations", response_model=list[OrganizationMembershipResponse])
def list_my_organizations(
    session: Session = Depends(get_session),
    subject: str = Depends(get_authenticated_subject),
    settings: Settings = Depends(get_settings),
) -> list[OrganizationMembershipResponse]:
    query = (
        select(Membership, Organization)
        .join(Organization, Organization.id == Membership.organization_id)
        .where(Membership.user_subject == subject)
        .order_by(Organization.name, Organization.id)
    )
    if settings.environment == "development":
        query = query.where(Organization.slug == settings.development_organization)

    return [
        OrganizationMembershipResponse(
            organization_id=organization.id,
            slug=organization.slug,
            name=organization.name,
            role=membership.role,
        )
        for membership, organization in session.execute(query)
    ]
