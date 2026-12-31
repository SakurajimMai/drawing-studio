"""HuggingFace Hub pure-HTTP integration: search, repo weight resolver, Drive pull, and Commit + LFS upload."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import re
from pathlib import Path, PurePosixPath
from typing import Callable
from urllib.parse import quote, unquote, urlsplit

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from .civitai import get_effective_tokens, read_json_dict
from .drive import KINDS, MODEL_EXT
from .manga import export_manga_book_cbz, hydrate_manga_book
from .model_catalog import (
    DEFAULT_HF_ENDPOINT,
    HF_HOSTS,
    HF_MIRROR_ENDPOINT,
    hf_resolve_url,
    normalize_hf_endpoint,
)
from .runtime import AdapterError

HF_WRITE_ENDPOINT = DEFAULT_HF_ENDPOINT
HF_USER_AGENT = 'Mozilla/5.0 (DrawingStudio/1.1.2; HuggingFaceIntegration)'
HF_LFS_MIME = 'application/vnd.git-lfs+json'

_REPO_ID_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}/[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$')
_REVISION_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._/-]{0,127}$')
_CONTROLLED_ID_RE = re.compile(r'^[A-Za-z0-9_-]{1,128}$')
_FORBIDDEN_PATH_FIELDS = frozenset({
    'file_path', 'filepath', 'local_path', 'source_path', 'host_path', 'disk_path', 'fs_path', 'path',
})
_HF_SORTS = frozenset({'downloads', 'likes', 'lastModified', 'trendingScore'})
_HF_REPO_TYPES = frozenset({'model', 'dataset'})
_FOLDER_KIND_ALIASES = {
    'checkpoint': 'checkpoints',
    'checkpoints': 'checkpoints',
    'lora': 'loras',
    'loras': 'loras',
    'locon': 'loras',
    'lycoris': 'loras',
    'vae': 'vae',
    'embedding': 'embeddings',
    'embeddings': 'embeddings',
    'textual_inversion': 'embeddings',
    'controlnet': 'controlnet',
    'upscale': 'upscale_models',
    'upscaler': 'upscale_models',
    'upscale_models': 'upscale_models',
    'latent_upscale_models': 'latent_upscale_models',
    'unet': 'diffusion_models',
    'diffusion_model': 'diffusion_models',
    'diffusion_models': 'diffusion_models',
    'text_encoder': 'text_encoders',
    'text_encoders': 'text_encoders',
    'clip': 'clip',
    'clip_vision': 'clip_vision',
    'seedvr2': 'seedvr2',
    'vfi_models': 'vfi_models',
    'llm': 'llm',
}


def scrub_secrets(text: str | None, *secrets: str | None) -> str:
    """Strip raw tokens and Bearer headers from any error or upstream text."""
    cleaned = str(text or '')
    for secret in secrets:
        tok = str(secret or '').strip()
        if tok:
            cleaned = cleaned.replace(tok, '***')
    cleaned = re.sub(r'(Bearer\s+)[A-Za-z0-9._~+/=-]+', r'\1***', cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r'\b(hf_[A-Za-z0-9]{8,})\b', 'hf_***', cleaned)
    return cleaned


def coded_error(status_code: int, detail: str, code: str) -> JSONResponse:
    return JSONResponse({'detail': detail, 'code': code}, status_code=status_code)


def ensure_no_host_path_fields(body: dict) -> None:
    if not isinstance(body, dict):
        return
    hit = _FORBIDDEN_PATH_FIELDS.intersection(body.keys())
    if hit:
        raise PermissionError('禁止传入宿主机文件路径参数，仅允许受控的 gallery_id 或 manga_book_id')


def validate_controlled_id(raw_id: str | None, label: str = '作品 ID') -> str:
    val = str(raw_id or '').strip()
    if not val or not _CONTROLLED_ID_RE.fullmatch(val):
        raise ValueError(f'无效的{label}格式')
    return val


def validate_hf_repo_id(raw_repo_id: str | None) -> str:
    repo_id = str(raw_repo_id or '').strip().strip('/')
    if not repo_id or '..' in repo_id or not _REPO_ID_RE.fullmatch(repo_id):
        raise ValueError('无效的 HuggingFace 仓库标识（格式须为 owner/repo）')
    return repo_id


def validate_hf_revision(raw_revision: str | None, *, default: str = 'main') -> str:
    rev = str(raw_revision or '').strip() or default
    if '..' in rev or '//' in rev or rev.startswith('/') or rev.endswith('/') or not _REVISION_RE.fullmatch(rev):
        raise ValueError('无效的 HuggingFace 分支或 revision 名称')
    return rev


def validate_hf_repo_type(raw_type: str | None, *, default: str = 'model') -> str:
    rt = str(raw_type or default).strip().lower()
    if rt.endswith('s') and rt[:-1] in _HF_REPO_TYPES:
        rt = rt[:-1]
    if rt not in _HF_REPO_TYPES:
        raise ValueError('repo_type 仅支持 model 或 dataset')
    return rt


def normalize_repo_path(raw_path: str | None, *, allow_empty: bool = False) -> str:
    text = unquote(str(raw_path or '').strip())
    if not text:
        if allow_empty:
            return ''
        raise ValueError('仓库内文件路径不能为空')
    if '\\' in text or any(ord(ch) < 32 for ch in text):
        raise ValueError('仓库内文件路径包含非法字符')
    stripped = text.strip('/')
    if not stripped:
        if allow_empty:
            return ''
        raise ValueError('仓库内文件路径不能为空')
    parts = [seg for seg in stripped.split('/') if seg]
    if not parts or any(seg in {'.', '..', '.git'} for seg in parts):
        raise ValueError('仓库内文件路径不合法（禁止包含 .. 或 .git）')
    return '/'.join(parts)


def normalize_upload_path_in_repo(raw_path_in_repo: str | None, default_filename: str) -> str:
    safe_default = PurePosixPath(str(default_filename or '').replace('\\', '/')).name.strip()
    if not safe_default or safe_default in {'.', '..'} or any(ord(c) < 32 for c in safe_default):
        raise ValueError('默认上传文件名无效')
    raw = str(raw_path_in_repo or '').strip()
    if not raw:
        return safe_default
    is_dir_hint = raw.endswith('/')
    cleaned = normalize_repo_path(raw, allow_empty=True)
    if not cleaned:
        return safe_default
    if is_dir_hint:
        return f'{cleaned}/{safe_default}'
    return cleaned


def parse_hf_input(
    raw_input: str | None,
    *,
    revision: str = '',
    repo_type: str = 'model',
    repo_path: str = '',
) -> dict:
    """Parse an HF repo ID ('owner/repo' or 'owner/repo@rev') or full HF/hf-mirror URL."""
    text = str(raw_input or '').strip()
    if not text:
        raise ValueError('请提供有效的 HuggingFace 仓库标识（owner/repo）或链接')

    detected_type = validate_hf_repo_type(repo_type, default='model')
    detected_rev = ''
    detected_path = ''

    url_candidate = text
    if url_candidate.lower().startswith(('huggingface.co/', 'www.huggingface.co/', 'hf-mirror.com/')):
        url_candidate = 'https://' + url_candidate

    parsed = urlsplit(url_candidate)
    host = (parsed.hostname or '').lower()
    if parsed.scheme.lower() in {'http', 'https'}:
        if host not in HF_HOSTS:
            raise ValueError('仅支持 huggingface.co 或 hf-mirror.com 链接')
        segs = [unquote(s) for s in parsed.path.split('/') if s]
        if segs and segs[0].lower() in {'datasets', 'models', 'spaces'}:
            prefix = segs.pop(0).lower()
            if prefix == 'spaces':
                raise ValueError('暂不支持 HuggingFace Spaces 仓库，请使用 model 或 dataset 仓库')
            detected_type = 'dataset' if prefix == 'datasets' else 'model'
        if len(segs) < 2:
            raise ValueError('HuggingFace 链接须包含完整的 <owner>/<repo>')
        repo_id = validate_hf_repo_id(f'{segs[0]}/{segs[1]}')
        rest = segs[2:]
        if len(rest) >= 2 and rest[0] in {'blob', 'resolve', 'raw'}:
            detected_rev = rest[1]
            if len(rest) >= 3:
                detected_path = normalize_repo_path('/'.join(rest[2:]))
        elif len(rest) >= 2 and rest[0] == 'tree':
            detected_rev = rest[1]
            if len(rest) >= 3:
                detected_path = normalize_repo_path('/'.join(rest[2:]), allow_empty=True)
    else:
        working = text.strip('/')
        if working.lower().startswith('datasets/'):
            detected_type = 'dataset'
            working = working[len('datasets/'):]
        elif working.lower().startswith('models/'):
            detected_type = 'model'
            working = working[len('models/'):]

        if '@' in working and working.count('@') == 1:
            working, at_rev = working.split('@', 1)
            detected_rev = at_rev.strip()

        segs = [s for s in working.split('/') if s]
        if len(segs) < 2:
            raise ValueError('HuggingFace 仓库格式应为 owner/repo')
        repo_id = validate_hf_repo_id(f'{segs[0]}/{segs[1]}')
        if len(segs) > 2:
            if len(segs) >= 4 and segs[2] in {'blob', 'resolve', 'raw', 'tree'}:
                detected_rev = segs[3]
                if len(segs) > 4:
                    detected_path = normalize_repo_path('/'.join(segs[4:]), allow_empty=True)
            else:
                detected_path = normalize_repo_path('/'.join(segs[2:]))

    final_rev = validate_hf_revision(revision or detected_rev, default='main')
    final_path = normalize_repo_path(repo_path, allow_empty=True) if repo_path else detected_path
    return {
        'repo_id': repo_id,
        'repo_type': detected_type,
        'revision': final_rev,
        'repo_path': final_path,
    }


def infer_hf_drive_kind(
    repo_path: str,
    *,
    tags: list[str] | None = None,
    pipeline_tag: str = '',
    library_name: str = '',
) -> str:
    """Recommend the target Drawing Studio Google Drive folder (`KINDS`) for an HF weight file."""
    norm_path = str(repo_path or '').replace('\\', '/').strip('/')
    low_path = norm_path.lower()
    ext = PurePosixPath(low_path).suffix.lower()
    if ext in {'.gguf', '.ninfer'}:
        return 'llm'

    parts = [p.lower() for p in PurePosixPath(norm_path).parts[:-1]]
    for seg in reversed(parts):
        if seg in _FOLDER_KIND_ALIASES:
            return _FOLDER_KIND_ALIASES[seg]

    tag_tokens = {str(t).strip().lower() for t in (tags or []) if str(t).strip()}
    lib_low = str(library_name or '').strip().lower()
    pipe_low = str(pipeline_tag or '').strip().lower()
    hay = ' '.join([low_path, lib_low, pipe_low, *sorted(tag_tokens)])

    if 'seedvr2' in low_path or 'seedvr2' in tag_tokens:
        return 'seedvr2'
    if 'rife' in low_path or 'vfi' in tag_tokens:
        return 'vfi_models'
    if 'latent_upscal' in low_path or ('latent' in low_path and 'upscal' in low_path):
        return 'latent_upscale_models'
    if any(k in low_path for k in ('upscal', 'esrgan', 'swinir', 'ultrasharp', 'animesharp', 'remacri')) or re.search(
        r'(?:^|/)(?:2x|4x|8x)[-_a-z0-9]', low_path
    ):
        return 'upscale_models'
    if 'controlnet' in low_path or 'controlnet' in tag_tokens:
        return 'controlnet'
    if any(k in low_path for k in ('lora', 'locon', 'lycoris', 'dora', 'adapter_model')) or (
        {'lora', 'locon', 'lycoris', 'dora', 'peft'} & tag_tokens or lib_low == 'peft'
    ):
        return 'loras'
    if any(k in low_path for k in ('textual_inversion', 'textual-inversion', 'embedding')) or (
        {'textual_inversion', 'textual-inversion', 'embedding'} & tag_tokens
    ):
        return 'embeddings'
    if 'clip_vision' in low_path:
        return 'clip_vision'
    if 'vae' in PurePosixPath(low_path).name or '/vae/' in f'/{low_path}' or 'vae' in tag_tokens:
        return 'vae'
    if any(k in low_path for k in ('text_encoder', 't5xxl', 'umt5', 'clip_l', 'clip_g')):
        return 'text_encoders'
    if any(k in low_path for k in ('diffusion_model', 'unet', 'transformer_2')) or 'dit' in tag_tokens:
        return 'diffusion_models'
    if pipe_low in {'text-generation', 'conversational'} and lib_low != 'diffusers' and 'diffusers' not in hay:
        return 'llm'
    return 'checkpoints'


def _hf_headers(url: str, hf_token: str = '', extra: dict[str, str] | None = None) -> dict[str, str]:
    host = (urlsplit(url).hostname or '').lower()
    headers = {'User-Agent': HF_USER_AGENT, 'Accept': 'application/json'}
    if hf_token and host in HF_HOSTS:
        headers['Authorization'] = f'Bearer {hf_token.strip()}'
    if extra:
        headers.update(extra)
    return headers


def _build_installed_hf_index(installed_models: list[dict] | None) -> dict:
    by_sha: dict[str, dict] = {}
    by_name: dict[str, dict] = {}
    for row in (installed_models or []):
        if not isinstance(row, dict):
            continue
        if not (row.get('drive_file_id') or row.get('file_id') or row.get('id')):
            continue
        sha = str(row.get('sha256') or '').strip().lower()
        if sha:
            by_sha.setdefault(sha, row)
        for key in ('filename', 'name'):
            fn = str(row.get(key) or '').strip()
            if fn:
                by_name.setdefault(PurePosixPath(fn.replace('\\', '/')).name.lower(), row)
    return {'by_sha': by_sha, 'by_name': by_name}


def _match_installed_hf_file(idx: dict, *, sha256: str, filename: str) -> dict | None:
    if sha256:
        hit = idx['by_sha'].get(sha256.lower())
        if hit:
            return hit
    if filename:
        row = idx['by_name'].get(filename.lower())
        if row:
            row_sha = str(row.get('sha256') or '').strip().lower()
            if not sha256 or not row_sha or row_sha == sha256.lower():
                return row
    return None


def _extract_hf_error_detail(resp: httpx.Response, hf_token: str = '') -> str:
    detail = ''
    try:
        payload = resp.json()
        if isinstance(payload, dict):
            detail = str(payload.get('error') or payload.get('message') or payload.get('detail') or '')
    except Exception:
        detail = resp.text[:200] if hasattr(resp, 'text') else ''
    return scrub_secrets(detail.strip(), hf_token)[:240]


async def search_huggingface_models(
    *,
    q: str = '',
    task: str = '',
    tags: str = '',
    library: str = '',
    author: str = '',
    sort: str = 'downloads',
    limit: int = 10,
    hf_token: str = '',
    use_hf_mirror: bool = False,
    hf_endpoint: str | None = None,
    client_factory: Callable | None = None,
) -> dict:
    """Search HuggingFace Hub /api/models via pure httpx."""
    ep = normalize_hf_endpoint(hf_endpoint, use_mirror=use_hf_mirror)
    bounded_limit = max(1, min(50, int(limit or 10)))
    sort_key = str(sort or 'downloads').strip()
    if sort_key not in _HF_SORTS:
        raise ValueError(f'不支持的排序字段：{sort_key}（支持：{", ".join(sorted(_HF_SORTS))}）')

    params: list[tuple[str, str]] = [
        ('limit', str(bounded_limit)),
        ('sort', sort_key),
    ]
    if sort_key != 'trendingScore':
        params.append(('direction', '-1'))
    if str(q or '').strip():
        params.append(('search', str(q).strip()))
    if str(task or '').strip():
        params.append(('pipeline_tag', str(task).strip()))
    if str(library or '').strip():
        params.append(('library', str(library).strip()))
    if str(author or '').strip():
        params.append(('author', str(author).strip()))
    for tag in [t.strip() for t in str(tags or '').split(',') if t.strip()]:
        params.append(('filter', tag))

    url = f'{ep}/api/models'
    factory = client_factory or (lambda: httpx.AsyncClient(timeout=httpx.Timeout(20.0, read=30.0)))
    try:
        async with factory() as client:
            resp = await client.get(url, params=params, headers=_hf_headers(url, hf_token))
    except httpx.HTTPError as exc:
        raise AdapterError(f'连接 HuggingFace API 失败：{scrub_secrets(str(exc), hf_token)}') from None

    if resp.status_code in (401, 403):
        raise AdapterError(f'HuggingFace API 认证失败（HTTP {resp.status_code}），请检查 HF Token 是否有效')
    if resp.status_code == 429:
        raise AdapterError('HuggingFace API 请求频率受限（HTTP 429），请稍后重试')
    if resp.status_code >= 400:
        detail = _extract_hf_error_detail(resp, hf_token)
        suffix = f'：{detail}' if detail else ''
        raise AdapterError(f'HuggingFace 搜索请求失败（HTTP {resp.status_code}）{suffix}')

    try:
        raw_list = resp.json()
    except ValueError as exc:
        raise AdapterError('HuggingFace API 返回了非 JSON 响应') from exc
    if not isinstance(raw_list, list):
        raise AdapterError('HuggingFace 搜索响应结构异常')

    items: list[dict] = []
    for entry in raw_list[:bounded_limit]:
        if not isinstance(entry, dict):
            continue
        rid = str(entry.get('id') or entry.get('modelId') or '').strip()
        if not rid:
            continue
        raw_tags = [str(t).strip() for t in (entry.get('tags') or []) if str(t).strip()]
        items.append({
            'repo_id': rid,
            'author': str(entry.get('author') or (rid.split('/', 1)[0] if '/' in rid else '')).strip(),
            'pipeline_tag': str(entry.get('pipeline_tag') or '').strip(),
            'library_name': str(entry.get('library_name') or '').strip(),
            'downloads': int(entry.get('downloads') or 0),
            'likes': int(entry.get('likes') or 0),
            'private': bool(entry.get('private')),
            'gated': bool(entry.get('gated')),
            'tags': raw_tags[:16],
            'last_modified': str(entry.get('lastModified') or '').strip(),
            'hf_url': f'{ep}/{rid}',
        })

    return {
        'endpoint': ep,
        'use_hf_mirror': ep == HF_MIRROR_ENDPOINT,
        'items': items,
    }


async def resolve_huggingface_repo(
    *,
    raw_input: str,
    revision: str = '',
    repo_type: str = 'model',
    repo_path: str = '',
    hf_token: str = '',
    use_hf_mirror: bool = False,
    hf_endpoint: str | None = None,
    installed_models: list[dict] | None = None,
    client_factory: Callable | None = None,
) -> dict:
    """Resolve an HF repo (or file URL) into weight files, sizes, SHA-256, and recommended Drive categories."""
    parsed = parse_hf_input(raw_input, revision=revision, repo_type=repo_type, repo_path=repo_path)
    rid = parsed['repo_id']
    rtype = parsed['repo_type']
    rev = parsed['revision']
    path_hint = parsed['repo_path']

    ep = normalize_hf_endpoint(hf_endpoint, use_mirror=use_hf_mirror)
    api_prefix = f'{ep}/api/{rtype}s/{rid}'
    url = api_prefix if rev == 'main' else f"{api_prefix}/revision/{quote(rev, safe='')}"

    factory = client_factory or (lambda: httpx.AsyncClient(timeout=httpx.Timeout(20.0, read=30.0)))
    try:
        async with factory() as client:
            resp = await client.get(url, params={'blobs': 'true'}, headers=_hf_headers(url, hf_token))
    except httpx.HTTPError as exc:
        raise AdapterError(f'连接 HuggingFace API 失败：{scrub_secrets(str(exc), hf_token)}') from None

    if resp.status_code == 404:
        raise ValueError(f'未在 HuggingFace 找到仓库或分支：{rid}@{rev}')
    if resp.status_code in (401, 403):
        if hf_token:
            raise AdapterError(f'访问 HuggingFace 仓库 {rid} 被拒绝（HTTP {resp.status_code}），请确认 HF Token 权限或协议授权（Gated Repo）')
        raise AdapterError(f'HuggingFace 仓库 {rid} 需要授权访问（HTTP {resp.status_code}），请在「设置」配置 HF Token')
    if resp.status_code == 429:
        raise AdapterError('HuggingFace API 请求频率受限（HTTP 429），请稍后重试')
    if resp.status_code >= 400:
        detail = _extract_hf_error_detail(resp, hf_token)
        suffix = f'：{detail}' if detail else ''
        raise AdapterError(f'解析 HuggingFace 仓库失败（HTTP {resp.status_code}）{suffix}')

    try:
        raw = resp.json()
    except ValueError as exc:
        raise AdapterError('HuggingFace API 返回了非 JSON 响应') from exc
    if not isinstance(raw, dict):
        raise AdapterError('HuggingFace 仓库详情响应结构异常')

    tags = [str(t).strip() for t in (raw.get('tags') or []) if str(t).strip()]
    pipeline_tag = str(raw.get('pipeline_tag') or '').strip()
    library_name = str(raw.get('library_name') or '').strip()
    installed_idx = _build_installed_hf_index(installed_models)

    siblings = raw.get('siblings') if isinstance(raw.get('siblings'), list) else []
    weight_files: list[dict] = []
    for sib in siblings:
        if not isinstance(sib, dict):
            continue
        raw_rfn = str(sib.get('rfilename') or sib.get('path') or '').strip()
        if not raw_rfn:
            continue
        try:
            rfn = normalize_repo_path(raw_rfn)
        except ValueError:
            continue
        ext = PurePosixPath(rfn).suffix.lower()
        if ext not in MODEL_EXT:
            continue

        lfs_obj = sib.get('lfs') if isinstance(sib.get('lfs'), dict) else {}
        raw_size = sib.get('size') if sib.get('size') is not None else lfs_obj.get('size')
        try:
            size_bytes = max(0, int(raw_size or 0))
        except (TypeError, ValueError):
            size_bytes = 0
        sha256 = str(lfs_obj.get('sha256') or lfs_obj.get('oid') or sib.get('sha256') or '').strip().lower()
        filename = PurePosixPath(rfn).name
        rec_kind = infer_hf_drive_kind(
            rfn,
            tags=tags,
            pipeline_tag=pipeline_tag,
            library_name=library_name,
        )
        existing = _match_installed_hf_file(installed_idx, sha256=sha256, filename=filename)
        dl_url = (
            hf_resolve_url(rid, rfn, revision=rev, hf_endpoint=ep)
            if rtype == 'model'
            else f"{ep}/datasets/{rid}/resolve/{quote(rev, safe='')}/{rfn}"
        )
        weight_files.append({
            'repo_path': rfn,
            'filename': filename,
            'size_bytes': size_bytes,
            'approx_gb': round(size_bytes / (1024 ** 3), 4) if size_bytes > 0 else 0.0,
            'sha256': sha256,
            'recommended_kind': rec_kind,
            'download_url': dl_url,
            'already_in_drive': bool(existing),
            'existing_model_id': existing.get('id') if existing else None,
        })

    def _rank_file(entry: dict) -> tuple[int, int, int]:
        fn_low = entry['filename'].lower()
        ext_low = PurePosixPath(fn_low).suffix.lower()
        is_aux = any(k in fn_low for k in ('mmproj', 'training', 'optimizer'))
        is_preferred_ext = ext_low in {'.safetensors', '.gguf', '.ninfer'}
        return (
            0 if is_aux else 1,
            1 if is_preferred_ext else 0,
            int(entry['size_bytes'] or 0),
        )

    weight_files.sort(key=_rank_file, reverse=True)

    selected_file = None
    if path_hint:
        hint_low = path_hint.lower()
        selected_file = next((f for f in weight_files if f['repo_path'].lower() == hint_low), None)
        if selected_file is None and '/' not in path_hint:
            basename_matches = [f for f in weight_files if f['filename'].lower() == hint_low]
            if len(basename_matches) == 1:
                selected_file = basename_matches[0]
        if selected_file is None:
            prefix_matches = [f for f in weight_files if f['repo_path'].lower().startswith(hint_low.rstrip('/') + '/')]
            if len(prefix_matches) == 1:
                selected_file = prefix_matches[0]
    elif len(weight_files) == 1:
        selected_file = weight_files[0]
    elif weight_files:
        selected_file = weight_files[0]

    web_prefix = 'datasets/' if rtype == 'dataset' else ''
    return {
        'repo_id': rid,
        'repo_type': rtype,
        'revision': rev,
        'author': str(raw.get('author') or rid.split('/', 1)[0]).strip(),
        'sha': str(raw.get('sha') or '').strip(),
        'private': bool(raw.get('private')),
        'gated': bool(raw.get('gated')),
        'pipeline_tag': pipeline_tag,
        'library_name': library_name,
        'tags': tags[:20],
        'downloads': int(raw.get('downloads') or 0),
        'likes': int(raw.get('likes') or 0),
        'endpoint': ep,
        'use_hf_mirror': ep == HF_MIRROR_ENDPOINT,
        'hf_url': f'{ep}/{web_prefix}{rid}',
        'path_hint': path_hint,
        'total_files': len(siblings),
        'total_weight_files': len(weight_files),
        'already_in_drive': any(f['already_in_drive'] for f in weight_files),
        'selected_file': selected_file,
        'files': weight_files,
    }


def select_hf_file_for_pull(resolved_repo: dict, explicit_repo_path: str = '') -> dict:
    """Pick the exact weight file from a resolved HF repo or raise a helpful disambiguation error."""
    files = resolved_repo.get('files') or []
    rid = resolved_repo['repo_id']
    if not files:
        raise ValueError(f'HuggingFace 仓库 {rid} 中没有可下载的权重文件')

    target_hint = normalize_repo_path(explicit_repo_path, allow_empty=True) if explicit_repo_path else (resolved_repo.get('path_hint') or '')
    if target_hint:
        low = target_hint.lower()
        exact = next((f for f in files if f['repo_path'].lower() == low), None)
        if exact:
            return exact
        by_name = [f for f in files if f['filename'].lower() == PurePosixPath(low).name]
        if len(by_name) == 1:
            return by_name[0]
        if len(by_name) > 1:
            candidates = ', '.join(f['repo_path'] for f in by_name[:5])
            raise ValueError(f'文件名 {target_hint} 在仓库 {rid} 中存在多个同名路径，请传完整 repo_path：{candidates}')
        candidates = ', '.join(f['repo_path'] for f in files[:5])
        raise ValueError(f'仓库 {rid} 中未找到权重文件 {target_hint}（可用文件：{candidates}）')

    if len(files) == 1:
        return files[0]

    candidates = ', '.join(f['repo_path'] for f in files[:6])
    raise ValueError(f'仓库 {rid} 包含 {len(files)} 个权重文件，请通过 repo_path 指定要拉取的文件（例如：{candidates}）')


def _build_gallery_sidecar_metadata(row: dict) -> dict:
    params = row.get('params') if isinstance(row.get('params'), dict) else {}
    safe_keys = (
        'prompt', 'negative_prompt', 'model', 'workflow_id', 'workflow', 'mode',
        'width', 'height', 'steps', 'cfg', 'sampler', 'scheduler', 'seed', 'shift', 'loras',
    )
    clean_params = {k: params[k] for k in safe_keys if k in params and params[k] not in (None, '')}
    return {
        'id': row['id'],
        'filename': row.get('filename') or '',
        'media_type': row.get('media_type') or 'image',
        'width': row.get('width'),
        'height': row.get('height'),
        'duration': row.get('duration'),
        'project': row.get('project') or '',
        'tags': list(row.get('tags') or []),
        'created_at': row.get('created_at') or '',
        'params': clean_params,
        'exported_by': 'Drawing Studio',
    }


def _build_hf_readme(
    *,
    repo_id: str,
    repo_type: str,
    title: str,
    target_path: str,
    summary: str = '',
    tags: list[str] | None = None,
    meta: dict | None = None,
) -> str:
    clean_tags = ['drawing-studio', *(str(t).strip() for t in (tags or []) if str(t).strip())]
    dedup_tags = list(dict.fromkeys(t for t in clean_tags if t))[:12]
    yaml_lines = ['---']
    if dedup_tags:
        yaml_lines.append('tags:')
        for t in dedup_tags:
            safe_t = re.sub(r'[\r\n"]+', '', t).strip()
            if safe_t:
                yaml_lines.append(f'  - "{safe_t}"')
    yaml_lines.append('---')
    lines = [
        '\n'.join(yaml_lines),
        '',
        f'# {title or repo_id}',
        '',
        f'Uploaded from **Drawing Studio** to HuggingFace Hub (`{repo_type}`: `{repo_id}`).',
        '',
        f'- **File**: `{target_path}`',
    ]
    if summary:
        lines.extend(['', summary.strip()])
    if meta:
        lines.extend([
            '',
            '## Metadata',
            '',
            '```json',
            json.dumps(meta, ensure_ascii=False, indent=2),
            '```',
        ])
    return '\n'.join(lines) + '\n'


async def _upload_lfs_objects(
    client: httpx.AsyncClient,
    *,
    endpoint: str,
    repo_id: str,
    repo_type: str,
    hf_token: str,
    lfs_files: list[dict],
) -> None:
    """Upload one or more files using HuggingFace Hub's Git LFS batch API (`basic` & `multipart`)."""
    if not lfs_files:
        return
    prefix = 'datasets/' if repo_type == 'dataset' else ''
    batch_url = f'{endpoint}/{prefix}{repo_id}.git/info/lfs/objects/batch'
    by_oid = {f['sha256']: f for f in lfs_files}

    batch_payload = {
        'operation': 'upload',
        'transfers': ['basic', 'multipart'],
        'objects': [{'oid': f['sha256'], 'size': f['size']} for f in lfs_files],
        'hash_algo': 'sha256',
    }
    resp = await client.post(
        batch_url,
        headers=_hf_headers(batch_url, hf_token, {'Accept': HF_LFS_MIME, 'Content-Type': HF_LFS_MIME}),
        json=batch_payload,
    )
    if resp.status_code in (401, 403):
        raise PermissionError('HuggingFace LFS 上传鉴权失败，请检查 HF Token 是否具备写权限')
    if resp.status_code >= 400:
        detail = _extract_hf_error_detail(resp, hf_token)
        raise AdapterError(f'HuggingFace LFS 批量协商失败（HTTP {resp.status_code}）{f"：{detail}" if detail else ""}')

    data = resp.json()
    transfer_mode = str(data.get('transfer') or 'basic').strip().lower()
    objects = data.get('objects') if isinstance(data.get('objects'), list) else []

    for obj in objects:
        if not isinstance(obj, dict):
            continue
        oid = str(obj.get('oid') or '').strip().lower()
        if isinstance(obj.get('error'), dict):
            err_msg = scrub_secrets(str(obj['error'].get('message') or obj['error'].get('code') or 'LFS error'), hf_token)
            raise AdapterError(f'HuggingFace LFS 对象拒绝上传：{err_msg}')
        file_entry = by_oid.get(oid)
        if not file_entry:
            continue
        actions = obj.get('actions')
        if not isinstance(actions, dict) or 'upload' not in actions:
            # Already stored in HF LFS storage
            continue

        upload_act = actions['upload']
        href = str(upload_act.get('href') or '').strip()
        if not href:
            raise AdapterError('HuggingFace LFS 响应缺少上传地址')
        act_header = dict(upload_act.get('header') or {})
        raw_bytes: bytes = file_entry['bytes']

        is_multipart = transfer_mode == 'multipart' or 'chunk_size' in act_header or isinstance(upload_act.get('parts'), list)
        if is_multipart and ('chunk_size' in act_header or isinstance(upload_act.get('parts'), list)):
            completed_parts: list[dict] = []
            if isinstance(upload_act.get('parts'), list):
                chunk_sz = int(upload_act.get('chunk_size') or act_header.get('chunk_size') or len(raw_bytes) or 1)
                for p_item in upload_act['parts']:
                    p_num = int(p_item['partNumber'])
                    start = (p_num - 1) * chunk_sz
                    end = min(len(raw_bytes), start + chunk_sz)
                    put_r = await client.put(p_item['href'], content=raw_bytes[start:end], headers=dict(p_item.get('header') or {}))
                    if put_r.status_code >= 400:
                        raise AdapterError(f'HuggingFace LFS 分片 #{p_num} 上传失败（HTTP {put_r.status_code}）')
                    etag = put_r.headers.get('etag') or put_r.headers.get('ETag') or ''
                    completed_parts.append({'partNumber': p_num, 'etag': etag})
            else:
                chunk_sz = max(1, int(act_header.get('chunk_size') or len(raw_bytes) or 1))
                part_keys = sorted((k for k in act_header if str(k).isdigit()), key=lambda k: int(k))
                for p_key in part_keys:
                    p_num = int(p_key)
                    part_url = act_header[p_key]
                    start = (p_num - 1) * chunk_sz
                    end = min(len(raw_bytes), start + chunk_sz)
                    put_r = await client.put(part_url, content=raw_bytes[start:end])
                    if put_r.status_code >= 400:
                        raise AdapterError(f'HuggingFace LFS 分片 #{p_num} 上传失败（HTTP {put_r.status_code}）')
                    etag = put_r.headers.get('etag') or put_r.headers.get('ETag') or ''
                    completed_parts.append({'partNumber': p_num, 'etag': etag})

            comp_r = await client.post(
                href,
                headers={'Accept': HF_LFS_MIME, 'Content-Type': HF_LFS_MIME},
                json={'oid': oid, 'parts': completed_parts},
            )
            if comp_r.status_code >= 400:
                detail = _extract_hf_error_detail(comp_r, hf_token)
                raise AdapterError(f'HuggingFace LFS 分片合并确认失败（HTTP {comp_r.status_code}）{f"：{detail}" if detail else ""}')
        else:
            put_r = await client.put(href, content=raw_bytes, headers=act_header)
            if put_r.status_code >= 400:
                raise AdapterError(f'HuggingFace LFS 文件上传失败（HTTP {put_r.status_code}）')

        verify_act = actions.get('verify')
        if isinstance(verify_act, dict) and verify_act.get('href'):
            v_href = str(verify_act['href'])
            v_hdrs = _hf_headers(v_href, hf_token, {'Accept': HF_LFS_MIME, 'Content-Type': HF_LFS_MIME})
            v_hdrs.update(dict(verify_act.get('header') or {}))
            ver_r = await client.post(v_href, headers=v_hdrs, json={'oid': oid, 'size': file_entry['size']})
            if ver_r.status_code >= 400:
                raise AdapterError(f'HuggingFace LFS 校验确认失败（HTTP {ver_r.status_code}）')


