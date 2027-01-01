"""Dedicated Colab LLM runtime manager (llama-server + OpenAI proxy pool)."""
from __future__ import annotations

import asyncio
import base64
import inspect
import json
import logging
import math
import os
import random
import re
import time
import uuid
import zlib
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from urllib.parse import quote, urlencode

import httpx
from websockets.asyncio.client import connect

from .runtime import (
    AdapterError,
    ColabRuntimeBase,
    DEFAULT_COLAB_ACCOUNT_ID,
    GPU_VRAM_GB,
    HIGH_RAM_FIXED_GPUS,
    OAuth,
    ROOT,
    TUNNEL,
    TunnelRequestError,
    _classify_assign_payload,
    _classify_http_error,
    _strip_xssi,
    effective_gpu_vram_gb,
    normalize_colab_account_id,
    normalize_race_targets,
    normalize_start_policy,
    parse_nvidia_smi_memory,
    private_json,
)

log = logging.getLogger(__name__)

_ACTIVE_LLM_STATES = {
    'allocating', 'waiting_for_capacity', 'bootstrapping',
    'downloading_binary', 'downloading_model', 'starting_llm',
    'ready', 'stopping', 'allocation_unknown',
}

MAX_PROXY_KERNELS = 4
PROXY_KERNEL_VERIFIED_TTL = 30.0
PAYLOAD_ZLIB_MIN_BYTES = 4096
REMOTE_PAYLOAD_THRESHOLD_BYTES = 1_500_000
REMOTE_PAYLOAD_CHUNK_BYTES = 750_000
STREAM_QUEUE_MAXSIZE = 128
SSE_KEEPALIVE_INTERVAL = 15.0
NINFER_PROFILE_REQUIRED_GPU = {
    'l4_sm89': 'L4',
    'g4_sm120a': 'G4',
}


def validate_ninfer_gpu_compatibility(cfg: dict, target_gpus: list[str], *, gpu_strategy: str = 'single') -> list[str]:
    """Verify selected GPU(s) match NInfer compiled architecture (sm_89=L4, sm_120a=G4)."""
    engine = str((cfg or {}).get('engine') or 'llama_cpp').strip().lower()
    if engine != 'ninfer':
        return list(target_gpus)
    profile = str((cfg or {}).get('ninfer_profile') or 'l4_sm89').strip().lower()
    required = NINFER_PROFILE_REQUIRED_GPU.get(profile)
    if not required:
        raise AdapterError(f'未知的 NInfer 架构配置：{profile}')
    normalized = [str(g or '').strip().upper() for g in (target_gpus or []) if g]
    matched = [g for g in normalized if g == required]
    if not matched:
        chosen = ', '.join(normalized) or str((cfg or {}).get('gpu') or '')
        raise AdapterError(
            f'NInfer ({profile}) 仅兼容 {required} 架构，当前目标 GPU（{chosen}）不匹配；'
            f'请改用 {required} 或切换为 llama.cpp 预设'
        )
    if gpu_strategy == 'single' and normalized[0] != required:
        raise AdapterError(
            f'NInfer ({profile}) 仅兼容 {required} 架构，无法在 {normalized[0]} 上运行；'
            f'请改用 {required} 或切换为 llama.cpp 预设'
        )
    return matched


def _ws_is_open(ws) -> bool:
    if ws is None:
        return False
    state = getattr(ws, 'state', None)
    if state is not None:
        name = getattr(state, 'name', None)
        if name is not None:
            return name == 'OPEN'
        return state == 1
    if getattr(ws, 'closed', None) is not None:
        return not bool(ws.closed)
    return getattr(ws, 'close_code', None) is None


def _slot_kid(slot) -> str:
    return slot['kid'] if isinstance(slot, dict) else str(slot)

