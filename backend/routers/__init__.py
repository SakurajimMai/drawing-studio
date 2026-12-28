"""Modular domain routers for Drawing Studio.

CRITICAL DESIGN INVARIANT:
Every router handler resolves runtime services (`db`, `runtime`, `llm_runtime`, `drive`,
`comfy`, `workflows`, `tasks`, `gallery`, `auth`, `oauth_flows`, `model_downloader`,
`ext_manager`, `DATA`, `ROOT`, `settings()`, `emit()`, `spawn()`, etc.) dynamically via
`get_main()` at request time so unit tests that monkeypatch attributes directly on
`backend.main` work with 100% backward compatibility.
"""
from __future__ import annotations

import sys
from fastapi import FastAPI


def get_main():
    """Return the live `backend.main` module reference for late-bound state lookup."""
    mod = sys.modules.get('backend.main')
    if mod is not None:
        return mod
    from .. import main as _main
    return _main


def include_domain_routers(app: FastAPI) -> None:
    """Mount all decomposed domain routers onto `app` in deterministic route-precedence order."""
    from .auth_settings import router as auth_settings_router
    from .extensions_routes import router as extensions_router
    from .oauth_routes import router as oauth_router
    from .runtime_routes import router as runtime_router
    from .llm_routes import router as llm_router
    from .models_routes import router as models_router
    from .tasks_workflows_routes import router as tasks_workflows_router
    from .gallery_routes import router as gallery_router
    from .manga_routes import router as manga_router
    from .comic_routes import router as comic_router
    from .openai_compat import router as openai_compat_router

    app.include_router(auth_settings_router)
    app.include_router(extensions_router)
    app.include_router(oauth_router)
    app.include_router(runtime_router)
    app.include_router(llm_router)
    app.include_router(models_router)
    app.include_router(tasks_workflows_router)
    app.include_router(gallery_router)
    app.include_router(manga_router)
    app.include_router(comic_router)
    app.include_router(openai_compat_router)
