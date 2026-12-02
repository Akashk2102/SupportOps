from fastapi import APIRouter

from app.api.v1.endpoints import admin, auth, categories, tickets

api_router = APIRouter()
api_router.include_router(auth.router, prefix="/auth", tags=["Authentication"])
api_router.include_router(tickets.router, prefix="/tickets", tags=["Tickets"])
api_router.include_router(categories.router, prefix="/categories", tags=["Categories"])
api_router.include_router(admin.router, prefix="/admin", tags=["Administration"])