LLM_PRESETS = [
    {
        'id': 'qwen4-35b-a3b-l4-ninfer',
        'group': 'qwen4-ninfer',
        'engine': 'ninfer',
        'ninfer_profile': 'l4_sm89',
        'label': 'Qwen4-35B-A3B 无审核 · L4 256K 性价比版（NInfer Heretic V2 IQ4_XS · ~147 tok/s）',
        'repo_id': 'SPK1337/Qwen4-35B-A3B-Uncensored-Unsloth-NInfer-v3',
        'filename': 'Qwen4-35B-A3B-Heretic-V2-UD-IQ4_XS-MTP1207-Q5_K-DFlash2-Q8_0-Vision.ninfer',
        'aux_filename': 'Qwen4-Engram-IQ4_NL.ninfer',
        'mmproj_filename': None,
        'model_alias': 'qwen4-35b-a3b-uncensored',
        'size_gb': 21.96,
        'aux_gb': 11.52,
        'mmproj_gb': 0.0,
        'vram_estimate_gb': 19.3,
        'ram_estimate_gb': 40.0,
        'recommended_gpu': 'L4',
        'default_ctx_size': 262144,
        'default_kv_cache_type': 'int8',
        'default_parallel': 2,
        'default_enable_thinking': True,
        'default_enable_vision': True,
        'expected_sha256': '93d0d106209dfe75c1b66d57847b02f89b969dfadfc3c12b2d531ff5a60b9f76',
        'aux_sha256': 'a1cdbf066b838fa3c9a83f2687ecac22bb14d3c242590c29616a804a15ee8aaf',
        'uncensored': True,
        'notes': 'dsh 线上 L4 验证方案（2.73 CU/h）：预编译 NInfer sm_89 + 宿主锁页专家 + RAM Engram + DFlash2 + Vision Overlay，实测 ~147 tok/s，2×256K',
    },
    {
        'id': 'qwen4-35b-a3b-l4-ninfer-iq3s',
        'group': 'qwen4-ninfer',
        'engine': 'ninfer',
        'ninfer_profile': 'l4_sm89',
        'label': 'Qwen4-35B-A3B 无审核 · L4 256K 省内存版（NInfer Heretic V2 IQ3_S）',
        'repo_id': 'SPK1337/Qwen4-35B-A3B-Uncensored-Unsloth-NInfer-v3',
        'filename': 'Qwen4-Heretic-V2-IQ3_S-Vision-MTP-DFlash2-Q8_0.ninfer',
        'aux_filename': 'Qwen4-Engram-IQ4_NL.ninfer',
        'mmproj_filename': None,
        'model_alias': 'qwen4-35b-a3b-uncensored',
        'size_gb': 19.73,
        'aux_gb': 11.52,
        'mmproj_gb': 0.0,
        'vram_estimate_gb': 17.5,
        'ram_estimate_gb': 38.0,
        'recommended_gpu': 'L4',
        'default_ctx_size': 262144,
        'default_kv_cache_type': 'int8',
        'default_parallel': 2,
        'default_enable_thinking': True,
        'default_enable_vision': True,
        'expected_sha256': '05409521acb48237adb7788d15f10ea6cbb562fc26fcf7cb36b13cd2ff5db4a7',
        'aux_sha256': 'a1cdbf066b838fa3c9a83f2687ecac22bb14d3c242590c29616a804a15ee8aaf',
        'uncensored': True,
        'notes': 'L4 内存极端紧张时兜底版（IQ3_S 19.73 GB）',
    },
    {
        'id': 'qwen4-35b-a3b-g4-ninfer',
        'group': 'qwen4-ninfer',
        'engine': 'ninfer',
        'ninfer_profile': 'g4_sm120a',
        'label': 'Qwen4-35B-A3B 无审核 · G4 96GB 满血 512K 版（NInfer AllowA4 NVFP4 · ~432 tok/s）',
        'repo_id': 'Gabt123/Qwen4-35B-A3B-Heretic-NVFP4-NInfer-V3',
        'revision': 'AllowA4',
        'filename': 'qwen4_35b_a3b_heretic_allowA4.ninfer',
        'aux_filename': '',
        'mmproj_filename': None,
        'model_alias': 'qwen4-35b-a3b-uncensored',
        'size_gb': 33.7,
        'mmproj_gb': 0.0,
        'vram_estimate_gb': 45.0,
        'ram_estimate_gb': 20.0,
        'recommended_gpu': 'G4',
        'default_ctx_size': 524288,
        'default_kv_cache_type': 'nvfp4',
        'default_parallel': 12,
        'default_enable_thinking': True,
        'default_enable_vision': True,
        'uncensored': True,
        'notes': 'dsh 96GB Blackwell G4 满血方案：源码原生 sm_120a + AllowA4 NVFP4 + PLE 全驻显存 + DFlash2(K=7) + KV nvfp4/fp8/fp32，单路 ~432 tok/s，12×512K',
    },
    {
        'id': 'essay-humanizer-v2-4b-grpo-q8',
        'group': 'essay-humanizer',
        'engine': 'llama_cpp',
        'label': 'Essay Humanizer v2.0 · 4B GRPO Q8_0（论文/工科摘要去 AI 味 · 52/52 人工 · 8G/T4 可跑）',
        'repo_id': 'HiggsQi/essay-humanizer',
        'filename': 'v2.0/qwen3.5-4b-base-gguf/Qwen3.5-4B-Base.Q8_0.gguf',
        'mmproj_filename': None,
        'model_alias': 'essay-humanizer-v2-4b',
        'size_gb': 4.61,
        'mmproj_gb': 0.0,
        'recommended_gpu': 'T4',
        'default_ctx_size': 16384,
        'default_kv_cache_type': 'q8_0',
        'default_parallel': 4,
        'default_enable_thinking': False,
        'default_enable_vision': False,
        'uncensored': False,
        'notes': 'HiggsQi 开源 v2.0 满贯版（52/52 人工判定，0/52 硬指标触发），仅 4.61 GB，免费 T4 16GB / L4 秒起，内置议论文与 GB/T 6447 工科摘要一键去 AI 味模式',
    },
    {
        'id': 'essay-humanizer-v2-9b-grpo-q4',
        'group': 'essay-humanizer',
        'engine': 'llama_cpp',
        'label': 'Essay Humanizer v2.0 · 9B GRPO Q4_K_M（深度论文去 AI 味 · T4/L4 可跑）',
        'repo_id': 'HiggsQi/essay-humanizer',
        'filename': 'v2.0/qwen3.5-9b-base-gguf/Qwen3.5-9B-Base.Q4_K_M.gguf',
        'mmproj_filename': None,
        'model_alias': 'essay-humanizer-v2-9b',
        'size_gb': 5.83,
        'mmproj_gb': 0.0,
        'recommended_gpu': 'T4',
        'default_ctx_size': 16384,
        'default_kv_cache_type': 'q8_0',
        'default_parallel': 4,
        'default_enable_thinking': False,
        'default_enable_vision': False,
        'uncensored': False,
        'notes': 'HiggsQi 开源 v2.0 9B GRPO 版本，5.83 GB，更强学术词汇多样性，T4 16GB / L4 均轻松运行',
    },
    {
        'id': 'huihui-qwen3.8-27b-ud-q4-k-xl',
        'group': 'qwen3.8-gguf',
        'engine': 'llama_cpp',
        'label': 'Qwen3.8-27B 无审核 · Huihui UD-Q4_K_XL（推荐 L4）',
        'repo_id': 'huihui-ai/Huihui-Qwen3.8-27B-abliterated-GGUF',
        'filename': 'Huihui-Qwen3.8-27B-abliterated-UD-Q4_K_XL.gguf',
        'mmproj_filename': 'mmproj-model-bf16.gguf',
        'model_alias': 'qwen3.8-27b-uncensored',
        'size_gb': 16.2,
        'mmproj_gb': 0.87,
        'recommended_gpu': 'L4',
        'default_ctx_size': 32768,
        'uncensored': True,
        'notes': '高口碑通用去审核版，16.2 GB 适配 24 GB L4 留足 KV 缓存余量',
    },
    {
        'id': 'huihui-qwen3.8-27b-ud-dw-q4-k-m',
        'group': 'qwen3.8-gguf',
        'engine': 'llama_cpp',
        'label': 'Qwen3.8-27B 无审核 · Huihui UD-DW-Q4_K_M（省显存长上下文）',
        'repo_id': 'huihui-ai/Huihui-Qwen3.8-27B-abliterated-GGUF',
        'filename': 'Huihui-Qwen3.8-27B-abliterated-UD-DW-Q4_K_M.gguf',
        'mmproj_filename': 'mmproj-model-bf16.gguf',
        'model_alias': 'qwen3.8-27b-uncensored',
        'size_gb': 15.4,
        'mmproj_gb': 0.87,
        'recommended_gpu': 'L4',
        'default_ctx_size': 49152,
        'uncensored': True,
        'notes': '15.4 GB 动态加权 4-bit，L4 上可开更大上下文窗口',
    },
    {
        'id': 'heretic-qwen3.8-27b-q4-k-m',
        'group': 'qwen3.8-gguf',
        'engine': 'llama_cpp',
        'label': 'Qwen3.8-27B 无审核 · Heretic Q4_K_M（低损伤正交去拒绝）',
        'repo_id': '0bserverx/Qwen3.8-27B-Heretic-Abliterated-Uncensored-GGUF',
        'filename': 'Qwen3.8-27B-Heretic-Q4_K_M.gguf',
        'mmproj_filename': None,
        'model_alias': 'qwen3.8-27b-heretic',
        'size_gb': 15.4,
        'mmproj_gb': 0.0,
        'recommended_gpu': 'L4',
        'default_ctx_size': 32768,
        'uncensored': True,
        'notes': 'Heretic SVD 引导正交去拒绝，保留原生推理与编程能力',
    },
    {
        'id': 'hauhaucs-qwen3.8-27b-aggressive-q4-k-p',
        'group': 'qwen3.8-gguf',
        'engine': 'llama_cpp',
        'label': 'Qwen3.8-27B 无审核 · HauhauCS Aggressive Q4_K_P',
        'repo_id': 'HauhauCS/Qwen3.8-27B-Uncensored-HauhauCS-Aggressive-MTP-GGUF',
        'filename': 'Qwen3.8-27B-Uncensored-HauhauCS-Aggressive-Q4_K_P.gguf',
        'mmproj_filename': 'mmproj-Qwen3.8-27B-Uncensored-HauhauCS-Aggressive-BF16.gguf',
        'model_alias': 'qwen3.8-27b-aggressive',
        'size_gb': 16.7,
        'mmproj_gb': 0.87,
        'recommended_gpu': 'L4',
        'default_ctx_size': 32768,
        'uncensored': True,
        'notes': '激进去拒绝版本，几乎零拒答，支持视觉多模态',
    },
    {
        'id': 'huihui-qwen3.8-27b-ud-q5-k-xl',
        'group': 'qwen3.8-gguf',
        'engine': 'llama_cpp',
        'label': 'Qwen3.8-27B 无审核 · Huihui UD-Q5_K_XL（需 A100 / G4 / H100）',
        'repo_id': 'huihui-ai/Huihui-Qwen3.8-27B-abliterated-GGUF',
        'filename': 'Huihui-Qwen3.8-27B-abliterated-UD-Q5_K_XL.gguf',
        'mmproj_filename': 'mmproj-model-bf16.gguf',
        'model_alias': 'qwen3.8-27b-uncensored-q5',
        'size_gb': 19.3,
        'mmproj_gb': 0.87,
        'recommended_gpu': 'A100',
        'default_ctx_size': 65536,
        'uncensored': True,
        'notes': '5-bit 高精度无审核版，24 GB L4 显存较紧，建议 40 GB+ 显卡',
    },
    {
        'id': 'huihui-qwen3.8-27b-q8-0',
        'group': 'qwen3.8-gguf',
        'engine': 'llama_cpp',
        'label': 'Qwen3.8-27B 无审核 · Huihui Q8_0（需 A100 / G4 / H100）',
        'repo_id': 'huihui-ai/Huihui-Qwen3.8-27B-abliterated-GGUF',
        'filename': 'Huihui-Qwen3.8-27B-abliterated-Q8_0.gguf',
        'mmproj_filename': 'mmproj-model-bf16.gguf',
        'model_alias': 'qwen3.8-27b-uncensored-q8',
        'size_gb': 27.1,
        'mmproj_gb': 0.87,
        'recommended_gpu': 'A100',
        'default_ctx_size': 65536,
        'uncensored': True,
        'notes': '8-bit 近无损质量，权重即超 27 GB，需 40 GB+ 显卡',
    },
    {
        'id': 'unsloth-qwen3.8-27b-ud-q4-k-xl',
        'group': 'qwen3.8-gguf',
        'engine': 'llama_cpp',
        'label': 'Qwen3.8-27B 官方原版 · Unsloth UD-Q4_K_XL（对照用）',
        'repo_id': 'unsloth/Qwen3.8-27B-GGUF',
        'filename': 'Qwen3.8-27B-UD-Q4_K_XL.gguf',
        'mmproj_filename': 'mmproj-BF16.gguf',
        'model_alias': 'qwen3.8-27b',
        'size_gb': 16.5,
        'mmproj_gb': 0.87,
        'recommended_gpu': 'L4',
        'default_ctx_size': 32768,
        'uncensored': False,
        'notes': 'Unsloth Dynamic 2.0 原版量化对照',
    },
]

_PRESET_MAP = {p['id']: p for p in LLM_PRESETS}

DEFAULT_LLM_CONFIG = {
    'preset_id': 'huihui-qwen3.8-27b-ud-q4-k-xl',
    'engine': 'llama_cpp',
    'ninfer_profile': 'l4_sm89',
    'repo_id': 'huihui-ai/Huihui-Qwen3.8-27B-abliterated-GGUF',
    'revision': '',
    'filename': 'Huihui-Qwen3.8-27B-abliterated-UD-Q4_K_XL.gguf',
    'aux_filename': '',
    'mmproj_filename': 'mmproj-model-bf16.gguf',
    'model_alias': 'qwen3.8-27b-uncensored',
    'gpu': 'L4',
    'mode': 'temporary',
    'idle_minutes': 60,
    'ctx_size': 32768,
    'kv_cache_type': 'q8_0',
    'parallel': 2,
    'gpu_layers': 999,
    'enable_thinking': True,
    'enable_vision': False,
    'high_ram': False,
    'use_drive_cache': True,
    'hf_endpoint': '',
    'expert_cache_mib': 11500,
    'host_cache_mib': 4096,
    'kv_resident': 32768,
    'draft_tokens': 6,
    'frp_enabled': False,
    'frp_server_addr': '',
    'frp_server_port': 7000,
    'frp_remote_port': 7029,
    'frp_token': '',
    'hf_token': '',
    'account_id': '',
    'gpu_strategy': 'single',
    'fallback_gpus': ['L4', 'A100', 'H100', 'G4'],
    'race_targets': [],
    'min_vram_gb': 24,
    'auto_retry': False,
    'max_retries': 20,
    'retry_interval': 30,
}

HTTP_PROXY_CODE = '''
import base64 as _b64, json as _json, os as _os, requests as _requests, zlib as _zlib
_payload_path = globals().get('PAYLOAD_PATH')
if _payload_path:
    try:
        with open(_payload_path, 'rb') as _pf:
            _raw_spec = _pf.read()
    finally:
        try:
            _os.unlink(_payload_path)
        except OSError:
            pass
else:
    _raw_spec = _b64.b64decode(PAYLOAD)
if globals().get('PAYLOAD_ZLIB'):
    _raw_spec = _zlib.decompress(_raw_spec)
_d = _json.loads(_raw_spec)
_u = 'http://127.0.0.1:18080/' + _d['path'].lstrip('/')
_r = _requests.request(
    _d['method'],
    _u,
    params=_d.get('params'),
    json=_d.get('json'),
    data=_b64.b64decode(_d['data']) if _d.get('data') is not None else None,
    headers=_d.get('headers') or {},
    timeout=(20, _d['timeout']),
)
print('LLM_HTTP:' + _json.dumps({
    'status': _r.status_code,
    'headers': {k: v for k, v in _r.headers.items() if k.lower() in ('content-type', 'cache-control')},
    'body': _b64.b64encode(_r.content).decode('ascii'),
}), flush=True)
'''

