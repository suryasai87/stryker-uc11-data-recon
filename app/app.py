"""Stryker UC11 Data Reconciliation — FastAPI monolith (Databricks Apps entry point: ``python app.py``).

* ``/api/*``  the API (``backend/routers/api.py``)
* ``/``       the built React UI from ``app/static`` (``/assets`` bundles + SPA fallback, registered AFTER every API
              route); without a build, ``/`` answers a short notice instead of failing.
* startup     migrations → seed config / routes → baseline publication → job-run poller, SLA sweep, outbox
              dispatcher, all in the background (``backend/background.py``); a store outage never blocks startup.
* errors      ``AppError`` → ``{detail, code}`` with its status; request validation → 400; an unexpected error on a
              GET answers a labelled empty payload (reads never 5xx).
"""
from __future__ import annotations

import logging
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from fastapi import FastAPI, Request  # noqa: E402
from fastapi.exceptions import RequestValidationError  # noqa: E402
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from starlette.exceptions import HTTPException as StarletteHTTPException  # noqa: E402

from backend import __version__  # noqa: E402
from backend.core.errors import AppError  # noqa: E402
from backend import background  # noqa: E402
from backend.routers.api import router  # noqa: E402

logging.basicConfig(level=os.environ.get("RECON_LOG_LEVEL", "INFO").upper(),
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("recon.app")
STATIC_DIR = APP_DIR / "static"


@asynccontextmanager
async def lifespan(_: FastAPI):
    if os.environ.get("RECON_BACKGROUND", "true").lower() not in ("0", "false"):
        background.start()
    yield
    try:
        from backend.core import lakebase

        lakebase.close_all()
    except Exception:  # noqa: BLE001
        log.debug("pool shutdown failed", exc_info=True)


def create_app() -> FastAPI:
    app = FastAPI(title="Stryker UC11 Data Reconciliation", version=__version__, lifespan=lifespan,
                  docs_url="/api/docs", redoc_url=None, openapi_url="/api/openapi.json")

    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(exc.body(), status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        parts = []
        for e in exc.errors()[:5]:
            loc = ".".join(str(x) for x in e.get("loc", []) if x not in ("body", "query", "path"))
            parts.append(f"{loc}: {e.get('msg')}" if loc else str(e.get("msg")))
        return JSONResponse({"detail": "; ".join(parts) or "invalid request", "code": "validation"}, status_code=400)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, f"http_{exc.status_code}")
        return JSONResponse({"detail": str(exc.detail), "code": code}, status_code=exc.status_code)

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled error on %s %s", request.method, request.url.path)
        if request.method == "GET" and request.url.path.startswith("/api/"):
            return JSONResponse({"source": "synthetic", "as_of": None, "rows": [],
                                 "degraded_reason": f"unexpected error ({type(exc).__name__})"}, status_code=200)
        return JSONResponse({"detail": f"unexpected error ({type(exc).__name__})", "code": "internal"}, status_code=500)

    app.include_router(router)

    if (STATIC_DIR / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="ui-bundles")

    @app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
    def _api_not_found(rest: str) -> JSONResponse:
        return JSONResponse({"detail": f"no API route /api/{rest}", "code": "not_found"}, status_code=404)

    @app.get("/{full_path:path}", include_in_schema=False)
    def _spa(full_path: str):
        root = STATIC_DIR.resolve()
        if full_path:
            candidate = (root / full_path).resolve()
            if candidate.is_file() and root in candidate.parents:
                return FileResponse(candidate)
        index = root / "index.html"
        if index.is_file():
            return FileResponse(index, headers={"Cache-Control": "no-cache"})
        return HTMLResponse("<!doctype html><title>Stryker UC11 Data Reconciliation</title>"
                            "<body style='font-family:system-ui;padding:2rem'><h1>Stryker UC11 Data Reconciliation</h1>"
                            "<p>The API is running (<a href='/api/health'>/api/health</a>, "
                            "<a href='/api/docs'>/api/docs</a>). The web UI has not been built into "
                            "<code>app/static</code> for this deployment yet.</p></body>")

    return app


app = create_app()

if __name__ == "__main__":
    import uvicorn

    # Databricks Apps injects DATABRICKS_APP_PORT (bind it, or the proxy answers 502); RECON_PORT is for local runs
    port = int(os.environ.get("DATABRICKS_APP_PORT") or os.environ.get("RECON_PORT") or "8000")
    uvicorn.run(app, host="0.0.0.0", port=port, workers=1,
                log_level=os.environ.get("RECON_LOG_LEVEL", "info").lower(), proxy_headers=True, forwarded_allow_ips="*")
