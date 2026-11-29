import hashlib
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from commerceos.config import Settings, get_settings
from commerceos.db import get_session
from commerceos.models import AccountSession, User, new_id
from commerceos.services.accounts import (
    SESSION_COOKIE,
    clear_account_cookies,
    complete_password_reset,
    create_account_session,
    email_delivery_configured,
    enforce_rate_limit,
    hash_password,
    normalize_email,
    request_email_verification,
    request_password_reset,
    reset_successful_login_rate_limit,
    resolve_account_session,
    revoke_account_session,
    validate_csrf,
    validate_password_strength,
    validate_same_origin,
    verify_account_email,
    verify_password,
)

router = APIRouter(prefix="/api/v1/auth", tags=["account authentication"])
DUMMY_PASSWORD_HASH = hash_password("CommerceOS-dummy-password-value-42!")


class RegisterRequest(BaseModel):
    full_name: str = Field(min_length=1, max_length=160)
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=12, max_length=128)
    password_confirmation: str = Field(min_length=12, max_length=128)
    accept_terms: bool

    @field_validator("full_name")
    @classmethod
    def clean_full_name(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("Enter your full name.")
        return value

    @field_validator("email")
    @classmethod
    def clean_email(cls, value: str) -> str:
        return normalize_email(value)

    @field_validator("password")
    @classmethod
    def strong_password(cls, value: str) -> str:
        validate_password_strength(value)
        return value

    @model_validator(mode="after")
    def check_confirmation_and_terms(self) -> "RegisterRequest":
        if self.password != self.password_confirmation:
            raise ValueError("Password confirmation does not match.")
        if not self.accept_terms:
            raise ValueError("Accept the terms to create an account.")
        return self


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)
    remember_me: bool = False

    @field_validator("email")
    @classmethod
    def clean_email(cls, value: str) -> str:
        return normalize_email(value)


class ForgotPasswordRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)

    @field_validator("email")
    @classmethod
    def clean_email(cls, value: str) -> str:
        return normalize_email(value)


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=32, max_length=256)
    password: str = Field(min_length=12, max_length=128)
    password_confirmation: str = Field(min_length=12, max_length=128)

    @field_validator("password")
    @classmethod
    def strong_password(cls, value: str) -> str:
        validate_password_strength(value)
        return value

    @model_validator(mode="after")
    def check_confirmation(self) -> "ResetPasswordRequest":
        if self.password != self.password_confirmation:
            raise ValueError("Password confirmation does not match.")
        return self


class EmailTokenRequest(BaseModel):
    token: str = Field(min_length=32, max_length=256)


class ResendVerificationRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)

    @field_validator("email")
    @classmethod
    def clean_email(cls, value: str) -> str:
        return normalize_email(value)


class AccountResponse(BaseModel):
    id: str
    full_name: str
    email: str


class RegistrationResponse(AccountResponse):
    verification_required: bool
    development_verification_url: str | None = None


class AccountSessionResponse(BaseModel):
    user: AccountResponse
    expires_at: datetime


class MessageResponse(BaseModel):
    message: str
    development_reset_url: str | None = None
    development_verification_url: str | None = None


def _account_response(user: User) -> AccountResponse:
    return AccountResponse(id=user.id, full_name=user.full_name, email=user.email)


@router.post("/register", response_model=RegistrationResponse, status_code=status.HTTP_201_CREATED)
def register_account(
    body: RegisterRequest,
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> RegistrationResponse:
    validate_same_origin(request, settings)
    enforce_rate_limit(session, settings, "register", body.email, limit=5)
    if settings.environment == "production" and (
        not email_delivery_configured(settings)
        or not settings.app_base_url.startswith("https://")
        or not settings.smtp_starttls
    ):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Configure HTTPS app URLs and authenticated email delivery before enabling registration.",
        )
    if session.scalar(select(User.id).where(User.email == body.email)) is not None:
        raise HTTPException(status_code=409, detail="An account already exists for this email.")

    user = User(
        id=new_id(),
        full_name=body.full_name,
        email=body.email,
        password_hash=hash_password(body.password),
        terms_accepted_at=datetime.now(UTC),
        email_verified_at=None if email_delivery_configured(settings) else datetime.now(UTC),
        created_at=datetime.now(UTC),
    )
    session.add(user)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        raise HTTPException(status_code=409, detail="An account already exists for this email.") from None

    verification_required = user.email_verified_at is None
    verification_url = None
    if verification_required:
        verification_url = request_email_verification(session, user, settings)
    else:
        create_account_session(session, user, response, settings, remember_me=False)
    return RegistrationResponse(
        **_account_response(user).model_dump(),
        verification_required=verification_required,
        development_verification_url=verification_url,
    )


