import base64
import hashlib
import hmac
import logging
import re
import secrets
import smtplib
import ssl
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from urllib.parse import urlencode, urlsplit

from fastapi import HTTPException, Request, Response, status
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from commerceos.config import Settings
from commerceos.models import (
    AccountSession,
    AuthRateLimitBucket,
    EmailVerificationToken,
    PasswordResetToken,
    User,
    new_id,
)

logger = logging.getLogger(__name__)

SESSION_COOKIE = "commerceos_session"
CSRF_COOKIE = "commerceos_csrf"
SESSION_HOURS = 12
REMEMBER_SESSION_DAYS = 30
PASSWORD_RESET_MINUTES = 30
EMAIL_VERIFICATION_HOURS = 24
RATE_LIMIT_MINUTES = 15
EMAIL_LOCAL_PATTERN = re.compile(r"^[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*$")
DOMAIN_LABEL_PATTERN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")


def normalize_email(value: str) -> str:
    email = value.strip()
    if len(email) > 254 or email.count("@") != 1:
        raise ValueError("Enter a valid email address.")
    local, domain = email.rsplit("@", maxsplit=1)
    try:
        ascii_domain = domain.rstrip(".").encode("idna").decode("ascii")
    except UnicodeError as error:
        raise ValueError("Enter a valid email address.") from error
    labels = ascii_domain.split(".")
    if (
        len(local) > 64
        or not EMAIL_LOCAL_PATTERN.fullmatch(local)
        or len(labels) < 2
        or any(not DOMAIN_LABEL_PATTERN.fullmatch(label) for label in labels)
        or len(ascii_domain) > 253
        or len(labels[-1]) < 2
    ):
        raise ValueError("Enter a valid email address.")
    return f"{local.casefold()}@{ascii_domain.casefold()}"


def validate_password_strength(password: str) -> None:
    if len(password) < 12 or len(password) > 128:
        raise ValueError("Password must be between 12 and 128 characters.")
    character_groups = sum(
        [
            any(character.islower() for character in password),
            any(character.isupper() for character in password),
            any(character.isdigit() for character in password),
            any(not character.isalnum() for character in password),
        ]
    )
    if character_groups < 3:
        raise ValueError("Use at least three of: lowercase, uppercase, number, symbol.")


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    salt_value = base64.urlsafe_b64encode(salt).decode("ascii")
    digest_value = base64.urlsafe_b64encode(digest).decode("ascii")
    return f"scrypt$16384$8$1${salt_value}${digest_value}"


def verify_password(password: str, encoded_hash: str) -> bool:
    try:
        scheme, n_value, r_value, p_value, salt_value, digest_value = encoded_hash.split("$", 5)
        if scheme != "scrypt":
            return False
        salt = base64.urlsafe_b64decode(salt_value.encode("ascii"))
        expected = base64.urlsafe_b64decode(digest_value.encode("ascii"))
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=int(n_value),
            r=int(r_value),
            p=int(p_value),
            dklen=len(expected),
        )
    except (ValueError, TypeError, UnicodeError):
        return False
    return hmac.compare_digest(actual, expected)


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _rate_limit_secret(settings: Settings) -> bytes:
    if settings.session_secret:
        secret = settings.session_secret.get_secret_value()
        if len(secret) >= 32:
            return secret.encode("utf-8")
    if settings.environment == "development":
        return b"commerceos-development-only-rate-limit-key"
    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Native account sessions are not configured.",
    )