async def commit_files_to_huggingface(
    *,
    repo_id: str,
    repo_type: str = 'dataset',
    revision: str = 'main',
    files: list[dict],
    hf_token: str,
    create_repo: bool = True,
    private: bool = False,
    commit_message: str = '',
    commit_description: str = '',
    endpoint: str = HF_WRITE_ENDPOINT,
    client_factory: Callable | None = None,
) -> dict:
    """Commit one or more in-memory files (`[{'path': ..., 'bytes': ...}]`) via HF Hub HTTP Commit + LFS API."""
    tok = str(hf_token or '').strip()
    if not tok:
        raise LookupError('尚未配置 HuggingFace Token，请先在「设置」中配置具备写权限的 HF Token')

    rid = validate_hf_repo_id(repo_id)
    rtype = validate_hf_repo_type(repo_type, default='dataset')
    rev = validate_hf_revision(revision, default='main')
    if not files:
        raise ValueError('没有可上传的文件内容')

    prepared: list[dict] = []
    seen_paths: set[str] = set()
    for item in files:
        rel_path = normalize_repo_path(item.get('path'))
        if rel_path in seen_paths:
            continue
        seen_paths.add(rel_path)
        raw_bytes = bytes(item.get('bytes') or b'')
        sha = hashlib.sha256(raw_bytes).hexdigest()
        prepared.append({
            'path': rel_path,
            'bytes': raw_bytes,
            'size': len(raw_bytes),
            'sha256': sha,
            'sample': base64.b64encode(raw_bytes[:512]).decode('ascii'),
            'mode': 'regular',
        })

    ep = str(endpoint or HF_WRITE_ENDPOINT).rstrip('/')
    owner, repo_name = rid.split('/', 1)
    summary = str(commit_message or '').strip() or f'Upload {prepared[0]["path"]} via Drawing Studio'

    factory = client_factory or (lambda: httpx.AsyncClient(timeout=httpx.Timeout(30.0, write=300.0, read=120.0)))
    try:
        async with factory() as client:
            # Step 1: Create repo (exist_ok=True)
            if create_repo:
                create_url = f'{ep}/api/repos/create'
                create_body = {
                    'name': repo_name,
                    'organization': owner,
                    'type': rtype,
                    'private': bool(private),
                }
                cr = await client.post(create_url, headers=_hf_headers(create_url, tok), json=create_body)
                if cr.status_code == 400 and 'organization' in _extract_hf_error_detail(cr, tok).lower():
                    fallback_body = {'name': repo_name, 'type': rtype, 'private': bool(private)}
                    cr = await client.post(create_url, headers=_hf_headers(create_url, tok), json=fallback_body)
                if cr.status_code in (401, 403):
                    raise PermissionError('HuggingFace Token 无效或无创建/写入目标仓库的权限')
                if cr.status_code not in (200, 201, 409):
                    detail = _extract_hf_error_detail(cr, tok)
                    raise AdapterError(f'创建 HuggingFace 仓库失败（HTTP {cr.status_code}）{f"：{detail}" if detail else ""}')

            # Step 2: Preupload check (regular vs lfs)
            pre_url = f"{ep}/api/{rtype}s/{rid}/preupload/{quote(rev, safe='')}"
            pre_body = {
                'files': [
                    {'path': f['path'], 'size': f['size'], 'sample': f['sample']}
                    for f in prepared
                ],
            }
            pr = await client.post(pre_url, headers=_hf_headers(pre_url, tok), json=pre_body)
            if pr.status_code in (401, 403):
                raise PermissionError('HuggingFace Token 无效或无目标仓库写权限')
            if pr.status_code == 404:
                raise ValueError(f'目标 HuggingFace 仓库或分支不存在：{rid}@{rev}（可开启 create_repo=true 自动创建）')
            if pr.status_code >= 400:
                detail = _extract_hf_error_detail(pr, tok)
                raise AdapterError(f'HuggingFace 预上传协商失败（HTTP {pr.status_code}）{f"：{detail}" if detail else ""}')

            pre_data = pr.json()
            mode_by_path: dict[str, str] = {}
            ignore_paths: set[str] = set()
            for p_file in (pre_data.get('files') or []):
                if not isinstance(p_file, dict):
                    continue
                p_path = str(p_file.get('path') or '').strip()
                if p_file.get('shouldIgnore'):
                    ignore_paths.add(p_path)
                mode_by_path[p_path] = 'lfs' if str(p_file.get('uploadMode') or '').lower() == 'lfs' else 'regular'

            active_files = [f for f in prepared if f['path'] not in ignore_paths]
            if not active_files:
                raise ValueError('所有待上传文件均被目标仓库 .gitignore 忽略')

            for f in active_files:
                # Force LFS automatically for files >= 10 MiB even if preupload omitted uploadMode
                f['mode'] = 'lfs' if (mode_by_path.get(f['path']) == 'lfs' or f['size'] >= 10 * 1024 * 1024) else 'regular'

            lfs_targets = [f for f in active_files if f['mode'] == 'lfs']
            if lfs_targets:
                await _upload_lfs_objects(
                    client,
                    endpoint=ep,
                    repo_id=rid,
                    repo_type=rtype,
                    hf_token=tok,
                    lfs_files=lfs_targets,
                )

            # Step 3: Commit NDJSON
            ndjson_lines = [
                json.dumps(
                    {'key': 'header', 'value': {'summary': summary, 'description': str(commit_description or '')}},
                    ensure_ascii=False,
                ),
            ]
            for f in active_files:
                if f['mode'] == 'lfs':
                    ndjson_lines.append(json.dumps({
                        'key': 'lfsFile',
                        'value': {
                            'path': f['path'],
                            'algo': 'sha256',
                            'oid': f['sha256'],
                            'size': f['size'],
                        },
                    }, ensure_ascii=False))
                else:
                    ndjson_lines.append(json.dumps({
                        'key': 'file',
                        'value': {
                            'content': base64.b64encode(f['bytes']).decode('ascii'),
                            'path': f['path'],
                            'encoding': 'base64',
                        },
                    }, ensure_ascii=False))

            commit_url = f"{ep}/api/{rtype}s/{rid}/commit/{quote(rev, safe='')}"
            ndjson_bytes = ('\n'.join(ndjson_lines) + '\n').encode('utf-8')
            cm_resp = await client.post(
                commit_url,
                headers=_hf_headers(commit_url, tok, {'Content-Type': 'application/x-ndjson'}),
                content=ndjson_bytes,
            )
            if cm_resp.status_code in (401, 403):
                raise PermissionError('HuggingFace Commit 鉴权被拒绝，请检查 HF Token 是否具备写权限')
            if cm_resp.status_code >= 400:
                detail = _extract_hf_error_detail(cm_resp, tok)
                raise AdapterError(f'HuggingFace 提交失败（HTTP {cm_resp.status_code}）{f"：{detail}" if detail else ""}')

            try:
                cm_data = cm_resp.json()
            except Exception:
                cm_data = {}
            if not isinstance(cm_data, dict):
                cm_data = {}
    except httpx.HTTPError as exc:
        raise AdapterError(f'上传至 HuggingFace 网络请求异常：{scrub_secrets(str(exc), tok)}') from None

    web_prefix = 'datasets/' if rtype == 'dataset' else ''
    repo_url = f'{ep}/{web_prefix}{rid}'
    commit_oid = str(cm_data.get('commitOid') or '').strip()
    commit_link = str(cm_data.get('commitUrl') or (f'{repo_url}/commit/{commit_oid}' if commit_oid else repo_url)).strip()

    return {
        'ok': True,
        'repo_id': rid,
        'repo_type': rtype,
        'revision': rev,
        'repo_url': repo_url,
        'commit_oid': commit_oid,
        'commit_url': commit_link,
        'commit_message': summary,
        'files': [
            {
                'path': f['path'],
                'size_bytes': f['size'],
                'sha256': f['sha256'],
                'upload_mode': f['mode'],
                'url': f"{repo_url}/blob/{quote(rev, safe='')}/{f['path']}",
            }
            for f in active_files
        ],
    }


