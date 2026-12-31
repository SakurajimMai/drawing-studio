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
HfRepoId = Annotated[
    str,
    Field(
        min_length=3,
        max_length=193,
        pattern=r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}/[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$',
    ),
]
Limit = Annotated[int, Field(ge=1, le=50)]
Page = Annotated[int, Field(ge=1, le=10000)]
Script = Annotated[str, Field(min_length=1, max_length=100000)]
Revision = Annotated[int, Field(ge=1)]
READ = ToolAnnotations(read_only_hint=True, open_world_hint=False)
LOOKUP = ToolAnnotations(read_only_hint=True, open_world_hint=True)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=True)
PUBLISH = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=True)
EDIT = ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False)

# Static allowlist mapping internal error codes to safe, secret-free Chinese messages.
_SAFE_CODED_HINTS = {
    'civitai_token_missing': '尚未配置 Civitai API Key，请先在 Drawing Studio「设置」中配置有效的 Civitai API Key',
    'civitai_auth_failed': 'Civitai API Key 无效或权限不足（需 MediaWrite / Full 权限且账号已完成 Onboarding）',
    'hf_token_missing': '尚未配置 HuggingFace Token，请先在 Drawing Studio「设置」中配置具备写权限的 HF Token',
    'hf_auth_failed': 'HuggingFace Token 无效或无目标仓库写权限',
    'drive_not_configured': 'Google Drive 尚未授权，请先在「设置」连接 Google Drive',
    'media_not_image': '所选作品不是图片格式，无法用于图片上传或发帖',
    'forbidden_local_path': '禁止访问宿主机文件路径，仅支持受控的 gallery_id 或 manga_book_id',
}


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
    # Do not relay dynamic exception text, provider URLs, or secrets into model context.
    coded_hint = None
    try:
        err_body = response.json()
        if isinstance(err_body, dict):
            coded_hint = _SAFE_CODED_HINTS.get(str(err_body.get('code') or ''))
    except ValueError:
        coded_hint = None
    hint = coded_hint or {
        400: '请检查参数',
        401: '密钥已失效',
        403: '访问被拒绝或上游凭据权限不足',
        404: '记录不存在',
        409: '记录已更新、缺页或正在制作，请刷新核对',
        422: '参数格式错误',
        502: '上游服务不可用',
        503: '服务暂未就绪',
    }.get(response.status_code, '操作失败')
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
    result = _pick(row, 'model_id name type kind creator nsfw civitai_url selected_version_id already_in_drive')
    result['versions'] = [
        _pick(
            r,
            'version_id name base_model family filename size_bytes sha256 already_in_drive trained_words recommended_weight',
        )
        for r in (row.get('versions') or [])[:5]
    ]
    return result


def _hf_repo(repo):
    result = _pick(
        repo,
        'repo_id repo_type revision author private gated pipeline_tag library_name tags downloads likes endpoint hf_url total_weight_files already_in_drive',
    )
    file_fields = 'repo_path filename size_bytes approx_gb sha256 recommended_kind already_in_drive'
    sel = repo.get('selected_file')
    result['selected_file'] = _pick(sel, file_fields) if isinstance(sel, dict) else None
    result['files'] = [_pick(f, file_fields) for f in (repo.get('files') or [])[:40]]
    return result


