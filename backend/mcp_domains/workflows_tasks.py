"""MCP tools for ComfyUI workflows (`ui_schema` & missing deps), presets, SeedVR2 catalog, and generation tasks."""
from __future__ import annotations

import math
from typing import Annotated, Any, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from .common import (
    EDIT,
    READ,
    WRITE,
    Identifier,
    Limit,
    Page,
    _api,
    _page,
    _pick,
    reject_host_paths,
    sanitize_text,
    strip_unsafe_fields,
)


StagedMediaRef = Annotated[
    str,
    Field(min_length=1, max_length=160, pattern=r'^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,159}$'),
]


async def _resolve_staged_media_ref(ctx: Context, ref: str) -> str:
    clean = str(ref or '').strip()
    if not clean or '..' in clean or '/' in clean or '\\' in clean:
        raise ToolError('无效的图片或暂存帧标识')
    staged = await _api(ctx, '/api/studio/stage-upload', body={'gallery_id': clean})
    return str(staged['id'])


def _compute_cu_cost(row: dict[str, Any]) -> float | None:
    for key in ('cu_cost', 'cu_actual_delta', 'cu_estimated'):
        raw = row.get(key)
        if isinstance(raw, (int, float)) and not isinstance(raw, bool) and math.isfinite(raw) and raw > 0:
            return round(float(raw), 4)
    if any(k in row for k in ('cu_cost', 'cu_actual_delta', 'cu_estimated')):
        return 0.0
    return None


def _task(row: dict[str, Any]) -> dict[str, Any]:
    result = _pick(row, 'id status stage progress media_kind retryable created_at finished_at')
    params = row.get('params') if isinstance(row.get('params'), dict) else {}
    if params.get('workflow_id') or params.get('workflow'):
        result['workflow_id'] = params.get('workflow_id') or params.get('workflow')
    if params.get('model'):
        result['model'] = params['model']
    if row.get('error'):
        result['error'] = sanitize_text(row['error'])
    cu = _compute_cu_cost(row)
    if cu is not None and cu > 0:
        result['cu_cost'] = cu
    result['results'] = [
        _pick(r, 'id width height media_type') if isinstance(r, dict) else {'id': r}
        for r in row.get('results') or []
    ]
    return result


def _task_detail(row: dict[str, Any]) -> dict[str, Any]:
    result = _task(row)
    params = row.get('params') if isinstance(row.get('params'), dict) else {}
    wf_id = params.get('workflow_id') or params.get('workflow') or row.get('workflow_id')
    if wf_id is not None:
        result['workflow_id'] = str(wf_id)
    model_val = params.get('model') or row.get('model_name')
    if model_val is not None:
        result['model'] = str(model_val)
    if isinstance(params.get('prompt'), str):
        result['prompt'] = params['prompt']
    elif isinstance(row.get('prompt'), str):
        result['prompt'] = row['prompt']
    if params.get('negative_prompt'):
        result['negative_prompt'] = str(params['negative_prompt'])
    if params.get('project'):
        result['project'] = str(params['project'])
    if 'error' in row:
        result['error'] = sanitize_text(row['error']) if row.get('error') else None
    cu = _compute_cu_cost(row)
    if cu is not None:
        result['cu_cost'] = cu
    for diag_key in ('sampling_step', 'total_steps', 'sync_seconds', 'gen_seconds', 'total_seconds'):
        if row.get(diag_key) is not None:
            result[diag_key] = row[diag_key]
    safe_param_keys = (
        'width height steps cfg sampler scheduler denoise shift seed batch_size '
        'loras auto_trigger_words duration_seconds video_crf frame_interp upscale custom_params'
    )
    picked_params = strip_unsafe_fields(_pick(params, safe_param_keys))
    if picked_params:
        result['params'] = picked_params
    return result


