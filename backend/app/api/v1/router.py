from fastapi import APIRouter

from app.api.v1.endpoints import admin, ai, analytics, auth, subscriptions, connections, dashboards, history, query, saved_queries, health, organizations, microsoft

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(microsoft.router)
api_router.include_router(health.router)
api_router.include_router(organizations.router)
api_router.include_router(connections.router)
api_router.include_router(ai.router)
api_router.include_router(query.router)
api_router.include_router(history.router)
api_router.include_router(saved_queries.router)
api_router.include_router(dashboards.router)
api_router.include_router(analytics.router)
api_router.include_router(subscriptions.router)
api_router.include_router(admin.router)
