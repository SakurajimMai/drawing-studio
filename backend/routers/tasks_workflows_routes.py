"""Presets, ComfyUI workflows, SeedVR2 catalog, generation tasks, and upload staging routes."""
from __future__ import annotations

import io
import uuid
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

from . import get_main

router = APIRouter()


@router.get('/api/presets')
async def presets():
    return get_main().db.list('presets')


@router.post('/api/presets')
async def save_preset(request: Request):
    return get_main().db.save('presets', await request.json())


@router.delete('/api/presets/{preset_id}')
async def remove_preset(preset_id: str):
    return {'ok': get_main().db.delete('presets', preset_id)}


@router.get('/api/workflows')
async def list_workflows():
    return get_main().workflows.list()


@router.post('/api/workflows/sync-defaults')
async def sync_default_workflows():
    m = get_main()
    return m.workflows.sync_bundled(m.ROOT / 'workflows')


@router.get('/api/seedvr2/catalog')
async def seedvr2_catalog():
    from ..workflows import SEEDVR2_MODELS, SEEDVR2_PRESETS
    return {'models': SEEDVR2_MODELS, 'presets': SEEDVR2_PRESETS}


@router.get('/api/workflows/{workflow_id}')
async def get_workflow(workflow_id: str):
    result = get_main().workflows.get(workflow_id)
    if not result:
        raise HTTPException(404, '工作流不存在')
    return result


@router.post('/api/workflows')
async def save_workflow(request: Request):
    m = get_main()
    body = await request.json()
    raw = body.get('workflow') or body.get('prompt') or {}
    info = await m.comfy.request('GET', '/object_info') if isinstance(raw, dict) and isinstance(raw.get('nodes'), list) else None
    return m.workflows.save(body, object_info=info)


@router.delete('/api/workflows/{workflow_id}')
async def delete_workflow(workflow_id: str):
    return {'ok': get_main().workflows.delete(workflow_id)}


@router.get('/api/tasks')
async def task_list(
    status: str = '',
    kind: str = '',
    model: str = '',
    date: str = '',
    page: int | None = None,
    limit: int | None = None,
    paginated: bool = False,
    include_active: bool = False,
):
    m = get_main()
    if hasattr(m.db, 'query_tasks'):
        return m.db.query_tasks(
            status=status,
            kind=kind,
            model=model,
            date=date,
            page=page,
            limit=limit,
            paginated=paginated,
            include_active=include_active,
        )
    rows = m.db.list('tasks')
    images = m.db.ids('gallery') if hasattr(m.db, 'ids') else {r['id'] for r in m.db.list('gallery')}
    visible = []
    for row in rows:
        results = [r for r in row.get('results', []) if (r if isinstance(r, str) else r.get('id')) in images]
        if row.get('status') == 'completed' and not results:
            continue
        visible.append({**row, 'results': results})
    return visible


@router.post('/api/tasks', status_code=202)
async def submit_task(request: Request):
    m = get_main()
    task = await m.tasks.submit(await request.json())
    ext_mgr = getattr(m, 'ext_manager', None)
    if ext_mgr is not None:
        await ext_mgr.emit_hook('task_submitted', task)
    return task


@router.get('/api/tasks/{task_id}')
async def task_status(task_id: str):
    row = get_main().db.get('tasks', task_id)
    if not row:
        raise HTTPException(404, '任务不存在')
    return row


@router.post('/api/tasks/{task_id}/cancel')
async def cancel_task(task_id: str):
    return await get_main().tasks.cancel(task_id)


@router.post('/api/uploads')
async def upload_image(file: UploadFile = File(...)):
    m = get_main()
    content = await file.read()
    suffix = Path(file.filename or '').suffix.lower()
    is_video_file = suffix in {'.mp4', '.webm', '.mov', '.mkv'} or (file.content_type or '').startswith('video/')
    if is_video_file:
        if not content:
            raise HTTPException(400, '视频文件为空')
        if suffix not in {'.mp4', '.webm', '.mov', '.mkv'}:
            suffix = '.mp4'
    else:
        from PIL import Image
        try:
            Image.open(io.BytesIO(content)).verify()
        except Exception:
            raise HTTPException(400, '无法读取图片')
        if not suffix:
            suffix = '.png'
    folder = m.DATA / 'uploads'
    folder.mkdir(exist_ok=True)
    filename = uuid.uuid4().hex + suffix
    path = folder / filename
    path.write_bytes(content)
    return {
        'id': filename,
        'path': filename,
        'url': '/api/uploads/' + filename,
        'media_type': 'video' if is_video_file else 'image',
    }


@router.get('/api/uploads/{filename}')
async def uploaded_file(filename: str):
    path = get_main().DATA / 'uploads' / Path(filename).name
    if not path.is_file():
        raise HTTPException(404, '图片不存在')
    return FileResponse(path)
