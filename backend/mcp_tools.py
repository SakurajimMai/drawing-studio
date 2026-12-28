"""A small, typed MCP surface over the same routes used by the web app."""
from typing import Annotated, Any, Literal

import httpx
from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from .routers import get_main

Identifier = Annotated[str, Field(pattern=r'^[a-zA-Z0-9_-]{1,128}$')]
Limit = Annotated[int, Field(ge=1, le=50)]
Page = Annotated[int, Field(ge=1, le=10000)]
Script = Annotated[str, Field(min_length=1, max_length=100000)]
Revision = Annotated[int, Field(ge=1)]
READ = ToolAnnotations(read_only_hint=True, open_world_hint=False)
LOOKUP = ToolAnnotations(read_only_hint=True, open_world_hint=True)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=True)
EDIT = ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False)


async def _api(ctx, path, *, query=None, body=None, method=None):
    # Internal ASGI dispatch keeps validation, hooks and revocation identical to REST.
    # Never send credentials to a supplied URL or inherit session cookies.
    token = (ctx.headers or {}).get('authorization')
    if not token:
        raise ToolError('需要 API 密钥')
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=get_main().app, raise_app_exceptions=False),
        base_url='http://studio.internal', headers={'Authorization': token},
        follow_redirects=False, trust_env=False,
    ) as client:
        response = await client.request(method or ('POST' if body is not None else 'GET'), path, params=query, json=body)
    if response.is_success:
        return response.json()
    # Do not relay exception text, provider URLs, or secrets into model context.
    hint = {400: '请检查参数', 401: '密钥已失效', 404: '记录不存在', 409: '记录已更新或正在制作，请刷新',
            422: '参数格式错误', 502: '上游服务不可用', 503: '服务暂未就绪'}.get(response.status_code, '操作失败')
    raise ToolError(f'{hint} (HTTP {response.status_code})')


def _pick(item, fields):
    return {key: item[key] for key in fields.split() if key in item}


def _page(rows, page, limit, fields):
    offset = (page - 1) * limit
    return {'total': len(rows), 'page': page, 'items': [_pick(r, fields) for r in rows[offset:offset+limit]]}


def _task(row):
    result = _pick(row, 'id status stage progress media_kind retryable created_at finished_at')
    result['results'] = [
        _pick(r, 'id width height media_type') if isinstance(r, dict) else {'id': r}
        for r in row.get('results') or []
    ]
    return result


def _model(row):
    result = _pick(row, 'model_id name type kind selected_version_id already_in_drive')
    result['versions'] = [
        _pick(r, 'version_id name filename family size_bytes already_in_drive trained_words')
        for r in (row.get('versions') or [])[:5]
    ]
    return result


def _comic(job, page=1):
    result = _pick(job, 'id title project kind status revision total_pages total_panels ready_pages ready_panels')
    result['chapters'] = [_pick(c, 'label start count book_id') for c in job['chapters']]
    if page > len(job['pages']):
        raise ToolError('漫画页码越界')
    current = job['pages'][page - 1]
    result['page'] = {'number': page, 'layout': current['layout'], 'image_id': current['image_id'],
                      'panels': [_pick(p, 'visual dialogue speaker image_id task_id') for p in current['panels']]}
    return result