def _civitai_post(row):
    result = _pick(
        row,
        'post_id url status published published_at title detail tags nsfw model_version_id image_count author processing_image_ids',
    )
    if isinstance(row.get('images'), list):
        result['images'] = [
            _pick(img, 'gallery_id uuid width height metadata_embedded resources')
            for img in row['images']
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
    server = MCPServer(
        'drawing-studio',
        title='Drawing Studio',
        version=version,
        subscriptions=False,
        log_level=None,
        instructions=(
            'Use read tools first. Ask before downloading models, submitting GPU tasks, '
            'uploading assets to HuggingFace, or publishing Civitai posts.'
        ),
    )

    @server.tool(annotations=READ)
    async def studio_status(ctx: Context) -> dict[str, Any]:
        """Read image runtime and queue state without starting a GPU."""
        return _pick(await _api(ctx, '/api/runtime'), 'state gpu mode queue_count')

    @server.tool(annotations=READ)
    async def integrations_status(ctx: Context) -> dict[str, Any]:
        """Read sanitized Civitai and HuggingFace token configuration status and active HF endpoint mode."""
        return _pick(
            await _api(ctx, '/api/integrations/tokens'),
            'civitai_configured civitai_token_preview hf_configured hf_token_preview use_hf_mirror hf_endpoint hf_endpoint_mode updated_at',
        )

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
    async def search_civitai(
        ctx: Context,
        q: str = '',
        types: str = 'LORA',
        base_model: str = '',
        sort: Literal['Highest Rated', 'Most Downloaded', 'Newest'] = 'Highest Rated',
        nsfw: bool = False,
        limit: Annotated[int, Field(ge=1, le=20)] = 5,
    ) -> dict[str, Any]:
        """Search Civitai models (LORA, LoCon, Checkpoint, VAE, TextualInversion/Embedding, Upscaler, Controlnet, or all)."""
        data = await _api(
            ctx,
            '/api/civitai/search',
            query={'q': q, 'types': types, 'base_model': base_model, 'sort': sort, 'nsfw': nsfw, 'limit': limit},
        )
        return {'items': [_model(item) for item in data['items'][:limit]]}

    @server.tool(annotations=LOOKUP)
    async def resolve_civitai(
        ctx: Context,
        source: Annotated[str, Field(min_length=1, max_length=512)],
        version_id: Annotated[int, Field(gt=0)] | None = None,
    ) -> dict[str, Any]:
        """Resolve a Civitai link, AIR identifier or model/version ID to its versions and Drive folder kind."""
        body: dict[str, Any] = {'input': source}
        if version_id is not None:
            body['version_id'] = version_id
        return _model((await _api(ctx, '/api/civitai/resolve', body=body))['model'])

    @server.tool(annotations=WRITE)
    async def pull_civitai_lora(ctx: Context, version_id: Annotated[int, Field(gt=0)]) -> dict[str, Any]:
        """Download a chosen Civitai LoRA version to Drive. Uses network and storage."""
        response = await _api(ctx, '/api/civitai/pull', body={
            'kind': 'loras', 'version_id': version_id, 'mode': 'server', 'also_cache_gpu': False,
        })
        return _pick(response['job'], 'id name filename kind status progress')

    @server.tool(annotations=WRITE)
    async def pull_civitai_model(
        ctx: Context,
        source: Annotated[str, Field(max_length=512)] = '',
        version_id: Annotated[int, Field(gt=0)] | None = None,
        kind: str = '',
        filename: Annotated[str, Field(max_length=200)] = '',
        mode: Literal['auto', 'server', 'colab'] = 'server',
    ) -> dict[str, Any]:
        """Download any Civitai model (LORA, LoCon, Checkpoint, VAE, Embedding, Upscaler, Controlnet) into its Drive folder."""
        if not source.strip() and version_id is None:
            raise ToolError('请提供 source（Civitai 链接 / AIR / 模型 ID）或 version_id')
        payload: dict[str, Any] = {'mode': mode, 'also_cache_gpu': False}
        if source.strip():
            payload['input'] = source.strip()
        if version_id is not None:
            payload['version_id'] = version_id
        if kind.strip():
            payload['kind'] = kind.strip()
        if filename.strip():
            payload['filename'] = filename.strip()
        response = await _api(ctx, '/api/civitai/pull', body=payload)
        return {
            'resolved': _pick(
                response['resolved'],
                'model_id version_id name type kind family filename size_bytes sha256 trained_words',
            ),
            'job': _pick(response['job'], 'id name filename kind status progress'),
        }

    @server.tool(annotations=WRITE)
    async def upload_civitai_image(
        ctx: Context,
        gallery_ids: Annotated[list[Identifier], Field(min_length=1, max_length=20)],
        embed_metadata: bool = True,
        model_version_id: Annotated[int, Field(gt=0)] | None = None,
    ) -> dict[str, Any]:
        """Upload controlled gallery images to Civitai (auto-restoring from Drive and embedding A1111/Civitai resource metadata)."""
        body: dict[str, Any] = {'gallery_ids': gallery_ids, 'embed_metadata': embed_metadata}
        if model_version_id is not None:
            body['model_version_id'] = model_version_id
        res = await _api(ctx, '/api/civitai/upload', body=body)
        return {
            'images': [
                _pick(img, 'gallery_id uuid width height url metadata_embedded metadata')
                for img in (res.get('images') or [])
            ],
        }

    @server.tool(annotations=WRITE)
    async def create_civitai_post(
        ctx: Context,
        gallery_ids: Annotated[list[Identifier], Field(min_length=1, max_length=20)],
        title: Annotated[str, Field(max_length=200)] = '',
        description: Annotated[str, Field(max_length=10000)] = '',
        tags: list[Annotated[str, Field(min_length=1, max_length=64)]] | None = None,
        nsfw: bool = False,
        publish: bool = False,
        embed_metadata: bool = True,
        hide_meta: bool = False,
        model_version_id: Annotated[int, Field(gt=0)] | None = None,
        collection_id: Annotated[int, Field(gt=0)] | None = None,
    ) -> dict[str, Any]:
        """Upload controlled gallery images and create a Civitai draft post (publish=False) or publish immediately (publish=True)."""
        body: dict[str, Any] = {
            'gallery_ids': gallery_ids,
            'title': title,
            'detail': description,
            'tags': tags or [],
            'nsfw': nsfw,
            'publish': publish,
            'embed_metadata': embed_metadata,
            'hide_meta': hide_meta,
        }
        if model_version_id is not None:
            body['model_version_id'] = model_version_id
        if collection_id is not None:
            body['collection_id'] = collection_id
        return _civitai_post(await _api(ctx, '/api/civitai/posts', body=body))

    @server.tool(annotations=PUBLISH)
    async def publish_civitai_post(
        ctx: Context,
        post_id: Annotated[int, Field(gt=0)],
        collection_id: Annotated[int, Field(gt=0)] | None = None,
    ) -> dict[str, Any]:
        """Publish an existing draft Civitai post by ID."""
        body: dict[str, Any] = {}
        if collection_id is not None:
            body['collection_id'] = collection_id
        return _civitai_post(await _api(ctx, f'/api/civitai/posts/{post_id}/publish', body=body))

    @server.tool(annotations=LOOKUP)
    async def get_civitai_post(
        ctx: Context,
        post_id: Annotated[int, Field(gt=0)],
    ) -> dict[str, Any]:
        """Fetch a Civitai post's publication status, URL, title and image count by ID."""
        return _civitai_post(await _api(ctx, f'/api/civitai/posts/{post_id}'))

    @server.tool(annotations=LOOKUP)
    async def search_huggingface(
        ctx: Context,
        q: str = '',
        task: str = '',
        tags: str = '',
        library: str = '',
        author: str = '',
        sort: Literal['downloads', 'likes', 'lastModified', 'trendingScore'] = 'downloads',
        limit: Annotated[int, Field(ge=1, le=30)] = 10,
    ) -> dict[str, Any]:
        """Search HuggingFace Hub model repositories by keyword, task/pipeline, tags, library or author."""
        data = await _api(
            ctx,
            '/api/huggingface/search',
            query={'q': q, 'task': task, 'tags': tags, 'library': library, 'author': author, 'sort': sort, 'limit': limit},
        )
        return {
            'endpoint': data['endpoint'],
            'use_hf_mirror': data['use_hf_mirror'],
            'items': [
                _pick(
                    r,
                    'repo_id author pipeline_tag library_name downloads likes private gated tags last_modified hf_url',
                )
                for r in (data.get('items') or [])[:limit]
            ],
        }

    @server.tool(annotations=LOOKUP)
    async def resolve_huggingface(
        ctx: Context,
        source: Annotated[str, Field(min_length=1, max_length=512)],
        revision: Annotated[str, Field(max_length=128)] = '',
        repo_type: Literal['model', 'dataset'] = 'model',
        repo_path: Annotated[str, Field(max_length=512)] = '',
    ) -> dict[str, Any]:
        """Inspect a HuggingFace repository (owner/repo or URL) for weight files, sizes, SHA-256 hashes and Drive categories."""
        res = await _api(
            ctx,
            '/api/huggingface/resolve',
            body={'source': source, 'revision': revision, 'repo_type': repo_type, 'repo_path': repo_path},
        )
        return _hf_repo(res['repo'])

    @server.tool(annotations=WRITE)
    async def pull_huggingface_model(
        ctx: Context,
        source: Annotated[str, Field(min_length=1, max_length=512)],
        repo_path: Annotated[str, Field(max_length=512)] = '',
        revision: Annotated[str, Field(min_length=1, max_length=128)] = 'main',
        kind: str = '',
        filename: Annotated[str, Field(max_length=200)] = '',
        mode: Literal['auto', 'server', 'colab'] = 'server',
    ) -> dict[str, Any]:
        """Stream a HuggingFace model weight file directly into Google Drive without using local disk."""
        payload: dict[str, Any] = {
            'source': source,
            'revision': revision,
            'mode': mode,
            'also_cache_gpu': False,
        }
        if repo_path.strip():
            payload['repo_path'] = repo_path.strip()
        if kind.strip():
            payload['kind'] = kind.strip()
        if filename.strip():
            payload['filename'] = filename.strip()
        res = await _api(ctx, '/api/huggingface/pull', body=payload)
        return {
            'resolved': _pick(
                res['resolved'],
                'repo_id revision repo_path filename kind size_bytes approx_gb sha256 endpoint',
            ),
            'job': _pick(res['job'], 'id name filename kind status progress'),
        }

    @server.tool(annotations=WRITE)
    async def upload_to_huggingface(
        ctx: Context,
        repo_id: HfRepoId,
        gallery_id: Identifier | None = None,
        manga_book_id: Identifier | None = None,
        repo_type: Literal['model', 'dataset'] = 'dataset',
        revision: Annotated[str, Field(min_length=1, max_length=128)] = 'main',
        path_in_repo: Annotated[str, Field(max_length=512)] = '',
        commit_message: Annotated[str, Field(max_length=500)] = '',
        create_repo: bool = True,
        private: bool = False,
        include_metadata: bool = False,
        include_readme: bool = False,
        allow_incomplete: bool = False,
    ) -> dict[str, Any]:
        """Upload a controlled gallery item (gallery_id) or manga volume CBZ (manga_book_id) to a HuggingFace repository."""
        if (gallery_id is None) == (manga_book_id is None):
            raise ToolError('请提供且仅提供一个受控标识：gallery_id（图库作品）或 manga_book_id（漫画册）')
        payload: dict[str, Any] = {
            'repo_id': repo_id,
            'repo_type': repo_type,
            'revision': revision,
            'path_in_repo': path_in_repo,
            'commit_message': commit_message,
            'create_repo': create_repo,
            'private': private,
            'include_metadata': include_metadata,
            'include_readme': include_readme,
            'allow_incomplete': allow_incomplete,
        }
        if gallery_id is not None:
            payload['gallery_id'] = gallery_id
        if manga_book_id is not None:
            payload['manga_book_id'] = manga_book_id
        res = await _api(ctx, '/api/huggingface/upload', body=payload)
        return _pick(
            res,
            'repo_id repo_type revision repo_url commit_oid commit_url commit_message source_kind source_id files',
        )

    @server.tool(annotations=READ)
    async def list_downloads(ctx: Context, page: Page = 1, limit: Limit = 20) -> dict[str, Any]:
        """Check model download jobs and their progress."""
        data = await _api(ctx, '/api/models/downloads')
        return _page(data['jobs'], page, limit, 'id name filename kind status progress')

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
