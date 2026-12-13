"""FastAPI app: routes, health probes, correlation-id + JSON access log."""
import json
import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.config import get_settings
from app.db import Base, engine
from app.routes import router

logging.basicConfig(level=logging.INFO, format="%(message)s")
log = logging.getLogger("noc")


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)          # demo convenience; use Alembic migrations in prod
    yield


app = FastAPI(title=get_settings().app_name, version="1.0.0", lifespan=lifespan,
              description="Mock 4G/5G NOC alarms & KPIs API. AI agents may only PROPOSE actions; "
                          "NOC engineers approve them (four-eyes rule).")
app.include_router(router)


@app.middleware("http")
async def correlation_and_access_log(request: Request, call_next):
    cid = request.headers.get("X-Correlation-ID", str(uuid.uuid4()))
    start = time.perf_counter()
    response = await call_next(request)
    response.headers["X-Correlation-ID"] = cid
    log.info(json.dumps({"cid": cid, "method": request.method, "path": request.url.path,
                         "status": response.status_code,
                         "ms": round((time.perf_counter() - start) * 1000, 1)}))
    return response


@app.get("/health/live", tags=["health"])
def live():
    return {"status": "ok"}


@app.get("/health/ready", tags=["health"])
def ready():
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except SQLAlchemyError:
        return JSONResponse({"status": "db-unavailable"}, status_code=503)
    return {"status": "ready"}