def enforce_rate_limit(
    session: Session,
    settings: Settings,
    action: str,
    identity: str,
    limit: int,
) -> None:
    now = datetime.now(UTC)
    digest = hmac.new(
        _rate_limit_secret(settings),
        f"{action}:{identity}".encode(),
        hashlib.sha256,
    ).hexdigest()
    window = timedelta(minutes=RATE_LIMIT_MINUTES)

    for attempt in range(3):
        bucket = session.scalar(
            select(AuthRateLimitBucket)
            .where(AuthRateLimitBucket.bucket_hash == digest)
            .with_for_update()
        )
        if bucket is None:
            session.add(
                AuthRateLimitBucket(
                    bucket_hash=digest,
                    attempts=1,
                    window_started_at=now,
                    updated_at=now,
                )
            )
        elif now - _utc(bucket.window_started_at) >= window:
            bucket.attempts = 1
            bucket.window_started_at = now
            bucket.updated_at = now
        elif bucket.attempts >= limit:
            retry_after = max(
                int((window - (now - _utc(bucket.window_started_at))).total_seconds()), 1
            )
            session.rollback()
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many attempts. Try again later.",
                headers={"Retry-After": str(retry_after)},
            )
        else:
            bucket.attempts += 1
            bucket.updated_at = now

        try:
            session.execute(
                delete(AuthRateLimitBucket).where(
                    AuthRateLimitBucket.window_started_at < now - timedelta(days=1)
                ),
                execution_options={"synchronize_session": False},
            )
            session.commit()
            return
        except IntegrityError:
            session.rollback()
            if attempt == 2:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Could not apply account rate limits.",
                ) from None


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_account_session(
    session: Session,
    user: User,
    response: Response,
    settings: Settings,
    remember_me: bool,
) -> None:
    now = datetime.now(UTC)
    max_age = (
        REMEMBER_SESSION_DAYS * 24 * 60 * 60 if remember_me else SESSION_HOURS * 60 * 60
    )
    raw_token = secrets.token_urlsafe(48)
    csrf_token = secrets.token_urlsafe(32)
    expires_at = now + timedelta(seconds=max_age)
    session.add(
        AccountSession(
            id=new_id(),
            user_id=user.id,
            token_hash=_token_hash(raw_token),
            csrf_token_hash=_token_hash(csrf_token),
            created_at=now,
            expires_at=expires_at,
        )
    )
    session.commit()
    secure = settings.environment != "development"
    response.set_cookie(
        SESSION_COOKIE,
        raw_token,
        max_age=max_age,
        httponly=True,
        secure=secure,
        samesite="lax",
        path="/",
    )
    response.set_cookie(
        CSRF_COOKIE,
        csrf_token,
        max_age=max_age,
        httponly=False,
        secure=secure,
        samesite="lax",
        path="/",
    )


def clear_account_cookies(response: Response, settings: Settings) -> None:
    secure = settings.environment != "development"
    response.delete_cookie(SESSION_COOKIE, path="/", secure=secure, httponly=True, samesite="lax")
    response.delete_cookie(CSRF_COOKIE, path="/", secure=secure, httponly=False, samesite="lax")


def resolve_account_session(
    session: Session, request: Request
) -> tuple[AccountSession, User] | None:
    raw_token = request.cookies.get(SESSION_COOKIE)
    if raw_token is None:
        return None
    if len(raw_token) > 256:
        raise HTTPException(status_code=401, detail="Account session is invalid.")
    row = session.execute(
        select(AccountSession, User)
        .join(User, User.id == AccountSession.user_id)
        .where(
            AccountSession.token_hash == _token_hash(raw_token),
            AccountSession.revoked_at.is_(None),
            AccountSession.expires_at > datetime.now(UTC),
            User.is_active.is_(True),
            User.email_verified_at.is_not(None),
        )
    ).first()
    if row is None:
        raise HTTPException(status_code=401, detail="Account session is invalid or expired.")
    account_session, user = row
    return account_session, user


def validate_csrf(request: Request, account_session: AccountSession) -> None:
    cookie_value = request.cookies.get(CSRF_COOKIE, "")
    header_value = request.headers.get("X-CSRF-Token", "")
    if (
        not cookie_value
        or not header_value
        or not hmac.compare_digest(cookie_value, header_value)
        or not hmac.compare_digest(_token_hash(header_value), account_session.csrf_token_hash)
    ):
        raise HTTPException(status_code=403, detail="CSRF validation failed.")


def _origin_tuple(value: str, *, allow_path: bool = False) -> tuple[str, str, int] | None:
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        return None
    if (
        parsed.scheme not in {"http", "https"}
        or parsed.hostname is None
        or parsed.username is not None
        or parsed.password is not None
        or (not allow_path and parsed.path not in {"", "/"})
        or parsed.query
        or parsed.fragment
    ):
        return None
    return (
        parsed.scheme.casefold(),
        parsed.hostname.casefold().rstrip("."),
        port or (443 if parsed.scheme.casefold() == "https" else 80),
    )


