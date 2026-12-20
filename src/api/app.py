"""FastAPI application: mounts the routers, allows the Vite dev origin, and (in
production) serves the built client. Run locally:

    DRY_RUN=true uvicorn src.api.app:app --host 127.0.0.1 --port 8000
"""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from .deps import get_config
from .routers import (account, armlive, conductor, config, decisions, dissect,
                      events, family, members, portfolio, prices, reference, runs,
                      security, signals, status)

app = FastAPI(title="stockMarket desk", version="1.0")

# Vite dev server origin (the client runs there during development and proxies
# /api here; in production the client is served from this same origin).
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

for r in (portfolio, signals, decisions, prices, reference, runs, security,
          members, family, config, armlive, status, events, conductor,
          account, dissect):
    app.include_router(r.router)


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "dry_run": get_config().dry_run}


# Serve the built SPA if it exists (client/dist). Mounted last so /api wins.
_DIST = Path(__file__).resolve().parents[2] / "client" / "dist"
if _DIST.exists():
    app.mount("/", StaticFiles(directory=str(_DIST), html=True), name="spa")
