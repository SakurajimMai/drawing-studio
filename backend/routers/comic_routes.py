"""Multi-page creation jobs, independent of the manual studio draft."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from ..civitai import read_json_dict
from ..studio_engine.comic_plan import consistency_notes, plan_comic
from ..studio_engine.comic_runs import BUSY, TABLE, ComicRuns, edit_panel, get_panel
from . import get_main

router = APIRouter(prefix='/api/studio/comics')
runs = ComicRuns(get_main)


def _load(key):
    job = get_main().db.get(TABLE, key)
    if not job:
        raise HTTPException(404, '未找到该多页作品')
    return job


def _editable(key, revision):
    job = _load(key)
    if job['status'] in BUSY or key in runs.active:
        raise HTTPException(409, '作品制作中，请暂停后再改动')
    if revision != job['revision']:
        raise HTTPException(409, '作品已有更新，请刷新后再操作')
    return job


def _progress(job):
    panels = [p for page in job['pages'] for p in page['panels']]
    return {
        'total_pages': len(job['pages']), 'total_panels': len(panels),
        'ready_pages': sum(bool(page['image_id']) for page in job['pages']),
        'ready_panels': sum(bool(p['image_id']) for p in panels),
    }


def _details(job):
    return {**job, **_progress(job), 'notes': consistency_notes(job)}


@router.get('')
async def list_comics(project: str = ''):
    return {'items': [
        {**{k: job[k] for k in ('id', 'title', 'project', 'kind', 'status', 'updated_at')}, **_progress(job)}
        for job in get_main().db.list(TABLE) if not project or job['project'] == project
    ]}


@router.post('', status_code=201)
async def create_comic(request: Request):
    body = await read_json_dict(request)
    job = plan_comic(body)
    if body.get('start') is True:
        job['status'] = 'running'
    elif job['use_llm']:
        job['status'] = 'planning'
    job = get_main().db.save(TABLE, job)
    if job['status'] in BUSY:
        runs.launch(job)
    return _details(job)


@router.get('/{key}')
async def comic_detail(key: str, since: int = 0):
    job = _load(key)
    current = job.get('current') or {}
    progress = {}
    if current.get('step') == 'generate':
        panel = get_panel(job, current['page'], current['panel'])
        task = get_main().db.get('tasks', panel['task_id']) or {}
        progress = {k: task.get(k) for k in ('status', 'stage', 'progress')}
    if since == job['revision']:
        return {'unchanged': True, 'task': progress}
    return {**_details(job), 'task': progress}


@router.patch('/{key}/panels/{page}/{index}')
async def patch_comic_panel(key: str, page: int, index: int, request: Request):
    body = await read_json_dict(request)
    job = _editable(key, body.get('revision'))
    edit_panel(get_main().db, job, page, index, body)
    runs.save(job)
    return _details(job)


@router.post('/{key}/pause')
async def pause_comic(key: str):
    _load(key)
    return _details(runs.pause(key))


@router.post('/{key}/start', status_code=202)
async def start_comic(key: str, request: Request):
    body = await read_json_dict(request)
    job = _editable(key, body.get('revision'))
    if body.get('resume_focus') is not True:
        job['focus'] = None
    if 'redraw' in body:
        indices = body['redraw']
        if not isinstance(indices, list) or len(indices) != 2 or not all(type(i) is int for i in indices):
            raise ValueError('请选择要重绘的页和格')
        pi, si = indices
        panel = get_panel(job, pi, si)
        panel.update(task_id='', image_id='')
        job['pages'][pi]['image_id'] = ''
        job['focus'] = [pi, si]
    if 'new_edition' in body:
        ci = body['new_edition']
        if type(ci) is not int or not 0 <= ci < len(job['chapters']):
            raise ValueError('请选择要另存的章节')
        job['chapters'][ci].update(book_id='', published_ids=[])
    job.update(status='running', current=None, error='')
    runs.save(job)
    runs.launch(job)
    return _details(job)


@router.delete('/{key}', status_code=204)
async def delete_comic(key: str, revision: int):
    _editable(key, revision)
    get_main().db.delete(TABLE, key)