def validate_same_origin(request: Request, settings: Settings) -> None:
    origin = request.headers.get("origin")
    if origin is None:
        return
    request_origin = _origin_tuple(origin)
    expected_origin = _origin_tuple(settings.app_base_url, allow_path=True)
    allowed_origins = {expected_origin} if expected_origin is not None else set()

    if settings.environment == "development":
        loopback_hosts = {"localhost", "127.0.0.1", "::1"}
        if expected_origin is not None and expected_origin[1] in loopback_hosts:
            allowed_origins.update(
                (expected_origin[0], host, expected_origin[2]) for host in loopback_hosts
            )
        # Vite's standard local origin is allowed when the API is accessed through its proxy,
        # even if the local app URL is configured for the Compose frontend on port 8080.
        allowed_origins.update(("http", host, 5173) for host in loopback_hosts)

    if request_origin is None or request_origin not in allowed_origins:
        raise HTTPException(status_code=403, detail="Cross-origin account request rejected.")


def request_password_reset(
    session: Session,
    user: User,
    settings: Settings,
) -> str | None:
    now = datetime.now(UTC)
    session.execute(
        update(PasswordResetToken)
        .where(PasswordResetToken.user_id == user.id, PasswordResetToken.used_at.is_(None))
        .values(used_at=now)
    )
    raw_token = secrets.token_urlsafe(40)
    session.add(
        PasswordResetToken(
            id=new_id(),
            user_id=user.id,
            token_hash=_token_hash(raw_token),
            created_at=now,
            expires_at=now + timedelta(minutes=PASSWORD_RESET_MINUTES),
        )
    )
    session.commit()
    reset_url = f"{settings.app_base_url.rstrip('/')}/reset-password?{urlencode({'token': raw_token})}"

    if settings.smtp_host and settings.smtp_from_email:
        try:
            _send_password_reset_email(settings, user.email, reset_url)
        except (OSError, smtplib.SMTPException):
            logger.exception("Password reset email delivery failed.")
        return None
    if settings.environment == "development":
        return reset_url
    logger.warning("Password reset requested but email delivery is not configured.")
    return None


def email_delivery_configured(settings: Settings) -> bool:
    return bool(settings.smtp_host and settings.smtp_from_email)


def request_email_verification(
    session: Session,
    user: User,
    settings: Settings,
) -> str | None:
    now = datetime.now(UTC)
    session.execute(
        update(EmailVerificationToken)
        .where(EmailVerificationToken.user_id == user.id, EmailVerificationToken.used_at.is_(None))
        .values(used_at=now)
    )
    raw_token = secrets.token_urlsafe(40)
    session.add(
        EmailVerificationToken(
            id=new_id(),
            user_id=user.id,
            token_hash=_token_hash(raw_token),
            created_at=now,
            expires_at=now + timedelta(hours=EMAIL_VERIFICATION_HOURS),
        )
    )
    session.commit()
    verification_url = (
        f"{settings.app_base_url.rstrip('/')}/verify-email?{urlencode({'token': raw_token})}"
    )
    if email_delivery_configured(settings):
        try:
            _send_account_verification_email(settings, user.email, verification_url)
        except (OSError, smtplib.SMTPException) as error:
            logger.exception("Account verification email delivery failed.")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Could not send a verification email. Try requesting a new link later.",
            ) from error
        return None
    if settings.environment == "development":
        return verification_url
    return None


def verify_account_email(session: Session, raw_token: str) -> None:
    now = datetime.now(UTC)
    consumed = session.execute(
        update(EmailVerificationToken)
        .where(
            EmailVerificationToken.token_hash == _token_hash(raw_token),
            EmailVerificationToken.used_at.is_(None),
            EmailVerificationToken.expires_at > now,
        )
        .values(used_at=now),
        execution_options={"synchronize_session": False},
    )
    if consumed.rowcount != 1:
        session.rollback()
        raise HTTPException(status_code=422, detail="Verification link is invalid or expired.")
    token = session.scalar(
        select(EmailVerificationToken).where(
            EmailVerificationToken.token_hash == _token_hash(raw_token)
        )
    )
    user = session.get(User, token.user_id) if token is not None else None
    if token is None or user is None or not user.is_active:
        session.rollback()
        raise HTTPException(status_code=422, detail="Verification link is invalid or expired.")
    user.email_verified_at = now
    session.commit()