def _ensure_within_gallery_root(local_path: Path, gallery_obj) -> Path:
    resolved = local_path.resolve()
    root_attr = getattr(gallery_obj, 'root', None)
    if root_attr is not None:
        gallery_root = Path(root_attr).resolve()
        if not resolved.is_relative_to(gallery_root):
            raise PermissionError('拒绝读取图库受控目录以外的文件')
    return resolved


def create_huggingface_router(
    *,
    get_db: Callable,
    get_drive: Callable,
    get_settings: Callable,
    get_downloader: Callable,
    get_gallery: Callable,
    client_factory_getter: Callable | None = None,
) -> APIRouter:
    """Create FastAPI APIRouter for /api/huggingface/{search,resolve,pull,upload}."""
    router = APIRouter()

    def _client_factory():
        if callable(client_factory_getter):
            return client_factory_getter()
        return None

    @router.get('/api/huggingface/search')
    async def hf_search(
        q: str = '',
        task: str = '',
        tags: str = '',
        library: str = '',
        author: str = '',
        sort: str = 'downloads',
        limit: int = 10,
        use_hf_mirror: bool | None = None,
    ):
        eff = get_effective_tokens(get_drive(), get_settings())
        mirror = eff['use_hf_mirror'] if use_hf_mirror is None else bool(use_hf_mirror)
        try:
            return await search_huggingface_models(
                q=q,
                task=task,
                tags=tags,
                library=library,
                author=author,
                sort=sort,
                limit=limit,
                hf_token=eff['hf_token'],
                use_hf_mirror=mirror,
                client_factory=_client_factory(),
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        except AdapterError as exc:
            raise HTTPException(502, str(exc)) from None

    @router.post('/api/huggingface/resolve')
    async def hf_resolve(request: Request):
        body = await read_json_dict(request)
        db = get_db()
        eff = get_effective_tokens(get_drive(), get_settings())
        mirror = eff['use_hf_mirror'] if body.get('use_hf_mirror') is None else bool(body.get('use_hf_mirror'))
        raw_source = body.get('input') if body.get('input') not in (None, '') else (body.get('source') or body.get('repo_id'))
        try:
            resolved = await resolve_huggingface_repo(
                raw_input=raw_source,
                revision=str(body.get('revision') or ''),
                repo_type=str(body.get('repo_type') or 'model'),
                repo_path=str(body.get('repo_path') or ''),
                hf_token=eff['hf_token'],
                use_hf_mirror=mirror,
                hf_endpoint=body.get('hf_endpoint'),
                installed_models=db.list('models') if db else [],
                client_factory=_client_factory(),
            )
            return {'ok': True, 'repo': resolved}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        except AdapterError as exc:
            raise HTTPException(502, str(exc)) from None

    @router.post('/api/huggingface/pull')
    async def hf_pull(request: Request):
        from .model_downloader import _normalize_kind, _validate_filename

        body = await read_json_dict(request)
        db = get_db()
        eff = get_effective_tokens(get_drive(), get_settings())
        mirror = eff['use_hf_mirror'] if body.get('use_hf_mirror') is None else bool(body.get('use_hf_mirror'))
        raw_source = (
            body.get('input')
            if body.get('input') not in (None, '')
            else (body.get('source') or body.get('repo_id') or body.get('url'))
        )

        try:
            resolved = await resolve_huggingface_repo(
                raw_input=raw_source,
                revision=str(body.get('revision') or ''),
                repo_type=str(body.get('repo_type') or 'model'),
                repo_path=str(body.get('repo_path') or ''),
                hf_token=eff['hf_token'],
                use_hf_mirror=mirror,
                hf_endpoint=body.get('hf_endpoint'),
                installed_models=db.list('models') if db else [],
                client_factory=_client_factory(),
            )
            chosen = select_hf_file_for_pull(resolved, str(body.get('repo_path') or ''))
            kind = _normalize_kind(body.get('kind') or chosen['recommended_kind'])
            filename = _validate_filename(str(body.get('filename') or chosen['filename']).strip())

            spec = {
                'catalog_id': '',
                'name': str(body.get('name') or f"{resolved['repo_id']} · {filename}").strip(),
                'filename': filename,
                'fallback_name': chosen['filename'],
                'kind': kind,
                'family': str(body.get('family') or '').strip(),
                'notes': str(body.get('notes') or f"HuggingFace {resolved['repo_id']}@{resolved['revision']}:{chosen['repo_path']}").strip(),
                'source_type': 'huggingface',
                'url': chosen['download_url'],
                'mode': str(body.get('mode') or 'auto'),
                'also_cache_gpu': bool(body.get('also_cache_gpu', False)),
                'skip_existing': bool(body.get('skip_existing', True)),
                'sha256': str(body.get('sha256') or chosen.get('sha256') or '').strip().lower(),
                'approx_gb': float(chosen.get('approx_gb') or 0.0),
                'tags': list(resolved.get('tags') or [])[:10],
            }
            downloader = get_downloader()
            job = downloader._enqueue_spec(spec, hf_token=eff['hf_token'])
            resolved_summary = {
                'repo_id': resolved['repo_id'],
                'repo_type': resolved['repo_type'],
                'revision': resolved['revision'],
                'repo_path': chosen['repo_path'],
                'filename': filename,
                'kind': kind,
                'size_bytes': chosen['size_bytes'],
                'approx_gb': chosen['approx_gb'],
                'sha256': spec['sha256'],
                'download_url': chosen['download_url'],
                'endpoint': resolved['endpoint'],
            }
            return {'ok': True, 'resolved': resolved_summary, 'job': job}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        except AdapterError as exc:
            if 'Google Drive' in str(exc) or '尚未配置' in str(exc):
                return coded_error(400, str(exc), 'drive_not_configured')
            status_code = 400 if ('不支持' in str(exc) or '无效' in str(exc)) else 502
            raise HTTPException(status_code, str(exc)) from None

    @router.post('/api/huggingface/upload')
    async def hf_upload(request: Request):
        body = await read_json_dict(request)
        try:
            ensure_no_host_path_fields(body)
        except PermissionError as exc:
            return coded_error(400, str(exc), 'forbidden_local_path')

        eff = get_effective_tokens(get_drive(), get_settings())
        if not eff['hf_token']:
            return coded_error(
                400,
                '尚未配置 HuggingFace Token，请先在「设置」中配置具备写权限的 HF Token',
                'hf_token_missing',
            )

        raw_gal_id = body.get('gallery_id')
        raw_book_id = body.get('manga_book_id') if body.get('manga_book_id') not in (None, '') else body.get('book_id')
        has_gal = raw_gal_id not in (None, '')
        has_book = raw_book_id not in (None, '')
        if has_gal == has_book:
            raise HTTPException(400, '请提供且仅提供一个受控资产标识：gallery_id（图库作品）或 manga_book_id（漫画册）')

        db = get_db()
        gallery = get_gallery()
        if db is None or gallery is None:
            raise HTTPException(503, '图库服务尚未就绪')

        try:
            repo_id = validate_hf_repo_id(body.get('repo_id'))
            repo_type = validate_hf_repo_type(body.get('repo_type'), default='dataset')
            revision = validate_hf_revision(body.get('revision'), default='main')
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

        include_metadata = bool(body.get('include_metadata', False))
        include_readme = bool(body.get('include_readme', False))
        upload_files: list[dict] = []
        asset_kind = 'gallery'
        asset_id = ''

        if has_gal:
            try:
                asset_id = validate_controlled_id(raw_gal_id, 'gallery_id')
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from None
            row = db.get('gallery', asset_id)
            if not row:
                raise HTTPException(404, '图库作品不存在')
            try:
                local_file = await gallery.ensure_local_file(row)
                safe_file = _ensure_within_gallery_root(local_file, gallery)
                content = await asyncio.to_thread(safe_file.read_bytes)
            except FileNotFoundError:
                raise HTTPException(404, '作品原文件不可用') from None
            except PermissionError as exc:
                return coded_error(400, str(exc), 'forbidden_local_path')

            default_fn = PurePosixPath(str(row.get('filename') or safe_file.name)).name
            try:
                target_path = normalize_upload_path_in_repo(body.get('path_in_repo'), default_fn)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from None

            upload_files.append({'path': target_path, 'bytes': content})
            sidecar = _build_gallery_sidecar_metadata(row)
            if include_metadata:
                p_obj = PurePosixPath(target_path)
                meta_rel = str(p_obj.with_suffix('.json')) if p_obj.suffix.lower() != '.json' else f'{target_path}.meta.json'
                upload_files.append({
                    'path': meta_rel,
                    'bytes': (json.dumps(sidecar, ensure_ascii=False, indent=2) + '\n').encode('utf-8'),
                })
            if include_readme:
                readme_text = _build_hf_readme(
                    repo_id=repo_id,
                    repo_type=repo_type,
                    title=str(row.get('project') or default_fn),
                    target_path=target_path,
                    tags=list(row.get('tags') or []),
                    meta=sidecar,
                )
                upload_files.append({'path': 'README.md', 'bytes': readme_text.encode('utf-8')})
        else:
            asset_kind = 'manga_book'
            try:
                asset_id = validate_controlled_id(raw_book_id, 'manga_book_id')
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from None
            book = db.get('manga_books', asset_id)
            if not book:
                raise HTTPException(404, '漫画册不存在')
            hydrated = hydrate_manga_book(book, db=db, include_pages=True)
            allow_incomplete = bool(body.get('allow_incomplete', False))
            if not allow_incomplete and (hydrated['missing_slots'] or hydrated['issues']):
                raise HTTPException(409, '刊物有缺页或页序异常，请核对后再上传（或显式设置 allow_incomplete=true）')
            try:
                cbz_bytes = await export_manga_book_cbz(book, db=db, gallery=gallery)
            except FileNotFoundError:
                raise HTTPException(404, '漫画册页面原图不可用') from None
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from None

            slug = re.sub(r'[^A-Za-z0-9._-]+', '_', hydrated['title']).strip('_') or asset_id
            default_fn = f'{slug}.cbz'
            try:
                target_path = normalize_upload_path_in_repo(body.get('path_in_repo'), default_fn)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from None

            upload_files.append({'path': target_path, 'bytes': cbz_bytes})
            book_meta = {
                'book_id': hydrated['id'],
                'title': hydrated['title'],
                'series': hydrated['series'],
                'chapter_label': hydrated['chapter_label'],
                'author': hydrated['author'],
                'kind': hydrated['kind'],
                'reading_mode': hydrated['reading_mode'],
                'page_count': hydrated['page_count'],
                'tags': hydrated['tags'],
            }
            if include_metadata:
                p_obj = PurePosixPath(target_path)
                meta_rel = str(p_obj.with_suffix('.json'))
                upload_files.append({
                    'path': meta_rel,
                    'bytes': (json.dumps(book_meta, ensure_ascii=False, indent=2) + '\n').encode('utf-8'),
                })
            if include_readme:
                readme_text = _build_hf_readme(
                    repo_id=repo_id,
                    repo_type=repo_type,
                    title=hydrated['title'],
                    target_path=target_path,
                    summary=hydrated['summary'],
                    tags=[hydrated['kind'], *hydrated['tags']],
                    meta=book_meta,
                )
                upload_files.append({'path': 'README.md', 'bytes': readme_text.encode('utf-8')})

        try:
            result = await commit_files_to_huggingface(
                repo_id=repo_id,
                repo_type=repo_type,
                revision=revision,
                files=upload_files,
                hf_token=eff['hf_token'],
                create_repo=bool(body.get('create_repo', True)),
                private=bool(body.get('private', False)),
                commit_message=str(body.get('commit_message') or ''),
                commit_description=str(body.get('commit_description') or ''),
                client_factory=_client_factory(),
            )
            return {
                **result,
                'source_kind': asset_kind,
                'source_id': asset_id,
            }
        except LookupError as exc:
            return coded_error(400, str(exc), 'hf_token_missing')
        except PermissionError as exc:
            return coded_error(403, str(exc), 'hf_auth_failed')
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        except AdapterError as exc:
            raise HTTPException(502, str(exc)) from None

    return router
