"""Civitai REST API v1 integration, 0600 provider token storage, and flexible LoRA normalizer."""
from __future__ import annotations

import copy
import json
import math
import os
import re
import time
from pathlib import Path, PurePosixPath
from typing import Callable
from urllib.parse import parse_qs, unquote, urlsplit

import httpx
from fastapi import APIRouter, HTTPException, Request

from .drive import KINDS, MODEL_EXT
from .model_catalog import CATALOG_MODELS, CIVITAI_HOSTS
from .runtime import AdapterError, OAuth, ROOT, private_json

CIVITAI_API_BASE = 'https://civitai.com/api/v1'
CIVITAI_DOWNLOAD_BASE = 'https://civitai.com/api/download/models'
CIVITAI_USER_AGENT = 'Mozilla/5.0 (DrawingStudio/1.1.2; CivitaiIntegration)'

_CIVITAI_TYPE_TO_KIND = {
    'lora': 'loras',
    'locon': 'loras',
    'dora': 'loras',
    'lycoris': 'loras',
    'checkpoint': 'checkpoints',
    'checkpoint merge': 'checkpoints',
    'textualinversion': 'embeddings',
    'textual inversion': 'embeddings',
    'embedding': 'embeddings',
    'vae': 'vae',
    'upscaler': 'upscale_models',
    'controlnet': 'controlnet',
    'unet': 'diffusion_models',
    'diffusionmodel': 'diffusion_models',
    'diffusion_models': 'diffusion_models',
}

_PROMPT_LORA_TAG_RE = re.compile(r'<lora:([^<>]+)>', re.IGNORECASE)


def mask_token_preview(token: str | None) -> str:
    """Return a masked token preview like 'civi...9a2f', never exposing raw credentials."""
    raw = str(token or '').strip()
    if not raw:
        return ''
    if len(raw) <= 8:
        if len(raw) >= 5:
            return f'{raw[:2]}...{raw[-1:]}'
        return '***'
    return f'{raw[:4]}...{raw[-4:]}'


def resolve_integrations_path(drive_obj=None, settings_fn: Callable | None = None) -> Path:
    """Resolve <drive.oauth._base_path().parent>/integrations.json consistently."""
    if drive_obj is not None and hasattr(drive_obj, 'oauth') and hasattr(drive_obj.oauth, '_base_path'):
        return Path(drive_obj.oauth._base_path()).parent / 'integrations.json'
    if callable(settings_fn):
        return OAuth(settings_fn, 'drive')._base_path().parent / 'integrations.json'
    env_drive = os.environ.get('DRAWING_DRIVE_CREDENTIALS', '').strip()
    if env_drive:
        return Path(env_drive).expanduser().parent / 'integrations.json'
    return ROOT / 'config' / 'private' / 'integrations.json'


