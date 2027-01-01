"""MCP tools for installed models, verified catalog/packs, Drive scanner, GPU sync, downloads, Civitai & HuggingFace."""
from __future__ import annotations

from typing import Annotated, Any, Literal
from urllib.parse import quote

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from .common import (
    EDIT,
    LOOKUP,
    PUBLISH,
    READ,
    WRITE,
    HfRepoId,
    Identifier,
    Limit,
    ModelId,
    Page,
    _api,
    _page,
    _pick,
    ensure_safe_model_id,
    reject_host_paths,
    strip_unsafe_fields,
)

_INSTALLED_MODEL_FIELDS = (
    'id name filename kind family status stage size favorite tags '
    'trigger_words recommended_weight notes civitai_model_id civitai_version_id '
    'civitai_url sha256 download_progress downloaded_bytes total_bytes error'
)

_DOWNLOAD_JOB_FIELDS = (
    'id catalog_id name filename kind mode status progress skipped approx_gb sha256 error'
)


def _civitai_model(row: dict[str, Any]) -> dict[str, Any]:
    result = _pick(row, 'model_id name type kind creator nsfw civitai_url selected_version_id already_in_drive')
    result['versions'] = [
        _pick(
            r,
            'version_id name base_model family filename size_bytes sha256 already_in_drive trained_words recommended_weight',
        )
        for r in (row.get('versions') or [])[:5]
    ]
    return result


def _hf_repo(repo: dict[str, Any]) -> dict[str, Any]:
    result = _pick(
        repo,
        'repo_id repo_type revision author private gated pipeline_tag library_name tags downloads likes endpoint hf_url total_weight_files already_in_drive',
    )
    file_fields = 'repo_path filename size_bytes approx_gb sha256 recommended_kind already_in_drive'
    sel = repo.get('selected_file')
    result['selected_file'] = _pick(sel, file_fields) if isinstance(sel, dict) else None
    result['files'] = [_pick(f, file_fields) for f in (repo.get('files') or [])[:40]]
    return result


def _civitai_post(row: dict[str, Any]) -> dict[str, Any]:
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