STREAM_PROXY_CODE = '''
import base64 as _b64, json as _json, os as _os, requests as _requests, zlib as _zlib
_payload_path = globals().get('PAYLOAD_PATH')
if _payload_path:
    try:
        with open(_payload_path, 'rb') as _pf:
            _raw_spec = _pf.read()
    finally:
        try:
            _os.unlink(_payload_path)
        except OSError:
            pass
else:
    _raw_spec = _b64.b64decode(PAYLOAD)
if globals().get('PAYLOAD_ZLIB'):
    _raw_spec = _zlib.decompress(_raw_spec)
_d = _json.loads(_raw_spec)
_u = 'http://127.0.0.1:18080/' + _d['path'].lstrip('/')
with _requests.request(
    _d['method'],
    _u,
    json=_d.get('json'),
    headers=_d.get('headers') or {},
    stream=True,
    timeout=(20, _d['timeout']),
) as _r:
    print('LLM_HEAD:' + _json.dumps({
        'status': _r.status_code,
        'content_type': _r.headers.get('content-type', 'text/event-stream; charset=utf-8'),
    }), flush=True)
    for _chunk in _r.iter_content(chunk_size=None):
        if _chunk:
            print('LLM_DATA:' + _b64.b64encode(_chunk).decode('ascii'), flush=True)
print('LLM_END', flush=True)
'''


def _encode_proxy_payload(spec: dict) -> tuple[bytes, bool]:
    raw = json.dumps(spec).encode('utf-8')
    if len(raw) >= PAYLOAD_ZLIB_MIN_BYTES:
        compressed = zlib.compress(raw, level=1)
        if len(compressed) < len(raw):
            return compressed, True
    return raw, False


