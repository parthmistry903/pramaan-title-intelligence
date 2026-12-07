"""FastAPI app: JSON request logs, latency samples, the routers and /health (NFR-9, NFR-12). OpenAPI docs at
/api/v1/docs."""

import asyncio
import json
import logging
import time

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.db import engine, redis_client
from app.routes import admin, assembly, auth, jobs, model, options, parcels
from app.security import limit_writes


class JsonFormatter(logging.Formatter):
    """One JSON object per log line, so logs can be filtered and parsed by tools (NFR-12)."""

    def format(self, record: logging.LogRecord) -> str:
        entry = {"time": self.formatTime(record), "level": record.levelname, "logger": record.name}
        entry["message"] = record.getMessage()
        entry.update(getattr(record, "fields", {}))
        if record.exc_info:
            entry["error"] = self.formatException(record.exc_info)
        return json.dumps(entry)


handler = logging.StreamHandler()
handler.setFormatter(JsonFormatter())
logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
logging.getLogger("uvicorn").handlers = [handler]  # uvicorn's own startup and error lines become JSON too
log = logging.getLogger("pramaan.api")
HEALTH = "/api/v1/health"

# Docs live under /api/v1 so the browser reaches them through web's same-origin proxy, like everything else. Every
# route counts writes per client (security.limit_writes); reads are cheap and change nothing, so they are not limited.
# Unhandled errors answer a bare "Internal Server Error": the traceback goes to the log, never to the client.
app = FastAPI(
    title="Pramaan API",
    version="1.1",
    docs_url="/api/v1/docs",
    openapi_url="/api/v1/openapi.json",
    redoc_url=None,
    dependencies=[Depends(limit_writes)],
)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    started = time.perf_counter()
    response = await call_next(request)
    fields = {
        "method": request.method,
        "path": request.url.path,
        "status": response.status_code,
        "ms": round((time.perf_counter() - started) * 1000, 1),
        "client": request.client.host if request.client else None,  # real IP via X-Forwarded-For (see compose)
    }
    log.info("request", extra={"fields": fields})
    if request.url.path != HEALTH:  # the healthcheck every 10 s would crowd out real requests
        await asyncio.to_thread(admin.remember_latency, fields["ms"])  # a Redis call: off the event loop
    return response


for router in (auth.router, parcels.router, jobs.router, model.router, options.router, assembly.router, admin.router):
    app.include_router(router, prefix="/api/v1")


@app.get(HEALTH, tags=["health"])
def health() -> JSONResponse:
    """Public: can the API reach the database and Redis? Docker uses it as the api healthcheck (NFR-9)."""
    status = {"database": "ok", "redis": "ok"}
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:  # any failure means "down"; the log keeps the reason
        log.exception("health: database unreachable")
        status["database"] = "down"
    try:
        redis_client.ping()
    except Exception:
        log.exception("health: redis unreachable")
        status["redis"] = "down"
    healthy = all(value == "ok" for value in status.values())
    return JSONResponse({"status": "ok" if healthy else "degraded", **status}, 200 if healthy else 503)