def create_server(version):
    server = MCPServer('drawing-studio', title='Drawing Studio', version=version, subscriptions=False,
                       log_level=None, instructions='Use read tools first. Ask before downloading models, submitting GPU tasks or publishing comics.')

    @server.tool(annotations=READ)
    async def studio_status(ctx: Context) -> dict[str, Any]:
        """Read image runtime and queue state without starting a GPU."""
        return _pick(await _api(ctx, '/api/runtime'), 'state gpu mode queue_count')

    @server.tool(annotations=READ)
    async def list_models(ctx: Context, q: str = '', kind: str = '', page: Page = 1, limit: Limit = 20) -> dict[str, Any]:
        """Find installed checkpoints or LoRAs by name or kind."""
        rows = await _api(ctx, '/api/models', query={'q': q, 'kind': kind})
        return _page(rows, page, limit, 'id name filename kind family status size')

    @server.tool(annotations=READ)
    async def list_workflows(ctx: Context, page: Page = 1, limit: Limit = 50) -> dict[str, Any]:
        """List usable workflow IDs and generation modes."""
        return _page(await _api(ctx, '/api/workflows'), page, limit, 'id name mode builtin')

    @server.tool(annotations=LOOKUP)
    async def search_civitai(ctx: Context, q: str, limit: Annotated[int, Field(ge=1, le=12)] = 5) -> dict[str, Any]:
        """Search Civitai LoRAs. Returns version IDs without downloading files."""
        data = await _api(ctx, '/api/civitai/search', query={'q': q, 'types': 'LORA', 'limit': limit})
        return {'items': [_model(item) for item in data['items'][:limit]]}

    @server.tool(annotations=LOOKUP)
    async def resolve_civitai(ctx: Context, source: str) -> dict[str, Any]:
        """Resolve a Civitai link, AIR identifier or model ID to its version."""
        return _model((await _api(ctx, '/api/civitai/resolve', body={'input': source}))['model'])

    @server.tool(annotations=WRITE)
    async def pull_civitai_lora(ctx: Context, version_id: Annotated[int, Field(gt=0)]) -> dict[str, Any]:
        """Download a chosen Civitai LoRA version to Drive. Uses network and storage."""
        response = await _api(ctx, '/api/civitai/pull', body={
            'kind': 'loras', 'version_id': version_id, 'mode': 'server', 'also_cache_gpu': False,
        })
        return _pick(response['job'], 'id name filename status progress')

    @server.tool(annotations=READ)
    async def list_downloads(ctx: Context, page: Page = 1, limit: Limit = 20) -> dict[str, Any]:
        """Check model download jobs and their progress."""
        data = await _api(ctx, '/api/models/downloads')
        return _page(data['jobs'], page, limit, 'id name filename status progress')

    @server.tool(annotations=WRITE)
    async def submit_task(ctx: Context, prompt: Annotated[str, Field(min_length=1, max_length=16000)],
                          workflow_id: str = '', model: str = '', negative_prompt: str = '', project: str = '',
                          width: int | None = None, height: int | None = None, steps: int | None = None,
                          seed: int | None = None, loras: list[str] | None = None,
                          image_id: Identifier | None = None) -> dict[str, Any]:
        """Queue a generation using the shared GPU. LoRAs use filename:weight. Poll get_task with the returned id."""
        args = {'prompt': prompt, 'workflow_id': workflow_id, 'model': model, 'negative_prompt': negative_prompt,
                'project': project, 'width': width, 'height': height, 'steps': steps, 'seed': seed,
                'loras': loras, 'image_id': image_id}
        return _task(await _api(ctx, '/api/tasks', body={k: v for k, v in args.items() if v not in (None, '')}))

    @server.tool(annotations=READ)
    async def list_tasks(ctx: Context, status: str = '', page: Page = 1, limit: Limit = 20) -> dict[str, Any]:
        """List shared generation tasks with optional status filter."""
        rows = await _api(ctx, '/api/tasks', query={'status': status, 'page': page, 'limit': limit})
        return {'total': rows['total'], 'page': page, 'items': [_task(r) for r in rows['items']]}

    @server.tool(annotations=READ)
    async def get_task(ctx: Context, task_id: Identifier) -> dict[str, Any]:
        """Check generation progress and result IDs."""
        return _task(await _api(ctx, '/api/tasks/' + task_id))

    @server.tool(annotations=EDIT)
    async def cancel_task(ctx: Context, task_id: Identifier) -> dict[str, Any]:
        """Cancel the selected queued or running generation in the shared queue."""
        return _task(await _api(ctx, f'/api/tasks/{task_id}/cancel', body={}))

    @server.tool(annotations=READ)
    async def list_gallery(ctx: Context, project: str = '', q: str = '', page: Page = 1, limit: Limit = 20) -> dict[str, Any]:
        """Find gallery images and videos. Original files require the same Bearer key on GET /api/gallery/{id}/download."""
        rows = await _api(ctx, '/api/gallery', query={'project': project, 'q': q, 'page': page, 'limit': limit})
        return {'total': rows['total'], 'page': page, 'items': [
            _pick(r, 'id filename project media_type width height archive_status created_at') for r in rows['items']
        ]}

    @server.tool(annotations=READ)
    async def storyboard(ctx: Context, script: Script, pipeline: Literal['comic', 'doujinshi', 'short_drama'] = 'comic',
                         shot_count: Annotated[int, Field(ge=1, le=16)] = 4) -> dict[str, Any]:
        """Split a script into shots using local rules. No GPU or LLM required."""
        result = await _api(ctx, '/api/studio/storyboard', body={
            'script': script, 'pipeline': pipeline, 'shot_count': shot_count, 'use_llm': False,
        })
        return {'pipeline': result['pipeline'], 'shots': [
            _pick(s, 'id title visual prompt dialogue speaker recommended_workflow_id') for s in result['shots']
        ]}

    @server.tool(annotations=WRITE)
    async def create_comic(ctx: Context, title: str, script: Script, project: str = '',
                           kind: Literal['comic', 'doujinshi'] = 'comic',
                           reading_order: Literal['rtl', 'ltr'] = 'rtl',
                           style_preset: Literal['webtoon_color', 'manga_bw', 'doujin_b5'] = 'webtoon_color',
                           target_pages: Annotated[int, Field(ge=0)] = 0,
                           panels_per_page: Annotated[int, Field(ge=0, le=5)] = 0) -> dict[str, Any]:
        """Save a multi-page draft only. Zero uses automatic pagination. Inspect with get_comic before starting."""
        return _comic(await _api(ctx, '/api/studio/comics', body={
            'title': title, 'project': project or title, 'script': script, 'kind': kind, 'start': False,
            'reading_order': reading_order, 'target_pages': target_pages, 'panels_per_page': panels_per_page,
            'style_preset': style_preset, 'use_llm': False,
        }))

    @server.tool(annotations=READ)
    async def list_comics(ctx: Context, project: str = '', page: Page = 1, limit: Limit = 20) -> dict[str, Any]:
        """List multi-page production jobs, including drafts in the web workshop."""
        data = await _api(ctx, '/api/studio/comics', query={'project': project})
        return _page(data['items'], page, limit, 'id title project status total_pages ready_pages total_panels ready_panels')

    @server.tool(annotations=READ)
    async def get_comic(ctx: Context, comic_id: Identifier, page: Page = 1) -> dict[str, Any]:
        """Get production progress, revision, published book IDs and one page's panels. Pages are one-based."""
        return _comic(await _api(ctx, '/api/studio/comics/' + comic_id), page)

    @server.tool(annotations=WRITE)
    async def start_comic(ctx: Context, comic_id: Identifier, revision: Revision) -> dict[str, Any]:
        """Start or resume production. Missing panels consume GPU and finished pages publish to the bookshelf."""
        return _comic(await _api(ctx, f'/api/studio/comics/{comic_id}/start', body={'revision': revision}))

    @server.tool(annotations=EDIT)
    async def edit_comic_panel(ctx: Context, comic_id: Identifier, revision: Revision,
                               page: Page, panel: Annotated[int, Field(ge=1, le=5)],
                               image_id: Identifier | None = None, dialogue: str | None = None) -> dict[str, Any]:
        """Attach a gallery image or change dialogue before composing. Page and panel are one-based. Use the latest revision."""
        if image_id is None and dialogue is None:
            raise ToolError('请选择原图或填写对白')
        changes = {'image_id': image_id, 'dialogue': dialogue}
        body = {'revision': revision, **{k: v for k, v in changes.items() if v is not None}}
        path = f'/api/studio/comics/{comic_id}/panels/{page-1}/{panel-1}'
        return _comic(await _api(ctx, path, body=body, method='PATCH'), page)

    @server.tool(annotations=EDIT)
    async def pause_comic(ctx: Context, comic_id: Identifier) -> dict[str, Any]:
        """Pause the specified comic after its current step. Resume with start_comic."""
        return _comic(await _api(ctx, f'/api/studio/comics/{comic_id}/pause', body={}))

    return server
