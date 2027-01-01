"""Google OAuth 2.0 (Drive & multi-account Colab) routes (`/api/oauth/*`)."""
from __future__ import annotations

import inspect

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

from . import get_main
from .auth_settings import (
    _clear_runtime_quota_caches,
    _is_llm_runtime_active_for_account_switch,
    _is_runtime_active_for_account_switch,
    _validate_colab_switch_target,
)

router = APIRouter()


async def _run_oauth_action(fn):
    from ..runtime import AdapterError
    try:
        res = fn()
        return (await res) if inspect.isawaitable(res) else res
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    except AdapterError as exc:
        raise HTTPException(502, str(exc)) from None


@router.get('/api/oauth/status')
async def oauth_status(request: Request):
    return get_main()._oauth_manager().all_status(request)


@router.post('/api/oauth/client')
async def oauth_save_client(request: Request):
    from ..civitai import read_json_dict
    m = get_main()
    body = await read_json_dict(request)

    def _do():
        mgr = m._oauth_manager()
        return {'ok': True, 'shared_client': mgr.save_shared_client(body), 'status': mgr.all_status(request)}

    return await _run_oauth_action(_do)


@router.get('/api/oauth/flows/{flow_id}')
async def oauth_poll_flow(flow_id: str):
    m = get_main()
    return await _run_oauth_action(lambda: m._oauth_manager().poll_flow(flow_id))


@router.get('/api/oauth/colab/accounts')
async def oauth_colab_accounts(request: Request):
    from ..oauth_flow import resolve_callback_url
    m = get_main()
    return {
        'active_colab_account': m.runtime.oauth.active_account_id if m.runtime else 'default',
        'accounts': m._oauth_manager().colab_accounts(callback_url=resolve_callback_url(request, 'colab')),
    }


