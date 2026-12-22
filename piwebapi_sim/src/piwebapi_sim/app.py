"""FastAPI application factory."""
from __future__ import annotations

from fastapi import FastAPI

from .config import Settings
from .db import Store
from .errors import install_error_handlers
from .htmlview import install_html_view
from .routers import af, batch, points, simulator, streams, streamsets, system
from .selected import install_selected_fields
from .seed import load_seed


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    app = FastAPI(title="PI Web API Simulator", version="0.1.0", redirect_slashes=False)
    app.state.settings = settings
    store = Store(settings.db_path)
    load_seed(store, settings.seed_path, settings)
    app.state.store = store
    install_error_handlers(app)
    install_selected_fields(app)
    install_html_view(app)  # added last = outermost: renders the already-filtered JSON
    app.include_router(system.router)
    app.include_router(points.router)
    app.include_router(streams.router)
    app.include_router(streamsets.router)
    app.include_router(af.router)
    app.include_router(batch.router)
    app.include_router(simulator.token_router)
    app.include_router(simulator.router)
    return app