def read_integrations_raw(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def get_effective_tokens(
    drive_obj=None,
    settings_fn: Callable | None = None,
    *,
    path: Path | None = None,
) -> dict:
    """Return effective Civitai & HuggingFace tokens (0600 file first, then env fallbacks)."""
    target = Path(path) if path is not None else resolve_integrations_path(drive_obj, settings_fn)
    saved = read_integrations_raw(target)

    saved_civitai = str(saved.get('civitai_token') or '').strip()
    env_civitai = (
        os.environ.get('CIVITAI_API_TOKEN')
        or os.environ.get('DRAWING_CIVITAI_TOKEN')
        or ''
    ).strip()
    civitai_token = saved_civitai or env_civitai

    saved_hf = str(saved.get('hf_token') or '').strip()
    env_hf = (
        os.environ.get('HF_TOKEN')
        or os.environ.get('DRAWING_HF_TOKEN')
        or ''
    ).strip()
    hf_token = saved_hf or env_hf

    if 'use_hf_mirror' in saved and saved.get('use_hf_mirror') is not None:
        use_hf_mirror = bool(saved.get('use_hf_mirror'))
    else:
        use_hf_mirror = os.environ.get('DRAWING_USE_HF_MIRROR', '').strip().lower() in {'1', 'true', 'yes'}

    updated_raw = saved.get('updated_at')
    try:
        updated_at = float(updated_raw) if updated_raw is not None else None
    except (TypeError, ValueError):
        updated_at = None

    return {
        'civitai_token': civitai_token,
        'hf_token': hf_token,
        'use_hf_mirror': use_hf_mirror,
        'updated_at': updated_at,
        'path': target,
    }


def get_integrations_status(
    drive_obj=None,
    settings_fn: Callable | None = None,
    *,
    path: Path | None = None,
) -> dict:
    """Return sanitized provider token configuration status (never raw tokens)."""
    eff = get_effective_tokens(drive_obj, settings_fn, path=path)
    hf_endpoint = 'https://hf-mirror.com' if eff['use_hf_mirror'] else 'https://huggingface.co'
    return {
        'civitai_configured': bool(eff['civitai_token']),
        'civitai_token_preview': mask_token_preview(eff['civitai_token']),
        'hf_configured': bool(eff['hf_token']),
        'hf_token_preview': mask_token_preview(eff['hf_token']),
        'use_hf_mirror': bool(eff['use_hf_mirror']),
        'hf_endpoint': hf_endpoint,
        'hf_endpoint_mode': 'mirror' if eff['use_hf_mirror'] else 'official',
        'updated_at': eff['updated_at'],
    }


def update_integrations_tokens(
    body: dict,
    drive_obj=None,
    settings_fn: Callable | None = None,
    *,
    path: Path | None = None,
) -> dict:
    """Persist provider tokens to 0600 integrations.json and return sanitized status."""
    if not isinstance(body, dict):
        raise ValueError('请求体必须是 JSON 对象')
    target = Path(path) if path is not None else resolve_integrations_path(drive_obj, settings_fn)
    saved = read_integrations_raw(target)

    civitai_token = str(saved.get('civitai_token') or '').strip()
    hf_token = str(saved.get('hf_token') or '').strip()
    use_hf_mirror = bool(saved.get('use_hf_mirror', False))

    if bool(body.get('clear_civitai')):
        civitai_token = ''
    elif 'civitai_token' in body and body.get('civitai_token') is not None:
        val = str(body['civitai_token']).strip()
        if val:
            civitai_token = val

    if bool(body.get('clear_hf')):
        hf_token = ''
    elif 'hf_token' in body and body.get('hf_token') is not None:
        val = str(body['hf_token']).strip()
        if val:
            hf_token = val

    if 'use_hf_mirror' in body and body.get('use_hf_mirror') is not None:
        use_hf_mirror = bool(body['use_hf_mirror'])

    now_ts = time.time()
    payload = {
        'civitai_token': civitai_token,
        'hf_token': hf_token,
        'use_hf_mirror': use_hf_mirror,
        'updated_at': now_ts,
    }
    private_json(target, payload)
    return get_integrations_status(drive_obj, settings_fn, path=target)


def map_civitai_type(civitai_type: str | None) -> str:
    """Map Civitai model type string to Drawing Studio Drive model kind."""
    low = str(civitai_type or '').strip().lower()
    if not low:
        return 'loras'
    if low in _CIVITAI_TYPE_TO_KIND:
        return _CIVITAI_TYPE_TO_KIND[low]
    if 'lora' in low or 'locon' in low or 'dora' in low or 'lycoris' in low:
        return 'loras'
    if 'checkpoint' in low:
        return 'checkpoints'
    if 'textual' in low or 'embed' in low:
        return 'embeddings'
    if 'upscal' in low:
        return 'upscale_models'
    if 'controlnet' in low:
        return 'controlnet'
    if 'vae' in low:
        return 'vae'
    return 'loras'


def map_civitai_base_model(base_model: str | None) -> str:
    """Map Civitai baseModel string to Drawing Studio family slug."""
    raw = str(base_model or '').strip()
    if not raw:
        return ''
    low = raw.lower()
    if 'illustrious' in low or 'noobai' in low:
        return 'illustrious'
    if 'anima' in low:
        return 'anima'
    if 'moss' in low:
        return 'moss'
    if 'flux' in low:
        return 'flux'
    if 'pony' in low:
        return 'pony'
    if 'sdxl' in low:
        return 'sdxl'
    if 'sd 1.5' in low or 'sd1.5' in low or low == 'sd15':
        return 'sd15'
    return re.sub(r'[^a-z0-9]+', '-', low).strip('-')


def normalize_trigger_words(raw) -> list[str]:
    """Normalize trigger_words / trainedWords from list or comma-separated string."""
    if raw is None:
        return []
    items: list[str] = []
    if isinstance(raw, str):
        parts = [p.strip() for p in re.split(r'[,，;；]+', raw)]
        items.extend(p for p in parts if p)
    elif isinstance(raw, (list, tuple, set)):
        for entry in raw:
            if entry is None:
                continue
            s = str(entry).strip()
            if not s:
                continue
            items.append(s)
    else:
        s = str(raw).strip()
        if s:
            items.append(s)
    deduped: list[str] = []
    seen: set[str] = set()
    for w in items:
        key = w.lower()
        if key not in seen:
            seen.add(key)
            deduped.append(w)
    return deduped


def sanitize_civitai_filename(
    raw_name: str | None,
    *,
    version_id: int | str | None = None,
    default_ext: str = '.safetensors',
) -> str:
    """Sanitize a Civitai filename into a safe single basename with a supported MODEL_EXT."""
    cleaned = unquote(str(raw_name or '').strip())
    cleaned = PurePosixPath(cleaned.replace('\\', '/')).name
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', '_', cleaned).strip(' .')
    if '..' in cleaned:
        cleaned = cleaned.replace('..', '_')
    ext = PurePosixPath(cleaned).suffix.lower()
    if not cleaned:
        vid_part = str(version_id or 'unknown')
        return f'civitai_model_{vid_part}{default_ext}'
    if ext not in MODEL_EXT:
        stem = PurePosixPath(cleaned).stem if ext else cleaned
        stem = stem.strip(' ._') or f'civitai_model_{version_id or "unknown"}'
        return f'{stem}{default_ext}'
    return cleaned


def parse_civitai_input(raw) -> dict:
    """Universal Civitai input parser accepting URLs, download endpoints, AIR URNs, and numeric IDs."""
    text = str(raw if raw is not None else '').strip()
    if not text:
        raise ValueError('请输入有效的 Civitai 链接、AIR 标识或模型 ID')

    # 1. Plain numeric ID -> treated as model_id with automatic fallback to version_id on 404
    if text.isdigit():
        num = int(text)
        if num <= 0:
            raise ValueError('Civitai ID 必须为正整数')
        return {
            'model_id': num,
            'version_id': None,
            'ambiguous_id': num,
            'kind_hint': None,
            'family_hint': None,
        }

    # 2. Explicit version:<id>
    m_ver = re.fullmatch(r'(?:version|modelversionid|ver|v)\s*[:=]\s*(\d+)', text, re.IGNORECASE)
    if m_ver:
        vid = int(m_ver.group(1))
        if vid <= 0:
            raise ValueError('Civitai version_id 必须为正整数')
        return {
            'model_id': None,
            'version_id': vid,
            'ambiguous_id': None,
            'kind_hint': None,
            'family_hint': None,
        }

    # 3. Explicit model:<id> or <model_id>@<version_id>
    m_pair = re.fullmatch(r'(?:model\s*[:=]\s*)?(\d+)@(\d+)', text, re.IGNORECASE)
    if m_pair:
        return {
            'model_id': int(m_pair.group(1)),
            'version_id': int(m_pair.group(2)),
            'ambiguous_id': None,
            'kind_hint': None,
            'family_hint': None,
        }
    m_mod = re.fullmatch(r'model\s*[:=]\s*(\d+)', text, re.IGNORECASE)
    if m_mod:
        return {
            'model_id': int(m_mod.group(1)),
            'version_id': None,
            'ambiguous_id': None,
            'kind_hint': None,
            'family_hint': None,
        }

    # 4. AIR URN: urn:air:sdxl:lora:civitai:2543841@3415950 or urn:air:sdxl:lora:civitai:2543841
    m_air = re.fullmatch(
        r'urn:air:(?:([^:]+):([^:]+):)?civitai:(\d+)?(?:@(\d+))?',
        text,
        re.IGNORECASE,
    )
    if m_air and (m_air.group(3) or m_air.group(4)):
        eco, ctype, mid_s, vid_s = m_air.group(1), m_air.group(2), m_air.group(3), m_air.group(4)
        return {
            'model_id': int(mid_s) if mid_s else None,
            'version_id': int(vid_s) if vid_s else None,
            'ambiguous_id': None,
            'kind_hint': map_civitai_type(ctype) if ctype else None,
            'family_hint': map_civitai_base_model(eco) if eco else None,
        }

    # 5. Short Civitai URN: civitai:2543841@3415950 or civitai:2543841 or civitai:@3415950
    m_civ = re.fullmatch(r'civitai:(\d+)?(?:@(\d+))?', text, re.IGNORECASE)
    if m_civ and (m_civ.group(1) or m_civ.group(2)):
        mid_s, vid_s = m_civ.group(1), m_civ.group(2)
        if mid_s and vid_s:
            return {
                'model_id': int(mid_s),
                'version_id': int(vid_s),
                'ambiguous_id': None,
                'kind_hint': None,
                'family_hint': None,
            }
        if vid_s:
            return {
                'model_id': None,
                'version_id': int(vid_s),
                'ambiguous_id': None,
                'kind_hint': None,
                'family_hint': None,
            }
        num = int(mid_s)
        return {
            'model_id': num,
            'version_id': None,
            'ambiguous_id': num,
            'kind_hint': None,
            'family_hint': None,
        }

    # 6. Civitai URLs (with or without https:// prefix)
    url_candidate = text
    if url_candidate.lower().startswith(('civitai.com/', 'www.civitai.com/', 'civitai.green/', 'civitai.red/', 'www.civitai.red/')):
        url_candidate = 'https://' + url_candidate
    parsed = urlsplit(url_candidate)
    host = (parsed.hostname or '').lower()
    if parsed.scheme.lower() in {'http', 'https'} and host in CIVITAI_HOSTS:
        qs = parse_qs(parsed.query)
        q_vid = next((int(v) for v in (qs.get('modelVersionId') or []) if str(v).isdigit()), None)

        m_dl = re.match(r'^/api/download/models/(\d+)/?$', parsed.path)
        if m_dl:
            return {
                'model_id': None,
                'version_id': int(m_dl.group(1)),
                'ambiguous_id': None,
                'kind_hint': None,
                'family_hint': None,
            }

        m_api_ver = re.match(r'^/api/v1/model-versions/(\d+)/?$', parsed.path)
        if m_api_ver:
            return {
                'model_id': None,
                'version_id': int(m_api_ver.group(1)),
                'ambiguous_id': None,
                'kind_hint': None,
                'family_hint': None,
            }

        m_api_mod = re.match(r'^/api/v1/models/(\d+)/?$', parsed.path)
        if m_api_mod:
            return {
                'model_id': int(m_api_mod.group(1)),
                'version_id': q_vid,
                'ambiguous_id': None,
                'kind_hint': None,
                'family_hint': None,
            }

        m_page = re.match(r'^/models/(\d+)(?:/[^/?#]*)?/?$', parsed.path)
        if m_page:
            return {
                'model_id': int(m_page.group(1)),
                'version_id': q_vid,
                'ambiguous_id': None,
                'kind_hint': None,
                'family_hint': None,
            }

        if q_vid is not None:
            return {
                'model_id': None,
                'version_id': q_vid,
                'ambiguous_id': None,
                'kind_hint': None,
                'family_hint': None,
            }

    raise ValueError(f'无法识别的 Civitai 链接或标识：{text}')


def _select_primary_weight_file(files: list[dict] | None) -> dict:
    candidates = [f for f in (files or []) if isinstance(f, dict)]
    if not candidates:
        return {}

    def _score(f: dict) -> tuple[int, int, int, float]:
        name = str(f.get('name') or '').strip()
        ext = PurePosixPath(name).suffix.lower()
        ftype = str(f.get('type') or '').strip().lower()
        is_training_or_archive = ftype in {'training data', 'archive', 'config'}
        is_model_ext = ext in MODEL_EXT and not is_training_or_archive
        is_safetensors = ext == '.safetensors' and not is_training_or_archive
        is_primary = bool(f.get('primary'))
        size_kb = float(f.get('sizeKB') or 0.0)
        return (
            1 if is_model_ext else 0,
            1 if (is_primary and is_model_ext) else 0,
            1 if is_safetensors else 0,
            size_kb,
        )

    ranked = sorted(candidates, key=_score, reverse=True)
    return ranked[0]


def _extract_recommended_weight(version: dict) -> float:
    settings_obj = version.get('settings')
    if isinstance(settings_obj, dict):
        for key in ('strength', 'recommendedWeight', 'weight'):
            val = settings_obj.get(key)
            if val is not None and not isinstance(val, bool):
                try:
                    num = float(val)
                    if math.isfinite(num) and -4.0 <= num <= 4.0:
                        return round(num, 2)
                except (TypeError, ValueError):
                    pass
        lo = settings_obj.get('minStrength')
        hi = settings_obj.get('maxStrength')
        if lo is not None and hi is not None:
            try:
                lo_f, hi_f = float(lo), float(hi)
                if math.isfinite(lo_f) and math.isfinite(hi_f):
                    return round((lo_f + hi_f) / 2.0, 2)
            except (TypeError, ValueError):
                pass
    return 0.8


def _extract_preview_url(images: list[dict] | None) -> str:
    imgs = [img for img in (images or []) if isinstance(img, dict) and str(img.get('url') or '').strip()]
    if not imgs:
        return ''
    # Prefer static image over video preview if available, else first URL
    for img in imgs:
        if str(img.get('type') or 'image').lower() != 'video':
            return str(img['url']).strip()
    return str(imgs[0]['url']).strip()


def _build_installed_index(installed_models: list[dict] | None) -> dict:
    by_vid: dict[str, dict] = {}
    by_sha: dict[str, dict] = {}
    by_filename: dict[str, dict] = {}

    # Map known catalog Civitai version IDs to their canonical filenames
    catalog_vid_by_fn: dict[str, str] = {}
    for cat in CATALOG_MODELS:
        m = re.search(r'/api/download/models/(\d+)', str(cat.get('url') or ''))
        if m and cat.get('filename'):
            catalog_vid_by_fn[str(cat['filename']).lower()] = m.group(1)

    for row in (installed_models or []):
        if not isinstance(row, dict):
            continue
        if not (row.get('drive_file_id') or row.get('file_id') or row.get('id')):
            continue
        vid = row.get('civitai_version_id')
        if vid is not None and str(vid).strip():
            by_vid.setdefault(str(vid).strip(), row)
        sha = str(row.get('sha256') or '').strip().lower()
        if sha:
            by_sha.setdefault(sha, row)
        for key in ('filename', 'name'):
            fn = str(row.get(key) or '').strip()
            if fn:
                base = PurePosixPath(fn.replace('\\', '/')).name.lower()
                by_filename.setdefault(base, row)
                cat_vid = catalog_vid_by_fn.get(base)
                if cat_vid and not vid:
                    by_vid.setdefault(cat_vid, row)

    return {'by_vid': by_vid, 'by_sha': by_sha, 'by_filename': by_filename}


def _match_installed_version(
    installed_idx: dict,
    *,
    version_id: int | None,
    sha256: str,
    filename: str,
) -> dict | None:
    if sha256:
        hit = installed_idx['by_sha'].get(sha256.lower())
        if hit:
            return hit
    candidates = []
    if version_id is not None:
        candidates.append(installed_idx['by_vid'].get(str(version_id)))
        candidates.append(installed_idx['by_filename'].get(f'civitai_model_{version_id}.safetensors'))
    if filename:
        candidates.append(installed_idx['by_filename'].get(filename.lower()))
    for row in candidates:
        if not row:
            continue
        vid = str(row.get('civitai_version_id') or '').strip()
        digest = str(row.get('sha256') or '').lower().strip()
        if version_id is not None and vid and vid != str(version_id):
            continue
        if sha256 and digest and digest != sha256.lower():
            continue
        return row
    return None


def normalize_civitai_version(
    raw_version: dict,
    *,
    model_id: int | None = None,
    installed_idx: dict | None = None,
    family_hint: str | None = None,
) -> dict:
    vid_raw = raw_version.get('id')
    vid = int(vid_raw) if str(vid_raw or '').isdigit() else 0
    mid_raw = model_id if model_id is not None else raw_version.get('modelId')
    mid = int(mid_raw) if str(mid_raw or '').isdigit() else None

    primary = _select_primary_weight_file(raw_version.get('files'))
    default_ext = '.safetensors'
    raw_fn = str(primary.get('name') or '').strip()
    filename = sanitize_civitai_filename(raw_fn, version_id=vid, default_ext=default_ext)

    if primary.get('sizeBytes') is not None:
        size_bytes = int(primary['sizeBytes'])
    elif primary.get('sizeKB') is not None:
        size_bytes = int(round(float(primary['sizeKB']) * 1024))
    else:
        size_bytes = 0

    hashes = primary.get('hashes') if isinstance(primary.get('hashes'), dict) else {}
    sha256 = str(hashes.get('SHA256') or hashes.get('sha256') or '').strip().lower()

    download_url = (
        str(primary.get('downloadUrl') or '').strip()
        or str(raw_version.get('downloadUrl') or '').strip()
        or (f'{CIVITAI_DOWNLOAD_BASE}/{vid}' if vid else '')
    )

    base_model = str(raw_version.get('baseModel') or '').strip()
    family = map_civitai_base_model(base_model) or (family_hint or '')
    trained_words = normalize_trigger_words(raw_version.get('trainedWords'))
    preview_url = _extract_preview_url(raw_version.get('images'))
    recommended_weight = _extract_recommended_weight(raw_version)

    idx = installed_idx or {'by_vid': {}, 'by_sha': {}, 'by_filename': {}}
    existing = _match_installed_version(idx, version_id=vid or None, sha256=sha256, filename=filename)

    return {
        'version_id': vid,
        'model_id': mid,
        'name': str(raw_version.get('name') or f'v{vid}').strip(),
        'base_model': base_model,
        'family': family,
        'trained_words': trained_words,
        'trigger_words': list(trained_words),
        'filename': filename,
        'size_bytes': size_bytes,
        'sha256': sha256,
        'download_url': download_url,
        'preview_url': preview_url,
        'recommended_weight': recommended_weight,
        'already_in_drive': bool(existing),
        'existing_model_id': existing.get('id') if existing else None,
    }


def coerce_optional_int(value):
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip()
    if text.isdigit():
        return int(text)
    return value or None


def _normalize_civitai_stats(raw_stats) -> dict:
    src = raw_stats if isinstance(raw_stats, dict) else {}
    rating_val = 0.0
    if 'rating' in src:
        try:
            rating_val = round(float(src.get('rating') or 0.0), 2)
        except (TypeError, ValueError):
            rating_val = 0.0
    return {
        'downloadCount': int(src.get('downloadCount') or 0),
        'rating': rating_val,
        'thumbsUpCount': int(src.get('thumbsUpCount') or 0),
    }


def merge_civitai_model_metadata(existing: dict | None, patch: dict | None) -> dict:
    """Merge Civitai / LoRA optional metadata fields cleanly without clobbering existing values."""
    old = existing or {}
    new = patch or {}
    out: dict = {}
    merged_tags = list(dict.fromkeys([*(old.get('tags') or []), *(new.get('tags') or [])]))
    if merged_tags:
        out['tags'] = merged_tags
    for int_field in ('civitai_model_id', 'civitai_version_id'):
        if new.get(int_field) is not None or old.get(int_field) is not None:
            out[int_field] = new[int_field] if new.get(int_field) is not None else old.get(int_field)
    if new.get('civitai_url') or old.get('civitai_url'):
        out['civitai_url'] = new.get('civitai_url') or old.get('civitai_url') or ''
    if new.get('preview_url') or old.get('preview_url'):
        out['preview_url'] = new.get('preview_url') or old.get('preview_url') or ''
        if not old.get('cover'):
            out['cover'] = out['preview_url']
    if new.get('trigger_words') or old.get('trigger_words'):
        out['trigger_words'] = list(new.get('trigger_words') or old.get('trigger_words') or [])
    if new.get('recommended_weight') is not None or old.get('recommended_weight') is not None:
        out['recommended_weight'] = (
            new['recommended_weight'] if new.get('recommended_weight') is not None else old.get('recommended_weight')
        )
    return out


def build_civitai_download_spec(resolved_model: dict, body: dict | None = None, *, kind: str = 'loras') -> dict:
    """Build a canonical DriveModelDownloader spec dict from a resolved Civitai model + request overrides."""
    opts = body if isinstance(body, dict) else {}
    ver = resolved_model['selected_version']
    raw_fn = str(opts.get('filename') or '').strip()
    default_ext = PurePosixPath(ver['filename']).suffix.lower() or '.safetensors'
    if default_ext not in MODEL_EXT:
        default_ext = '.safetensors'
    filename = sanitize_civitai_filename(
        raw_fn or ver['filename'],
        version_id=ver['version_id'],
        default_ext=default_ext,
    )
    family = str(opts.get('family') if opts.get('family') not in (None, '') else (ver.get('family') or '')).strip()
    if 'trigger_words' in opts and opts.get('trigger_words') is not None:
        trigger_words = normalize_trigger_words(opts.get('trigger_words'))
    else:
        trigger_words = list(ver.get('trained_words') or [])
    if opts.get('recommended_weight') not in (None, ''):
        rec_weight = float(opts['recommended_weight'])
        if not math.isfinite(rec_weight):
            raise ValueError('recommended_weight 须为有效数字')
    else:
        rec_weight = float(ver.get('recommended_weight', 0.8))

    mid = resolved_model.get('model_id') or None
    vid = ver['version_id']
    civitai_url = (
        f'https://civitai.com/models/{mid}?modelVersionId={vid}'
        if mid
        else f'{CIVITAI_DOWNLOAD_BASE}/{vid}'
    )
    preview_url = str(ver.get('preview_url') or resolved_model.get('preview_url') or '')
    tags = list(resolved_model.get('tags') or [])
    notes = str(
        opts.get('notes')
        or f"Civitai #{mid or vid} · {resolved_model.get('name', '')} ({ver.get('name', '')})"
    ).strip()
    approx_gb = round(float(ver.get('size_bytes') or 0) / (1024 ** 3), 4) if ver.get('size_bytes') else 0.0

    return {
        'catalog_id': '',
        'name': opts.get('name') or resolved_model.get('name') or filename,
        'filename': filename,
        'fallback_name': ver.get('filename') or '',
        'kind': kind,
        'family': family,
        'notes': notes,
        'source_type': 'civitai',
        'url': ver['download_url'],
        'mode': opts.get('mode') or 'auto',
        'also_cache_gpu': bool(opts.get('also_cache_gpu', True)),
        'skip_existing': bool(opts.get('skip_existing', True)),
        'sha256': opts.get('sha256') or ver.get('sha256') or '',
        'approx_gb': approx_gb,
        'civitai_model_id': mid,
        'civitai_version_id': vid,
        'civitai_url': civitai_url,
        'preview_url': preview_url,
        'trigger_words': trigger_words,
        'recommended_weight': rec_weight,
        'tags': tags,
    }


async def read_json_dict(request: Request, *, allow_empty: bool = False) -> dict:
    """Parse an incoming FastAPI Request JSON body and enforce dict structure (400 on failure)."""
    if allow_empty:
        raw = await request.body()
        if not raw:
            return {}
        try:
            body = json.loads(raw)
        except ValueError as exc:
            raise HTTPException(400, '请求体必须是有效的 JSON') from exc
    else:
        try:
            body = await request.json()
        except ValueError as exc:
            raise HTTPException(400, '请求体必须是有效的 JSON') from exc
    if not isinstance(body, dict):
        raise HTTPException(400, '请求体必须是 JSON 对象')
    return body


def normalize_civitai_model(
    raw_model: dict,
    *,
    installed_models: list[dict] | None = None,
    installed_idx: dict | None = None,
    kind_hint: str | None = None,
    family_hint: str | None = None,
) -> dict:
    idx = installed_idx or _build_installed_index(installed_models)
    mid_raw = raw_model.get('id')
    mid = int(mid_raw) if str(mid_raw or '').isdigit() else 0
    raw_type = str(raw_model.get('type') or '').strip() or 'LORA'
    kind = map_civitai_type(raw_type) if raw_model.get('type') else (kind_hint or 'loras')

    creator_obj = raw_model.get('creator')
    if isinstance(creator_obj, dict):
        creator = str(creator_obj.get('username') or '').strip()
    else:
        creator = str(creator_obj or '').strip()

    raw_tags = raw_model.get('tags') or []
    tags = []
    for t in raw_tags:
        if isinstance(t, dict):
            t_name = str(t.get('name') or '').strip()
        else:
            t_name = str(t or '').strip()
        if t_name:
            tags.append(t_name)

    stats = _normalize_civitai_stats(raw_model.get('stats'))

    versions = [
        normalize_civitai_version(v, model_id=mid or None, installed_idx=idx, family_hint=family_hint)
        for v in (raw_model.get('modelVersions') or [])
        if isinstance(v, dict)
    ]
    preview_url = next((v['preview_url'] for v in versions if v.get('preview_url')), '')

    return {
        'model_id': mid,
        'name': str(raw_model.get('name') or f'Civitai #{mid}').strip(),
        'type': raw_type,
        'kind': kind,
        'creator': creator,
        'tags': tags,
        'stats': stats,
        'nsfw': bool(raw_model.get('nsfw')),
        'civitai_url': f'https://civitai.com/models/{mid}' if mid else '',
        'preview_url': preview_url,
        'already_in_drive': any(v.get('already_in_drive') for v in versions),
        'versions': versions,
    }


def _civitai_headers(url: str, token: str = '') -> dict[str, str]:
    host = (urlsplit(url).hostname or '').lower()
    headers = {
        'User-Agent': CIVITAI_USER_AGENT,
        'Accept': 'application/json',
    }
    if token and host in {'civitai.com', 'www.civitai.com'}:
        headers['Authorization'] = f'Bearer {token.strip()}'
    return headers


async def _civitai_api_get(
    path: str,
    *,
    params: dict | list[tuple[str, str]] | None = None,
    civitai_token: str = '',
    client_factory: Callable | None = None,
) -> tuple[int, dict]:
    url = path if path.startswith('https://') else f'{CIVITAI_API_BASE}{path}'
    headers = _civitai_headers(url, civitai_token)
    factory = client_factory or (lambda: httpx.AsyncClient(timeout=httpx.Timeout(20.0, read=30.0)))
    try:
        async with factory() as client:
            resp = await client.get(url, params=params, headers=headers)
    except httpx.HTTPError as exc:
        raise AdapterError(f'连接 Civitai API 失败：{exc}') from None

    if resp.status_code == 404:
        return 404, {}
    if resp.status_code in (401, 403):
        if civitai_token:
            raise AdapterError(f'Civitai API 认证被拒绝（HTTP {resp.status_code}），请检查已配置的 Civitai API Key 是否有效')
        raise AdapterError(f'Civitai API 需要授权（HTTP {resp.status_code}），请在「设置」配置 Civitai API Key')
    if resp.status_code == 429:
        raise AdapterError('Civitai API 请求频率受限（HTTP 429），请稍后重试或配置 Civitai API Key')
    if resp.status_code >= 400:
        detail = ''
        try:
            err_json = resp.json()
            if isinstance(err_json, dict):
                detail = str(err_json.get('message') or err_json.get('error') or '')
        except Exception:
            detail = ''
        suffix = f'：{detail}' if detail else ''
        raise AdapterError(f'Civitai API 请求失败（HTTP {resp.status_code}）{suffix}')

    try:
        payload = resp.json()
    except ValueError as exc:
        raise AdapterError('Civitai API 返回了非 JSON 响应') from exc
    if not isinstance(payload, dict):
        raise AdapterError('Civitai API 响应结构异常')
    return resp.status_code, payload


async def search_civitai_models(
    *,
    q: str = '',
    types: str = 'LORA',
    base_model: str = '',
    sort: str = 'Highest Rated',
    nsfw: bool = False,
    limit: int = 12,
    page: int = 1,
    cursor: str = '',
    civitai_token: str = '',
    installed_models: list[dict] | None = None,
    client_factory: Callable | None = None,
) -> dict:
    """Search Civitai /api/v1/models and cross-check installed Google Drive models."""
    bounded_limit = max(1, min(50, int(limit or 12)))
    query_str = str(q or '').strip()
    cursor_str = str(cursor or '').strip()

    params: list[tuple[str, str]] = [
        ('limit', str(bounded_limit)),
        ('nsfw', 'true' if nsfw else 'false'),
    ]
    if sort and str(sort).strip():
        params.append(('sort', str(sort).strip()))

    type_aliases = {
        'lora': 'LORA',
        'loras': 'LORA',
        'locon': 'LoCon',
        'lycoris': 'LoCon',
        'dora': 'DoRA',
        'checkpoint': 'Checkpoint',
        'checkpoints': 'Checkpoint',
        'vae': 'VAE',
        'textualinversion': 'TextualInversion',
        'textual_inversion': 'TextualInversion',
        'textual inversion': 'TextualInversion',
        'embedding': 'TextualInversion',
        'embeddings': 'TextualInversion',
        'upscaler': 'Upscaler',
        'upscale': 'Upscaler',
        'upscale_models': 'Upscaler',
        'controlnet': 'Controlnet',
        'hypernetwork': 'Hypernetwork',
        'motionmodule': 'MotionModule',
        'poses': 'Poses',
        'wildcards': 'Wildcards',
        'other': 'Other',
    }
    raw_types = str(types or '').strip()
    if raw_types.lower() in {'all', '*'}:
        type_items: list[str] = []
    else:
        type_items = [
            type_aliases.get(t.strip().lower(), t.strip())
            for t in raw_types.split(',')
            if t.strip()
        ]
    for t in dict.fromkeys(type_items):
        params.append(('types', t))

    bm_items = [b.strip() for b in str(base_model or '').split(',') if b.strip()]
    for bm in bm_items:
        params.append(('baseModels', bm))

    # Civitai API forbids combining `page` with `query` search (uses cursor pagination for query search).
    if query_str:
        params.append(('query', query_str))
        if cursor_str:
            params.append(('cursor', cursor_str))
    else:
        if cursor_str:
            params.append(('cursor', cursor_str))
        else:
            params.append(('page', str(max(1, int(page or 1)))))

    status_code, raw = await _civitai_api_get(
        '/models',
        params=params,
        civitai_token=civitai_token,
        client_factory=client_factory,
    )
    if status_code == 404:
        return {'items': [], 'metadata': {}}

    installed_idx = _build_installed_index(installed_models)
    items = [
        normalize_civitai_model(entry, installed_idx=installed_idx)
        for entry in (raw.get('items') or [])
        if isinstance(entry, dict)
    ]
    metadata = raw.get('metadata') if isinstance(raw.get('metadata'), dict) else {}
    return {
        'items': items,
        'metadata': metadata,
    }


def _model_from_single_version_payload(
    raw_version: dict,
    *,
    installed_idx: dict,
    kind_hint: str | None = None,
    family_hint: str | None = None,
) -> dict:
    parent = raw_version.get('model') if isinstance(raw_version.get('model'), dict) else {}
    mid_raw = raw_version.get('modelId') or parent.get('id')
    mid = int(mid_raw) if str(mid_raw or '').isdigit() else 0
    raw_type = str(parent.get('type') or '').strip() or 'LORA'
    kind = map_civitai_type(raw_type) if parent.get('type') else (kind_hint or 'loras')
    ver = normalize_civitai_version(raw_version, model_id=mid or None, installed_idx=installed_idx, family_hint=family_hint)
    return {
        'model_id': mid,
        'name': str(parent.get('name') or raw_version.get('name') or f'Civitai Version #{ver["version_id"]}').strip(),
        'type': raw_type,
        'kind': kind,
        'creator': '',
        'tags': [],
        'stats': _normalize_civitai_stats(raw_version.get('stats')),
        'nsfw': bool(parent.get('nsfw') or raw_version.get('nsfw')),
        'civitai_url': f'https://civitai.com/models/{mid}?modelVersionId={ver["version_id"]}' if mid else ver['download_url'],
        'preview_url': ver['preview_url'],
        'already_in_drive': ver['already_in_drive'],
        'versions': [ver],
    }


async def resolve_civitai_target(
    *,
    raw_input: str | int | None = None,
    version_id: int | str | None = None,
    civitai_token: str = '',
    installed_models: list[dict] | None = None,
    client_factory: Callable | None = None,
) -> dict:
    """Resolve any Civitai URL/ID/AIR input (and optional version_id) to normalized model + selected version."""
    explicit_vid = None
    if version_id not in (None, ''):
        if isinstance(version_id, bool) or not str(version_id).strip().isdigit():
            raise ValueError('version_id 必须为正整数')
        explicit_vid = int(str(version_id).strip())
        if explicit_vid <= 0:
            raise ValueError('version_id 必须为正整数')

    if raw_input not in (None, ''):
        parsed = parse_civitai_input(raw_input)
    elif explicit_vid is not None:
        parsed = {
            'model_id': None,
            'version_id': explicit_vid,
            'ambiguous_id': None,
            'kind_hint': None,
            'family_hint': None,
        }
    else:
        raise ValueError('请提供 Civitai 链接、模型 ID 或 version_id')

    target_mid = parsed.get('model_id')
    target_vid = explicit_vid if explicit_vid is not None else parsed.get('version_id')
    ambiguous_id = parsed.get('ambiguous_id')
    kind_hint = parsed.get('kind_hint')
    family_hint = parsed.get('family_hint')

    installed_idx = _build_installed_index(installed_models)
    normalized_model = None

    if target_mid is not None:
        st, raw_mod = await _civitai_api_get(
            f'/models/{target_mid}',
            civitai_token=civitai_token,
            client_factory=client_factory,
        )
        if st == 200 and raw_mod:
            normalized_model = normalize_civitai_model(
                raw_mod,
                installed_idx=installed_idx,
                kind_hint=kind_hint,
                family_hint=family_hint,
            )
        elif st == 404 and ambiguous_id is not None and target_vid is None:
            # Plain numeric ID was actually a modelVersionId! Fallback to /model-versions/{id}.
            target_vid = ambiguous_id
            target_mid = None
        elif st == 404 and target_vid is not None:
            # Parent model 404'd, try version endpoint directly
            target_mid = None
        else:
            raise ValueError(f'未在 Civitai 找到模型 ID：{target_mid}')

    if normalized_model is None and target_vid is not None:
        st_v, raw_ver = await _civitai_api_get(
            f'/model-versions/{target_vid}',
            civitai_token=civitai_token,
            client_factory=client_factory,
        )
        if st_v == 404 or not raw_ver:
            label = f'ID {ambiguous_id}' if ambiguous_id else f'version_id {target_vid}'
            raise ValueError(f'未在 Civitai 找到对应的模型或版本（{label}）')

        parent_mid = raw_ver.get('modelId') or (raw_ver.get('model') or {}).get('id')
        if str(parent_mid or '').isdigit():
            try:
                st_m, raw_parent = await _civitai_api_get(
                    f'/models/{int(parent_mid)}',
                    civitai_token=civitai_token,
                    client_factory=client_factory,
                )
            except AdapterError:
                st_m, raw_parent = 0, {}
            if st_m == 200 and raw_parent:
                normalized_model = normalize_civitai_model(
                    raw_parent,
                    installed_idx=installed_idx,
                    kind_hint=kind_hint,
                    family_hint=family_hint,
                )
                if not any(v['version_id'] == int(target_vid) for v in normalized_model['versions']):
                    normalized_model['versions'].insert(
                        0,
                        normalize_civitai_version(
                            raw_ver,
                            model_id=normalized_model['model_id'] or None,
                            installed_idx=installed_idx,
                            family_hint=family_hint,
                        ),
                    )
        if normalized_model is None:
            normalized_model = _model_from_single_version_payload(
                raw_ver,
                installed_idx=installed_idx,
                kind_hint=kind_hint,
                family_hint=family_hint,
            )

    if not normalized_model or not normalized_model.get('versions'):
        raise ValueError('该 Civitai 模型没有任何可下载的版本')

    versions = normalized_model['versions']
    selected = None
    if target_vid is not None:
        selected = next((v for v in versions if v['version_id'] == target_vid), None)
        if selected is None:
            # Fetch exact requested version if not in top modelVersions list
            st_v, raw_ver = await _civitai_api_get(
                f'/model-versions/{target_vid}',
                civitai_token=civitai_token,
                client_factory=client_factory,
            )
            if st_v == 200 and raw_ver:
                selected = normalize_civitai_version(
                    raw_ver,
                    model_id=normalized_model['model_id'] or None,
                    installed_idx=installed_idx,
                    family_hint=family_hint,
                )
                versions.insert(0, selected)
            else:
                raise ValueError(f'模型 #{normalized_model["model_id"]} 下未找到版本 {target_vid}')
    else:
        selected = versions[0]

    return {
        **normalized_model,
        'selected_version_id': selected['version_id'],
        'selected_version': selected,
        'versions': versions,
    }


def format_lora_record(row: dict) -> dict:
    """Format a SQLite models row (kind in ('lora', 'loras')) into clean /api/loras metadata."""
    mid = coerce_optional_int(row.get('civitai_model_id'))
    vid = coerce_optional_int(row.get('civitai_version_id'))

    rec_w = row.get('recommended_weight')
    if rec_w not in (None, '') and not isinstance(rec_w, bool):
        try:
            weight_val = float(rec_w)
        except (TypeError, ValueError):
            weight_val = 0.8
    else:
        weight_val = 0.8

    return {
        'id': row['id'],
        'name': str(row.get('name') or row.get('filename') or row['id']),
        'filename': str(row.get('filename') or row.get('name') or row['id']),
        'family': str(row.get('family') or ''),
        'status': str(row.get('status') or 'drive'),
        'size': int(row.get('size') or 0),
        'trigger_words': normalize_trigger_words(row.get('trigger_words')),
        'recommended_weight': weight_val,
        'civitai_model_id': mid,
        'civitai_version_id': vid,
        'civitai_url': str(row.get('civitai_url') or ''),
        'preview_url': str(row.get('preview_url') or row.get('cover') or ''),
        'favorite': bool(row.get('favorite')),
        'tags': [str(t).strip() for t in (row.get('tags') or []) if str(t).strip()],
        'notes': str(row.get('notes') or ''),
    }


def list_loras_from_db(db, *, q: str = '', family: str = '', status: str = '') -> list[dict]:
    rows = [
        r for r in (db.list('models') or [])
        if isinstance(r, dict) and str(r.get('kind') or r.get('type') or '').lower() in {'lora', 'loras'}
    ]
    fam_q = str(family or '').strip().lower()
    if fam_q:
        rows = [r for r in rows if fam_q in str(r.get('family') or '').strip().lower()]
    st_q = str(status or '').strip().lower()
    if st_q:
        rows = [r for r in rows if str(r.get('status') or '').strip().lower() == st_q]
    out = [format_lora_record(r) for r in rows]
    text_q = str(q or '').strip().lower()
    if text_q:
        filtered = []
        for item in out:
            haystack = ' '.join([
                item['id'],
                item['name'],
                item['filename'],
                item['family'],
                item['notes'],
                ' '.join(item['trigger_words']),
                ' '.join(item['tags']),
                str(item['civitai_model_id'] or ''),
                str(item['civitai_version_id'] or ''),
            ]).lower()
            if text_q in haystack:
                filtered.append(item)
        out = filtered
    return out


def _find_lora_model_by_name(models: list[dict], ref: str) -> dict | None:
    target = str(ref or '').strip()
    if not target:
        return None
    target_low = target.lower()
    target_base = PurePosixPath(target.replace('\\', '/')).name.lower()
    target_stem = PurePosixPath(target_base).stem.lower()

    candidates: list[tuple[int, int, int, dict]] = []
    for m in models:
        if not isinstance(m, dict):
            continue
        is_lora = str(m.get('kind') or m.get('type') or '').lower() in {'lora', 'loras'}
        has_drive = bool(m.get('drive_file_id') or m.get('file_id'))
        fields = [str(m.get(k) or '').strip() for k in ('id', 'filename', 'name', 'comfy_name')]
        fields = [f for f in fields if f]
        if target in fields:
            candidates.append((3, 1 if is_lora else 0, 1 if has_drive else 0, m))
            continue
        low_fields = [f.lower() for f in fields]
        base_fields = [PurePosixPath(f.replace('\\', '/')).name.lower() for f in fields]
        if target_low in low_fields or target_base in base_fields:
            candidates.append((2, 1 if is_lora else 0, 1 if has_drive else 0, m))
            continue
        stem_fields = [PurePosixPath(b).stem.lower() for b in base_fields]
        if target_stem and target_stem in stem_fields:
            candidates.append((1, 1 if is_lora else 0, 1 if has_drive else 0, m))

    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
    return candidates[0][3]


def _find_lora_model_by_civitai(
    models: list[dict],
    *,
    version_id: int | str | None = None,
    model_id: int | str | None = None,
    allow_ambiguous: bool = False,
) -> dict | None:
    # Catalog filename mapping for builtin Civitai LoRAs
    catalog_fns_for_vid: set[str] = set()
    if version_id is not None:
        vid_str = str(version_id).strip()
        for cat in CATALOG_MODELS:
            if f'/api/download/models/{vid_str}' in str(cat.get('url') or '') and cat.get('filename'):
                catalog_fns_for_vid.add(str(cat['filename']).lower())
        catalog_fns_for_vid.add(f'civitai_model_{vid_str}.safetensors'.lower())

    if version_id is not None:
        vid_str = str(version_id).strip()
        for m in models:
            if not isinstance(m, dict):
                continue
            if str(m.get('civitai_version_id') or '').strip() == vid_str:
                return m
        for m in models:
            if not isinstance(m, dict):
                continue
            fn = PurePosixPath(str(m.get('filename') or m.get('name') or '').replace('\\', '/')).name.lower()
            if fn and fn in catalog_fns_for_vid:
                return m
        if allow_ambiguous:
            for m in models:
                if isinstance(m, dict) and str(m.get('civitai_model_id') or '').strip() == vid_str:
                    return m

    if model_id is not None:
        mid_str = str(model_id).strip()
        for m in models:
            if isinstance(m, dict) and str(m.get('civitai_model_id') or '').strip() == mid_str:
                return m

    return None


def _parse_trailing_weights(spec_str: str) -> tuple[str, float | None, float | None]:
    """Split optional trailing ':weight' or ':model_weight:clip_weight' from a compact LoRA string."""
    parts = spec_str.split(':')
    low_parts = [p.strip().lower() for p in parts]
    min_head_parts = 1
    if low_parts and low_parts[0] == 'civitai':
        min_head_parts = 2
    elif len(low_parts) >= 3 and low_parts[0] == 'urn' and low_parts[1] == 'air' and 'civitai' in low_parts:
        civ_idx = low_parts.index('civitai')
        min_head_parts = civ_idx + 2

    if len(parts) >= min_head_parts + 2:
        try:
            w1 = float(parts[-2])
            w2 = float(parts[-1])
            if math.isfinite(w1) and math.isfinite(w2):
                head = ':'.join(parts[:-2]).strip()
                if head:
                    return head, w1, w2
        except ValueError:
            pass
    if len(parts) >= min_head_parts + 1:
        try:
            w1 = float(parts[-1])
            if math.isfinite(w1):
                head = ':'.join(parts[:-1]).strip()
                if head:
                    return head, w1, None
        except ValueError:
            pass
    return spec_str.strip(), None, None


def _normalize_single_lora_entry(entry, models: list[dict]) -> tuple[dict | None, dict | None]:
    """Normalize one flexible LoRA entry into a workflow-compatible dict + matched DB record."""
    if isinstance(entry, str):
        raw = entry.strip()
        if not raw:
            return None, None
        if raw.startswith('<') and raw.endswith('>'):
            m_tag = _PROMPT_LORA_TAG_RE.fullmatch(raw)
            if not m_tag:
                raise ValueError(f'无效的 LoRA 标签语法：{raw}')
            raw = m_tag.group(1).strip()

        head, w_model, w_clip = _parse_trailing_weights(raw)
        if head.lower().startswith(('civitai:', 'urn:air:')):
            parsed = parse_civitai_input(head)
            return _normalize_single_lora_entry(
                {
                    'civitai_version_id': parsed['version_id'],
                    'civitai_model_id': parsed['model_id'],
                    '_ambiguous_civitai_id': parsed.get('ambiguous_id'),
                    **({'strength_model': w_model, 'weight': w_model} if w_model is not None else {}),
                    **({'strength_clip': w_clip} if w_clip is not None else {}),
                },
                models,
            )

        return _normalize_single_lora_entry(
            {
                'name': head,
                **({'strength_model': w_model, 'weight': w_model} if w_model is not None else {}),
                **({'strength_clip': w_clip} if w_clip is not None else {}),
            },
            models,
        )

    if not isinstance(entry, dict):
        raise ValueError(f'不支持的 LoRA 条目格式：{entry!r}')

    item = copy.deepcopy(entry)
    enabled = item.get('enabled', True) is not False

    ambiguous_id = item.pop('_ambiguous_civitai_id', None)
    civ_vid = item.get('civitai_version_id')
    if civ_vid is None and 'version_id' in item and not (item.get('id') or item.get('name') or item.get('lora') or item.get('filename')):
        civ_vid = item.get('version_id')
    civ_mid = item.get('civitai_model_id')

    matched = None
    if ambiguous_id is not None:
        matched = _find_lora_model_by_civitai(models, version_id=ambiguous_id, allow_ambiguous=True)
        if matched is None:
            raise ValueError(
                f'Civitai LoRA ({ambiguous_id}) 尚未拉取到 Google Drive，'
                f'请先调用 POST /api/civitai/pull 传入 {{"version_id": {ambiguous_id}}} 下载入库后再生成'
            )
    elif civ_vid not in (None, ''):
        matched = _find_lora_model_by_civitai(models, version_id=civ_vid)
        if matched is None:
            raise ValueError(
                f'Civitai LoRA (version_id={civ_vid}) 尚未拉取到 Google Drive，'
                f'请先调用 POST /api/civitai/pull 传入 {{"version_id": {civ_vid}}} 下载入库后再生成'
            )
    elif civ_mid not in (None, ''):
        matched = _find_lora_model_by_civitai(models, model_id=civ_mid)
        if matched is None:
            raise ValueError(
                f'Civitai LoRA (model_id={civ_mid}) 尚未拉取到 Google Drive，'
                f'请先调用 POST /api/civitai/pull 传入 {{"input": "{civ_mid}"}} 下载入库后再生成'
            )
    else:
        raw_ref = item.get('id') or item.get('name') or item.get('lora') or item.get('filename')
        if raw_ref is None or str(raw_ref).strip() == '':
            return None, None
        ref_str = str(raw_ref).strip()
        if ref_str.lower().startswith(('civitai:', 'urn:air:')) or (ref_str.startswith('<lora:') and ref_str.endswith('>')):
            return _normalize_single_lora_entry(
                f'{ref_str}:{item["weight"]}' if ('weight' in item and ':' not in ref_str and not ref_str.endswith('>')) else ref_str,
                models,
            )
        matched = _find_lora_model_by_name(models, ref_str)

    # Determine weights while 100% preserving explicit strength_model / strength_clip / strength / weight
    rec_default = 0.8
    if matched and matched.get('recommended_weight') not in (None, ''):
        try:
            rec_default = float(matched['recommended_weight'])
        except (TypeError, ValueError):
            rec_default = 0.8

    has_explicit_weight = any(k in item and item[k] is not None for k in ('strength', 'weight', 'strength_model', 'strength_clip'))
    if has_explicit_weight:
        base_raw = item.get('strength')
        if base_raw is None:
            base_raw = item.get('weight')
        if base_raw is None:
            base_raw = item.get('strength_model', item.get('strength_clip', rec_default))
        base_w = float(base_raw)
        sm = float(item['strength_model']) if item.get('strength_model') is not None else base_w
        sc = float(item['strength_clip']) if item.get('strength_clip') is not None else base_w
    else:
        base_w = rec_default
        sm = rec_default
        sc = rec_default

    if not (math.isfinite(base_w) and math.isfinite(sm) and math.isfinite(sc)):
        raise ValueError('LoRA 权重必须为有效有限数字')

    normalized: dict = {}
    if item.get('node_id') is not None:
        normalized['node_id'] = item['node_id']

    if matched:
        normalized['id'] = matched['id']
        normalized['name'] = matched.get('filename') or matched.get('name') or matched['id']
        if matched.get('civitai_version_id') is not None:
            normalized['civitai_version_id'] = matched['civitai_version_id']
    else:
        raw_id = item.get('id')
        raw_name = item.get('name') or item.get('lora') or item.get('filename') or raw_id
        if raw_id:
            normalized['id'] = str(raw_id).strip()
        if raw_name:
            normalized['name'] = str(raw_name).strip()

    normalized['enabled'] = enabled
    if has_explicit_weight or matched is not None or not (item.get('id') or item.get('name')):
        normalized['weight'] = base_w
        normalized['strength'] = base_w
        normalized['strength_model'] = sm
        normalized['strength_clip'] = sc
    return normalized, matched


def normalize_generation_loras_and_prompt(params: dict, models: list[dict] | None = None) -> dict:
    """Normalize flexible params['loras'], extract <lora:...> tags, and inject auto_trigger_words."""
    catalog = list(models or [])
    out = params

    raw_loras = out.get('loras')
    entries: list = []
    if raw_loras is None:
        entries = []
    elif isinstance(raw_loras, dict):
        entries = [raw_loras]
    elif isinstance(raw_loras, str):
        s = raw_loras.strip()
        if s:
            tag_hits = _PROMPT_LORA_TAG_RE.findall(s)
            if tag_hits and not _PROMPT_LORA_TAG_RE.sub('', s).strip(' ,'):
                entries = [f'<lora:{t}>' for t in tag_hits]
            else:
                entries = [s]
    elif isinstance(raw_loras, (list, tuple)):
        entries = list(raw_loras)
    else:
        raise ValueError('loras 参数须为数组或简写字符串')

    prompt_text = str(out.get('prompt') or '')
    extract_flag = out.get('extract_prompt_loras')
    if prompt_text and extract_flag is not False and '<lora:' in prompt_text.lower():
        extracted_tags = _PROMPT_LORA_TAG_RE.findall(prompt_text)
        if extracted_tags:
            for tag_inner in extracted_tags:
                entries.append(f'<lora:{tag_inner}>')
            cleaned_prompt = _PROMPT_LORA_TAG_RE.sub(' ', prompt_text)
            cleaned_prompt = re.sub(r'\s*,\s*,+', ', ', cleaned_prompt)
            cleaned_prompt = re.sub(r'[ \t]{2,}', ' ', cleaned_prompt).strip(' ,')
            out['prompt'] = cleaned_prompt
            prompt_text = cleaned_prompt

    normalized_loras: list[dict] = []
    matched_records: list[tuple[dict, dict | None]] = []
    seen_lora_keys: set[tuple] = set()

    for raw_entry in entries:
        norm_entry, matched_rec = _normalize_single_lora_entry(raw_entry, catalog)
        if norm_entry is None:
            continue
        dedup_key = (
            str(norm_entry.get('node_id') or ''),
            str(norm_entry.get('id') or '').lower(),
            str(norm_entry.get('name') or '').lower(),
        )
        if dedup_key in seen_lora_keys and norm_entry.get('node_id') is None:
            continue
        seen_lora_keys.add(dedup_key)
        normalized_loras.append(norm_entry)
        matched_records.append((norm_entry, matched_rec))

    if raw_loras is not None or normalized_loras:
        out['loras'] = normalized_loras

    if bool(out.get('auto_trigger_words')) and matched_records:
        cur_prompt = str(out.get('prompt') or '').strip()
        moss_doc = None
        check_target = cur_prompt
        if cur_prompt.startswith('{'):
            try:
                parsed_doc = json.loads(cur_prompt)
                if isinstance(parsed_doc, dict) and isinstance(parsed_doc.get('summary'), dict) and isinstance(parsed_doc['summary'].get('caption'), str):
                    moss_doc = parsed_doc
                    check_target = parsed_doc['summary']['caption']
            except ValueError:
                moss_doc = None

        missing_words: list[str] = []
        cur_low = check_target.lower()
        for norm_entry, rec in matched_records:
            if norm_entry.get('enabled', True) is False or not rec:
                continue
            for tw in normalize_trigger_words(rec.get('trigger_words')):
                if tw.lower() not in cur_low and all(tw.lower() != m.lower() for m in missing_words):
                    missing_words.append(tw)
        if missing_words:
            addition = ', '.join(missing_words)
            if moss_doc is not None:
                cap = moss_doc['summary']['caption'].strip()
                moss_doc['summary']['caption'] = (
                    addition if not cap
                    else f'{cap} {addition}' if cap.endswith((',', '，'))
                    else f'{cap}, {addition}'
                )
                out['prompt'] = json.dumps(moss_doc, ensure_ascii=False)
            elif not cur_prompt:
                out['prompt'] = addition
            elif cur_prompt.endswith((',', '，')):
                out['prompt'] = f'{cur_prompt} {addition}'
            else:
                out['prompt'] = f'{cur_prompt}, {addition}'

    out.pop('auto_trigger_words', None)
    out.pop('extract_prompt_loras', None)
    return out


def create_civitai_router(
    *,
    get_db: Callable,
    get_drive: Callable,
    get_settings: Callable,
    get_downloader: Callable,
    get_gallery: Callable = lambda: None,
    client_factory_getter: Callable | None = None,
) -> APIRouter:
    """Create FastAPI APIRouter for /api/integrations/tokens, /api/civitai/*, and /api/loras."""
    router = APIRouter()

    def _client_factory():
        if callable(client_factory_getter):
            return client_factory_getter()
        return None

    async def _read_tokens():
        return get_integrations_status(get_drive(), get_settings())

    async def _write_tokens(request: Request):
        body = await read_json_dict(request)
        try:
            return update_integrations_tokens(body, get_drive(), get_settings())
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    router.add_api_route('/api/integrations/tokens', _read_tokens, methods=['GET'])
    router.add_api_route('/api/civitai/config', _read_tokens, methods=['GET'])
    router.add_api_route('/api/integrations/tokens', _write_tokens, methods=['POST'])
    router.add_api_route('/api/civitai/config', _write_tokens, methods=['POST'])

    @router.get('/api/civitai/search')
    async def civitai_search(
        q: str = '',
        types: str = 'LORA',
        base_model: str = '',
        sort: str = 'Highest Rated',
        nsfw: bool = False,
        limit: int = 12,
        page: int = 1,
        cursor: str = '',
    ):
        db = get_db()
        eff = get_effective_tokens(get_drive(), get_settings())
        try:
            return await search_civitai_models(
                q=q,
                types=types,
                base_model=base_model,
                sort=sort,
                nsfw=nsfw,
                limit=limit,
                page=page,
                cursor=cursor,
                civitai_token=eff['civitai_token'],
                installed_models=db.list('models') if db else [],
                client_factory=_client_factory(),
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        except AdapterError as exc:
            raise HTTPException(502, str(exc)) from None

    @router.post('/api/civitai/resolve')
    async def civitai_resolve(request: Request):
        body = await read_json_dict(request)
        db = get_db()
        eff = get_effective_tokens(get_drive(), get_settings())
        tok = str(body.get('civitai_token') or '').strip() or eff['civitai_token']
        try:
            resolved = await resolve_civitai_target(
                raw_input=body.get('input'),
                version_id=body.get('version_id'),
                civitai_token=tok,
                installed_models=db.list('models') if db else [],
                client_factory=_client_factory(),
            )
            return {'ok': True, 'model': resolved}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        except AdapterError as exc:
            raise HTTPException(502, str(exc)) from None

    @router.post('/api/civitai/pull')
    async def civitai_pull(request: Request):
        from .model_downloader import _normalize_kind

        body = await read_json_dict(request)
        db = get_db()
        eff = get_effective_tokens(get_drive(), get_settings())
        req_token = str(body.get('civitai_token') or '').strip()
        tok = req_token or eff['civitai_token']

        try:
            resolved_model = await resolve_civitai_target(
                raw_input=body.get('input'),
                version_id=body.get('version_id'),
                civitai_token=tok,
                installed_models=db.list('models') if db else [],
                client_factory=_client_factory(),
            )
            ver = resolved_model['selected_version']
            kind = _normalize_kind(body.get('kind') or resolved_model.get('kind') or 'loras')
            spec = build_civitai_download_spec(resolved_model, body, kind=kind)

            downloader = get_downloader()
            if spec['skip_existing'] and ver.get('existing_model_id') and db:
                existing_row = db.get('models', ver['existing_model_id'])
                if existing_row:
                    db.save('models', {
                        **existing_row,
                        'id': existing_row['id'],
                        'family': spec['family'] or existing_row.get('family') or '',
                        'notes': spec['notes'] or existing_row.get('notes') or '',
                        'sha256': existing_row.get('sha256') or spec['sha256'] or '',
                        **merge_civitai_model_metadata(existing_row, spec),
                    })
            job = downloader._enqueue_spec(spec, civitai_token=tok)

            resolved_summary = {
                'name': spec['name'],
                'model_id': spec['civitai_model_id'],
                'model_name': spec['name'],
                'type': resolved_model.get('type') or 'LORA',
                'kind': kind,
                'version_id': spec['civitai_version_id'],
                'selected_version_id': spec['civitai_version_id'],
                'version_name': ver.get('name') or '',
                'base_model': ver.get('base_model') or '',
                'family': spec['family'],
                'filename': spec['filename'],
                'size_bytes': ver.get('size_bytes') or 0,
                'sha256': spec['sha256'],
                'download_url': spec['url'],
                'civitai_url': spec['civitai_url'],
                'preview_url': spec['preview_url'],
                'trained_words': list(ver.get('trained_words') or []),
                'trigger_words': spec['trigger_words'],
                'recommended_weight': spec['recommended_weight'],
                'tags': spec['tags'],
            }
            return {'ok': True, 'resolved': resolved_summary, 'job': job}
        except (ValueError, AdapterError) as exc:
            if isinstance(exc, AdapterError) and 'Google Drive' in str(exc):
                from .huggingface import coded_error
                return coded_error(400, str(exc), 'drive_not_configured')
            status_code = 400 if isinstance(exc, ValueError) or '尚未配置' in str(exc) or '不支持' in str(exc) or '无效' in str(exc) else 502
            raise HTTPException(status_code, str(exc)) from None

    @router.get('/api/loras')
    async def get_loras(q: str = '', family: str = '', status: str = ''):
        db = get_db()
        return list_loras_from_db(db, q=q, family=family, status=status)

    from .civitai_publish import register_civitai_publish_routes
    register_civitai_publish_routes(
        router,
        get_db=get_db,
        get_drive=get_drive,
        get_settings=get_settings,
        get_gallery=get_gallery,
        client_factory_getter=client_factory_getter,
    )

    return router
