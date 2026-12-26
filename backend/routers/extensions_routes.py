"""Extension & plugin introspection and hot-reload routes (`/api/extensions*`)."""
from __future__ import annotations

from fastapi import APIRouter

from . import get_main

router = APIRouter()


@router.get('/api/extensions')
async def get_extensions():
    m = get_main()
    return m.ext_manager.summary()


@router.post('/api/extensions/reload')
async def reload_extensions():
    m = get_main()
    return m.ext_manager.reload_manifests()
