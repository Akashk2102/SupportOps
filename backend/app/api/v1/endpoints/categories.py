import uuid
from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_roles
from app.core.database import get_db
from app.core.exceptions import ConflictException, NotFoundException
from app.core.redis_client import cache_delete, cache_get_json, cache_set_json
from app.models.category import Category
from app.models.enums import UserRole
from app.models.user import User
from app.schemas.ticket import CategoryCreate, CategoryOut, CategoryUpdate
from app.services.audit_service import record_audit_log

router = APIRouter()
ACTIVE_CATEGORIES_CACHE_KEY = "supportops:categories:active"


@router.get("", response_model=list[CategoryOut])
async def list_categories(
    include_inactive: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List support categories (cached in Redis for active category lookups)."""
    show_all = include_inactive and current_user.role == UserRole.ADMIN
    if not show_all:
        cached = await cache_get_json(ACTIVE_CATEGORIES_CACHE_KEY)
        if cached is not None:
            return cached

    query = select(Category).order_by(Category.name.asc())
    if not show_all:
        query = query.where(Category.is_active.is_(True))
    result = await db.execute(query)
    categories = list(result.scalars().all())

    if not show_all:
        serialized = [CategoryOut.model_validate(c).model_dump(mode="json") for c in categories]
        await cache_set_json(ACTIVE_CATEGORIES_CACHE_KEY, serialized, ttl_seconds=60)

    return categories


@router.post("", response_model=CategoryOut, status_code=status.HTTP_201_CREATED)
async def create_category(
    payload: CategoryCreate,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Create a new support category and routing team mapping (Admin only)."""
    name = payload.name.strip()
    existing = await db.execute(select(Category).where(Category.name == name))
    if existing.scalar_one_or_none() is not None:
        raise ConflictException(
            message=f"Category '{name}' already exists",
            code="CATEGORY_ALREADY_EXISTS",
        )

    category = Category(
        name=name,
        description=payload.description.strip() if payload.description else None,
        default_routing_team=payload.default_routing_team.strip(),
        is_active=True,
    )
    db.add(category)
    await db.flush()

    await record_audit_log(
        db,
        action="CATEGORY_CREATED",
        user_id=current_user.id,
        new_state={"category_id": str(category.id), "name": category.name},
        ip_address=request.client.host if request.client else None,
    )
    await db.commit()
    await db.refresh(category)
    await cache_delete(ACTIVE_CATEGORIES_CACHE_KEY)
    return category


@router.patch("/{category_id}", response_model=CategoryOut)
async def update_category(
    category_id: uuid.UUID,
    payload: CategoryUpdate,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Update category properties or toggle active status (Admin only)."""
    result = await db.execute(select(Category).where(Category.id == category_id))
    category = result.scalar_one_or_none()
    if category is None:
        raise NotFoundException(message="Category not found", code="CATEGORY_NOT_FOUND")

    old_state = {
        "name": category.name,
        "default_routing_team": category.default_routing_team,
        "is_active": category.is_active,
    }

    if payload.name is not None:
        new_name = payload.name.strip()
        if new_name != category.name:
            dup = await db.execute(select(Category).where(Category.name == new_name))
            if dup.scalar_one_or_none() is not None:
                raise ConflictException(
                    message=f"Category '{new_name}' already exists",
                    code="CATEGORY_ALREADY_EXISTS",
                )
            category.name = new_name

    if payload.description is not None:
        category.description = payload.description.strip()
    if payload.default_routing_team is not None:
        category.default_routing_team = payload.default_routing_team.strip()
    if payload.is_active is not None:
        category.is_active = payload.is_active

    await record_audit_log(
        db,
        action="CATEGORY_UPDATED",
        user_id=current_user.id,
        old_state=old_state,
        new_state={
            "name": category.name,
            "default_routing_team": category.default_routing_team,
            "is_active": category.is_active,
        },
        ip_address=request.client.host if request.client else None,
    )
    await db.commit()
    await db.refresh(category)
    await cache_delete(ACTIVE_CATEGORIES_CACHE_KEY)
    return category
