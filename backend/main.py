"""Drawing Studio: modular, extensible, single-user ComfyUI & Colab LLM control plane."""
import asyncio
from contextlib import asynccontextmanager
import inspect
import logging
import mimetypes
import os
from pathlib import Path
import secrets
import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from .auth import Auth, password_hash, password_hash_async
from .civitai import create_civitai_router as _create_civitai_router
from .creative_studio import create_creative_studio_router as _create_creative_studio_router
from .database import Database
from .extensions import ExtensionManager
from .gallery import Gallery, normalize_project_name, record_project
from .huggingface import create_huggingface_router as _create_huggingface_router
from .mcp_gateway import MCP_PATHS, mcp_lifespan, mcp_endpoint
from .routers import include_domain_routers
from .routers.auth_settings import PRIVATE_FIELDS, WRITABLE_SETTINGS_FIELDS, events
from .routers.models_routes import sync_model
from .routers.runtime_routes import (
    _has_active_gpu_work,
    idle_watchdog,
    idle_watchdog_tick,
    llm_idle_watchdog_tick,
)

mimetypes.add_type('image/webp', '.webp')
mimetypes.add_type('video/webm', '.webm')
mimetypes.add_type('application/manifest+json', '.webmanifest')

ROOT = Path(os.environ.get('DRAWING_ROOT', str(Path(__file__).resolve().parent.parent)))
DATA = Path(os.environ.get('DRAWING_DATA', str(ROOT / 'data')))
DATA.mkdir(parents=True, exist_ok=True)
db = Database(DATA / 'studio.sqlite3')
initial = db.get('settings', 'main')
if not initial:
    private = DATA / 'admin-password'
    password = os.environ.get('DRAWING_PASSWORD') or secrets.token_urlsafe(18)
    private.write_text(password, encoding='utf-8')
    private.chmod(0o600)
    db.save('settings', {
        'id': 'main',
        'password_hash': password_hash(password),
        'theme': 'system',
        'mode': 'temporary',
        'comfy_workers': 1,
        'idle_minutes': 60,
        'drive_root_name': 'DrawingStudio',
        'prune_local_after_archive': True,
    })
    if os.environ.get('DRAWING_PRINT_INITIAL_PASSWORD') == '1':
        print(f'[Drawing Studio] 初始管理员密码 (data/admin-password): {password}', flush=True)

auth = Auth(db)
listeners: set[asyncio.Queue] = set()
runtime = llm_runtime = cu_ledger = drive = comfy = workflows = tasks = gallery = oauth_flows = model_downloader = None
civitai_http_client_factory = None
hf_http_client_factory = None
ext_manager: ExtensionManager | None = None
background: set[asyncio.Task] = set()
log = logging.getLogger(__name__)
last_sync_activity = 0.0

MODEL_SYNC_CONCURRENCY = 2
sync_locks: dict[str, asyncio.Lock] = {}
sync_tasks: dict[str, asyncio.Task] = {}

_GPU_MODEL_ACTIVE_STATUSES = {'ready', 'cached'}
_GPU_MODEL_SYNC_STATUSES = {'downloading', 'queued_sync', 'verifying', 'cancelled', 'error'}


def settings() -> dict:
    return db.get('settings', 'main') or {}


def _invalidate_task_caches() -> None:
    if tasks and hasattr(tasks, 'invalidate_object_info'):
        tasks.invalidate_object_info()


def _active_runtimes_snapshot() -> list[dict]:
    rows = []
    active_states = {
        'allocating', 'waiting_for_capacity', 'bootstrapping',
        'downloading_binary', 'downloading_model', 'starting_llm',
        'syncing', 'starting', 'starting_comfy', 'ready',
    }
    for sc, rt in (('image', runtime), ('llm', llm_runtime)):
        if rt is None:
            continue
        h = getattr(rt, 'handle', None) or {}
        ep = h.get('endpoint')
        if ep or h.get('state') in active_states:
            aid = rt._effective_account_id() if hasattr(rt, '_effective_account_id') else (h.get('colab_account') or 'default')
            rows.append({
                'scope': sc,
                'account_id': aid,
                'gpu': h.get('actual_gpu') or h.get('gpu'),
                'model': h.get('model_alias'),
                'endpoint': ep,
                'active': bool(ep),
            })
    return rows


def _runtime_endpoint_list(rt) -> list[str]:
    if rt is None:
        return []
    ep = (getattr(rt, 'handle', None) or {}).get('endpoint')
    return [ep] if ep else []


def _protected_for_image() -> list[str]:
    return _runtime_endpoint_list(llm_runtime)


def _protected_for_llm() -> list[str]:
    return _runtime_endpoint_list(runtime)


def _touch_runtime_activity(at=None, *, sync: bool = False) -> float:
    global last_sync_activity
    ts = float(at if at is not None else time.time())
    if sync:
        last_sync_activity = ts if at is not None else max(last_sync_activity, ts)
    if runtime is not None and hasattr(runtime, 'touch_activity'):
        return runtime.touch_activity(at)
    return ts