class _StreamBody:
    """Bounded SSE-keepalive async byte iterator with eager pump cancellation on aclose()."""

    def __init__(
        self,
        chunk_queue: asyncio.Queue,
        pump_task: asyncio.Task,
        *,
        content_type: str,
        keepalive_interval: float | None = None,
    ):
        self._queue = chunk_queue
        self._pump_task = pump_task
        self._is_sse = 'text/event-stream' in (content_type or '').lower()
        self._keepalive = float(SSE_KEEPALIVE_INTERVAL if keepalive_interval is None else keepalive_interval)
        self._saw_eof = False
        self._closed = False

    def __aiter__(self):
        return self

    async def __anext__(self) -> bytes:
        if self._closed or self._saw_eof:
            raise StopAsyncIteration
        while True:
            try:
                if self._is_sse:
                    chunk = await asyncio.wait_for(self._queue.get(), timeout=self._keepalive)
                else:
                    chunk = await self._queue.get()
            except asyncio.TimeoutError:
                if self._pump_task.done() and self._queue.empty():
                    self._saw_eof = True
                    await self.aclose()
                    raise StopAsyncIteration from None
                return b': keep-alive\n\n'
            if chunk is None:
                self._saw_eof = True
                await self.aclose()
                raise StopAsyncIteration
            return chunk

    async def aclose(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            if not self._saw_eof and not self._pump_task.done():
                self._pump_task.cancel()
            await asyncio.gather(self._pump_task, return_exceptions=True)
        except BaseException:
            pass


_pack = ColabRuntimeBase.pack
_unpack = ColabRuntimeBase.unpack


REPO_ID_RE = re.compile(r'^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$')


def validate_hf_repo_id(repo_id: str) -> str:
    value = str(repo_id or '').strip()
    if not value or '..' in value or not REPO_ID_RE.fullmatch(value):
        raise ValueError(f'无效的 Hugging Face 仓库名：{repo_id}')
    return value


def validate_safe_relpath(filename: str) -> str:
    raw = str(filename or '').strip()
    if not raw or raw.startswith(('/', '\\')) or '\\' in raw:
        raise ValueError(f'无效的模型文件名：{filename}')
    if any(ord(ch) < 32 for ch in raw):
        raise ValueError(f'模型文件名包含非法字符：{filename}')
    parts = [p for p in raw.split('/') if p != '']
    if not parts or any(p in {'.', '..'} for p in parts):
        raise ValueError(f'模型文件名不能包含路径穿越：{filename}')
    return '/'.join(parts)


def normalize_llm_config(patch: dict | None = None, base: dict | None = None) -> dict:
    merged = dict(DEFAULT_LLM_CONFIG)
    if isinstance(base, dict):
        for k in DEFAULT_LLM_CONFIG:
            if k in base and base[k] is not None:
                merged[k] = base[k]

    p = patch if isinstance(patch, dict) else {}
    preset_id = str(p.get('preset_id', merged['preset_id']) or 'custom').strip()
    if preset_id != 'custom':
        preset = _PRESET_MAP.get(preset_id)
        if not preset:
            raise ValueError(f'未知的模型预设：{preset_id}')
        merged['preset_id'] = preset_id
        preset_changed = (p.get('preset_id') is not None and p.get('preset_id') != (base or {}).get('preset_id'))
        if preset_changed or not merged.get('repo_id'):
            merged['repo_id'] = preset['repo_id']
        if preset_changed or not merged.get('filename'):
            merged['filename'] = preset['filename']
        if preset_changed or 'mmproj_filename' not in (base or {}):
            merged['mmproj_filename'] = preset.get('mmproj_filename') or ''
        if preset_changed or 'aux_filename' not in (base or {}):
            merged['aux_filename'] = preset.get('aux_filename') or ''
        if preset_changed or 'revision' not in (base or {}):
            merged['revision'] = preset.get('revision') or ''
        if preset_changed or not merged.get('model_alias'):
            merged['model_alias'] = preset['model_alias']
        if preset_changed and 'engine' not in p:
            merged['engine'] = preset.get('engine', 'llama_cpp')
        if preset_changed and 'ninfer_profile' not in p and preset.get('ninfer_profile'):
            merged['ninfer_profile'] = preset['ninfer_profile']
        if preset_changed and 'ctx_size' not in p:
            merged['ctx_size'] = preset.get('default_ctx_size', 32768)
        if preset_changed and 'kv_cache_type' not in p:
            if preset.get('default_kv_cache_type'):
                merged['kv_cache_type'] = preset['default_kv_cache_type']
            elif merged.get('engine') == 'llama_cpp' and merged.get('kv_cache_type') not in {'f16', 'q8_0', 'q4_0'}:
                merged['kv_cache_type'] = 'q8_0'
        if preset_changed and 'parallel' not in p and preset.get('default_parallel'):
            merged['parallel'] = preset['default_parallel']
        if preset_changed and 'enable_thinking' not in p and 'default_enable_thinking' in preset:
            merged['enable_thinking'] = bool(preset['default_enable_thinking'])
        if preset_changed and 'enable_vision' not in p and 'default_enable_vision' in preset:
            merged['enable_vision'] = bool(preset['default_enable_vision'])
        if preset_changed and 'gpu' not in p and preset.get('recommended_gpu'):
            merged['gpu'] = preset['recommended_gpu']
    else:
        merged['preset_id'] = 'custom'

    for str_key in (
        'engine', 'ninfer_profile', 'repo_id', 'revision', 'filename', 'aux_filename',
        'mmproj_filename', 'model_alias', 'gpu', 'mode', 'kv_cache_type', 'account_id',
        'hf_endpoint', 'frp_server_addr',
    ):
        if str_key in p and p[str_key] is not None:
            merged[str_key] = str(p[str_key]).strip()

    for secret_key in ('hf_token', 'frp_token'):
        if secret_key in p and p[secret_key] is not None:
            tok = str(p[secret_key]).strip()
            if tok != '__KEEP__':
                merged[secret_key] = tok

    engine = str(merged.get('engine') or 'llama_cpp').strip().lower()
    if engine not in {'llama_cpp', 'ninfer'}:
        raise ValueError('engine 仅支持 llama_cpp 或 ninfer')
    merged['engine'] = engine

    ninfer_profile = str(merged.get('ninfer_profile') or 'l4_sm89').strip().lower()
    if ninfer_profile not in {'l4_sm89', 'g4_sm120a'}:
        raise ValueError('ninfer_profile 仅支持 l4_sm89 或 g4_sm120a')
    merged['ninfer_profile'] = ninfer_profile

    merged['repo_id'] = validate_hf_repo_id(merged['repo_id'])
    merged['filename'] = validate_safe_relpath(merged['filename'])
    if (
        merged['repo_id'] == 'SPK1337/Qwen4-35B-A3B-Uncensored-Unsloth-NInfer-v3'
        and merged['filename'] == 'Qwen4-Heretic-V2-IQ4_XS-Vision-MTP-DFlash2-Q8_0.ninfer'
    ):
        merged['filename'] = 'Qwen4-35B-A3B-Heretic-V2-UD-IQ4_XS-MTP1207-Q5_K-DFlash2-Q8_0-Vision.ninfer'
    for opt_rel in ('mmproj_filename', 'aux_filename'):
        if merged.get(opt_rel):
            merged[opt_rel] = validate_safe_relpath(merged[opt_rel])
        else:
            merged[opt_rel] = ''

    rev = str(merged.get('revision') or '').strip()
    if rev and ('..' in rev or '/' in rev or '\\' in rev or any(ord(c) < 32 for c in rev)):
        raise ValueError('revision 包含非法字符')
    merged['revision'] = rev

    hf_ep = str(merged.get('hf_endpoint') or '').strip().rstrip('/')
    if hf_ep and hf_ep not in {'https://huggingface.co', 'https://hf-mirror.com'}:
        raise ValueError('hf_endpoint 仅支持 https://huggingface.co 或 https://hf-mirror.com')
    merged['hf_endpoint'] = hf_ep

    merged['model_alias'] = str(merged.get('model_alias') or 'qwen3.8-27b-uncensored').strip() or 'qwen3.8-27b-uncensored'
    merged['gpu'] = str(merged.get('gpu') or 'L4').strip().upper() or 'L4'
    mode = str(merged.get('mode') or 'temporary').strip().lower()
    if mode not in {'temporary', 'persistent'}:
        raise ValueError('mode 仅支持 temporary 或 persistent')
    merged['mode'] = mode

    try:
        idle_min = float(p.get('idle_minutes', merged['idle_minutes']))
    except (TypeError, ValueError) as exc:
        raise ValueError('idle_minutes 须为正数') from exc
    if not math.isfinite(idle_min) or idle_min < 1 or idle_min > 1440:
        raise ValueError('idle_minutes 须在 1 到 1440 分钟之间')
    merged['idle_minutes'] = int(idle_min) if idle_min.is_integer() else round(idle_min, 1)

    try:
        ctx_size = int(p.get('ctx_size', merged['ctx_size']))
    except (TypeError, ValueError) as exc:
        raise ValueError('ctx_size 须为整数') from exc
    if ctx_size < 1024 or ctx_size > 524288:
        raise ValueError('ctx_size 须在 1024 到 524288 之间')
    merged['ctx_size'] = ctx_size

    kv_type = str(merged.get('kv_cache_type') or 'q8_0').strip().lower()
    if kv_type not in {'f16', 'q8_0', 'q4_0', 'int8', 'fp8', 'nvfp4'}:
        raise ValueError('kv_cache_type 仅支持 f16、q8_0、q4_0、int8、fp8 或 nvfp4')
    merged['kv_cache_type'] = kv_type

    try:
        parallel = int(p.get('parallel', merged['parallel']))
    except (TypeError, ValueError) as exc:
        raise ValueError('parallel 须为整数') from exc
    if parallel < 1 or parallel > 16:
        raise ValueError('parallel 须在 1 到 16 之间')
    merged['parallel'] = parallel

    try:
        gpu_layers = int(p.get('gpu_layers', merged['gpu_layers']))
    except (TypeError, ValueError) as exc:
        raise ValueError('gpu_layers 须为整数') from exc
    if gpu_layers < 0 or gpu_layers > 999:
        raise ValueError('gpu_layers 须在 0 到 999 之间')
    merged['gpu_layers'] = gpu_layers

    for int_key, lo, hi, default_val in (
        ('expert_cache_mib', 0, 96000, 11500),
        ('host_cache_mib', 512, 65536, 4096),
        ('kv_resident', 0, 524288, 32768),
        ('draft_tokens', 1, 16, 6),
        ('frp_server_port', 1, 65535, 7000),
        ('frp_remote_port', 1, 65535, 7029),
    ):
        try:
            v = int(p.get(int_key, merged.get(int_key, default_val)))
        except (TypeError, ValueError) as exc:
            raise ValueError(f'{int_key} 须为整数') from exc
        if v < lo or v > hi:
            raise ValueError(f'{int_key} 须在 {lo} 到 {hi} 之间')
        merged[int_key] = v

    for bool_key in ('enable_thinking', 'enable_vision', 'high_ram', 'use_drive_cache', 'frp_enabled'):
        if bool_key in p:
            merged[bool_key] = bool(p[bool_key])
        else:
            merged[bool_key] = bool(merged.get(bool_key, False))

    if merged.get('account_id'):
        merged['account_id'] = normalize_colab_account_id(merged['account_id'])

    raw_strategy = str(p.get('gpu_strategy', merged.get('gpu_strategy', 'single')) or 'single').strip().lower()
    raw_race_targets = p.get('race_targets', merged.get('race_targets'))
    policy = normalize_start_policy(
        merged['gpu'],
        gpu_strategy=raw_strategy,
        fallback_gpus=p.get('fallback_gpus', merged.get('fallback_gpus')),
        race_targets=raw_race_targets if raw_strategy == 'race' else None,
        min_vram_gb=p.get('min_vram_gb', merged.get('min_vram_gb', 24)),
        auto_retry=p.get('auto_retry', merged.get('auto_retry')),
        max_retries=p.get('max_retries', merged.get('max_retries')),
        retry_interval=p.get('retry_interval', merged.get('retry_interval')),
        min_retry_interval=0.0,
        default_high_ram=merged['high_ram'],
    )
    merged['gpu_strategy'] = policy['gpu_strategy']
    if policy['gpu_strategy'] == 'race':
        merged['race_targets'] = policy['race_targets']
        merged['gpu'] = policy['gpu']
    else:
        merged['fallback_gpus'] = policy['candidate_gpus']
        if 'race_targets' in p:
            merged['race_targets'] = (
                normalize_race_targets(p['race_targets'], default_high_ram=merged['high_ram'])
                if p['race_targets']
                else []
            )
        elif not isinstance(merged.get('race_targets'), list):
            merged['race_targets'] = []
    merged['min_vram_gb'] = policy['min_vram_gb']
    merged['auto_retry'] = bool(p.get('auto_retry', merged.get('auto_retry', False)))
    merged['max_retries'] = int(p.get('max_retries', merged.get('max_retries', 20)) or 20)
    merged['retry_interval'] = float(p.get('retry_interval', merged.get('retry_interval', 30)) or 30)
    return merged


def public_llm_config(cfg: dict) -> dict:
    out = {k: v for k, v in (cfg or {}).items() if k not in {'hf_token', 'frp_token'}}
    out['has_hf_token'] = bool(str((cfg or {}).get('hf_token') or '').strip())
    out['has_frp_token'] = bool(str((cfg or {}).get('frp_token') or '').strip())
    return out


class LlmRuntime(ColabRuntimeBase):
    """Manages a dedicated Colab GPU runtime running llama-server on loopback port 18080."""

    _event_channel = 'llm_runtime'
    _jupyter_username = 'drawing-studio-llm'
    _unallocated_error_msg = '大模型 GPU 尚未启动'
    _reclaimed_error_msg = 'Colab LLM 运行时已回收或释放'
    _reset_stop_reason = '手动复位大模型状态并清理残留实例'
    _reset_done_msg = '已完成大模型状态复位与残留清理'
    _orphan_cleared_msg = '已确认无大模型残留实例，状态已复位'
    _allocation_unknown_stop_error = '分配结果未知，请先复位核对再关闭'
    _stop_target_label = '大模型运行时'
    _colab_runtime_label = '大模型 Colab 运行时'
    _jupyter_unreachable_msg = 'LLM Jupyter 控制通道不可达'
    _health_log_prefix = 'LLM'
    _health_probe_states = frozenset({'ready', 'disconnected', 'error'})
    _active_states = _ACTIVE_LLM_STATES

    def __init__(
        self,
        settings,
        emit=lambda *args: None,
        *,
        cu_ledger=None,
        protected_endpoints=None,
        scope='llm',
        active_runtimes_provider=None,
        data_dir: Path | str | None = None,
        drive=None,
        models_provider=None,
    ):
        self.drive = drive
        self.models_provider = models_provider
        base_data = Path(data_dir or os.environ.get('DRAWING_DATA', str(ROOT / 'data')))
        self.config_path = base_data / 'llm_config.json'
        self._init_colab_base(
            settings,
            emit,
            cu_ledger=cu_ledger,
            protected_endpoints=protected_endpoints,
            scope=scope,
            active_runtimes_provider=active_runtimes_provider,
            handle_path=base_data / 'llm_runtime.json',
            corrupted_msg='llm_runtime.json 损坏；请保留原文件并人工核对 Colab 实例，禁止自动新申请',
        )

        try:
            raw_cfg = json.loads(self.config_path.read_text(encoding='utf-8'))
            self._config = normalize_llm_config(raw_cfg)
        except Exception:
            self._config = dict(DEFAULT_LLM_CONFIG)

        self._proxy_pool_lock = asyncio.Lock()
        self._proxy_sem = asyncio.Semaphore(MAX_PROXY_KERNELS)
        self._proxy_idle: list[dict] = []
        self._proxy_all: set[str] = set()
        self._proxy_http_client: httpx.AsyncClient | None = None
        self._proxy_http_loop = None
        self._prewarm_task: asyncio.Task | None = None
        self._active_requests = 0
        self._request_count = int(self.handle.get('request_count') or 0)
        self._control_kernel_id = self.handle.get('kernel_id')

    def get_config(self) -> dict:
        return public_llm_config(self._config)

    def update_config(self, patch: dict | None) -> dict:
        self._config = normalize_llm_config(patch, self._config)
        private_json(self.config_path, self._config)
        return self.get_config()

    def _snapshot_extra_fields(self) -> dict:
        return {'model': self.handle.get('model_alias') or self._config.get('model_alias')}

    def _fallback_account_id(self) -> str | None:
        return self._config.get('account_id') or None

    def _on_disconnected(self):
        self._schedule_close_proxy_pool()
        self._control_kernel_id = None
        self._kernel_verified_id = None
        self._kernel_verified_at = 0.0

    async def _on_teardown(self):
        self._control_kernel_id = None
        self._kernel_verified_id = None
        self._kernel_verified_at = 0.0
        await self._close_proxy_pool()

    def _get_current_kernel_id(self) -> str | None:
        return self._control_kernel_id

    def _is_kernel_cached(self, kernel: str | None, now_m: float) -> bool:
        return bool(kernel and (now_m - self._kernel_verified_at) < 60.0)

    def _set_verified_kernel(self, kid: str, *, save: bool = False):
        self._control_kernel_id = kid
        self._kernel_verified_id = kid
        self._kernel_verified_at = time.monotonic()
        if save:
            self._save(kernel_id=kid)

    def _excluded_kernel_ids(self) -> set[str]:
        return self._proxy_all

    def _ws_connect(self, ws_url: str, headers: dict):
        return connect(ws_url, additional_headers=headers, open_timeout=30, max_size=None)

    def _public(self) -> dict:
        return self._base_public_dict(
            extra_handle_keys=('engine', 'model_alias', 'repo_id', 'filename', 'loaded_models'),
            extra_fields={
                'request_count': self._request_count,
                'active_requests': self._active_requests,
                'config': self.get_config(),
                'openai_base_path': '/api/llm/v1',
                'unified_base_path': '/v1',
            },
        )

    def reserve_start(self, payload: dict | None = None):
        if self.lifecycle_lock.locked() or self.handle.get('endpoint') or self.handle.get('state') in _ACTIVE_LLM_STATES:
            raise AdapterError('大模型机器正在运行、启动或待协调，禁止重复申请')
        if payload:
            self.update_config(payload)
        cfg = self._config
        policy = normalize_start_policy(
            cfg['gpu'],
            gpu_strategy=cfg['gpu_strategy'],
            fallback_gpus=cfg['fallback_gpus'],
            race_targets=cfg.get('race_targets'),
            min_vram_gb=cfg['min_vram_gb'],
            auto_retry=cfg['auto_retry'],
            max_retries=cfg['max_retries'],
            retry_interval=cfg['retry_interval'],
            min_retry_interval=self._min_retry_interval,
            default_high_ram=bool(cfg.get('high_ram')),
        )
        if policy['gpu_strategy'] == 'race':
            self._validate_race_accounts_configured(policy['race_targets'])
            checked_targets = []
            for t in policy['race_targets']:
                compat = validate_ninfer_gpu_compatibility(cfg, t['gpus'], gpu_strategy='race')
                checked_targets.append({**t, 'gpu': compat[0], 'gpus': compat})
            policy['race_targets'] = checked_targets
            policy['gpu'] = checked_targets[0]['gpu']
            policy['candidate_gpus'] = list(dict.fromkeys(g for t in checked_targets for g in t['gpus']))
            aid = checked_targets[0]['account_id']
            init_msg = (
                f"正在并发启动 {len(checked_targets)} 账号大模型抢卡竞速（"
                + ' / '.join(f"{t['account_id']}→{'/'.join(t['gpus'])}" for t in checked_targets)
                + '）'
            )
        else:
            aid = self._effective_account_id(cfg.get('account_id') or None)
            compat_gpus = validate_ninfer_gpu_compatibility(
                cfg,
                [policy['gpu']] if policy['gpu_strategy'] == 'single' else policy['candidate_gpus'],
                gpu_strategy=policy['gpu_strategy'],
            )
            if policy['gpu_strategy'] == 'fallback':
                policy['candidate_gpus'] = compat_gpus
                policy['gpu'] = compat_gpus[0]
            init_msg = '正在核对大模型 GPU 可用性'
        self._schedule_close_proxy_pool()
        self._control_kernel_id = None
        self._kernel_verified_id = None
        self._kernel_verified_at = 0.0
        return self._init_reserved_handle(
            policy=policy,
            mode=cfg['mode'],
            aid=aid,
            high_ram=bool(cfg.get('high_ram')),
            init_message=init_msg,
            extra_fields={
                'engine': cfg.get('engine', 'llama_cpp'),
                'model_alias': cfg['model_alias'],
                'repo_id': cfg['repo_id'],
                'filename': cfg['filename'],
            },
        )

    async def _build_boot_config(self, cfg: dict) -> dict:
        engine = str(cfg.get('engine') or 'llama_cpp').strip().lower()
        preset = _PRESET_MAP.get(cfg.get('preset_id') or '') or {}
        boot_cfg = {
            'engine': engine,
            'ninfer_profile': cfg.get('ninfer_profile') or 'l4_sm89',
            'repo_id': cfg['repo_id'],
            'revision': cfg.get('revision') or None,
            'filename': cfg['filename'],
            'aux_filename': cfg.get('aux_filename') or None,
            'mmproj_filename': cfg.get('mmproj_filename') or None,
            'model_alias': cfg['model_alias'],
            'ctx_size': cfg['ctx_size'],
            'kv_cache_type': cfg['kv_cache_type'],
            'parallel': cfg['parallel'],
            'gpu_layers': cfg['gpu_layers'],
            'enable_thinking': cfg['enable_thinking'],
            'enable_vision': cfg['enable_vision'],
            'hf_token': cfg.get('hf_token') or None,
            'hf_endpoint': cfg.get('hf_endpoint') or None,
            'expert_cache_mib': cfg.get('expert_cache_mib', 11500),
            'host_cache_mib': cfg.get('host_cache_mib', 4096),
            'kv_resident': cfg.get('kv_resident', 32768),
            'draft_tokens': cfg.get('draft_tokens', 6),
            'expected_sha256': preset.get('expected_sha256') or None,
            'aux_sha256': preset.get('aux_sha256') or None,
            'frp_enabled': bool(cfg.get('frp_enabled')),
            'frp_server_addr': cfg.get('frp_server_addr') or None,
            'frp_server_port': cfg.get('frp_server_port', 7000),
            'frp_remote_port': cfg.get('frp_remote_port', 7029),
            'frp_token': cfg.get('frp_token') or None,
        }

        drive_obj = self.drive() if callable(self.drive) else self.drive
        if cfg.get('use_drive_cache', True) and drive_obj and drive_obj.is_configured() and callable(self.models_provider):
            try:
                rows = [r for r in (self.models_provider() or []) if isinstance(r, dict) and (r.get('drive_file_id') or r.get('file_id'))]
                by_name = {}
                for r in rows:
                    fn = PurePosixPath(str(r.get('filename') or r.get('name') or '')).name
                    if fn:
                        # Prefer kind='llm' rows when multiple exist
                        if fn not in by_name or r.get('kind') == 'llm':
                            by_name[fn] = r
                m_base = PurePosixPath(cfg['filename'].replace('\\', '/')).name
                mm_base = PurePosixPath(str(cfg.get('mmproj_filename') or '').replace('\\', '/')).name if cfg.get('mmproj_filename') else ''
                aux_base = PurePosixPath(str(cfg.get('aux_filename') or '').replace('\\', '/')).name if cfg.get('aux_filename') else ''

                m_row = by_name.get(m_base)
                mm_row = by_name.get(mm_base) if (mm_base and cfg.get('enable_vision')) else None
                aux_row = by_name.get(aux_base) if aux_base else None
                if m_row or mm_row or aux_row:
                    boot_cfg['drive_token'] = await drive_obj.access_token()
                    if m_row:
                        boot_cfg['drive_file_id'] = m_row.get('drive_file_id') or m_row.get('file_id')
                    if mm_row:
                        boot_cfg['mmproj_drive_file_id'] = mm_row.get('drive_file_id') or mm_row.get('file_id')
                    if aux_row:
                        boot_cfg['aux_drive_file_id'] = aux_row.get('drive_file_id') or aux_row.get('file_id')
            except Exception as exc:
                log.warning('Drive LLM cache lookup skipped: %s', exc)
        return boot_cfg

    async def start(self, payload: dict | None = None, *, reserved: bool = False):
        if not reserved:
            self.reserve_start(payload)
        async with self.lifecycle_lock:
            self._starting_task = asyncio.current_task()
            self._post_inflight = False
            try:
                cfg = dict(self._config)
                effective_strategy = self.handle.get('gpu_strategy') or cfg.get('gpu_strategy') or 'single'
                if effective_strategy == 'race':
                    targets = list(self.handle.get('race_targets') or cfg.get('race_targets') or [])
                    assigned, aid, target_gpu, _, start_balance = await self._allocate_colab_race(
                        race_targets=targets,
                        min_vram_gb=float(self.handle.get('min_vram_gb') or 0.0),
                        retry_max=int(self.handle.get('retry_max') or 0),
                        retry_interval=float(
                            self.handle.get('retry_interval')
                            if self.handle.get('retry_interval') is not None
                            else 25.0
                        ),
                        validate_candidates=lambda gpus, strategy: validate_ninfer_gpu_compatibility(
                            cfg, gpus, gpu_strategy=strategy
                        ),
                        instance_noun=' LLM 实例',
                    )
                else:
                    aid = self._effective_account_id(cfg.get('account_id') or None)
                    policy, candidates, start_balance = await self._resolve_start_candidates(
                        aid=aid,
                        fallback_gpu=cfg['gpu'],
                        fallback_strategy=cfg['gpu_strategy'],
                        use_high_ram=bool(cfg.get('high_ram')),
                        single_ineligible_msg='所选 GPU 不在当前账号真实可用列表中',
                        validate_candidates=lambda gpus, strategy: validate_ninfer_gpu_compatibility(
                            cfg, gpus, gpu_strategy=strategy
                        ),
                    )

                    assigned, target_gpu = await self._allocate_colab_instance(
                        aid=aid,
                        candidates=candidates,
                        retry_max=policy['retry_max'],
                        retry_interval=policy['retry_interval'],
                        use_high_ram=bool(cfg.get('high_ram')),
                        start_balance=start_balance,
                        instance_noun=' LLM 实例',
                    )
                if self.cu_ledger is not None:
                    self.cu_ledger.bind_endpoint(
                        self.scope,
                        assigned['endpoint'],
                        gpu=target_gpu,
                        model=cfg['model_alias'],
                        account_id=aid,
                        start_balance=start_balance,
                    )

                engine = str(cfg.get('engine') or 'llama_cpp').strip().lower()
                engine_label = 'NInfer' if engine == 'ninfer' else 'llama.cpp'
                bin_label = 'ninfer-serve' if engine == 'ninfer' else 'llama-server (CUDA 12.8)'
                await self._event('bootstrapping', f'大模型运行时已分配，正在准备 {engine_label} CUDA 环境')
                code = (ROOT / 'colab' / 'llm_bootstrap.py').read_text(encoding='utf-8')
                stage_messages = {
                    'binary': ('downloading_binary', f'正在安装或校验 {bin_label}'),
                    'model': ('downloading_model', f'正在拉取模型权重：{PurePosixPath(cfg["filename"]).name}'),
                    'starting': ('starting_llm', f'正在加载 {cfg["model_alias"]} 至显存并启动 OpenAI API'),
                }

                async def _on_stdout_line(line: str):
                    if line.startswith('LLM_STAGE:'):
                        stage_key = line[len('LLM_STAGE:'):].strip()
                        if stage_key in stage_messages:
                            st_name, st_msg = stage_messages[stage_key]
                            await self._event(st_name, st_msg)

                boot_cfg = await self._build_boot_config(cfg)
                result = await self.execute(
                    code + '\nbootstrap_llm(' + repr(boot_cfg) + ')',
                    timeout=1800,
                    on_line=_on_stdout_line,
                )
                if result.get('executionError'):
                    err = result['executionError']
                    detail = f"{err.get('name', 'Error')}: {err.get('value', '')}".strip(': ')
                    raise AdapterError(f'大模型服务启动失败：{detail or "请检查启动日志"}')

                ready_line = next((v for v in result['stdout'].splitlines() if v.startswith('LLM_READY:')), None)
                if not ready_line:
                    raise AdapterError(f'{bin_label} 就绪信号缺失，请检查启动日志')
                self._apply_llm_ready_info(
                    json.loads(ready_line[len('LLM_READY:'):]),
                    cfg,
                    engine,
                    fallback_gpu=target_gpu,
                    clear_next_retry=True,
                )
                try:
                    await asyncio.wait_for(self.quota(force=True), timeout=8)
                except Exception:
                    pass
                await self._event('ready', f'大模型 {cfg["model_alias"]} 已就绪（OpenAI API 可用）')
                self._schedule_prewarm()
                return self._public()
            except BaseException as exc:
                await self._record_start_failure(exc, '大模型启动失败，请检查连接与日志')
                raise
            finally:
                self._starting_task = None

    def _apply_llm_ready_info(
        self,
        ready_info: dict,
        cfg: dict,
        engine: str,
        *,
        fallback_gpu: str | None = None,
        clear_next_retry: bool = False,
    ):
        patch = parse_nvidia_smi_memory(ready_info.get('memory'))
        if ready_info.get('gpu'):
            patch['actual_gpu'] = ready_info['gpu']
        elif fallback_gpu:
            patch['actual_gpu'] = fallback_gpu
        if clear_next_retry:
            patch['next_retry_at'] = None
        ready_ts = time.time()
        self.last_activity = ready_ts
        self._health_failures = 0
        self._save(
            engine=ready_info.get('engine') or engine,
            ready_at=ready_ts,
            last_activity=ready_ts,
            model_alias=cfg['model_alias'],
            repo_id=cfg['repo_id'],
            filename=cfg['filename'],
            loaded_models=ready_info.get('models') or [cfg['model_alias']],
            error=None,
            disconnected_at=None,
            stopped_at=None,
            stop_reason=None,
            stop_trigger=None,
            **patch,
        )

    async def restart_server(self):
        async with self.lifecycle_lock:
            if not self.handle.get('endpoint'):
                raise AdapterError('大模型 GPU 尚未启动')
            cfg = dict(self._config)
            engine = str(cfg.get('engine') or 'llama_cpp').strip().lower()
            bin_label = 'ninfer-serve' if engine == 'ninfer' else 'llama-server'
            await self._event('starting_llm', f'重启 {bin_label} 服务，保留 GPU 与已缓存权重')
            code = (ROOT / 'colab' / 'llm_bootstrap.py').read_text(encoding='utf-8')
            boot_cfg = await self._build_boot_config(cfg)
            result = await self.execute(code + '\nrestart_llm(' + repr(boot_cfg) + ')', timeout=600)
            if result.get('executionError'):
                err = result['executionError']
                detail = f"{err.get('name', 'Error')}: {err.get('value', '')}".strip(': ')
                msg = f'{bin_label} 重启失败：{detail}' if detail else f'{bin_label} 重启失败'
                await self._event('error', msg)
                raise AdapterError(msg)
            ready_line = next((v for v in result['stdout'].splitlines() if v.startswith('LLM_READY:')), None)
            if not ready_line:
                msg = f'{bin_label} 重启完成但未返回就绪信号，请检查启动日志'
                await self._event('error', msg)
                raise AdapterError(msg)
            self._apply_llm_ready_info(json.loads(ready_line[len('LLM_READY:'):]), cfg, engine)
            await self._event('ready', f'{bin_label} 重启完成，{cfg["model_alias"]} 已就绪')
            self._schedule_prewarm()
            return await self.status()

    def _build_health_probe(self) -> tuple[str, str]:
        code = (
            "import requests,json,subprocess\n"
            "_ok=False;_models=[]\n"
            "try:\n"
            " _r=requests.get('http://127.0.0.1:18080/health',timeout=4)\n"
            " _ok=(_r.status_code==200)\n"
            " if _ok:\n"
            "  _mr=requests.get('http://127.0.0.1:18080/v1/models',timeout=4)\n"
            "  if _mr.status_code==200: _models=[m.get('id') for m in (_mr.json().get('data') or []) if m.get('id')]\n"
            "except Exception: pass\n"
            "print('LLM_HEALTH:'+json.dumps({'ok':_ok,'models':_models,'memory':subprocess.getoutput('nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader,nounits')}))"
        )
        return code, 'LLM_HEALTH:'

    def _build_health_patch(self, health: dict) -> dict:
        ok = bool(health.get('ok'))
        alias = self.handle.get('model_alias') or self._config.get('model_alias')
        bin_label = 'ninfer-serve' if (self.handle.get('engine') or self._config.get('engine')) == 'ninfer' else 'llama-server'
        patch = {
            'state': 'ready' if ok else 'error',
            'error': None if ok else f'{bin_label} 不可用，可尝试重启服务',
            'message': f'大模型 {alias} 已就绪（OpenAI API 可用）' if ok else f'{bin_label} 不可用，可尝试重启服务',
            'disconnected_at': None,
        }
        if health.get('models'):
            patch['loaded_models'] = health['models']
        return patch

    async def status(self) -> dict:
        return await self._poll_runtime_status(compute_fallback_delta=False)

    async def read_server_logs(self, lines: int = 120) -> str:
        if not self.handle.get('endpoint'):
            return ''
        n = max(1, int(lines or 120))
        prefer_ninfer = str(self.handle.get('engine') or (self._config or {}).get('engine') or '').strip().lower() == 'ninfer'
        tail_code = (
            "import json\n"
            "from pathlib import Path\n"
            "_root=Path('/content/DrawingStudioLLM')\n"
            "_cands=[_root/'ninfer-serve.log', _root/'llama-server.log']\n"
            "if not " + repr(prefer_ninfer) + ":\n"
            " _cands=[_root/'llama-server.log', _root/'ninfer-serve.log']\n"
            "_sf=_root/'process.json'\n"
            "if _sf.is_file():\n"
            " try:\n"
            "  _eng=str(json.loads(_sf.read_text(encoding='utf-8')).get('engine') or '')\n"
            "  if _eng=='ninfer': _cands=[_root/'ninfer-serve.log', _root/'llama-server.log']\n"
            "  elif _eng: _cands=[_root/'llama-server.log', _root/'ninfer-serve.log']\n"
            " except Exception: pass\n"
            "_ex=[p for p in _cands if p.is_file()]\n"
            "_p=_ex[0] if _ex else _cands[0]\n"
            "print('\\n'.join(_p.read_text(encoding='utf-8',errors='replace').splitlines()[-" + str(n) + ":]) if _p.is_file() else '')\n"
        )
        # Prefer reusing an open idle keep-alive proxy slot when available to avoid cold WS handshakes.
        if self.handle.get('state') == 'ready' and self.handle.get('proxy_url') and self.handle.get('proxy_token'):
            url = self.handle['proxy_url']
            token = self.handle['proxy_token']
            slot = None
            async with self._proxy_pool_lock:
                for idx in range(len(self._proxy_idle) - 1, -1, -1):
                    cand = self._proxy_idle[idx]
                    if isinstance(cand, dict) and _ws_is_open(cand.get('ws')) and cand.get('url') == url and cand.get('token') == token:
                        slot = self._proxy_idle.pop(idx)
                        break
            if slot is not None:
                healthy = False
                try:
                    res = await self._run_proxy_cell_slot(slot, url, token, tail_code, timeout=45.0)
                    healthy = res.get('executionError') is None
                    return res.get('stdout', '')
                except Exception:
                    healthy = False
                finally:
                    await asyncio.shield(self._release_proxy_slot(slot, healthy=healthy, url=url, token=token))
        res = await self.execute(tail_code, timeout=45, activity=False, interrupt_on_timeout=False)
        return res.get('stdout', '')

    def _get_proxy_http_client(self) -> httpx.AsyncClient:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if (
            self._proxy_http_client is None
            or getattr(self._proxy_http_client, 'is_closed', False)
            or (loop is not None and self._proxy_http_loop is not loop)
        ):
            self._proxy_http_client = httpx.AsyncClient(timeout=20.0)
            self._proxy_http_loop = loop
        return self._proxy_http_client

    async def _close_slot_ws(self, slot):
        if not isinstance(slot, dict):
            return
        ws_cm = slot.pop('ws_cm', None)
        ws = slot.pop('ws', None)
        try:
            if ws_cm is not None and hasattr(ws_cm, '__aexit__'):
                await asyncio.wait_for(ws_cm.__aexit__(None, None, None), timeout=3.0)
            elif ws is not None and hasattr(ws, 'close'):
                await asyncio.wait_for(ws.close(), timeout=3.0)
        except Exception:
            pass

    def _schedule_close_proxy_pool(self):
        prewarm = self._prewarm_task
        self._prewarm_task = None
        if prewarm and not prewarm.done():
            prewarm.cancel()
        idle = list(self._proxy_idle)
        self._proxy_idle.clear()
        self._proxy_all.clear()
        client = self._proxy_http_client
        self._proxy_http_client = None
        self._proxy_http_loop = None
        if idle or client is not None:
            try:
                loop = asyncio.get_running_loop()
                async def _cleanup():
                    for s in idle:
                        await self._close_slot_ws(s)
                    if client is not None and not getattr(client, 'is_closed', False):
                        try:
                            await client.aclose()
                        except Exception:
                            pass
                loop.create_task(_cleanup())
            except RuntimeError:
                pass

    async def _close_proxy_pool(self):
        prewarm = self._prewarm_task
        self._prewarm_task = None
        if prewarm and not prewarm.done():
            prewarm.cancel()
            await asyncio.gather(prewarm, return_exceptions=True)
        async with self._proxy_pool_lock:
            idle = list(self._proxy_idle)
            self._proxy_idle.clear()
            self._proxy_all.clear()
        for s in idle:
            await self._close_slot_ws(s)
        client = self._proxy_http_client
        self._proxy_http_client = None
        self._proxy_http_loop = None
        if client is not None and not getattr(client, 'is_closed', False):
            try:
                await client.aclose()
            except Exception:
                pass

    def _schedule_prewarm(self, target_count: int | None = None):
        if self.handle.get('state') != 'ready' or not self.handle.get('endpoint'):
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if self._prewarm_task is not None and not self._prewarm_task.done():
            return
        cfg_parallel = int((self._config or {}).get('parallel') or 1)
        goal = min(MAX_PROXY_KERNELS, max(1, int(target_count or cfg_parallel)))

        async def _worker():
            try:
                for step in range(goal):
                    if self.handle.get('state') != 'ready' or not self.handle.get('endpoint'):
                        return
                    async with self._proxy_pool_lock:
                        cur_count = len(self._proxy_idle)
                    if cur_count >= goal:
                        return
                    if step > 0:
                        await asyncio.sleep(0.3)
                    url = self.handle.get('proxy_url')
                    token = self.handle.get('proxy_token')
                    if not (url and token and self.handle.get('proxy_expires_at', 0) > time.time() + 120):
                        url, token = await self._connection()
                    slot = await self._acquire_proxy_slot(url, token)
                    healthy = False
                    try:
                        await self._ensure_slot_ws(slot, url, token)
                        healthy = True
                    finally:
                        await asyncio.shield(self._release_proxy_slot(slot, healthy=healthy, url=url, token=token, allow_prewarm=False))
            except (Exception, asyncio.CancelledError):
                return

        self._prewarm_task = loop.create_task(_worker())

    async def _acquire_proxy_slot(self, url: str, token: str) -> dict:
        if '_acquire_proxy_kernel' in self.__dict__:
            kid = await self._acquire_proxy_kernel(url, token)
            return {'kid': kid, 'ws': None, 'ws_cm': None, 'session': uuid.uuid4().hex, 'url': url, 'token': token, 'verified_at': 0.0}

        params = {'colab-runtime-proxy-token': token, 'authuser': '0'}
        headers = {'X-Colab-Client-Agent': 'colab-cli', 'X-Colab-Runtime-Proxy-Token': token}
        client = self._get_proxy_http_client()

        while True:
            async with self._proxy_pool_lock:
                cand = self._proxy_idle.pop() if self._proxy_idle else None
            if cand is None:
                break
            slot = (
                cand
                if isinstance(cand, dict)
                else {'kid': str(cand), 'ws': None, 'ws_cm': None, 'session': uuid.uuid4().hex, 'url': url, 'token': token, 'verified_at': 0.0}
            )
            kid = slot['kid']
            same_conn = slot.get('url') == url and slot.get('token') == token
            if same_conn and (_ws_is_open(slot.get('ws')) or (time.monotonic() - float(slot.get('verified_at') or 0.0)) < PROXY_KERNEL_VERIFIED_TTL):
                return slot
            if not same_conn:
                await self._close_slot_ws(slot)
                slot['url'] = url
                slot['token'] = token
            try:
                r = await client.get(url + '/api/kernels/' + quote(kid, safe=''), params=params, headers=headers, timeout=15.0)
                if r.status_code == 200:
                    slot['verified_at'] = time.monotonic()
                    return slot
            except httpx.HTTPError:
                pass
            await self._close_slot_ws(slot)
            async with self._proxy_pool_lock:
                self._proxy_all.discard(kid)

        r = await client.post(url + '/api/kernels', json={'name': 'python3'}, params=params, headers=headers, timeout=20.0)
        if r.status_code not in (200, 201):
            raise AdapterError(f'创建代理内核失败（HTTP {r.status_code}）')
        kid = r.json()['id']
        async with self._proxy_pool_lock:
            self._proxy_all.add(kid)
        return {'kid': kid, 'ws': None, 'ws_cm': None, 'session': uuid.uuid4().hex, 'url': url, 'token': token, 'verified_at': time.monotonic()}

    async def _ensure_slot_ws(self, slot: dict, url: str, token: str):
        ws = slot.get('ws')
        if _ws_is_open(ws) and slot.get('url') == url and slot.get('token') == token:
            return ws
        await self._close_slot_ws(slot)
        params = {'colab-runtime-proxy-token': token, 'authuser': '0'}
        ws_headers = {'X-Colab-Client-Agent': 'colab-cli', 'X-Colab-Runtime-Proxy-Token': token}
        if not slot.get('session'):
            slot['session'] = uuid.uuid4().hex
        ws_url = (
            url.replace('https://', 'wss://', 1).replace('http://', 'ws://', 1)
            + '/api/kernels/' + quote(slot['kid'], safe='')
            + '/channels?' + urlencode({**params, 'session_id': slot['session']})
        )
        cm = connect(
            ws_url,
            additional_headers=ws_headers,
            open_timeout=30,
            ping_interval=15,
            ping_timeout=8,
            max_size=None,
        )
        ws = await cm.__aenter__()
        slot['ws_cm'] = cm
        slot['ws'] = ws
        slot['url'] = url
        slot['token'] = token
        slot['verified_at'] = time.monotonic()
        return ws

    async def _release_proxy_slot(self, slot: dict, *, healthy: bool, url: str, token: str, allow_prewarm: bool = True):
        kid = _slot_kid(slot)
        if '_release_proxy_kernel' in self.__dict__:
            if not healthy and isinstance(slot, dict):
                await self._close_slot_ws(slot)
            await self._release_proxy_kernel(kid, healthy=healthy, url=url, token=token)
            if allow_prewarm and not healthy and self.handle.get('state') == 'ready' and not self._proxy_idle:
                self._schedule_prewarm(1)
            return

        if not healthy:
            if isinstance(slot, dict):
                await self._close_slot_ws(slot)
            params = {'colab-runtime-proxy-token': token, 'authuser': '0'}
            headers = {'X-Colab-Client-Agent': 'colab-cli', 'X-Colab-Runtime-Proxy-Token': token}
            client = self._get_proxy_http_client()
            try:
                await client.post(url + '/api/kernels/' + quote(kid, safe='') + '/interrupt', params=params, headers=headers, timeout=8.0)
            except Exception:
                pass
            try:
                await client.delete(url + '/api/kernels/' + quote(kid, safe=''), params=params, headers=headers, timeout=8.0)
            except Exception:
                pass
            async with self._proxy_pool_lock:
                self._proxy_all.discard(kid)
                pool_empty = not self._proxy_idle
            if allow_prewarm and pool_empty and self.handle.get('state') == 'ready':
                self._schedule_prewarm(1)
            return

        if isinstance(slot, dict) and slot.get('ws') is not None and not _ws_is_open(slot.get('ws')):
            await self._close_slot_ws(slot)
        slot['verified_at'] = time.monotonic()
        returned = False
        async with self._proxy_pool_lock:
            if len(self._proxy_idle) < MAX_PROXY_KERNELS:
                self._proxy_idle.append(slot)
                returned = True
            else:
                self._proxy_all.discard(kid)
        if not returned and isinstance(slot, dict):
            await self._close_slot_ws(slot)

    async def _acquire_proxy_kernel(self, url: str, token: str) -> str:
        slot = await self._acquire_proxy_slot(url, token)
        return slot['kid']

    async def _release_proxy_kernel(self, kid: str, *, healthy: bool, url: str, token: str):
        await self._release_proxy_slot({'kid': kid, 'ws': None, 'ws_cm': None}, healthy=healthy, url=url, token=token)

    async def _run_proxy_cell_slot(self, slot: dict, url: str, token: str, code: str, *, timeout: float, on_sent=None) -> dict:
        session = slot.get('session') or uuid.uuid4().hex
        slot['session'] = session
        msgid = uuid.uuid4().hex
        message = {
            'header': {
                'msg_id': msgid, 'session': session, 'username': 'drawing-studio-llm-proxy',
                'date': datetime.now(timezone.utc).isoformat(), 'msg_type': 'execute_request', 'version': '5.3',
            },
            'parent_header': {}, 'metadata': {}, 'channel': 'shell',
            'content': {'code': code, 'silent': False, 'store_history': False, 'user_expressions': {}, 'allow_stdin': False, 'stop_on_error': True},
        }
        stdout, stderr, error, reply, idle = [], [], None, False, False
        async with asyncio.timeout(timeout):
            ws = await self._ensure_slot_ws(slot, url, token)
            await ws.send(_pack(message))
            if on_sent is not None:
                on_sent()
            async for raw in ws:
                m = _unpack(raw)
                if (m.get('parent_header') or {}).get('msg_id') != msgid:
                    continue
                kind, c = (m.get('header') or {}).get('msg_type'), m.get('content') or {}
                if kind == 'stream':
                    (stderr if c.get('name') == 'stderr' else stdout).append(c.get('text', ''))
                elif kind in ('execute_result', 'display_data'):
                    stdout.append(str(c.get('data', {}).get('text/plain', '')) + '\n')
                elif kind == 'error':
                    error = {'name': c.get('ename'), 'value': c.get('evalue')}
                elif kind == 'execute_reply':
                    reply = True
                    if c.get('status') == 'error':
                        error = {'name': c.get('ename'), 'value': c.get('evalue')}
                    elif c.get('status') not in {'ok'}:
                        error = {'name': 'ExecutionAborted', 'value': c.get('status')}
                elif kind == 'status' and c.get('execution_state') == 'idle':
                    idle = True
                if reply and idle:
                    break
        if not (reply and idle):
            raise AdapterError('LLM 代理 WebSocket 连接提前关闭')
        return {'stdout': ''.join(stdout), 'stderr': ''.join(stderr), 'executionError': error}

    async def _run_proxy_cell(self, kid: str, url: str, token: str, code: str, *, timeout: float) -> dict:
        slot = {'kid': kid, 'ws': None, 'ws_cm': None, 'session': uuid.uuid4().hex, 'url': url, 'token': token, 'verified_at': 0.0}
        try:
            return await self._run_proxy_cell_slot(slot, url, token, code, timeout=timeout)
        finally:
            await self._close_slot_ws(slot)

    async def _cleanup_remote_payload(self, slot: dict, url: str, token: str, remote_path: str | None) -> None:
        if not remote_path or not isinstance(slot, dict):
            return
        cleanup_code = (
            'import os as _os\n'
            'try:\n'
            f'    _os.unlink({remote_path!r})\n'
            'except OSError:\n'
            '    pass\n'
        )
        try:
            await self._run_proxy_cell_slot(slot, url, token, cleanup_code, timeout=15.0)
        except Exception:
            pass

    async def _prepare_proxy_code(
        self,
        slot: dict,
        url: str,
        token: str,
        raw_payload: bytes,
        use_zlib: bool,
        template: str,
    ) -> tuple[str, str | None]:
        if len(raw_payload) <= REMOTE_PAYLOAD_THRESHOLD_BYTES:
            encoded = base64.b64encode(raw_payload).decode('ascii')
            code = (
                f'PAYLOAD = {encoded!r}\n'
                f'PAYLOAD_ZLIB = {use_zlib!r}\n'
                'PAYLOAD_PATH = None\n'
                + template
            )
            return code, None

        remote_path = f'/tmp/ds_llm_payload_{uuid.uuid4().hex}.bin'
        chunk_size = max(1, int(REMOTE_PAYLOAD_CHUNK_BYTES))
        wrote_any = False
        try:
            for offset in range(0, len(raw_payload), chunk_size):
                part_b64 = base64.b64encode(raw_payload[offset:offset + chunk_size]).decode('ascii')
                mode = 'wb' if offset == 0 else 'ab'
                write_code = (
                    'import base64 as _b64\n'
                    f'with open({remote_path!r}, {mode!r}) as _pf:\n'
                    f'    _pf.write(_b64.b64decode({part_b64!r}))\n'
                )
                chunk_res = await self._run_proxy_cell_slot(slot, url, token, write_code, timeout=30.0)
                wrote_any = True
                if chunk_res.get('executionError'):
                    err = chunk_res['executionError']
                    raise AdapterError(f"LLM 分片写入失败：{err.get('value') or err.get('name')}")
        except Exception:
            if wrote_any:
                await self._cleanup_remote_payload(slot, url, token, remote_path)
            raise

        code = (
            'PAYLOAD = None\n'
            f'PAYLOAD_ZLIB = {use_zlib!r}\n'
            f'PAYLOAD_PATH = {remote_path!r}\n'
            + template
        )
        return code, remote_path

    async def proxy_http(self, method: str, path: str, *, payload: dict | None = None, query: dict | None = None, headers: dict | None = None, timeout: float = 300.0) -> tuple[int, dict, bytes]:
        if self.handle.get('state') != 'ready':
            raise AdapterError('大模型服务未就绪，请先在「大模型」页启动 GPU')
        self.touch_activity()
        self._active_requests += 1
        self._request_count += 1
        try:
            url, token = await self._connection()
            spec = {
                'method': str(method or 'GET').upper(),
                'path': path,
                'params': query,
                'json': payload,
                'headers': headers or {},
                'timeout': float(timeout),
            }
            raw_payload, use_zlib = _encode_proxy_payload(spec)
            async with self._proxy_sem:
                res = None
                for attempt in range(2):
                    slot = await self._acquire_proxy_slot(url, token)
                    healthy = False
                    sent = False
                    remote_path = None
                    try:
                        code, remote_path = await self._prepare_proxy_code(
                            slot, url, token, raw_payload, use_zlib, HTTP_PROXY_CODE,
                        )
                        def _mark_sent():
                            nonlocal sent
                            sent = True

                        res = await self._run_proxy_cell_slot(
                            slot,
                            url,
                            token,
                            code,
                            timeout=timeout + 20.0,
                            on_sent=_mark_sent,
                        )
                        healthy = res.get('executionError') is None
                        break
                    except asyncio.CancelledError:
                        if remote_path and not sent:
                            await asyncio.shield(self._cleanup_remote_payload(slot, url, token, remote_path))
                        raise
                    except Exception:
                        if remote_path and not sent:
                            await asyncio.shield(self._cleanup_remote_payload(slot, url, token, remote_path))
                        if sent or attempt == 1:
                            raise
                        await asyncio.shield(self._release_proxy_slot(slot, healthy=False, url=url, token=token, allow_prewarm=False))
                        slot = None
                        continue
                    finally:
                        if slot is not None:
                            await asyncio.shield(self._release_proxy_slot(slot, healthy=healthy, url=url, token=token, allow_prewarm=sent))
            if res.get('executionError'):
                err = res['executionError']
                raise AdapterError(f"LLM 请求代理错误：{err.get('value') or err.get('name')}")
            line = next((ln for ln in res['stdout'].splitlines() if ln.startswith('LLM_HTTP:')), None)
            if not line:
                raise AdapterError('LLM 代理未返回有效响应')
            parsed = json.loads(line[len('LLM_HTTP:'):])
            self.touch_activity()
            return int(parsed.get('status') or 502), dict(parsed.get('headers') or {}), base64.b64decode(parsed.get('body') or '')
        finally:
            self._active_requests = max(0, self._active_requests - 1)

    async def open_stream(self, method: str, path: str, *, payload: dict | None = None, headers: dict | None = None, timeout: float = 600.0):
        """Start streaming an OpenAI request via keep-alive proxy WS; returns (status, content_type, _StreamBody)."""
        if self.handle.get('state') != 'ready':
            raise AdapterError('大模型服务未就绪，请先在「大模型」页启动 GPU')

        url, token = await self._connection()
        spec = {
            'method': str(method or 'POST').upper(),
            'path': path,
            'json': payload,
            'headers': headers or {},
            'timeout': float(timeout),
        }
        raw_payload, use_zlib = _encode_proxy_payload(spec)

        await self._proxy_sem.acquire()
        sem_released = False
        try:
            slot = await self._acquire_proxy_slot(url, token)
        except Exception:
            sem_released = True
            self._proxy_sem.release()
            raise

        self.touch_activity()
        self._active_requests += 1
        self._request_count += 1

        chunk_queue: asyncio.Queue = asyncio.Queue(maxsize=STREAM_QUEUE_MAXSIZE)
        loop = asyncio.get_running_loop()
        head_future = loop.create_future()

        async def _pump():
            nonlocal sem_released, slot
            healthy = False
            sent_any = False
            try:
                for attempt in range(2):
                    if slot is None:
                        slot = await self._acquire_proxy_slot(url, token)
                    buf = ''
                    reply = False
                    idle = False
                    sent = False
                    remote_path = None
                    try:
                        code, remote_path = await self._prepare_proxy_code(
                            slot, url, token, raw_payload, use_zlib, STREAM_PROXY_CODE,
                        )
                        session = slot.get('session') or uuid.uuid4().hex
                        slot['session'] = session
                        msgid = uuid.uuid4().hex
                        message = {
                            'header': {
                                'msg_id': msgid, 'session': session, 'username': 'drawing-studio-llm-stream',
                                'date': datetime.now(timezone.utc).isoformat(), 'msg_type': 'execute_request', 'version': '5.3',
                            },
                            'parent_header': {}, 'metadata': {}, 'channel': 'shell',
                            'content': {'code': code, 'silent': False, 'store_history': False, 'user_expressions': {}, 'allow_stdin': False, 'stop_on_error': True},
                        }
                        async with asyncio.timeout(timeout + 30.0):
                            ws = await self._ensure_slot_ws(slot, url, token)
                            await ws.send(_pack(message))
                            sent = True
                            sent_any = True
                            async for raw in ws:
                                m = _unpack(raw)
                                if (m.get('parent_header') or {}).get('msg_id') != msgid:
                                    continue
                                kind, c = (m.get('header') or {}).get('msg_type'), m.get('content') or {}
                                if kind == 'stream' and c.get('name') != 'stderr':
                                    buf += c.get('text', '')
                                    while '\n' in buf:
                                        ln, buf = buf.split('\n', 1)
                                        ln = ln.rstrip('\r')
                                        if ln.startswith('LLM_HEAD:'):
                                            info = json.loads(ln[len('LLM_HEAD:'):])
                                            if not head_future.done():
                                                head_future.set_result((int(info.get('status') or 200), str(info.get('content_type') or 'text/event-stream; charset=utf-8')))
                                        elif ln.startswith('LLM_DATA:'):
                                            self.touch_activity()
                                            await chunk_queue.put(base64.b64decode(ln[len('LLM_DATA:'):]))
                                        elif ln == 'LLM_END':
                                            healthy = True
                                elif kind == 'error':
                                    err_msg = f"{c.get('ename', 'Error')}: {c.get('evalue', '')}".strip(': ')
                                    if not head_future.done():
                                        head_future.set_exception(AdapterError(err_msg or 'LLM 流式请求异常'))
                                elif kind == 'execute_reply':
                                    reply = True
                                    if c.get('status') == 'error' and not head_future.done():
                                        head_future.set_exception(AdapterError(c.get('evalue') or 'LLM 流式执行失败'))
                                    elif c.get('status') == 'ok':
                                        healthy = True
                                elif kind == 'status' and c.get('execution_state') == 'idle':
                                    idle = True
                                if reply and idle:
                                    break
                        if not (reply and idle):
                            healthy = False
                        break
                    except asyncio.CancelledError:
                        if remote_path and not sent:
                            await asyncio.shield(self._cleanup_remote_payload(slot, url, token, remote_path))
                        raise
                    except Exception:
                        if remote_path and not sent:
                            await asyncio.shield(self._cleanup_remote_payload(slot, url, token, remote_path))
                        if sent or attempt == 1:
                            raise
                        bad_slot = slot
                        slot = None
                        try:
                            await asyncio.shield(self._release_proxy_slot(bad_slot, healthy=False, url=url, token=token, allow_prewarm=False))
                        except BaseException:
                            pass
                        continue
                if not head_future.done():
                    head_future.set_exception(AdapterError('LLM 流式响应未返回头信息'))
            except BaseException as exc:
                if not head_future.done():
                    head_future.set_exception(exc)
            finally:
                self._active_requests = max(0, self._active_requests - 1)
                self.touch_activity()
                rel_slot = slot
                slot = None
                if rel_slot is not None:
                    try:
                        await asyncio.shield(self._release_proxy_slot(rel_slot, healthy=healthy, url=url, token=token, allow_prewarm=sent_any))
                    except BaseException:
                        pass
                if not sem_released:
                    sem_released = True
                    self._proxy_sem.release()
                try:
                    chunk_queue.put_nowait(None)
                except asyncio.QueueFull:
                    try:
                        chunk_queue.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                    try:
                        chunk_queue.put_nowait(None)
                    except BaseException:
                        pass
                except BaseException:
                    pass

        pump_task = asyncio.create_task(_pump())
        try:
            status_code, content_type = await head_future
        except BaseException:
            if not pump_task.done():
                pump_task.cancel()
            await asyncio.gather(pump_task, return_exceptions=True)
            raise

        return status_code, content_type, _StreamBody(chunk_queue, pump_task, content_type=content_type)