@router.post("/login", response_model=AccountResponse)
def login_account(
    body: LoginRequest,
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> AccountResponse:
    validate_same_origin(request, settings)
    enforce_rate_limit(session, settings, "login", body.email, limit=10)
    user = session.scalar(select(User).where(User.email == body.email))
    password_hash_value = user.password_hash if user is not None else DUMMY_PASSWORD_HASH
    password_matches = verify_password(body.password, password_hash_value)
    if user is None or not user.is_active or user.email_verified_at is None or not password_matches:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Email or password is incorrect.",
        )

    session.execute(
        update(AccountSession)
        .where(
            AccountSession.user_id == user.id,
            AccountSession.revoked_at.is_(None),
            AccountSession.expires_at <= datetime.now(UTC),
        )
        .values(revoked_at=datetime.now(UTC))
        .execution_options(synchronize_session=False)
    )
    session.commit()
    reset_successful_login_rate_limit(session, settings, body.email)
    create_account_session(session, user, response, settings, body.remember_me)
    return _account_response(user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout_account(
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> Response:
    validate_same_origin(request, settings)
    raw_token = request.cookies.get(SESSION_COOKIE)
    if raw_token:
        record = session.scalar(
            select(AccountSession).where(
                AccountSession.token_hash == hashlib.sha256(raw_token.encode("utf-8")).hexdigest(),
                AccountSession.revoked_at.is_(None),
            )
        )
        if record is not None:
            validate_csrf(request, record)
            revoke_account_session(session, record)
    clear_account_cookies(response, settings)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get("/session", response_model=AccountSessionResponse)
def read_account_session(
    request: Request,
    session: Session = Depends(get_session),
) -> AccountSessionResponse:
    account = resolve_account_session(session, request)
    if account is None:
        raise HTTPException(status_code=401, detail="Account session is required.")
    auth_session, user = account
    return AccountSessionResponse(user=_account_response(user), expires_at=auth_session.expires_at)


@router.post("/forgot-password", response_model=MessageResponse, status_code=202)
def forgot_password(
    body: ForgotPasswordRequest,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> MessageResponse:
    validate_same_origin(request, settings)
    enforce_rate_limit(session, settings, "forgot-password", body.email, limit=5)
    user = session.scalar(select(User).where(User.email == body.email, User.is_active.is_(True)))
    reset_url = request_password_reset(session, user, settings) if user is not None else None
    return MessageResponse(
        message="If an account matches that email, reset instructions will be sent.",
        development_reset_url=reset_url,
    )


@router.post("/resend-verification", response_model=MessageResponse, status_code=202)
def resend_verification(
    body: ResendVerificationRequest,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> MessageResponse:
    validate_same_origin(request, settings)
    enforce_rate_limit(session, settings, "resend-verification", body.email, limit=3)
    user = session.scalar(
        select(User).where(
            User.email == body.email,
            User.is_active.is_(True),
            User.email_verified_at.is_(None),
        )
    )
    verification_url = (
        request_email_verification(session, user, settings) if user is not None else None
    )
    return MessageResponse(
        message="If the account needs verification, new instructions will be sent.",
        development_verification_url=verification_url,
    )


@router.post("/verify-email", response_model=MessageResponse)
def verify_email(
    body: EmailTokenRequest,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> MessageResponse:
    validate_same_origin(request, settings)
    verify_account_email(session, body.token)
    return MessageResponse(message="Email verified. You can now sign in.")


@router.post("/reset-password", response_model=MessageResponse)
def reset_password(
    body: ResetPasswordRequest,
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> MessageResponse:
    validate_same_origin(request, settings)
    complete_password_reset(session, body.token, body.password)
    clear_account_cookies(response, settings)
    return MessageResponse(message="Password updated. Sign in with your new password.")