def _send_account_verification_email(settings: Settings, email: str, verification_url: str) -> None:
    message = EmailMessage()
    message["Subject"] = "Verify your CommerceOS email"
    message["From"] = settings.smtp_from_email
    message["To"] = email
    message.set_content(
        "Verify your email address to finish creating your CommerceOS account. "
        f"This link expires in {EMAIL_VERIFICATION_HOURS} hours.\n\n{verification_url}\n\n"
        "If you did not create this account, you can ignore this email."
    )
    context = ssl.create_default_context()
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as client:
        if settings.smtp_starttls:
            client.starttls(context=context)
        if settings.smtp_username:
            password = settings.smtp_password.get_secret_value() if settings.smtp_password else ""
            client.login(settings.smtp_username, password)
        client.send_message(message)


def _send_password_reset_email(settings: Settings, email: str, reset_url: str) -> None:
    message = EmailMessage()
    message["Subject"] = "Reset your CommerceOS password"
    message["From"] = settings.smtp_from_email
    message["To"] = email
    message.set_content(
        "A password reset was requested for your CommerceOS account. "
        f"The link expires in {PASSWORD_RESET_MINUTES} minutes.\n\n{reset_url}\n\n"
        "If you did not request this, you can ignore this email."
    )
    context = ssl.create_default_context()
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as client:
        if settings.smtp_starttls:
            client.starttls(context=context)
        if settings.smtp_username:
            password = settings.smtp_password.get_secret_value() if settings.smtp_password else ""
            client.login(settings.smtp_username, password)
        client.send_message(message)


def send_workspace_invitation_email(
    settings: Settings, email: str, workspace_name: str, role: str, invitation_url: str
) -> None:
    message = EmailMessage()
    message["Subject"] = f"Invitation to join {workspace_name} on CommerceOS"
    message["From"] = settings.smtp_from_email
    message["To"] = email
    message.set_content(
        f"You have been invited to join {workspace_name} as a {role}. "
        "Create or sign in to a CommerceOS account with this email address, then accept the invitation. "
        "The invitation expires in 7 days.\n\n"
        f"{invitation_url}\n\n"
        "If you were not expecting this invitation, you can ignore this email."
    )
    context = ssl.create_default_context()
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as client:
        if settings.smtp_starttls:
            client.starttls(context=context)
        if settings.smtp_username:
            password = settings.smtp_password.get_secret_value() if settings.smtp_password else ""
            client.login(settings.smtp_username, password)
        client.send_message(message)


def complete_password_reset(session: Session, raw_token: str, new_password: str) -> None:
    now = datetime.now(UTC)
    consumed = session.execute(
        update(PasswordResetToken)
        .where(
            PasswordResetToken.token_hash == _token_hash(raw_token),
            PasswordResetToken.used_at.is_(None),
            PasswordResetToken.expires_at > now,
        )
        .values(used_at=now),
        execution_options={"synchronize_session": False},
    )
    if consumed.rowcount != 1:
        session.rollback()
        raise HTTPException(status_code=422, detail="Reset link is invalid or expired.")
    token = session.scalar(
        select(PasswordResetToken)
        .where(PasswordResetToken.token_hash == _token_hash(raw_token))
    )
    if (
        token is None
        or _utc(token.expires_at) <= now
    ):
        session.rollback()
        raise HTTPException(status_code=422, detail="Reset link is invalid or expired.")
    user = session.get(User, token.user_id)
    if user is None or not user.is_active:
        session.rollback()
        raise HTTPException(status_code=422, detail="Reset link is invalid or expired.")
    user.password_hash = hash_password(new_password)
    user.email_verified_at = now
    session.execute(
        update(AccountSession)
        .where(AccountSession.user_id == user.id, AccountSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    session.commit()


def revoke_account_session(session: Session, account_session: AccountSession) -> None:
    account_session.revoked_at = datetime.now(UTC)
    session.commit()


def reset_successful_login_rate_limit(
    session: Session, settings: Settings, email: str
) -> None:
    digest = hmac.new(
        _rate_limit_secret(settings), f"login:{email}".encode(), hashlib.sha256
    ).hexdigest()
    session.execute(
        delete(AuthRateLimitBucket).where(AuthRateLimitBucket.bucket_hash == digest),
        execution_options={"synchronize_session": False},
    )
    session.commit()


def new_session_token_hash(raw_token: str) -> str:
    return _token_hash(raw_token)