async def _emit_oauth_event(event_payload) -> None:
    res = emit('oauth', event_payload)
    if inspect.isawaitable(res):
        await res


def _oauth_manager():
    global oauth_flows
    if oauth_flows is None:
        from .oauth_flow import OAuthFlowManager
        oauth_flows = OAuthFlowManager(runtime, drive, on_complete=_emit_oauth_event)
    return oauth_flows


def _get_cu_ledger():
    global cu_ledger
    if cu_ledger is None:
        from .cu_accounting import CuLedger
        cu_ledger = CuLedger(DATA / 'cu_ledger.json')
    return cu_ledger


def _get_llm_runtime():
    global llm_runtime
    if llm_runtime is None:
        from .llm_runtime import LlmRuntime
        llm_runtime = LlmRuntime(
            settings,
            emit,
            cu_ledger=_get_cu_ledger(),
            protected_endpoints=_protected_for_llm,
            scope='llm',
            active_runtimes_provider=_active_runtimes_snapshot,
            data_dir=DATA,
            drive=lambda: drive,
            models_provider=lambda: db.list('models'),
        )
    return llm_runtime


def _get_model_downloader():
    global model_downloader
    if model_downloader is None:
        from .model_downloader import DriveModelDownloader
        model_downloader = DriveModelDownloader(
            db,
            drive,
            lambda: runtime,
            lambda: llm_runtime,
            emit,
            DATA,
            allow_private_urls=os.environ.get('DRAWING_DOWNLOAD_ALLOW_PRIVATE', '').strip().lower() in {'1', 'true', 'yes'},
        )
    return model_downloader


def _reset_gpu_model_states(*, reason=None, new_endpoint=None, include_syncing: bool = True) -> int:
    """Reset ephemeral GPU model statuses back to Drive on shutdown/reset/new instance."""
    if db is None:
        return 0
    targets = _GPU_MODEL_ACTIVE_STATUSES | (_GPU_MODEL_SYNC_STATUSES if include_syncing else set())
    updated = []
    for row in db.list('models'):
        if row.get('status') in targets or row.get('gpu_path'):
            saved = db.save('models', {
                'id': row['id'],
                'status': 'drive',
                'stage': 'drive',
                'gpu_path': None,
                'downloaded_bytes': 0,
                'download_progress': None,
                'error': None,
            })
            updated.append(saved)
    if new_endpoint is not None:
        db.save('settings', {'id': 'main', 'last_gpu_endpoint': str(new_endpoint)})
    if updated:
        log.info('Reset %d GPU model statuses (%s)', len(updated), reason or 'runtime_change')
        emit('models', updated)
    return len(updated)


def emit(event: str, payload=None) -> None:
    if event == 'runtime' and isinstance(payload, dict) and db is not None:
        st = payload.get('state') or payload.get('status')
        ep = payload.get('endpoint') or ''
        if st == 'off':
            _reset_gpu_model_states(reason='runtime_off', new_endpoint='')
        elif st == 'ready' and ep:
            prev_ep = (db.get('settings', 'main') or {}).get('last_gpu_endpoint') or ''
            if prev_ep and prev_ep != ep:
                _reset_gpu_model_states(reason='endpoint_changed', new_endpoint=ep)
            elif prev_ep != ep:
                db.save('settings', {'id': 'main', 'last_gpu_endpoint': ep})
    message = {'event': event, 'data': payload}
    for queue in tuple(listeners):
        if queue.full():
            try:
                queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        try:
            queue.put_nowait(message)
        except asyncio.QueueFull:
            pass
    if ext_manager is not None:
        ext_manager.notify_hook_sync('sse_emit', message)


def spawn(coroutine) -> asyncio.Task:
    task = asyncio.create_task(coroutine)
    background.add(task)

    def finished(done: asyncio.Task) -> None:
        background.discard(done)
        if not done.cancelled():
            exc = done.exception()
            if exc is not None:
                log.error('Background task failed: %r', exc, exc_info=exc)
                emit('error', {'message': str(exc)})

    task.add_done_callback(finished)
    return task


