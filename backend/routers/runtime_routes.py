"""Image GPU runtime, CU accounting, and ComfyUI HTTP/WebSocket proxy routes."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request, WebSocket

from . import get_main

log = logging.getLogger(__name__)
router = APIRouter()


def _has_active_gpu_work() -> bool:
    m = get_main()
    has_active = (
        m.db.active_task_count() > 0
        if hasattr(m.db, 'active_task_count')
        else any(t['status'] in {'queued', 'running'} for t in m.db.list('tasks'))
    )
    return (
        has_active
        or any(lock.locked() for lock in m.sync_locks.values())
        or any(not t.done() for t in m.sync_tasks.values())
    )


def _effective_runtime_mode(state, config) -> str:
    mode = (state or {}).get('mode') or (config or {}).get('mode') or 'temporary'
    return str(mode).strip().lower()


def _compute_runtime_idle_anchor(state, *extra_sources, now=None) -> float:
    cur = float(now if now is not None else time.time())
    ready_at = (state or {}).get('ready_at')
    floor = (
        float(ready_at)
        if ready_at is not None
        else float((state or {}).get('last_activity') or (state or {}).get('started_at') or cur)
    )
    candidates = [floor]
    for raw in ((state or {}).get('last_activity'), *extra_sources):
        if raw is None:
            continue
        val = float(raw)
        if floor <= val <= cur + 5.0:
            candidates.append(val)
    return max(candidates)


def _compute_idle_anchor(state, *, now=None) -> float:
    m = get_main()
    return _compute_runtime_idle_anchor(
        state,
        getattr(m.runtime, 'last_activity', None),
        getattr(m.tasks, 'last_activity', None),
        m.last_sync_activity,
        now=now,
    )


def _compute_llm_idle_anchor(state, *, now=None) -> float:
    m = get_main()
    return _compute_runtime_idle_anchor(state, getattr(m.llm_runtime, 'last_activity', None), now=now)


async def _run_idle_watchdog_for(
    rt, *, config_fn, is_busy_fn, anchor_fn, reason_prefix: str, log_label: str, on_stopped=None, now=None
) -> bool:
    if rt is None:
        return False
    state = await rt.status()
    cfg = config_fn()
    if state.get('state') != 'ready' or _effective_runtime_mode(state, cfg) == 'persistent' or is_busy_fn():
        return False
    try:
        idle_minutes = float(cfg.get('idle_minutes', 60))
    except (TypeError, ValueError):
        idle_minutes = 60.0
    threshold_s = max(1.0, idle_minutes) * 60.0
    cur = float(now if now is not None else time.time())
    if cur - anchor_fn(state, now=cur) <= threshold_s:
        return False
    latest_handle = rt.handle if isinstance(getattr(rt, 'handle', None), dict) else {}
    latest_state = {**state, **latest_handle}
    if 'last_activity' in state and state.get('last_activity') is not None:
        h_act = latest_handle.get('last_activity')
        s_act = float(state['last_activity'])
        latest_state['last_activity'] = max(s_act, float(h_act)) if h_act is not None else s_act
    latest_cfg = config_fn()
    if latest_state.get('state') != 'ready' or _effective_runtime_mode(latest_state, latest_cfg) == 'persistent' or is_busy_fn():
        return False
    if now is None:
        cur = time.time()
    latest_last = anchor_fn(latest_state, now=cur)
    idle_s = cur - latest_last
    if idle_s <= threshold_s:
        return False
    reason = f'{reason_prefix}（已空闲 {idle_s / 60.0:.1f} 分钟 > 阈值 {idle_minutes:g} 分钟）'
    log.info(
        'Idle watchdog stopping %s: %s (mode=%s, ready_at=%s, anchor=%s)',
        log_label, reason, _effective_runtime_mode(latest_state, latest_cfg), latest_state.get('ready_at'), latest_last,
    )
    await rt.stop(reason=reason, trigger='idle_watchdog', require_ready=True)
    if on_stopped is not None:
        on_stopped()
    return True


async def idle_watchdog_tick(*, now=None) -> bool:
    m = get_main()
    return await _run_idle_watchdog_for(
        m.runtime,
        config_fn=lambda: m.settings(),
        is_busy_fn=_has_active_gpu_work,
        anchor_fn=_compute_idle_anchor,
        reason_prefix='空闲超时自动关机',
        log_label='runtime',
        on_stopped=lambda: (
            m._reset_gpu_model_states(reason='idle_watchdog', new_endpoint=''),
            m._invalidate_task_caches(),
        ),
        now=now,
    )


async def llm_idle_watchdog_tick(*, now=None) -> bool:
    m = get_main()
    return await _run_idle_watchdog_for(
        m.llm_runtime,
        config_fn=lambda: (m.llm_runtime.get_config() if hasattr(m.llm_runtime, 'get_config') else {}),
        is_busy_fn=lambda: int(getattr(m.llm_runtime, '_active_requests', 0) or 0) > 0,
        anchor_fn=_compute_llm_idle_anchor,
        reason_prefix='大模型空闲超时自动关机',
        log_label='LLM runtime',
        now=now,
    )


async def idle_watchdog() -> None:
    m = get_main()
    while True:
        try:
            await asyncio.sleep(30)
            await m.idle_watchdog_tick()
            await m.llm_idle_watchdog_tick()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception('Idle watchdog tick failed')


async def _query_runtime_gpus(rt, account_id: str | None = None):
    from ..runtime import normalize_colab_account_id
    aid = rt._effective_account_id(account_id) if hasattr(rt, '_effective_account_id') else normalize_colab_account_id(account_id)
    inst_dict = getattr(rt, '__dict__', {})
    oauth_obj = getattr(rt, 'oauth', None)
    if (
        oauth_obj is not None
        and hasattr(oauth_obj, 'path_for')
        and 'gpus' not in inst_dict
        and '_tun' not in inst_dict
        and not oauth_obj.path_for(aid).is_file()
    ):
        return {
            'gpus': [],
            'balance': None,
            'consumption_rate': None,
            'assignments_count': None,
            'cpu_available': True,
            'account_id': aid,
            'configured': False,
        }
    res = await rt.gpus(account_id=account_id)
    return {**res, 'configured': True} if isinstance(res, dict) and 'configured' not in res else res


@router.get('/api/runtime')
async def runtime_status():
    m = get_main()
    state = await m.runtime.status()
    cfg = m.settings() if callable(getattr(m, 'settings', None)) else {}
    state['queue_count'] = (
        m.db.active_task_count()
        if hasattr(m.db, 'active_task_count')
        else len([t for t in m.db.list('tasks') if t['status'] in {'queued', 'running'}])
    )
    state.setdefault('idle_minutes', (cfg or {}).get('idle_minutes', 60))
    state.setdefault(
        'account_id',
        state.get('colab_account') or state.get('active_colab_account') or (cfg or {}).get('active_colab_account') or 'default',
    )
    state['comfy_url'] = '/comfy/' if state.get('state') == 'ready' else None
    return state


@router.get('/api/runtime/accounts')
async def list_runtime_accounts():
    """Return sanitized Colab account slots (no email or host path_hint) and live runtime occupancy."""
    from ..runtime import normalize_colab_account_id
    m = get_main()
    cfg = m.settings() if callable(getattr(m, 'settings', None)) else {}
    raw_active = (cfg or {}).get('active_colab_account') or 'default'
    try:
        active_id = normalize_colab_account_id(raw_active)
    except ValueError:
        active_id = 'default'

    if m.runtime is not None and getattr(m.runtime, 'oauth', None) is not None and m.drive is not None:
        raw_accounts = m._oauth_manager().colab_accounts()
        active_id = m.runtime.oauth.active_account_id
    else:
        oauth_obj = getattr(m.runtime, 'oauth', None) or getattr(m.llm_runtime, 'oauth', None)
        meta_by_id: dict[str, dict] = {}
        for item in ((cfg or {}).get('colab_accounts') or []):
            if isinstance(item, dict) and item.get('id'):
                try:
                    aid = normalize_colab_account_id(item['id'])
                except ValueError:
                    continue
                meta_by_id[aid] = item
        if oauth_obj is not None and hasattr(oauth_obj, 'list_colab_account_ids'):
            ids = list(oauth_obj.list_colab_account_ids())
        else:
            ids = ['default', *[k for k in meta_by_id if k != 'default']]
        for k in meta_by_id:
            if k not in ids:
                ids.append(k)
        if active_id not in ids:
            ids.append(active_id)
        raw_accounts = []
        for aid in ids:
            meta = meta_by_id.get(aid) or {}
            if 'configured' in meta:
                is_cfg = bool(meta.get('configured'))
            elif oauth_obj is not None and hasattr(oauth_obj, 'path_for'):
                is_cfg = oauth_obj.path_for(aid).is_file()
            else:
                is_cfg = False
            raw_accounts.append({
                'id': aid,
                'label': meta.get('label') or ('主账号' if aid == 'default' else aid),
                'configured': is_cfg,
                'active': aid == active_id,
            })

    sanitized_accounts = [
        {
            'id': str(acc['id']),
            'label': str(acc.get('label') or ('主账号' if acc['id'] == 'default' else acc['id'])),
            'configured': bool(acc.get('configured')),
            'active': bool(acc.get('active')),
        }
        for acc in (raw_accounts or [])
        if isinstance(acc, dict) and acc.get('id')
    ]

    img_h = getattr(m.runtime, 'handle', None) if m.runtime is not None else {}
    if not isinstance(img_h, dict):
        img_h = {}
    llm_rt = m.llm_runtime
    llm_h = getattr(llm_rt, 'handle', None) if llm_rt is not None else {}
    if not isinstance(llm_h, dict):
        llm_h = {}
    llm_cfg_acc = ''
    if llm_rt is not None and hasattr(llm_rt, 'get_config'):
        try:
            llm_cfg_acc = str((llm_rt.get_config() or {}).get('account_id') or '')
        except Exception:
            llm_cfg_acc = ''

    def _racing_ids(h: dict) -> list[str]:
        if h.get('gpu_strategy') != 'race' or h.get('state') not in {'allocating', 'waiting_for_capacity'}:
            return []
        return [
            str(t.get('account_id'))
            for t in (h.get('race_targets') or [])
            if isinstance(t, dict) and t.get('account_id')
        ]

    return {
        'active_colab_account': active_id,
        'configured_count': sum(1 for a in sanitized_accounts if a['configured']),
        'accounts': sanitized_accounts,
        'runtimes': {
            'image': {
                'state': img_h.get('state') or 'off',
                'account_id': img_h.get('colab_account') or active_id,
                'gpu': img_h.get('actual_gpu') or img_h.get('gpu'),
                'gpu_strategy': img_h.get('gpu_strategy') or 'single',
                'winning_account': img_h.get('winning_account'),
                'winning_gpu': img_h.get('winning_gpu'),
                'racing_accounts': _racing_ids(img_h),
            },
            'llm': {
                'state': llm_h.get('state') or 'off',
                'account_id': llm_h.get('colab_account') or llm_cfg_acc or active_id,
                'gpu': llm_h.get('actual_gpu') or llm_h.get('gpu'),
                'gpu_strategy': llm_h.get('gpu_strategy') or 'single',
                'winning_account': llm_h.get('winning_account'),
                'winning_gpu': llm_h.get('winning_gpu'),
                'racing_accounts': _racing_ids(llm_h),
            },
        },
    }


@router.get('/api/runtime/gpus')
async def gpu_list(account_id: str | None = None):
    return await _query_runtime_gpus(get_main().runtime, account_id=account_id)


@router.get('/api/runtime/logs')
async def runtime_logs():
    return (await get_main().runtime.status()).get('logs', [])


@router.post('/api/runtime/start', status_code=202)
async def start_runtime(request: Request):
    from ..civitai import read_json_dict
    from ..runtime import HIGH_RAM_FIXED_GPUS, normalize_colab_account_id
    m = get_main()
    body = await read_json_dict(request, allow_empty=True)
    cfg = m.settings()
    gpu, mode = body.get('gpu', 'G4'), body.get('mode', cfg.get('mode', 'temporary'))
    raw_account = body.get('account_id') or body.get('colab_account')
    account_id = None
    if raw_account is not None and str(raw_account).strip() != '':
        try:
            account_id = normalize_colab_account_id(raw_account)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
    raw_high_ram = body.get('high_ram')
    high_ram = bool(raw_high_ram) if raw_high_ram is not None else None
    policy_kwargs = {
        'gpu_strategy': body.get('gpu_strategy', 'single'),
        'fallback_gpus': body.get('fallback_gpus'),
        'race_targets': body.get('race_targets'),
        'min_vram_gb': body.get('min_vram_gb', 0),
        'auto_retry': body.get('auto_retry'),
        'max_retries': body.get('max_retries'),
        'retry_interval': body.get('retry_interval'),
        'high_ram': high_ram,
    }
    try:
        accepted = m.runtime.reserve_start(gpu, mode, account_id=account_id, **policy_kwargs)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from None
    settings_patch = {}
    is_race = str(policy_kwargs['gpu_strategy'] or '').strip().lower() == 'race'
    if not is_race and account_id is not None and account_id != (cfg.get('active_colab_account') or 'default'):
        settings_patch['active_colab_account'] = account_id
        m.runtime._quota = None
        m.runtime._quota_checked = 0.0
    primary_upper = str(gpu or '').strip().upper()
    can_persist_high_ram = policy_kwargs['gpu_strategy'] in {'fallback', 'race'} or primary_upper not in HIGH_RAM_FIXED_GPUS
    if high_ram is not None and can_persist_high_ram and bool(cfg.get('high_ram')) != high_ram:
        settings_patch['high_ram'] = high_ram
    if settings_patch:
        m.db.save('settings', {'id': 'main', **settings_patch})
    m._reset_gpu_model_states(reason='runtime_starting', new_endpoint='')
    m.spawn(m.runtime.start(gpu, mode, reserved=True, account_id=account_id, **policy_kwargs))
    return accepted


@router.post('/api/runtime/stop')
async def stop_runtime():
    m = get_main()
    res = await m.runtime.stop(reason='手动关机', trigger='manual')
    m._reset_gpu_model_states(reason='manual_stop', new_endpoint='')
    m._invalidate_task_caches()
    return res


async def _do_reset_runtime(reason: str):
    m = get_main()
    res = await m.runtime.reset()
    m._reset_gpu_model_states(reason=reason, new_endpoint='')
    m._invalidate_task_caches()
    return res


@router.post('/api/runtime/reset')
async def reset_runtime():
    return await _do_reset_runtime('runtime_reset')


@router.post('/api/runtime/recover')
async def recover_runtime():
    return await _do_reset_runtime('runtime_recover')


@router.post('/api/runtime/restart')
async def restart_comfy():
    m = get_main()
    res = await m.runtime.restart_comfy()
    m._invalidate_task_caches()
    return res


@router.get('/api/cu/summary')
async def cu_summary():
    m = get_main()
    ledger = m._get_cu_ledger()
    aid = m.settings().get('active_colab_account') or 'default'
    if m.runtime is not None:
        try:
            await asyncio.wait_for(m.runtime.quota(), timeout=6)
        except Exception:
            pass
        aid = m.runtime._effective_account_id()
    return ledger.summary(account_id=aid)


@router.post('/api/cu/reset-totals')
async def reset_cu_totals(request: Request):
    m = get_main()
    raw = await request.body()
    body = json.loads(raw) if raw else {}
    scope = body.get('scope') if isinstance(body, dict) else None
    try:
        return m._get_cu_ledger().reset_totals(scope=scope)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


async def comfy_proxy(path: str, request: Request):
    m = get_main()
    m._touch_runtime_activity()
    res = await m.comfy.proxy(path, request)
    m._touch_runtime_activity()
    return res


for _comfy_method in ('GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS'):
    router.add_api_route(
        '/comfy/{path:path}',
        comfy_proxy,
        methods=[_comfy_method],
        operation_id=f'comfy_proxy_{_comfy_method.lower()}',
    )


def _is_same_origin_websocket(websocket: WebSocket) -> bool:
    origin = (websocket.headers.get('origin') or '').strip()
    if not origin:
        return False
    parsed = urlsplit(origin)
    if parsed.scheme not in ('http', 'https') or not parsed.netloc:
        return False
    origin_host = parsed.netloc.lower()
    candidates = set()
    for raw in (websocket.headers.get('x-forwarded-host'), websocket.headers.get('host'), websocket.url.netloc):
        if raw:
            val = raw.split(',')[0].strip().lower()
            if val:
                candidates.add(val)
    return origin_host in candidates


@router.websocket('/comfy/ws')
async def comfy_websocket(websocket: WebSocket):
    m = get_main()
    try:
        identity = m.auth.check(websocket)
    except HTTPException:
        await websocket.close(code=4401)
        return
    if identity == 'session' and not _is_same_origin_websocket(websocket):
        await websocket.close(code=4403)
        return
    m._touch_runtime_activity()
    await m.comfy.websocket_proxy(websocket)
