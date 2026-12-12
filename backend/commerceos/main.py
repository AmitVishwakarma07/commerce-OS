from fastapi import Depends, FastAPI
from sqlalchemy import text
from sqlalchemy.orm import Session

from commerceos.api.accounts import router as accounts_router
from commerceos.api.analytics import router as analytics_router
from commerceos.api.customers import router as customers_router
from commerceos.api.identity import router as identity_router
from commerceos.api.imports import router as imports_router
from commerceos.api.inventory import router as inventory_router
from commerceos.api.team import router as team_router
from commerceos.api.tools import router as tools_router
from commerceos.db import get_session

app = FastAPI(
    title="CommerceOS API",
    version="0.1.0",
    description="Local-first commerce sales, profitability, and inventory analytics.",
)
app.include_router(analytics_router)
app.include_router(customers_router)
app.include_router(accounts_router)
app.include_router(identity_router)
app.include_router(inventory_router)
app.include_router(imports_router)
app.include_router(tools_router)
app.include_router(team_router)


@app.get("/healthz/live", tags=["health"])
def liveness() -> dict[str, str]:
    return {"status": "alive"}


@app.get("/healthz/ready", tags=["health"])
def readiness(session: Session = Depends(get_session)) -> dict[str, str]:
    session.execute(text("SELECT 1"))
    return {"status": "ready"}