@router.post('/api/oauth/colab/accounts')
async def oauth_create_colab_account(request: Request):
    from ..oauth_flow import resolve_callback_url
    m = get_main()
    body = await request.json()
    try:
        return m._oauth_manager().create_colab_account(
            m.db,
            account_id=body.get('account_id') or body.get('id'),
            label=body.get('label'),
            callback_url=resolve_callback_url(request, 'colab'),
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@router.delete('/api/oauth/colab/accounts/{account_id}')
async def oauth_delete_colab_account(account_id: str, request: Request):
    from ..oauth_flow import resolve_callback_url
    from ..runtime import normalize_colab_account_id
    m = get_main()
    try:
        target = normalize_colab_account_id(account_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    img_h = (getattr(m.runtime, 'handle', None) or {}) if m.runtime else {}
    img_racing = {
        t.get('account_id') for t in (img_h.get('race_targets') or []) if isinstance(t, dict)
    } if img_h.get('gpu_strategy') == 'race' and not img_h.get('endpoint') else set()
    if _is_runtime_active_for_account_switch() and (img_h.get('colab_account') == target or target in img_racing):
        raise HTTPException(409, '该 Colab 账号正在运行或抢卡中，请先关机或停止抢卡后再删除')
    llm_h = (getattr(m.llm_runtime, 'handle', None) or {}) if m.llm_runtime else {}
    llm_racing = {
        t.get('account_id') for t in (llm_h.get('race_targets') or []) if isinstance(t, dict)
    } if llm_h.get('gpu_strategy') == 'race' and not llm_h.get('endpoint') else set()
    if _is_llm_runtime_active_for_account_switch() and (llm_h.get('colab_account') == target or target in llm_racing):
        raise HTTPException(409, '该 Colab 账号正在运行大模型或抢卡中，请先关闭大模型后再删除')
    try:
        return m._oauth_manager().delete_colab_account(
            m.db,
            target,
            callback_url=resolve_callback_url(request, 'colab'),
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@router.post('/api/oauth/colab/active')
async def oauth_select_colab_account(request: Request):
    m = get_main()
    body = await request.json()
    target = _validate_colab_switch_target(body.get('account_id'))
    patch: dict = {'id': 'main', 'active_colab_account': target}
    if body.get('label'):
        meta = [dict(x) for x in (m.settings().get('colab_accounts') or []) if isinstance(x, dict) and x.get('id')]
        existing = next((x for x in meta if x.get('id') == target), None)
        if existing:
            existing['label'] = str(body['label']).strip()
        else:
            meta.append({'id': target, 'label': str(body['label']).strip()})
        patch['colab_accounts'] = meta
    m.db.save('settings', patch)
    _clear_runtime_quota_caches(include_llm=True)
    return {
        'ok': True,
        'active_colab_account': target,
        'status': m._oauth_manager().all_status(request),
    }


@router.post('/api/oauth/{purpose}/start')
async def oauth_start(purpose: str, request: Request):
    from ..civitai import read_json_dict
    from ..oauth_flow import resolve_callback_url
    m = get_main()
    body = await read_json_dict(request, allow_empty=True)
    return await _run_oauth_action(
        lambda: m._oauth_manager().start_async(purpose, body, callback_url=resolve_callback_url(request, purpose))
    )


@router.post('/api/oauth/{purpose}/exchange')
async def oauth_exchange(purpose: str, request: Request):
    from ..civitai import read_json_dict
    m = get_main()
    body = await read_json_dict(request)
    return await _run_oauth_action(
        lambda: m._oauth_manager().exchange(
            purpose,
            flow_id=body.get('flow_id'),
            state=body.get('state'),
            code_or_url=body.get('code_or_url') or body.get('code') or '',
        )
    )


@router.get('/api/oauth/{purpose}/callback')
async def oauth_callback(
    purpose: str,
    request: Request,
    code: str = '',
    state: str = '',
    error: str = '',
    error_description: str = '',
):
    from ..oauth_flow import render_oauth_result_html, validate_purpose
    from ..runtime import AdapterError
    m = get_main()
    safe_purpose = purpose
    err_entry = None
    try:
        safe_purpose = validate_purpose(purpose)
        if error:
            detail = f'{error}: {error_description}' if error_description else error
            err_msg = f'Google 授权被拒绝或取消（{detail}）'
            err_entry = await m._oauth_manager().record_callback_error(safe_purpose, state=state, error=err_msg)
            raise ValueError(err_msg)
        res = await m._oauth_manager().exchange(safe_purpose, state=state, code_or_url=code)
        return HTMLResponse(render_oauth_result_html(
            purpose=safe_purpose,
            ok=True,
            account_email=res.get('account_email', ''),
            account_id=res.get('account_id'),
            post_message=True,
        ))
    except (ValueError, AdapterError) as exc:
        if err_entry is None and safe_purpose in ('colab', 'drive') and state:
            err_entry = await m._oauth_manager().record_callback_error(safe_purpose, state=state, error=str(exc))
        return HTMLResponse(
            render_oauth_result_html(
                purpose=safe_purpose,
                ok=False,
                error=str(exc),
                account_id=(err_entry or {}).get('account_id'),
                post_message=True,
            ),
            status_code=400,
        )


@router.post('/api/oauth/{purpose}/import')
async def oauth_import(purpose: str, request: Request):
    m = get_main()
    try:
        body = await request.json()
    except ValueError as exc:
        raise HTTPException(400, '请求体必须是有效的 JSON') from exc
    return await _run_oauth_action(lambda: m._oauth_manager().import_credentials(purpose, body))


@router.post('/api/oauth/{purpose}/test')
async def oauth_test(purpose: str, account_id: str | None = None):
    m = get_main()
    return await _run_oauth_action(lambda: m._oauth_manager().test_connection(purpose, account_id=account_id))


@router.delete('/api/oauth/{purpose}')
async def oauth_disconnect(purpose: str, account_id: str | None = None):
    return get_main()._oauth_manager().disconnect(purpose, account_id=account_id)
