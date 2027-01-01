"""Shared MCP types, annotations, internal ASGI dispatch, and strict output/input sanitizers."""
from __future__ import annotations

import re
from typing import Annotated, Any

import httpx
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from ..routers import get_main

Identifier = Annotated[str, Field(pattern=r'^[a-zA-Z0-9_-]{1,128}$')]
ModelId = Annotated[str, Field(min_length=1, max_length=200, pattern=r'^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,199}$')]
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
    'manga_pages_protected': '该作品已被漫画或同人志刊物引用，直接删除会导致刊物缺页；如需强制删除请显式设置 confirm_manga=True',
    'llm_not_ready': '大模型服务未就绪，请先启动 LLM GPU 运行时并等待 state 变为 ready',
    'llm_proxy_error': '大模型推理代理请求失败，请检查 LLM 运行时状态或稍后重试',
    'gpu_not_ready': '绘图 GPU 尚未就绪，请先启动绘图运行时并等待 state 变为 ready',
    'model_not_found': '未找到指定的模型标识',
    'invalid_size': '图片尺寸格式无效，请使用如 1024x1024 的宽高参数',
}

_FORBIDDEN_INPUT_KEYS = frozenset({
    'local_path', 'file_path', 'filepath', 'source_path', 'host_path', 'disk_path',
    'fs_path', 'path', 'gpu_path', 'drive_credentials_file', 'hf_token', 'frp_token',
    'civitai_token', 'proxy_token', 'password', 'password_hash', 'client_secret',
    'refresh_token', 'colab_credentials', 'drive_credentials',
})

_FORBIDDEN_OUTPUT_KEYS = frozenset({
    'local_path', 'gpu_path', 'drive_credentials_file', 'endpoint', 'runtime_id',
    'instance_id', 'kernel_id', 'proxy_token', 'hf_token', 'frp_token', 'civitai_token',
    'password', 'password_hash', 'client_secret', 'refresh_token', 'colab_credentials',
    'drive_credentials', 'colab_refresh_token', 'drive_refresh_token',
    'extension_dirs', 'plugin_dirs',
})

_HOST_PATH_PREFIX_RE = re.compile(
    r'^(?:file://|/(?:etc|root|home|var|tmp|opt|usr|proc|sys|dev|mnt|srv|data|app)(?:/|$)|[A-Za-z]:[\\/])',
    re.IGNORECASE,
)
_UNIX_PATH_TOKEN_RE = re.compile(
    r'(?:file://)?/(?:etc|root|home|var|tmp|opt|usr|proc|sys|dev|mnt|srv|private)[^\s"\'<>]*'
)
_SECRET_TOKEN_RE = re.compile(
    r'(?:Bearer\s+[A-Za-z0-9._~+/=-]+|\b(?:hf_|ds-)[A-Za-z0-9_-]{6,}|\bya29\.[A-Za-z0-9._-]+)',
    re.IGNORECASE,
)


def sanitize_text(value: Any, *, max_len: int = 500) -> str | None:
    """Scrub tokens and host filesystem paths from any diagnostic message or log line."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return ''
    text = _SECRET_TOKEN_RE.sub('[REDACTED]', text)
    text = _UNIX_PATH_TOKEN_RE.sub('[PATH]', text)
    return text[:max_len]


def reject_host_paths(payload: Any, *, allow_keys: frozenset[str] = frozenset()) -> None:
    """Recursively reject any host filesystem path or credential key in user-supplied dicts/lists."""
    if isinstance(payload, dict):
        for raw_k, val in payload.items():
            key = str(raw_k)
            low = key.lower()
            if low not in allow_keys and (
                low in _FORBIDDEN_INPUT_KEYS
                or low.endswith(('_local_path', '_file_path', '_filepath', '_host_path'))
            ):
                raise ToolError('禁止传入宿主机文件路径或敏感凭据字段')
            reject_host_paths(val, allow_keys=allow_keys)
    elif isinstance(payload, list):
        for item in payload:
            reject_host_paths(item, allow_keys=allow_keys)
    elif isinstance(payload, str):
        stripped = payload.strip()
        if ('../' in stripped or '..\\' in stripped) or _HOST_PATH_PREFIX_RE.match(stripped):
            raise ToolError('参数包含受限的宿主机路径或路径穿越字符')


def strip_unsafe_fields(value: Any) -> Any:
    """Recursively strip host filesystem paths, tunnel endpoints, and secret keys from outputs."""
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for k, v in value.items():
            key_str = str(k)
            if key_str in _FORBIDDEN_OUTPUT_KEYS:
                continue
            if key_str in {'error', 'archive_error', 'cancel_error', 'message', 'stop_reason'} and isinstance(v, str):
                cleaned[key_str] = sanitize_text(v)
            else:
                cleaned[key_str] = strip_unsafe_fields(v)
        return cleaned
    if isinstance(value, list):
        return [strip_unsafe_fields(item) for item in value]
    return value


def ensure_safe_model_id(model_id: str) -> str:
    val = str(model_id or '').strip()
    if not val or '..' in val or '/' in val or '\\' in val:
        raise ToolError('无效的模型 ID')
    return val


async def _api(ctx: Context, path: str, *, query: dict[str, Any] | None = None, body: Any = None, method: str | None = None) -> Any:
    # Internal ASGI dispatch keeps validation, hooks and revocation identical to REST.
    # Never send credentials to a supplied URL or inherit session cookies.
    token = (ctx.headers or {}).get('authorization')
    if not token:
        raise ToolError('需要 API 密钥')
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=get_main().app, raise_app_exceptions=False),
        base_url='http://studio.internal',
        headers={'Authorization': token},
        follow_redirects=False,
        trust_env=False,
    ) as client:
        response = await client.request(method or ('POST' if body is not None else 'GET'), path, params=query, json=body)
    if response.is_success:
        if response.status_code == 204 or not response.content:
            return {'ok': True}
        return response.json()
    # Do not relay dynamic exception text, provider URLs, or secrets into model context.
    coded_hint = None
    try:
        err_body = response.json()
        if isinstance(err_body, dict):
            raw_code = err_body.get('code')
            if not raw_code and isinstance(err_body.get('error'), dict):
                raw_code = err_body['error'].get('code')
            coded_hint = _SAFE_CODED_HINTS.get(str(raw_code or ''))
    except ValueError:
        coded_hint = None
    hint = coded_hint or {
        400: '请检查参数',
        401: '密钥已失效',
        403: '访问被拒绝或上游凭据权限不足',
        404: '记录不存在',
        409: '记录已更新、缺页或正在制作，请刷新核对',
        413: '请求内容超出体积上限',
        422: '参数格式错误',
        429: '请求过于频繁，请稍后重试',
        502: '上游服务不可用',
        503: '服务暂未就绪',
    }.get(response.status_code, '操作失败')
    raise ToolError(f'{hint} (HTTP {response.status_code})')


def _pick(item: dict[str, Any], fields: str) -> dict[str, Any]:
    return {key: item[key] for key in fields.split() if key in item}


def _page(rows: list[dict[str, Any]], page: int, limit: int, fields: str) -> dict[str, Any]:
    offset = (page - 1) * limit
    return {'total': len(rows), 'page': page, 'items': [_pick(r, fields) for r in rows[offset:offset + limit]]}