def _workflow_detail(wf: dict[str, Any], missing: dict[str, Any] | None = None) -> dict[str, Any]:
    ui_schema = wf.get('ui_schema') if isinstance(wf.get('ui_schema'), list) else []
    mapping = wf.get('mapping') if isinstance(wf.get('mapping'), dict) else {}
    schema_keys = [
        str(item['key'])
        for item in ui_schema
        if isinstance(item, dict) and item.get('key')
    ]
    mappable_keys = sorted({*(str(k) for k in mapping.keys()), *schema_keys})
    out = _pick(
        wf,
        'id name mode builtin version category category_label badges dependency requires_import model_fields updated_at',
    )
    out['ui_schema'] = strip_unsafe_fields(ui_schema)
    out['mappable_keys'] = mappable_keys
    if isinstance(missing, dict):
        dl_items = [
            _pick(item, 'id name filename kind category family approx_gb repo_id recommended')
            for item in (missing.get('downloadable') or [])
            if isinstance(item, dict)
        ]
        manual_items = [
            _pick(item, 'filename kind node_class hint')
            for item in (missing.get('manual') or [])
            if isinstance(item, dict)
        ]
        installed_items = [
            _pick(item, 'filename kind')
            for item in (missing.get('already_installed') or [])
            if isinstance(item, dict)
        ]
        missing_count = len(dl_items) + len(manual_items)
        out['missing_dependencies'] = {
            'ready_to_run': missing_count == 0,
            'missing_count': missing_count,
            'already_installed': installed_items,
            'downloadable': dl_items,
            'manual': manual_items,
        }
    return strip_unsafe_fields(out)


