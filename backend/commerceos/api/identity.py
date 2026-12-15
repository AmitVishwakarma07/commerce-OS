import re
from datetime import UTC, datetime
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import AnyHttpUrl, BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from commerceos.auth import Principal, get_authenticated_subject, require_owner
from commerceos.config import Settings, get_settings
from commerceos.db import get_session
from commerceos.models import Membership, Organization, Store, new_id
from commerceos.services.accounts import (
    resolve_account_session,
    validate_csrf,
    validate_same_origin,
)

router = APIRouter(prefix="/api/v1/identity", tags=["identity"])


class OrganizationMembershipResponse(BaseModel):
    organization_id: str
    slug: str
    name: str
    role: str
    data_mode: str
    reporting_timezone: str | None
    business_type: str | None
    industry: str | None
    country_code: str | None
    website_url: str | None
    business_size: str | None


class CreateOrganizationRequest(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    slug: str = Field(min_length=3, max_length=80)
    store_name: str = Field(min_length=1, max_length=160)
    timezone: str = Field(min_length=1, max_length=80)
    currency: str = Field(min_length=3, max_length=3)
    business_type: Literal["retailer", "brand", "marketplace", "wholesaler", "other"]
    industry: str = Field(min_length=2, max_length=80)
    country_code: str = Field(min_length=2, max_length=2)
    website_url: AnyHttpUrl | None = None
    business_size: Literal["solo", "small", "medium", "large", "enterprise"]

    @field_validator("name", "store_name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("This field cannot be empty.")
        return value

    @field_validator("slug")
    @classmethod
    def clean_slug(cls, value: str) -> str:
        slug = value.strip().casefold()
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
            raise ValueError("Use lowercase letters, numbers, and single hyphens in the workspace URL.")
        return slug

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise ValueError("Choose a valid time zone.") from error
        return value

    @field_validator("currency")
    @classmethod
    def clean_currency(cls, value: str) -> str:
        currency = value.strip().upper()
        if not currency.isascii() or not currency.isalpha():
            raise ValueError("Use a three-letter currency code.")
        return currency

    @field_validator("industry")
    @classmethod
    def clean_industry(cls, value: str) -> str:
        industry = " ".join(value.split())
        if not industry:
            raise ValueError("Enter an industry or category.")
        return industry

    @field_validator("country_code")
    @classmethod
    def clean_country_code(cls, value: str) -> str:
        country_code = value.strip().upper()
        if not re.fullmatch(r"[A-Z]{2}", country_code):
            raise ValueError("Use the two-letter ISO country code.")
        return country_code


class UpdateWorkspacePreferencesRequest(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    reporting_timezone: str = Field(min_length=1, max_length=80)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = " ".join(value.split())
        if len(value) < 2:
            raise ValueError("Workspace name must contain at least two characters.")
        return value

    @field_validator("reporting_timezone")
    @classmethod
    def valid_reporting_timezone(cls, value: str) -> str:
        value = value.strip()
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise ValueError("Choose a valid IANA time zone.") from error
        return value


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
    if settings.environment == "development" and subject == settings.development_user:
        query = query.where(Organization.slug == settings.development_organization)

    return [
        OrganizationMembershipResponse(
            organization_id=organization.id,
            slug=organization.slug,
            name=organization.name,
            role=membership.role,
            data_mode=organization.data_mode,
            reporting_timezone=organization.reporting_timezone,
            business_type=organization.business_type,
            industry=organization.industry,
            country_code=organization.country_code,
            website_url=organization.website_url,
            business_size=organization.business_size,
        )
        for membership, organization in session.execute(query)
    ]


@router.post(
    "/organizations",
    response_model=OrganizationMembershipResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_organization(
    body: CreateOrganizationRequest,
    request: Request,
    session: Session = Depends(get_session),
    subject: str = Depends(get_authenticated_subject),
    settings: Settings = Depends(get_settings),
) -> OrganizationMembershipResponse:
    validate_same_origin(request, settings)
    account = resolve_account_session(session, request)
    if account is not None:
        validate_csrf(request, account[0])

    try:
        organization = Organization(
            id=new_id(),
            slug=body.slug,
            name=body.name,
            data_mode="live",
            reporting_timezone=body.timezone,
            business_type=body.business_type,
            industry=body.industry,
            country_code=body.country_code,
            website_url=str(body.website_url) if body.website_url else None,
            business_size=body.business_size,
            created_at=datetime.now(UTC),
        )
        session.add(organization)
        session.flush()
        store = Store(
            id=new_id(),
            organization_id=organization.id,
            name=body.store_name,
            timezone=body.timezone,
            currency=body.currency,
        )
        session.add_all(
            [store, Membership(user_subject=subject, organization_id=organization.id, role="owner")]
        )
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="That workspace URL or store name is already in use.",
        ) from None

    return OrganizationMembershipResponse(
        organization_id=organization.id,
        slug=organization.slug,
        name=organization.name,
        role="owner",
        data_mode=organization.data_mode,
        reporting_timezone=organization.reporting_timezone,
        business_type=organization.business_type,
        industry=organization.industry,
        country_code=organization.country_code,
        website_url=organization.website_url,
        business_size=organization.business_size,
    )


@router.put("/preferences", response_model=OrganizationMembershipResponse)
def update_workspace_preferences(
    body: UpdateWorkspacePreferencesRequest,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    principal: Principal = Depends(require_owner),
) -> OrganizationMembershipResponse:
    validate_same_origin(request, settings)
    organization = session.get(Organization, principal.organization_id)
    if organization is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found.")

    organization.name = body.name
    organization.reporting_timezone = body.reporting_timezone
    session.commit()
    return OrganizationMembershipResponse(
        organization_id=organization.id,
        slug=organization.slug,
        name=organization.name,
        role=principal.role,
        data_mode=organization.data_mode,
        reporting_timezone=organization.reporting_timezone,
        business_type=organization.business_type,
        industry=organization.industry,
        country_code=organization.country_code,
        website_url=organization.website_url,
        business_size=organization.business_size,
    )
