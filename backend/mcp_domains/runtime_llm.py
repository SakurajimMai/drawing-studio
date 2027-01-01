"""MCP tools for Image GPU runtime, CU accounting ledger, and Colab LLM runtime & chat."""
from __future__ import annotations

from typing import Annotated, Any, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from ..runtime import normalize_race_targets
from .common import (
    EDIT,
    READ,
    WRITE,
    HfRepoId,
    Identifier,
    _api,
    _pick,
    reject_host_paths,
    sanitize_text,
    strip_unsafe_fields,
)

_RUNTIME_FIELDS = (
    'state gpu actual_gpu mode high_ram queue_count account_id active_colab_account '
    'idle_minutes started_at ready_at stopped_at stop_reason stop_trigger '
    'disconnected_at last_activity uptime memory_used memory_total '
    'gpu_strategy candidate_gpus min_vram_gb retry_attempt retry_max retry_interval '
    'next_retry_at current_target_gpu race_targets race_status winning_account winning_gpu '
    'worker_ports comfy_url session_cu_used total_cu_used rate_hourly message error'
)

_LLM_STATUS_FIELDS = (
    'state gpu actual_gpu mode high_ram account_id active_colab_account '
    'engine model_alias repo_id filename loaded_models request_count active_requests '
    'started_at ready_at stopped_at stop_reason stop_trigger disconnected_at '
    'last_activity uptime memory_used memory_total gpu_strategy candidate_gpus '
    'min_vram_gb retry_attempt retry_max retry_interval next_retry_at current_target_gpu '
    'race_targets race_status winning_account winning_gpu '
    'session_cu_used total_cu_used rate_hourly message error'
)

_LLM_SAFE_CONFIG_FIELDS = (
    'preset_id engine ninfer_profile repo_id revision filename aux_filename '
    'mmproj_filename model_alias gpu mode idle_minutes ctx_size kv_cache_type '
    'parallel gpu_layers enable_thinking enable_vision high_ram use_drive_cache '
    'hf_endpoint account_id gpu_strategy fallback_gpus race_targets min_vram_gb '
    'auto_retry max_retries retry_interval has_hf_token'
)

_LLM_PRESET_FIELDS = (
    'id group engine ninfer_profile label repo_id revision filename aux_filename '
    'mmproj_filename model_alias size_gb aux_gb mmproj_gb vram_estimate_gb '
    'recommended_gpu default_ctx_size default_kv_cache_type default_parallel '
    'default_enable_thinking default_enable_vision uncensored notes'
)


def _runtime_payload(data: dict[str, Any]) -> dict[str, Any]:
    raw = dict(data or {})
    if 'account_id' not in raw and (raw.get('colab_account') or raw.get('active_colab_account')):
        raw['account_id'] = raw.get('colab_account') or raw.get('active_colab_account')
    return strip_unsafe_fields(_pick(raw, _RUNTIME_FIELDS))


def _llm_payload(data: dict[str, Any]) -> dict[str, Any]:
    raw = dict(data or {})
    if 'account_id' not in raw and (raw.get('colab_account') or raw.get('active_colab_account')):
        raw['account_id'] = raw.get('colab_account') or raw.get('active_colab_account')
    out = strip_unsafe_fields(_pick(raw, _LLM_STATUS_FIELDS))
    if isinstance(raw.get('config'), dict):
        out['config'] = strip_unsafe_fields(_pick(raw['config'], _LLM_SAFE_CONFIG_FIELDS))
    return out


def _sanitize_log_entries(logs: Any, limit: int) -> list[dict[str, Any]]:
    rows = logs if isinstance(logs, list) else []
    items: list[dict[str, Any]] = []
    for entry in rows[-limit:]:
        if isinstance(entry, dict):
            items.append({
                'time': entry.get('time'),
                'state': entry.get('state'),
                'message': sanitize_text(entry.get('message') or '', max_len=320),
            })
        else:
            items.append({'message': sanitize_text(entry, max_len=320)})
    return items


def _validate_mcp_race_targets(targets: list[dict[str, Any]], *, min_items: int = 1) -> list[dict[str, Any]]:
    reject_host_paths(targets)
    if not isinstance(targets, list) or len(targets) < min_items:
        raise ToolError(f'多账号并发抢卡至少需要提供 {min_items} 个不同的 Colab 账号目标')
    try:
        return normalize_race_targets(targets)
    except ValueError as exc:
        raise ToolError(str(exc)) from None


