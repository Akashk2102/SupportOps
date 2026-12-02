from fastapi import APIRouter, Depends, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db
from app.core.exceptions import ConflictException, ForbiddenException, UnauthorizedException
from app.core.security import create_access_token, get_password_hash, verify_password
from app.models.enums import UserRole
from app.models.user import User
from app.schemas.user import TokenResponse, UserLogin, UserOut, UserRegister
from app.services.audit_service import record_audit_log

router = APIRouter()


async def _authenticate_user(
    db: AsyncSession,
    email: str,
    password: str,
    ip_address: str | None = None,
) -> TokenResponse:
    """Validate credentials, verify active status, audit login, and issue JWT."""
    normalized_email = email.strip().lower()
    result = await db.execute(select(User).where(User.email == normalized_email))
    user = result.scalar_one_or_none()

    if user is None or not verify_password(password, user.hashed_password):
        await record_audit_log(
            db,
            action="AUTH_LOGIN_FAILED",
            user_id=user.id if user else None,
            new_state={"email": normalized_email},
            ip_address=ip_address,
        )
        await db.commit()
        raise UnauthorizedException(message="Incorrect email or password", code="INVALID_CREDENTIALS")

    if not user.is_active:
        raise ForbiddenException(message="Account is deactivated", code="ACCOUNT_INACTIVE")

    token = create_access_token(subject=str(user.id), role=user.role.value)
    await record_audit_log(
        db,
        action="AUTH_LOGIN_SUCCESS",
        user_id=user.id,
        new_state={"role": user.role.value},
        ip_address=ip_address,
    )
    await db.commit()

    return TokenResponse(
        access_token=token,
        token_type="bearer",
        user=UserOut.model_validate(user),
    )


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def register_customer(
    payload: UserRegister,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Register a new customer account. Role is strictly enforced as CUSTOMER."""
    normalized_email = payload.email.strip().lower()
    existing = await db.execute(select(User).where(User.email == normalized_email))
    if existing.scalar_one_or_none() is not None:
        raise ConflictException(
            message="An account with this email already exists",
            code="EMAIL_ALREADY_REGISTERED",
        )

    user = User(
        email=normalized_email,
        hashed_password=get_password_hash(payload.password),
        full_name=payload.full_name.strip(),
        role=UserRole.CUSTOMER,
        is_active=True,
    )
    db.add(user)
    await db.flush()

    ip_address = request.client.host if request.client else None
    await record_audit_log(
        db,
        action="USER_REGISTERED",
        user_id=user.id,
        new_state={"email": user.email, "role": user.role.value},
        ip_address=ip_address,
    )
    await db.commit()
    await db.refresh(user)
    return user


@router.post("/login", response_model=TokenResponse)
async def login_json(
    payload: UserLogin,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Authenticate with JSON email & password and receive a Bearer JWT."""
    ip_address = request.client.host if request.client else None
    return await _authenticate_user(db, payload.email, payload.password, ip_address)


@router.post("/login/form", response_model=TokenResponse, include_in_schema=False)
async def login_oauth2_form(
    request: Request,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: AsyncSession = Depends(get_db),
):
    """OAuth2 password flow endpoint used by Swagger UI Authorize modal."""
    ip_address = request.client.host if request.client else None
    return await _authenticate_user(db, form_data.username, form_data.password, ip_address)


@router.get("/me", response_model=UserOut)
async def read_current_user(current_user: User = Depends(get_current_user)):
    """Return the authenticated user's profile."""
    return current_user
