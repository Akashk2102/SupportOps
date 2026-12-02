import uuid
from collections.abc import Callable
from fastapi import Depends
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.exceptions import ForbiddenException, UnauthorizedException
from app.core.security import decode_access_token
from app.models.enums import UserRole
from app.models.user import User

oauth2_scheme = OAuth2PasswordBearer(tokenUrl=f"{settings.API_V1_STR}/auth/login/form")


async def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Authenticate request via Bearer JWT and load the User ORM record."""
    payload = decode_access_token(token)
    subject = payload.get("sub")
    try:
        user_id = uuid.UUID(subject)
    except (ValueError, TypeError) as exc:
        raise UnauthorizedException(message="Invalid user identifier in token") from exc

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if user is None:
        raise UnauthorizedException(message="User associated with token no longer exists")
    if not user.is_active:
        raise ForbiddenException(message="Account is deactivated", code="ACCOUNT_INACTIVE")
    return user


def require_roles(*allowed_roles: UserRole) -> Callable:
    """Dependency factory enforcing Role-Based Access Control (RBAC)."""

    async def role_checker(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in allowed_roles:
            allowed_str = ", ".join(r.value for r in allowed_roles)
            raise ForbiddenException(
                message=f"Access denied. Required role(s): {allowed_str}",
                code="INSUFFICIENT_PERMISSIONS",
            )
        return current_user

    return role_checker