def register_runtime_and_llm_tools(server: MCPServer) -> None:
    # --- Domain 1: Image GPU Runtime & CU Ledger ---

    @server.tool(annotations=READ)
    async def studio_status(ctx: Context) -> dict[str, Any]:
        """Read image GPU runtime, sanitized Colab account, multi-account race status, idle timeout, and task queue state (0 CU)."""
        return _runtime_payload(await _api(ctx, '/api/runtime'))

    @server.tool(annotations=READ)
    async def list_colab_accounts(ctx: Context) -> dict[str, Any]:
        """List configured Colab account slots (sanitized id, label, configured, active) and live image/LLM runtime account occupancy (0 CU)."""
        data = await _api(ctx, '/api/runtime/accounts')
        accounts = [
            _pick(acc, 'id label configured active')
            for acc in (data.get('accounts') or [])
            if isinstance(acc, dict)
        ]
        return strip_unsafe_fields({
            'active_colab_account': data.get('active_colab_account') or 'default',
            'configured_count': int(
                data.get('configured_count')
                if data.get('configured_count') is not None
                else sum(1 for a in accounts if a.get('configured'))
            ),
            'accounts': accounts,
            'runtimes': data.get('runtimes') or {},
        })

    @server.tool(annotations=READ)
    async def list_runtime_gpus(
        ctx: Context,
        account_id: Identifier | None = None,
    ) -> dict[str, Any]:
        """Query available Colab GPU tiers, eligibility, and CU balance for the active or specified Colab account."""
        query = {'account_id': account_id} if account_id else None
        data = await _api(ctx, '/api/runtime/gpus', query=query)
        return strip_unsafe_fields(
            _pick(
                data,
                'account_id configured cpu_available balance consumption_rate assignments_count gpus',
            )
        )

    @server.tool(annotations=READ)
    async def get_cu_summary(ctx: Context) -> dict[str, Any]:
        """Read split Colab CU consumption accounting across image and LLM runtimes (0 CU)."""
        data = await _api(ctx, '/api/cu/summary')
        return strip_unsafe_fields(
            _pick(
                data,
                'scopes learned_gpu_rates accounts active_account_snapshot combined_total_cu_used',
            )
        )

    @server.tool(annotations=READ)
    async def get_runtime_logs(
        ctx: Context,
        limit: Annotated[int, Field(ge=1, le=180)] = 40,
    ) -> dict[str, Any]:
        """Read recent sanitized image GPU runtime lifecycle log entries."""
        logs = await _api(ctx, '/api/runtime/logs')
        total = len(logs) if isinstance(logs, list) else 0
        return {'total': total, 'items': _sanitize_log_entries(logs, limit)}

    @server.tool(annotations=WRITE)
    async def start_runtime(
        ctx: Context,
        gpu: Annotated[str, Field(min_length=1, max_length=32)] = 'G4',
        mode: Literal['temporary', 'persistent'] | None = None,
        gpu_strategy: Literal['single', 'fallback', 'race'] = 'single',
        fallback_gpus: list[Annotated[str, Field(min_length=1, max_length=32)]] | None = None,
        race_targets: list[dict[str, Any]] | None = None,
        min_vram_gb: Annotated[float, Field(ge=0, le=256)] = 0,
        high_ram: bool | None = None,
        auto_retry: bool | None = None,
        max_retries: Annotated[int, Field(ge=0, le=120)] | None = None,
        retry_interval: Annotated[float, Field(ge=0, le=600)] | None = None,
        account_id: Identifier | None = None,
    ) -> dict[str, Any]:
        """Allocate and start the ComfyUI image GPU runtime on Colab ('single', 'fallback', or multi-account 'race'). Consumes Colab CU once allocated."""
        body: dict[str, Any] = {
            'gpu': gpu.strip().upper(),
            'gpu_strategy': gpu_strategy,
            'min_vram_gb': min_vram_gb,
        }
        if gpu_strategy == 'race':
            if not race_targets:
                raise ToolError('gpu_strategy="race" 时必须提供 race_targets 列表')
            clean_targets = _validate_mcp_race_targets(race_targets, min_items=1)
            body['race_targets'] = clean_targets
            body['gpu'] = clean_targets[0]['gpu']
        elif race_targets is not None:
            reject_host_paths(race_targets)
        if mode is not None:
            body['mode'] = mode
        if fallback_gpus is not None:
            body['fallback_gpus'] = [g.strip().upper() for g in fallback_gpus if g.strip()]
        if high_ram is not None:
            body['high_ram'] = high_ram
        if auto_retry is not None:
            body['auto_retry'] = auto_retry
        if max_retries is not None:
            body['max_retries'] = max_retries
        if retry_interval is not None:
            body['retry_interval'] = retry_interval
        if account_id is not None and gpu_strategy != 'race':
            body['account_id'] = account_id
        return _runtime_payload(await _api(ctx, '/api/runtime/start', body=body))

    @server.tool(annotations=WRITE)
    async def race_runtime_gpus(
        ctx: Context,
        targets: list[dict[str, Any]],
        mode: Literal['temporary', 'persistent'] | None = None,
        auto_retry: bool = True,
        max_retries: Annotated[int, Field(ge=0, le=120)] = 30,
        retry_interval: Annotated[float, Field(ge=0, le=300)] = 25.0,
        min_vram_gb: Annotated[float, Field(ge=0, le=256)] = 0,
    ) -> dict[str, Any]:
        """Concurrently race 2+ Colab accounts for image GPUs (e.g., account 1 -> A100, account 2 -> G4); first hit stops and cancels all other branches with zero duplicate billing."""
        clean_targets = _validate_mcp_race_targets(targets, min_items=2)
        body: dict[str, Any] = {
            'gpu': clean_targets[0]['gpu'],
            'gpu_strategy': 'race',
            'race_targets': clean_targets,
            'auto_retry': auto_retry,
            'max_retries': max_retries,
            'retry_interval': retry_interval,
            'min_vram_gb': min_vram_gb,
        }
        if mode is not None:
            body['mode'] = mode
        return _runtime_payload(await _api(ctx, '/api/runtime/start', body=body))

    @server.tool(annotations=EDIT)
    async def stop_runtime(ctx: Context) -> dict[str, Any]:
        """Stop and release the active ComfyUI image GPU runtime on Colab."""
        return _runtime_payload(await _api(ctx, '/api/runtime/stop', body={}))

    @server.tool(annotations=EDIT)
    async def manage_runtime(
        ctx: Context,
        action: Literal['restart', 'recover', 'reset'],
    ) -> dict[str, Any]:
        """Restart ComfyUI processes ('restart') or recover/reset orphan image runtime state ('recover' / 'reset')."""
        return _runtime_payload(await _api(ctx, f'/api/runtime/{action}', body={}))

    # --- Domain 2: Colab LLM Runtime & Chat Inference ---

    @server.tool(annotations=READ)
    async def llm_status(ctx: Context) -> dict[str, Any]:
        """Read dedicated Colab LLM runtime status, active model alias, CU metrics, and sanitized configuration (0 CU)."""
        return _llm_payload(await _api(ctx, '/api/llm/runtime'))

    @server.tool(annotations=READ)
    async def list_llm_presets(ctx: Context) -> dict[str, Any]:
        """List built-in Colab LLM presets (Qwen4 NInfer, Essay Humanizer v2.0, Qwen3.8 GGUF) and default config."""
        data = await _api(ctx, '/api/llm/presets')
        return {
            'presets': [_pick(p, _LLM_PRESET_FIELDS) for p in (data.get('presets') or [])],
            'default_config': strip_unsafe_fields(_pick(data.get('default_config') or {}, _LLM_SAFE_CONFIG_FIELDS)),
        }

    @server.tool(annotations=READ)
    async def get_llm_logs(
        ctx: Context,
        lines: Annotated[int, Field(ge=10, le=300)] = 80,
        limit: Annotated[int, Field(ge=1, le=180)] = 40,
    ) -> dict[str, Any]:
        """Read recent sanitized LLM runtime lifecycle logs and remote inference server log tail."""
        data = await _api(ctx, '/api/llm/runtime/logs', query={'lines': lines})
        raw_logs = data.get('logs') if isinstance(data, dict) else []
        total = len(raw_logs) if isinstance(raw_logs, list) else 0
        return {
            'total': total,
            'items': _sanitize_log_entries(raw_logs, limit),
            'server_log': sanitize_text((data or {}).get('server_log') or '', max_len=8000) or '',
        }

    @server.tool(annotations=EDIT)
    async def update_llm_config(
        ctx: Context,
        preset_id: Annotated[str, Field(max_length=120)] | None = None,
        engine: Literal['llama_cpp', 'ninfer'] | None = None,
        ninfer_profile: Literal['l4_sm89', 'g4_sm120a'] | None = None,
        repo_id: HfRepoId | None = None,
        revision: Annotated[str, Field(max_length=128)] | None = None,
        filename: Annotated[str, Field(max_length=240)] | None = None,
        aux_filename: Annotated[str, Field(max_length=240)] | None = None,
        mmproj_filename: Annotated[str, Field(max_length=240)] | None = None,
        model_alias: Annotated[str, Field(max_length=120)] | None = None,
        gpu: Annotated[str, Field(max_length=32)] | None = None,
        mode: Literal['temporary', 'persistent'] | None = None,
        idle_minutes: Annotated[float, Field(ge=1, le=1440)] | None = None,
        ctx_size: Annotated[int, Field(ge=1024, le=524288)] | None = None,
        kv_cache_type: Literal['f16', 'q8_0', 'q4_0', 'int8', 'fp8', 'nvfp4'] | None = None,
        parallel: Annotated[int, Field(ge=1, le=16)] | None = None,
        gpu_layers: Annotated[int, Field(ge=0, le=999)] | None = None,
        enable_thinking: bool | None = None,
        enable_vision: bool | None = None,
        high_ram: bool | None = None,
        use_drive_cache: bool | None = None,
        hf_endpoint: Literal['', 'https://huggingface.co', 'https://hf-mirror.com'] | None = None,
        account_id: Identifier | None = None,
        gpu_strategy: Literal['single', 'fallback', 'race'] | None = None,
        fallback_gpus: list[Annotated[str, Field(min_length=1, max_length=32)]] | None = None,
        race_targets: list[dict[str, Any]] | None = None,
        min_vram_gb: Annotated[float, Field(ge=0, le=256)] | None = None,
        auto_retry: bool | None = None,
        max_retries: Annotated[int, Field(ge=0, le=120)] | None = None,
        retry_interval: Annotated[float, Field(ge=0, le=300)] | None = None,
    ) -> dict[str, Any]:
        """Update safe Colab LLM runtime parameters (preset, context window, engine, multi-account race targets, thinking/vision toggles). Never reads or writes tokens."""
        clean_race_targets = None
        if race_targets is not None:
            clean_race_targets = _validate_mcp_race_targets(race_targets, min_items=1) if race_targets else []
        if gpu_strategy == 'race' and clean_race_targets == []:
            raise ToolError('gpu_strategy="race" 时 race_targets 不能为空')
        candidates = {
            'preset_id': preset_id,
            'engine': engine,
            'ninfer_profile': ninfer_profile,
            'repo_id': repo_id,
            'revision': revision,
            'filename': filename,
            'aux_filename': aux_filename,
            'mmproj_filename': mmproj_filename,
            'model_alias': model_alias,
            'gpu': gpu.strip().upper() if isinstance(gpu, str) and gpu.strip() else gpu,
            'mode': mode,
            'idle_minutes': idle_minutes,
            'ctx_size': ctx_size,
            'kv_cache_type': kv_cache_type,
            'parallel': parallel,
            'gpu_layers': gpu_layers,
            'enable_thinking': enable_thinking,
            'enable_vision': enable_vision,
            'high_ram': high_ram,
            'use_drive_cache': use_drive_cache,
            'hf_endpoint': hf_endpoint,
            'account_id': account_id,
            'gpu_strategy': gpu_strategy,
            'fallback_gpus': [g.strip().upper() for g in fallback_gpus if g.strip()] if fallback_gpus is not None else None,
            'race_targets': clean_race_targets,
            'min_vram_gb': min_vram_gb,
            'auto_retry': auto_retry,
            'max_retries': max_retries,
            'retry_interval': retry_interval,
        }
        patch = {k: v for k, v in candidates.items() if v is not None}
        if not patch:
            raise ToolError('请至少提供一个要修改的 LLM 配置参数')
        for rel_k in ('filename', 'aux_filename', 'mmproj_filename'):
            if rel_k in patch and patch[rel_k]:
                val = str(patch[rel_k]).strip()
                if val.startswith(('/', '\\')) or '\\' in val or '..' in val:
                    raise ToolError(f'{rel_k} 不能包含绝对路径或路径穿越')
        res = await _api(ctx, '/api/llm/config', body=patch, method='PATCH')
        return {
            'ok': True,
            'config': strip_unsafe_fields(_pick(res.get('config') or {}, _LLM_SAFE_CONFIG_FIELDS)),
        }

    @server.tool(annotations=WRITE)
    async def start_llm_runtime(
        ctx: Context,
        preset_id: Annotated[str, Field(max_length=120)] | None = None,
        gpu: Annotated[str, Field(min_length=1, max_length=32)] | None = None,
        mode: Literal['temporary', 'persistent'] | None = None,
        ctx_size: Annotated[int, Field(ge=1024, le=524288)] | None = None,
        enable_thinking: bool | None = None,
        enable_vision: bool | None = None,
        high_ram: bool | None = None,
        gpu_strategy: Literal['single', 'fallback', 'race'] | None = None,
        fallback_gpus: list[Annotated[str, Field(min_length=1, max_length=32)]] | None = None,
        race_targets: list[dict[str, Any]] | None = None,
        min_vram_gb: Annotated[float, Field(ge=0, le=256)] | None = None,
        auto_retry: bool | None = None,
        max_retries: Annotated[int, Field(ge=0, le=120)] | None = None,
        retry_interval: Annotated[float, Field(ge=0, le=300)] | None = None,
        account_id: Identifier | None = None,
    ) -> dict[str, Any]:
        """Allocate and start the dedicated Colab LLM GPU runtime (NInfer or llama.cpp, supporting 'single', 'fallback', or multi-account 'race'). Consumes Colab CU."""
        clean_race_targets = None
        if race_targets is not None:
            clean_race_targets = _validate_mcp_race_targets(race_targets, min_items=1)
        elif gpu_strategy == 'race':
            raise ToolError('gpu_strategy="race" 时必须提供 race_targets 列表')
        candidates = {
            'preset_id': preset_id,
            'gpu': (
                clean_race_targets[0]['gpu']
                if gpu_strategy == 'race' and clean_race_targets
                else (gpu.strip().upper() if isinstance(gpu, str) and gpu.strip() else None)
            ),
            'mode': mode,
            'ctx_size': ctx_size,
            'enable_thinking': enable_thinking,
            'enable_vision': enable_vision,
            'high_ram': high_ram,
            'gpu_strategy': gpu_strategy,
            'fallback_gpus': [g.strip().upper() for g in fallback_gpus if g.strip()] if fallback_gpus is not None else None,
            'race_targets': clean_race_targets,
            'min_vram_gb': min_vram_gb,
            'auto_retry': auto_retry,
            'max_retries': max_retries,
            'retry_interval': retry_interval,
            'account_id': account_id if gpu_strategy != 'race' else None,
        }
        body = {k: v for k, v in candidates.items() if v is not None}
        return _llm_payload(await _api(ctx, '/api/llm/runtime/start', body=body))

    @server.tool(annotations=WRITE)
    async def race_llm_gpus(
        ctx: Context,
        targets: list[dict[str, Any]],
        preset_id: Annotated[str, Field(max_length=120)] | None = None,
        mode: Literal['temporary', 'persistent'] | None = None,
        ctx_size: Annotated[int, Field(ge=1024, le=524288)] | None = None,
        enable_thinking: bool | None = None,
        enable_vision: bool | None = None,
        auto_retry: bool = True,
        max_retries: Annotated[int, Field(ge=0, le=120)] = 30,
        retry_interval: Annotated[float, Field(ge=0, le=300)] = 25.0,
    ) -> dict[str, Any]:
        """Concurrently race 2+ Colab accounts for LLM GPUs; first account that secures capacity wins and cancels all sibling branches with zero duplicate billing."""
        clean_targets = _validate_mcp_race_targets(targets, min_items=2)
        candidates = {
            'preset_id': preset_id,
            'gpu': clean_targets[0]['gpu'],
            'mode': mode,
            'ctx_size': ctx_size,
            'enable_thinking': enable_thinking,
            'enable_vision': enable_vision,
            'gpu_strategy': 'race',
            'race_targets': clean_targets,
            'auto_retry': auto_retry,
            'max_retries': max_retries,
            'retry_interval': retry_interval,
        }
        body = {k: v for k, v in candidates.items() if v is not None}
        return _llm_payload(await _api(ctx, '/api/llm/runtime/start', body=body))

    @server.tool(annotations=EDIT)
    async def stop_llm_runtime(ctx: Context) -> dict[str, Any]:
        """Stop and release the dedicated Colab LLM GPU runtime."""
        return _llm_payload(await _api(ctx, '/api/llm/runtime/stop', body={}))

    @server.tool(annotations=EDIT)
    async def manage_llm_runtime(
        ctx: Context,
        action: Literal['restart', 'reset'],
    ) -> dict[str, Any]:
        """Restart the remote LLM inference server ('restart') or force-reset LLM runtime state ('reset')."""
        return _llm_payload(await _api(ctx, f'/api/llm/runtime/{action}', body={}))

    @server.tool(annotations=WRITE)
    async def llm_chat(
        ctx: Context,
        prompt: Annotated[str, Field(max_length=100000)] = '',
        system_prompt: Annotated[str, Field(max_length=32000)] = '',
        messages: list[dict[str, Any]] | None = None,
        model: Annotated[str, Field(max_length=160)] = '',
        temperature: Annotated[float, Field(ge=0.0, le=2.0)] | None = None,
        max_tokens: Annotated[int, Field(ge=1, le=65536)] | None = None,
        reasoning_effort: Literal['off', 'low', 'medium', 'high'] | None = None,
    ) -> dict[str, Any]:
        """Run non-streaming chat inference against the hosted Colab LLM (`/v1/chat/completions`, `stream=False`) for prompt expansion or script writing."""
        built_messages: list[dict[str, Any]] = []
        if messages is not None:
            if not messages:
                raise ToolError('messages 不能为空列表')
            reject_host_paths(messages)
            if system_prompt.strip() and str((messages[0] or {}).get('role') or '') != 'system':
                built_messages.append({'role': 'system', 'content': system_prompt.strip()})
            for msg in messages:
                if not isinstance(msg, dict):
                    raise ToolError('messages 中的每一项必须是包含 role 与 content 的对象')
                role = str(msg.get('role') or '').strip()
                if role not in {'system', 'user', 'assistant'}:
                    raise ToolError('message.role 仅支持 system、user 或 assistant')
                content = msg.get('content')
                if not isinstance(content, (str, list)) or (isinstance(content, str) and not content.strip()):
                    raise ToolError('message.content 不能为空')
                built_messages.append({'role': role, 'content': content})
        else:
            if not prompt.strip():
                raise ToolError('请提供 prompt 或 messages')
            if system_prompt.strip():
                built_messages.append({'role': 'system', 'content': system_prompt.strip()})
            built_messages.append({'role': 'user', 'content': prompt.strip()})

        body: dict[str, Any] = {
            'messages': built_messages,
            'stream': False,
        }
        if model.strip():
            body['model'] = model.strip()
        if temperature is not None:
            body['temperature'] = temperature
        if max_tokens is not None:
            body['max_tokens'] = max_tokens
        if reasoning_effort is not None:
            body['reasoning_effort'] = reasoning_effort

        resp = await _api(ctx, '/v1/chat/completions', body=body)
        choices = resp.get('choices') if isinstance(resp, dict) else None
        first_choice = choices[0] if isinstance(choices, list) and choices and isinstance(choices[0], dict) else {}
        msg_obj = first_choice.get('message') if isinstance(first_choice.get('message'), dict) else {}
        reasoning = msg_obj.get('reasoning_content')
        if reasoning is None:
            reasoning = msg_obj.get('reasoning')
        out: dict[str, Any] = {
            'id': resp.get('id') or '',
            'model': resp.get('model') or model or '',
            'content': str(msg_obj.get('content') or ''),
            'finish_reason': first_choice.get('finish_reason'),
        }
        if reasoning:
            out['reasoning_content'] = str(reasoning)
        if isinstance(resp.get('usage'), dict):
            out['usage'] = _pick(resp['usage'], 'prompt_tokens completion_tokens total_tokens')
        return out
