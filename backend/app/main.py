import time
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse

from app.api.routes import router
from app.core.monitoring import get_runtime_monitor

DASHBOARD_HTML = Path(__file__).resolve().parent / "dashboard" / "index.html"


def create_app() -> FastAPI:
    app = FastAPI(title="JUDOL RADAR", version="0.1.0")
    monitor = get_runtime_monitor()

    @app.middleware("http")
    async def monitor_requests(request: Request, call_next):
        t0 = time.monotonic()
        response = await call_next(request)
        elapsed_ms = (time.monotonic() - t0) * 1000.0
        monitor.record_request(request.url.path, response.status_code, elapsed_ms)
        return response

    app.include_router(router, prefix="/api")

    @app.get("/dashboard", response_class=HTMLResponse, include_in_schema=False)
    def dashboard() -> HTMLResponse:
        return HTMLResponse(DASHBOARD_HTML.read_text(encoding="utf-8"))

    return app


app = create_app()