def register_workflow_and_task_tools(server: MCPServer) -> None:
    @server.tool(annotations=READ)
    async def list_workflows(ctx: Context, page: Page = 1, limit: Limit = 50) -> dict[str, Any]:
        """List usable workflow IDs and generation modes."""
        return _page(await _api(ctx, '/api/workflows'), page, limit, 'id name mode builtin category badges')

    @server.tool(annotations=READ)
    async def get_workflow(ctx: Context, workflow_id: Identifier) -> dict[str, Any]:
        """Inspect a workflow's generation mode, `ui_schema` custom controls, mappable parameter keys, and missing model dependencies."""
        wf = await _api(ctx, f'/api/workflows/{workflow_id}')
        missing = await _api(ctx, f'/api/models/workflow-missing/{workflow_id}')
        return _workflow_detail(wf, missing)

    @server.tool(annotations=WRITE)
    async def save_workflow(
        ctx: Context,
        workflow: dict[str, Any],
        name: Annotated[str, Field(min_length=1, max_length=120)],
        workflow_id: Identifier | None = None,
        mode: Annotated[str, Field(min_length=1, max_length=40)] = 'custom',
        mapping: dict[str, Any] | None = None,
        model_field_kinds: dict[str, str] | None = None,
        ui_schema: list[dict[str, Any]] | None = None,
        category: Annotated[str, Field(max_length=60)] = '',
        badges: list[Annotated[str, Field(min_length=1, max_length=40)]] | None = None,
    ) -> dict[str, Any]:
        """Create or update a ComfyUI API/LiteGraph workflow JSON with parameter `mapping`, `model_field_kinds`, and `ui_schema` definitions."""
        if not workflow:
            raise ToolError('workflow 节点图不能为空')
        reject_host_paths({'workflow': workflow, 'mapping': mapping, 'ui_schema': ui_schema, 'model_fields': model_field_kinds})
        body: dict[str, Any] = {
            'name': name.strip(),
            'mode': mode.strip(),
            'workflow': workflow,
        }
        if workflow_id is not None:
            body['id'] = workflow_id
        if mapping is not None:
            body['mapping'] = mapping
        if model_field_kinds is not None:
            body['model_fields'] = model_field_kinds
        if ui_schema is not None:
            body['ui_schema'] = ui_schema
        if category.strip():
            body['category'] = category.strip()
        if badges is not None:
            body['badges'] = badges
        saved = await _api(ctx, '/api/workflows', body=body)
        return _workflow_detail(saved)

    @server.tool(annotations=EDIT)
    async def delete_workflow(ctx: Context, workflow_id: Identifier) -> dict[str, Any]:
        """Delete a custom saved workflow by ID (built-in native workflows remain intact)."""
        return strip_unsafe_fields(await _api(ctx, f'/api/workflows/{workflow_id}', method='DELETE'))

    @server.tool(annotations=WRITE)
    async def sync_default_workflows(ctx: Context) -> dict[str, Any]:
        """Incrementally seed bundled official workflow JSON presets without overwriting user edits."""
        res = await _api(ctx, '/api/workflows/sync-defaults', body={})
        return {
            'added': list(res.get('added') or []),
            'skipped': list(res.get('skipped') or []),
            'total': int(res.get('total') or 0),
            'error_count': len(res.get('errors') or []),
        }

    @server.tool(annotations=READ)
    async def list_seedvr2_catalog(ctx: Context) -> dict[str, Any]:
        """List SeedVR2 image/video upscaler DiT & VAE models and recommended quality/VRAM presets."""
        data = await _api(ctx, '/api/seedvr2/catalog')
        return strip_unsafe_fields(_pick(data, 'models presets'))

    @server.tool(annotations=READ)
    async def list_presets(ctx: Context, page: Page = 1, limit: Limit = 50) -> dict[str, Any]:
        """List saved generation parameter presets."""
        rows = await _api(ctx, '/api/presets')
        cleaned = [strip_unsafe_fields(_pick(r, 'id name params created_at updated_at')) for r in (rows or [])]
        offset = (page - 1) * limit
        return {'total': len(cleaned), 'page': page, 'items': cleaned[offset:offset + limit]}

    @server.tool(annotations=WRITE)
    async def save_preset(
        ctx: Context,
        name: Annotated[str, Field(min_length=1, max_length=120)],
        params: dict[str, Any],
        preset_id: Identifier | None = None,
    ) -> dict[str, Any]:
        """Save or update a reusable generation parameter preset."""
        reject_host_paths(params)
        body: dict[str, Any] = {'name': name.strip(), 'params': params}
        if preset_id is not None:
            body['id'] = preset_id
        saved = await _api(ctx, '/api/presets', body=body)
        return strip_unsafe_fields(_pick(saved, 'id name params created_at updated_at'))

    @server.tool(annotations=EDIT)
    async def delete_preset(ctx: Context, preset_id: Identifier) -> dict[str, Any]:
        """Delete a saved generation preset by ID."""
        return strip_unsafe_fields(await _api(ctx, f'/api/presets/{preset_id}', method='DELETE'))

    @server.tool(annotations=WRITE)
    async def submit_task(
        ctx: Context,
        prompt: Annotated[str, Field(min_length=1, max_length=16000)],
        workflow_id: str = '',
        model: str = '',
        negative_prompt: str = '',
        project: str = '',
        width: int | None = None,
        height: int | None = None,
        steps: int | None = None,
        seed: int | None = None,
        loras: list[str] | None = None,
        image_id: Identifier | None = None,
        input_image: StagedMediaRef | None = None,
        cfg: Annotated[float, Field(ge=0.0, le=100.0)] | None = None,
        sampler: Annotated[str, Field(max_length=64)] | None = None,
        scheduler: Annotated[str, Field(max_length=64)] | None = None,
        denoise: Annotated[float, Field(ge=0.0, le=1.0)] | None = None,
        shift: Annotated[float, Field(ge=0.0, le=100.0)] | None = None,
        batch_size: Annotated[int, Field(ge=1, le=16)] | None = None,
        auto_trigger_words: bool | None = None,
        source_video_id: Identifier | None = None,
        duration_seconds: Annotated[float, Field(ge=1.0, le=30.0)] | None = None,
        video_crf: Annotated[int, Field(ge=0, le=30)] | None = None,
        frame_interp: Literal['off', '48', '60'] | None = None,
        continue_frames: Annotated[int, Field(ge=5, le=3599)] | None = None,
        ref_images: Annotated[list[StagedMediaRef], Field(min_length=1, max_length=9)] | None = None,
        keyframes: Annotated[list[StagedMediaRef], Field(min_length=1, max_length=9)] | None = None,
        keyframe_frames: Annotated[list[Annotated[int, Field(ge=-3600, le=3600)]], Field(min_length=1, max_length=9)] | None = None,
        upscale: dict[str, Any] | None = None,
        regions: list[dict[str, Any]] | None = None,
        custom_params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Queue an image, video, or refinement generation task on the shared GPU. Supports LoRAs (`filename:weight`), `input_image` / H3 `ref_images` / `keyframes` (accepting either `gallery_id` or `extract_video_frame` `upload_id`), `continue_frames`, `upscale`, regional prompts, and workflow `ui_schema` `custom_params`."""
        reject_host_paths({
            'loras': loras,
            'upscale': upscale,
            'regions': regions,
            'custom_params': custom_params,
        })
        if model and ('/' in model or '\\' in model or '..' in model):
            raise ToolError('model 仅支持已索引模型 ID 或文件名，禁止包含路径分隔符')
        resolved_input = await _resolve_staged_media_ref(ctx, input_image) if input_image else None
        resolved_refs = (
            [await _resolve_staged_media_ref(ctx, r) for r in ref_images]
            if ref_images is not None
            else None
        )
        resolved_kfs = (
            [await _resolve_staged_media_ref(ctx, k) for k in keyframes]
            if keyframes is not None
            else None
        )
        args: dict[str, Any] = {
            'prompt': prompt,
            'workflow_id': workflow_id,
            'model': model,
            'negative_prompt': negative_prompt,
            'project': project,
            'width': width,
            'height': height,
            'steps': steps,
            'seed': seed,
            'loras': loras,
            'image_id': image_id,
            'input_image': resolved_input,
            'cfg': cfg,
            'sampler': sampler,
            'scheduler': scheduler,
            'denoise': denoise,
            'shift': shift,
            'batch_size': batch_size,
            'auto_trigger_words': auto_trigger_words,
            'source_video_id': source_video_id,
            'duration_seconds': duration_seconds,
            'video_crf': video_crf,
            'frame_interp': frame_interp,
            'continue_frames': continue_frames,
            'ref_images': resolved_refs,
            'keyframes': resolved_kfs,
            'keyframe_frames': keyframe_frames,
            'upscale': upscale,
            'regions': regions,
            'custom_params': custom_params,
        }
        payload = {k: v for k, v in args.items() if v not in (None, '')}
        return _task(await _api(ctx, '/api/tasks', body=payload))

    @server.tool(annotations=READ)
    async def list_tasks(
        ctx: Context,
        status: str = '',
        page: Page = 1,
        limit: Limit = 20,
        kind: Literal['', 'image', 'video', 'refine'] = '',
        model: str = '',
        date: str = '',
    ) -> dict[str, Any]:
        """List shared generation tasks with optional status, kind (`image`/`video`/`refine`), model, and YYYY-MM-DD date filters."""
        query: dict[str, Any] = {'status': status, 'page': page, 'limit': limit}
        if kind:
            query['kind'] = kind
        if model:
            query['model'] = model
        if date:
            query['date'] = date
        rows = await _api(ctx, '/api/tasks', query=query)
        out: dict[str, Any] = {
            'total': rows['total'],
            'page': rows.get('page', page),
            'items': [_task(r) for r in rows['items']],
        }
        if isinstance(rows.get('stats'), dict):
            out['stats'] = _pick(rows['stats'], 'active completed failed total_cu')
        return out

    @server.tool(annotations=READ)
    async def get_task(ctx: Context, task_id: Identifier) -> dict[str, Any]:
        """Check generation progress, result gallery IDs, workflow/model/prompt snapshot, sanitized error, and CU cost."""
        return _task_detail(await _api(ctx, '/api/tasks/' + task_id))

    @server.tool(annotations=EDIT)
    async def cancel_task(ctx: Context, task_id: Identifier) -> dict[str, Any]:
        """Cancel the selected queued or running generation in the shared queue."""
        return _task(await _api(ctx, f'/api/tasks/{task_id}/cancel', body={}))