def register_model_and_hub_tools(server: MCPServer) -> None:
    @server.tool(annotations=READ)
    async def integrations_status(ctx: Context) -> dict[str, Any]:
        """Read sanitized Civitai and HuggingFace token configuration status and active HF endpoint mode."""
        return _pick(
            await _api(ctx, '/api/integrations/tokens'),
            'civitai_configured civitai_token_preview hf_configured hf_token_preview use_hf_mirror hf_endpoint hf_endpoint_mode updated_at',
        )

    @server.tool(annotations=READ)
    async def list_models(
        ctx: Context,
        q: str = '',
        kind: str = '',
        page: Page = 1,
        limit: Limit = 20,
        favorite: bool = False,
        status: str = '',
    ) -> dict[str, Any]:
        """Find installed Drive/GPU models by keyword, kind, favorite flag, or sync status (`drive`/`ready`/`downloading`)."""
        query: dict[str, Any] = {'q': q, 'kind': kind}
        if favorite:
            query['favorite'] = True
        if status:
            query['status'] = status
        rows = await _api(ctx, '/api/models', query=query)
        offset = (page - 1) * limit
        items = [strip_unsafe_fields(_pick(r, _INSTALLED_MODEL_FIELDS)) for r in rows[offset:offset + limit]]
        return {'total': len(rows), 'page': page, 'items': items}

    @server.tool(annotations=EDIT)
    async def update_model(
        ctx: Context,
        model_id: ModelId,
        favorite: bool | None = None,
        tags: list[Annotated[str, Field(min_length=1, max_length=48)]] | None = None,
        trigger_words: list[Annotated[str, Field(min_length=1, max_length=80)]] | None = None,
        recommended_weight: Annotated[float, Field(ge=-4.0, le=4.0)] | None = None,
        family: Annotated[str, Field(max_length=80)] | None = None,
        notes: Annotated[str, Field(max_length=1000)] | None = None,
    ) -> dict[str, Any]:
        """Update an installed model's metadata (favorite, tags, trigger words, recommended LoRA weight, family, or notes)."""
        safe_id = ensure_safe_model_id(model_id)
        candidates = {
            'favorite': favorite,
            'tags': tags,
            'trigger_words': trigger_words,
            'recommended_weight': recommended_weight,
            'family': family,
            'notes': notes,
        }
        patch = {k: v for k, v in candidates.items() if v is not None}
        if not patch:
            raise ToolError('请至少提供一个要更新的模型属性（favorite、tags、trigger_words、recommended_weight、family 或 notes）')
        saved = await _api(ctx, f'/api/models/{quote(safe_id, safe="")}', body=patch, method='PATCH')
        return strip_unsafe_fields(_pick(saved, _INSTALLED_MODEL_FIELDS))

    @server.tool(annotations=EDIT)
    async def delete_model(ctx: Context, model_id: ModelId) -> dict[str, Any]:
        """Remove a model record from the local Studio registry index (does not delete files from Google Drive)."""
        safe_id = ensure_safe_model_id(model_id)
        return strip_unsafe_fields(await _api(ctx, f'/api/models/{quote(safe_id, safe="")}', method='DELETE'))

    @server.tool(annotations=WRITE)
    async def scan_drive_models(ctx: Context) -> dict[str, Any]:
        """Scan Google Drive `DrawingStudio/models/*` folders and refresh the installed model registry."""
        rows = await _api(ctx, '/api/models/scan', body={})
        items = [strip_unsafe_fields(_pick(r, _INSTALLED_MODEL_FIELDS)) for r in (rows or [])[:50]]
        return {'total': len(rows or []), 'items': items}

    @server.tool(annotations=READ)
    async def list_model_catalog(
        ctx: Context,
        category: Annotated[str, Field(max_length=40)] = '',
        kind: Annotated[str, Field(max_length=40)] = '',
        q: Annotated[str, Field(max_length=120)] = '',
        only_missing: bool = False,
    ) -> dict[str, Any]:
        """List official verified model catalog items and 1-click download packs (`packs`) with installation status."""
        data = await _api(ctx, '/api/models/catalog')
        models = list(data.get('models') or [])
        if category.strip():
            cat_low = category.strip().lower()
            models = [m for m in models if str(m.get('category') or '').lower() == cat_low]
        if kind.strip():
            k_low = kind.strip().lower()
            models = [m for m in models if str(m.get('kind') or '').lower() == k_low]
        if only_missing:
            models = [m for m in models if not m.get('installed')]
        if q.strip():
            needle = q.strip().lower()
            models = [
                m for m in models
                if needle in ' '.join(
                    str(m.get(f) or '') for f in ('id', 'name', 'filename', 'family', 'notes', 'repo_id')
                ).lower()
            ]
        pack_fields = 'id name category description model_ids total_gb missing_count installed_count'
        model_fields = 'id name filename kind category family repo_id approx_gb recommended installed status tags notes'
        return {
            'total_models': len(models),
            'packs': [_pick(p, pack_fields) for p in (data.get('packs') or [])],
            'models': [_pick(m, model_fields) for m in models],
            'active_colab_ready': _pick(data.get('active_colab_ready') or {}, 'draw_ready llm_ready'),
        }

    @server.tool(annotations=READ)
    async def list_downloads(ctx: Context, page: Page = 1, limit: Limit = 20) -> dict[str, Any]:
        """Check model download jobs and their progress."""
        data = await _api(ctx, '/api/models/downloads')
        offset = (page - 1) * limit
        jobs = data.get('jobs') or []
        items = [strip_unsafe_fields(_pick(r, 'id name filename kind status progress mode skipped error')) for r in jobs[offset:offset + limit]]
        return {'total': len(jobs), 'page': page, 'items': items}

    @server.tool(annotations=WRITE)
    async def enqueue_model_download(
        ctx: Context,
        item_id: Annotated[str, Field(max_length=128)] = '',
        item_ids: list[Annotated[str, Field(min_length=1, max_length=128)]] | None = None,
        pack_id: Annotated[str, Field(max_length=128)] = '',
        workflow_id: Identifier | None = None,
        url: Annotated[str, Field(max_length=1024)] = '',
        kind: Annotated[str, Field(max_length=40)] = '',
        filename: Annotated[str, Field(max_length=200)] = '',
        sha256: Annotated[str, Field(max_length=64)] = '',
        mode: Literal['auto', 'server', 'colab'] = 'server',
        use_hf_mirror: bool | None = None,
        also_cache_gpu: bool = False,
        skip_existing: bool = True,
    ) -> dict[str, Any]:
        """Enqueue direct-to-Drive model download job(s) by catalog `item_id`, `pack_id`, `workflow_id` missing deps, or supported HTTPS URL."""
        catalog_ids = [cid.strip() for cid in (item_ids or []) if cid.strip()]
        if item_id.strip() and item_id.strip() not in catalog_ids:
            catalog_ids.insert(0, item_id.strip())
        if not (catalog_ids or pack_id.strip() or workflow_id or url.strip()):
            raise ToolError('请至少指定 item_id、pack_id、workflow_id 或下载 url 中的一项')
        reject_host_paths({'url': url, 'filename': filename})
        if filename.strip() and ('/' in filename or '\\' in filename or '..' in filename):
            raise ToolError('filename 不能包含路径分隔符')

        body: dict[str, Any] = {
            'mode': mode,
            'also_cache_gpu': also_cache_gpu,
            'skip_existing': skip_existing,
        }
        if catalog_ids:
            body['catalog_ids'] = catalog_ids
        if pack_id.strip():
            body['pack_id'] = pack_id.strip()
        if workflow_id:
            body['workflow_id'] = workflow_id
        if url.strip():
            body['url'] = url.strip()
        if kind.strip():
            body['kind'] = kind.strip()
        if filename.strip():
            body['filename'] = filename.strip()
        if sha256.strip():
            body['sha256'] = sha256.strip()
        if use_hf_mirror is not None:
            body['use_hf_mirror'] = use_hf_mirror

        res = await _api(ctx, '/api/models/downloads', body=body)
        return {
            'jobs': [strip_unsafe_fields(_pick(j, _DOWNLOAD_JOB_FIELDS)) for j in (res.get('jobs') or [])],
            'manual': [_pick(m, 'filename kind node_class hint') for m in (res.get('manual') or [])],
        }

    @server.tool(annotations=EDIT)
    async def manage_model_download(
        ctx: Context,
        job_id: Identifier,
        action: Literal['cancel', 'retry', 'delete'],
    ) -> dict[str, Any]:
        """Cancel, retry, or delete a model download queue job (`/api/models/downloads/{job_id}`)."""
        if action == 'delete':
            res = await _api(ctx, f'/api/models/downloads/{job_id}', method='DELETE')
            return strip_unsafe_fields(res) if isinstance(res, dict) else {'ok': True}
        res = await _api(ctx, f'/api/models/downloads/{job_id}/{action}', body={})
        return strip_unsafe_fields(_pick(res, _DOWNLOAD_JOB_FIELDS))

    @server.tool(annotations=WRITE)
    async def sync_models_to_gpu(
        ctx: Context,
        model_ids: Annotated[list[ModelId], Field(min_length=1, max_length=20)],
    ) -> dict[str, Any]:
        """Pre-sync one or more Drive models onto the active ComfyUI GPU runtime (`POST /api/models/sync-batch`)."""
        safe_ids = [ensure_safe_model_id(mid) for mid in model_ids]
        res = await _api(ctx, '/api/models/sync-batch', body={'ids': safe_ids})
        return {
            'started': list(res.get('started') or []),
            'skipped': list(res.get('skipped') or []),
            'concurrency': res.get('concurrency'),
            'models': [strip_unsafe_fields(_pick(m, _INSTALLED_MODEL_FIELDS)) for m in (res.get('models') or [])],
        }

    @server.tool(annotations=EDIT)
    async def cancel_model_sync(ctx: Context, model_id: ModelId) -> dict[str, Any]:
        """Cancel an in-progress Drive-to-GPU model sync while keeping `.part` progress."""
        safe_id = ensure_safe_model_id(model_id)
        res = await _api(ctx, f'/api/models/{quote(safe_id, safe="")}/sync/cancel', body={})
        return strip_unsafe_fields(_pick(res, _INSTALLED_MODEL_FIELDS))

    @server.tool(annotations=EDIT)
    async def clear_model_gpu_cache(ctx: Context, model_id: ModelId) -> dict[str, Any]:
        """Remove a synced model's cached file from the active GPU disk while retaining it in Google Drive."""
        safe_id = ensure_safe_model_id(model_id)
        res = await _api(ctx, f'/api/models/{quote(safe_id, safe="")}/cache', method='DELETE')
        return strip_unsafe_fields(_pick(res, _INSTALLED_MODEL_FIELDS))

    # --- Civitai & HuggingFace Hub Tools ---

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
        return {'items': [_civitai_model(item) for item in data['items'][:limit]]}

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
        return _civitai_model((await _api(ctx, '/api/civitai/resolve', body=body))['model'])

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