@asynccontextmanager
async def lifespan(app: FastAPI):
    global runtime, llm_runtime, cu_ledger, drive, comfy, workflows, tasks, gallery, oauth_flows, model_downloader
    from .comfy import Comfy
    from .drive import Drive
    from .runtime import Runtime
    from .tasks import Tasks
    from .routers.comic_routes import runs as comic_runs
    from .workflows import WorkflowStore

    cu_ledger = llm_runtime = oauth_flows = model_downloader = None
    runtime = Runtime(
        settings, emit, cu_ledger=_get_cu_ledger(), protected_endpoints=_protected_for_image,
        scope='image', active_runtimes_provider=_active_runtimes_snapshot,
    )
    drive = Drive(settings)
    _get_llm_runtime()
    comfy = Comfy(runtime)
    workflows = WorkflowStore(DATA)
    sync_res = workflows.sync_bundled(ROOT / 'workflows')
    if sync_res['added']:
        log.info('Synced %d bundled workflow preset(s): %s', len(sync_res['added']), ', '.join(sync_res['added']))
    gallery = Gallery(db, drive, DATA, settings=settings)
    _oauth_manager()
    _get_model_downloader()
    if ext_manager is not None:
        await ext_manager.startup()
    tasks = Tasks(db, runtime, comfy, drive, workflows, emit, gallery=gallery, sync_model=sync_model)
    await tasks.start()
    comic_runs.restore()
    watchdog = spawn(idle_watchdog())
    async with mcp_lifespan(app):
        yield
    if ext_manager is not None:
        await ext_manager.shutdown()
    watchdog.cancel()
    if model_downloader is not None:
        await model_downloader.shutdown()
    for task in tuple(sync_tasks.values()):
        task.cancel()
    if sync_tasks:
        await asyncio.gather(*sync_tasks.values(), return_exceptions=True)
    await comic_runs.close()
    await tasks.stop()
    if oauth_flows and hasattr(oauth_flows, 'aclose'):
        await oauth_flows.aclose()
    if gallery and hasattr(gallery, 'close'):
        await gallery.close()
    if drive and hasattr(drive, 'aclose'):
        await drive.aclose()
    for task in background:
        task.cancel()


app = FastAPI(title='Drawing Studio', version='1.1.2', lifespan=lifespan)
ext_manager = ExtensionManager(
    app=app,
    get_root=lambda: ROOT,
    get_data=lambda: DATA,
    get_workflows=lambda: workflows,
    get_db=lambda: db,
    get_settings=settings,
    emit_sse=emit,
)


@app.middleware('http')
async def authenticate(request: Request, call_next):
    is_mcp = request.url.path in MCP_PATHS
    protected = request.url.path.startswith(('/api/', '/v1/', '/comfy/'))
    public_paths = {
        '/api/auth/login',
        '/api/auth/status',
        '/api/health',
        '/api/oauth/colab/callback',
        '/api/oauth/drive/callback',
    }
    if is_mcp:
        try:
            request.state.identity = auth.check_key(request)
        except HTTPException:
            return JSONResponse({'detail': '请提供有效的 API 密钥'}, status_code=401,
                                headers={'WWW-Authenticate': 'Bearer realm="Drawing Studio"'})
    elif protected and request.url.path not in public_paths:
        try:
            request.state.identity = auth.check(request)
        except HTTPException as exc:
            return JSONResponse({'detail': exc.detail}, status_code=exc.status_code, headers=getattr(exc, 'headers', None))
    started = time.monotonic()
    response = await call_next(request)
    if is_mcp or request.url.path.startswith(('/v1/', '/api/llm/v1/')):
        db.save('requests', {
            'path': request.url.path,
            'status': response.status_code,
            'duration': round(time.monotonic() - started, 3),
            'key_id': getattr(request.state, 'identity', ''),
        })
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response


@app.exception_handler(ValueError)
async def invalid_value(request, exc):
    return JSONResponse({'detail': str(exc)}, status_code=400)


@app.exception_handler(RuntimeError)
async def runtime_error(request, exc):
    return JSONResponse({'detail': str(exc)}, status_code=503)


app.include_router(_create_civitai_router(
    get_db=lambda: db, get_drive=lambda: drive, get_settings=lambda: settings,
    get_downloader=_get_model_downloader, get_gallery=lambda: gallery,
    client_factory_getter=lambda: civitai_http_client_factory,
))
app.include_router(_create_huggingface_router(
    get_db=lambda: db, get_drive=lambda: drive, get_settings=lambda: settings,
    get_downloader=_get_model_downloader, get_gallery=lambda: gallery,
    client_factory_getter=lambda: hf_http_client_factory,
))
app.include_router(_create_creative_studio_router(
    get_db=lambda: db, get_gallery=lambda: gallery, get_workflows=lambda: workflows,
    get_llm_runtime=lambda: llm_runtime, get_data_dir=lambda: DATA,
))
include_domain_routers(app)
for mcp_path in MCP_PATHS:
    app.router.add_route(mcp_path, mcp_endpoint, methods=['GET', 'POST', 'DELETE'])

DIST = Path(os.environ.get('DRAWING_WEB_DIST', str(ROOT / 'web' / 'dist')))
if DIST.is_dir():
    from starlette.middleware.base import BaseHTTPMiddleware

    class NoCacheStaticMiddleware(BaseHTTPMiddleware):
        async def dispatch(self, request, call_next):
            response = await call_next(request)
            if request.url.path.startswith('/assets/') or request.url.path in {'/', '/index.html'}:
                response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
                response.headers['Pragma'] = 'no-cache'
                response.headers['Expires'] = '0'
            return response

    app.add_middleware(NoCacheStaticMiddleware)
    app.mount('/', StaticFiles(directory=DIST, html=True), name='web')
