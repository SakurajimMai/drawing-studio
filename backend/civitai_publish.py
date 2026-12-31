"""Civitai official MCP (`https://mcp.civitai.com/mcp`) image upload, PNG metadata embedder, and post publishing."""
from __future__ import annotations

import asyncio
import base64
import io
import json
import re
import struct
import zlib
from pathlib import Path, PurePosixPath
from typing import Any, Callable

import httpx
from fastapi import APIRouter, HTTPException, Request
from PIL import Image, PngImagePlugin

from .civitai import (
    CIVITAI_USER_AGENT,
    get_effective_tokens,
    normalize_trigger_words,
    parse_civitai_input,
    read_json_dict,
)
from .huggingface import (
    coded_error,
    ensure_no_host_path_fields,
    scrub_secrets,
    validate_controlled_id,
)
from .model_catalog import CATALOG_MODELS
from .runtime import AdapterError

CIVITAI_MCP_ENDPOINT = 'https://mcp.civitai.com/mcp'
CIVITAI_MCP_PROTOCOL_VERSION = '2025-03-26'
PNG_SIGNATURE = b'\x89PNG\r\n\x1a\n'
MAX_POST_IMAGES = 20
ALLOWED_IMAGE_FORMATS = frozenset({'PNG', 'JPEG', 'WEBP', 'GIF', 'AVIF'})


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type)
    crc = zlib.crc32(data, crc) & 0xFFFFFFFF
    return struct.pack('!I', len(data)) + chunk_type + data + struct.pack('!I', crc)


def inject_png_parameters_chunk(png_bytes: bytes, parameters_text: str) -> bytes:
    """Losslessly inject or replace the `parameters` text chunk in a PNG stream without re-encoding pixels."""
    if not png_bytes.startswith(PNG_SIGNATURE) or not parameters_text:
        return png_bytes

    try:
        text_payload = b'parameters\x00' + parameters_text.encode('latin-1')
        new_chunk = _png_chunk(b'tEXt', text_payload)
    except UnicodeEncodeError:
        # iTXt: keyword + NUL + compression_flag(0) + compression_method(0) + lang("") + NUL + translated("") + NUL + UTF-8 text
        text_payload = b'parameters\x00\x00\x00\x00\x00' + parameters_text.encode('utf-8')
        new_chunk = _png_chunk(b'iTXt', text_payload)

    out = bytearray(PNG_SIGNATURE)
    pos = len(PNG_SIGNATURE)
    total = len(png_bytes)
    injected = False

    while pos + 8 <= total:
        length = struct.unpack('!I', png_bytes[pos:pos + 4])[0]
        ctype = png_bytes[pos + 4:pos + 8]
        chunk_end = pos + 8 + length + 4
        if chunk_end > total:
            raise ValueError('Malformed PNG stream')
        cdata = png_bytes[pos + 8:pos + 8 + length]

        # Drop any pre-existing `parameters` tEXt / iTXt / zTXt chunk to avoid duplicates
        if ctype in (b'tEXt', b'iTXt', b'zTXt') and cdata.startswith(b'parameters\x00'):
            pos = chunk_end
            continue

        out.extend(png_bytes[pos:chunk_end])
        if ctype == b'IHDR' and not injected:
            out.extend(new_chunk)
            injected = True
        pos = chunk_end
        if ctype == b'IEND':
            break

    if not injected:
        raise ValueError('PNG missing IEND chunk')
    return bytes(out)


def _extract_prompt_text(raw_prompt: Any) -> str:
    text = str(raw_prompt or '').strip()
    if not text:
        return ''
    if text.startswith('{'):
        try:
            doc = json.loads(text)
            if isinstance(doc, dict) and isinstance(doc.get('summary'), dict):
                cap = str(doc['summary'].get('caption') or '').strip()
                if cap:
                    return cap
        except ValueError:
            pass
    return text.replace('\r\n', '\n').replace('\r', '\n').strip()


def _catalog_civitai_version_by_filename() -> dict[str, tuple[int, str, str]]:
    mapping: dict[str, tuple[int, str, str]] = {}
    for item in CATALOG_MODELS:
        m = re.search(r'/api/download/models/(\d+)', str(item.get('url') or ''))
        if m and item.get('filename'):
            mapping[str(item['filename']).lower()] = (
                int(m.group(1)),
                str(item.get('kind') or 'loras'),
                str(item.get('name') or item['filename']),
            )
    return mapping


def _resolve_model_civitai_resource(
    ref: Any,
    installed_models: list[dict],
    catalog_map: dict[str, tuple[int, str, str]],
) -> tuple[int | None, str, str]:
    target = str(ref or '').strip()
    if not target:
        return None, '', ''
    low = target.lower()
    base = PurePosixPath(target.replace('\\', '/')).name.lower()
    stem = PurePosixPath(base).stem.lower()

    for m in installed_models:
        if not isinstance(m, dict):
            continue
        fields = [str(m.get(k) or '').strip() for k in ('id', 'filename', 'name', 'comfy_name') if m.get(k)]
        low_fields = [f.lower() for f in fields]
        base_fields = [PurePosixPath(f.replace('\\', '/')).name.lower() for f in fields]
        stem_fields = [PurePosixPath(b).stem.lower() for b in base_fields]
        if low in low_fields or base in base_fields or (stem and stem in stem_fields):
            vid = m.get('civitai_version_id')
            if vid is not None and str(vid).strip().isdigit():
                return (
                    int(str(vid).strip()),
                    str(m.get('kind') or m.get('type') or 'checkpoints'),
                    str(m.get('filename') or m.get('name') or target),
                )
            for bf in base_fields:
                if bf in catalog_map:
                    return catalog_map[bf]
            return None, str(m.get('kind') or ''), str(m.get('filename') or m.get('name') or target)

    if base in catalog_map:
        return catalog_map[base]
    m_auto = re.fullmatch(r'civitai_model_(\d+)\.[a-z0-9]+', base)
    if m_auto:
        return int(m_auto.group(1)), 'loras', base
    return None, '', PurePosixPath(target.replace('\\', '/')).name


def _map_kind_to_civitai_resource_type(kind: str) -> str:
    low = str(kind or '').strip().lower()
    if low in {'lora', 'loras', 'locon'}:
        return 'lora'
    if low == 'vae':
        return 'vae'
    if low in {'embedding', 'embeddings', 'textualinversion'}:
        return 'embed'
    return 'checkpoint'


def _parse_lora_resource_entries(raw_loras: Any, installed_models: list[dict], catalog_map: dict) -> list[dict]:
    if not raw_loras:
        return []
    items = [raw_loras] if isinstance(raw_loras, (str, dict)) else list(raw_loras) if isinstance(raw_loras, (list, tuple)) else []
    resources: list[dict] = []
    seen_vids: set[int] = set()

    for entry in items:
        vid: int | None = None
        weight: float = 0.8
        if isinstance(entry, dict):
            if entry.get('enabled', True) is False:
                continue
            raw_vid = entry.get('civitai_version_id') if entry.get('civitai_version_id') is not None else entry.get('version_id')
            if raw_vid is not None and str(raw_vid).strip().isdigit():
                vid = int(str(raw_vid).strip())
            else:
                ref = entry.get('filename') or entry.get('name') or entry.get('lora') or entry.get('id')
                vid, _, _ = _resolve_model_civitai_resource(ref, installed_models, catalog_map)
            raw_w = entry.get('weight', entry.get('strength', entry.get('strength_model')))
            if raw_w is not None and not isinstance(raw_w, bool):
                try:
                    weight = float(raw_w)
                except (TypeError, ValueError):
                    weight = 0.8
        elif isinstance(entry, str):
            text = entry.strip()
            if not text:
                continue
            if text.startswith('<lora:') and text.endswith('>'):
                text = text[6:-1].strip()
            parts = text.split(':')
            if len(parts) >= 2:
                try:
                    weight = float(parts[-1])
                    text = ':'.join(parts[:-1]).strip()
                except ValueError:
                    pass
            if text.lower().startswith(('civitai:', 'urn:air:')):
                try:
                    parsed = parse_civitai_input(text)
                    if parsed.get('version_id'):
                        vid = int(parsed['version_id'])
                except ValueError:
                    vid = None
            if vid is None:
                vid, _, _ = _resolve_model_civitai_resource(text, installed_models, catalog_map)

        if vid and vid > 0 and vid not in seen_vids:
            seen_vids.add(vid)
            resources.append({
                'type': 'lora',
                'modelVersionId': vid,
                'weight': round(weight, 3),
            })
    return resources


def build_civitai_image_metadata(
    row: dict,
    *,
    installed_models: list[dict] | None = None,
    width: int | None = None,
    height: int | None = None,
    extra_model_version_id: int | None = None,
) -> dict:
    """Extract generation metadata and build A1111 + `Civitai resources` PNG parameters string."""
    params = row.get('params') if isinstance(row.get('params'), dict) else {}
    models = list(installed_models or [])
    catalog_map = _catalog_civitai_version_by_filename()

    prompt = _extract_prompt_text(params.get('prompt'))
    negative_prompt = str(params.get('negative_prompt') or params.get('negativePrompt') or '').replace('\r', '').strip()

    steps = None
    if params.get('steps') not in (None, '') and not isinstance(params.get('steps'), bool):
        try:
            s_val = int(params['steps'])
            if s_val > 0:
                steps = s_val
        except (TypeError, ValueError):
            steps = None

    cfg_scale = None
    for cfg_key in ('cfg', 'cfg_scale', 'cfgScale'):
        if params.get(cfg_key) not in (None, '') and not isinstance(params.get(cfg_key), bool):
            try:
                cfg_scale = round(float(params[cfg_key]), 2)
                break
            except (TypeError, ValueError):
                pass

    sampler = str(params.get('sampler') or params.get('sampler_name') or '').strip()
    scheduler = str(params.get('scheduler') or '').strip()
    sampler_display = f'{sampler} {scheduler}'.strip() if (sampler and scheduler and scheduler.lower() not in {'normal', 'simple'}) else sampler

    seed = None
    if params.get('seed') not in (None, '') and not isinstance(params.get('seed'), bool):
        try:
            seed = int(params['seed'])
        except (TypeError, ValueError):
            seed = None

    w = int(width or row.get('width') or params.get('width') or 0)
    h = int(height or row.get('height') or params.get('height') or 0)

    resources: list[dict] = []
    seen_vids: set[int] = set()
    model_name = ''
    if params.get('model'):
        m_vid, m_kind, resolved_name = _resolve_model_civitai_resource(params['model'], models, catalog_map)
        model_name = PurePosixPath(resolved_name).stem if resolved_name else ''
        if m_vid and m_vid > 0:
            seen_vids.add(m_vid)
            resources.append({
                'type': _map_kind_to_civitai_resource_type(m_kind),
                'modelVersionId': m_vid,
            })

    for lora_res in _parse_lora_resource_entries(params.get('loras'), models, catalog_map):
        if lora_res['modelVersionId'] not in seen_vids:
            seen_vids.add(lora_res['modelVersionId'])
            resources.append(lora_res)

    if extra_model_version_id and extra_model_version_id > 0 and extra_model_version_id not in seen_vids:
        seen_vids.add(extra_model_version_id)
        resources.append({
            'type': 'checkpoint' if not any(r['type'] == 'checkpoint' for r in resources) else 'lora',
            'modelVersionId': int(extra_model_version_id),
        })

    mode_str = f"{params.get('mode') or ''} {params.get('workflow_id') or ''} {params.get('workflow') or ''}".lower()
    if 'inpaint' in mode_str:
        techniques = ['inpainting']
    elif 'img2img' in mode_str or params.get('image_id') or params.get('image'):
        techniques = ['img2img']
    else:
        techniques = ['txt2img']

    has_any_gen_meta = bool(prompt or negative_prompt or steps or cfg_scale is not None or sampler_display or seed is not None or resources)
    parameters_text = ''
    if has_any_gen_meta:
        kv_parts = [f'Steps: {steps or 20}']
        if sampler_display:
            kv_parts.append(f'Sampler: {sampler_display}')
        if cfg_scale is not None:
            kv_parts.append(f'CFG scale: {cfg_scale:g}')
        if seed is not None:
            kv_parts.append(f'Seed: {seed}')
        if w > 0 and h > 0:
            kv_parts.append(f'Size: {w}x{h}')
        if model_name:
            kv_parts.append(f'Model: {model_name}')
        if resources:
            kv_parts.append('Civitai resources: ' + json.dumps(resources, separators=(',', ':')))

        lines = []
        if prompt:
            lines.append(prompt)
        if negative_prompt:
            lines.append(f'Negative prompt: {negative_prompt}')
        lines.append(', '.join(kv_parts))
        parameters_text = '\n'.join(lines)

    return {
        'prompt': prompt,
        'negativePrompt': negative_prompt,
        'steps': steps,
        'cfgScale': cfg_scale,
        'sampler': sampler_display,
        'seed': seed,
        'width': w or None,
        'height': h or None,
        'model': model_name,
        'techniques': techniques,
        'resources': resources,
        'parameters_text': parameters_text,
    }


def prepare_image_bytes_for_civitai(
    raw_bytes: bytes,
    *,
    row: dict,
    installed_models: list[dict] | None = None,
    embed_metadata: bool = True,
    extra_model_version_id: int | None = None,
) -> tuple[bytes, str, int, int, dict]:
    """Validate image format, compute dimensions, and optionally embed A1111 + Civitai resources metadata."""
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            fmt = str(img.format or '').upper()
            width, height = img.size
            if fmt not in ALLOWED_IMAGE_FORMATS:
                raise ValueError(f'不支持的图片编码格式：{fmt or "未知"}（仅支持 PNG / JPEG / WebP / GIF / AVIF）')
            meta = build_civitai_image_metadata(
                row,
                installed_models=installed_models,
                width=width,
                height=height,
                extra_model_version_id=extra_model_version_id,
            )
            params_text = meta['parameters_text']
            if embed_metadata and params_text:
                if fmt == 'PNG' and raw_bytes.startswith(PNG_SIGNATURE):
                    try:
                        injected = inject_png_parameters_chunk(raw_bytes, params_text)
                        return injected, 'image/png', width, height, meta
                    except ValueError:
                        pass
                png_info = PngImagePlugin.PngInfo()
                png_info.add_text('parameters', params_text)
                buf = io.BytesIO()
                save_img = img if img.mode in ('RGB', 'RGBA', 'L', 'LA', 'P') else img.convert('RGBA')
                save_img.save(buf, format='PNG', pnginfo=png_info)
                return buf.getvalue(), 'image/png', width, height, meta
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f'无法读取图片文件：{exc}') from None

    mime_map = {
        'PNG': 'image/png',
        'JPEG': 'image/jpeg',
        'WEBP': 'image/webp',
        'GIF': 'image/gif',
        'AVIF': 'image/avif',
    }
    return raw_bytes, mime_map.get(fmt, 'image/png'), width, height, meta


def _resp_body_text(resp) -> str:
    if hasattr(resp, 'text') and isinstance(resp.text, str):
        return resp.text
    raw = getattr(resp, 'content', None)
    if raw is None:
        raw = getattr(resp, '_body', b'')
    if isinstance(raw, (bytes, bytearray)):
        return raw.decode('utf-8', errors='replace')
    return ''


def _parse_jsonrpc_response(resp: httpx.Response, civitai_token: str) -> dict:
    if resp.status_code in (401, 403):
        raise PermissionError('Civitai API Key 无效或权限不足（需 MediaWrite / Full 权限）')
    if resp.status_code == 429:
        raise AdapterError('Civitai 服务请求频率受限（HTTP 429），请稍后重试')
    if resp.status_code >= 400:
        snippet = ''
        try:
            err_j = resp.json()
            if isinstance(err_j, dict):
                snippet = str(err_j.get('error') or err_j.get('message') or err_j.get('detail') or '')
        except Exception:
            snippet = _resp_body_text(resp)[:240]
        snippet = scrub_secrets(snippet, civitai_token).strip()[:240]
        raise AdapterError(f'Civitai MCP 请求失败（HTTP {resp.status_code}）{f"：{snippet}" if snippet else ""}')

    ctype = str(resp.headers.get('content-type') or '').lower()
    raw_text = _resp_body_text(resp)
    packet = None
    if 'text/event-stream' in ctype or raw_text.lstrip().startswith(('event:', 'data:')):
        for line in raw_text.splitlines():
            stripped = line.strip()
            if stripped.startswith('data:'):
                raw_data = stripped[5:].strip()
                if not raw_data:
                    continue
                try:
                    cand = json.loads(raw_data)
                    if isinstance(cand, dict) and ('result' in cand or 'error' in cand):
                        packet = cand
                except ValueError:
                    continue
    if packet is None:
        try:
            packet = resp.json()
        except ValueError as exc:
            raise AdapterError('Civitai MCP 返回了非 JSON 响应') from exc

    if not isinstance(packet, dict):
        raise AdapterError('Civitai MCP 响应结构无效')

    if 'error' in packet and packet['error']:
        err_obj = packet['error']
        msg = err_obj.get('message') if isinstance(err_obj, dict) else str(err_obj)
        clean_msg = scrub_secrets(str(msg or '未知错误'), civitai_token)
        low_msg = clean_msg.lower()
        if any(k in low_msg for k in ('unauthorized', 'api key', 'forbidden', 'authentication', 'scope', '401', '403')):
            raise PermissionError(f'Civitai 鉴权失败：{clean_msg}')
        raise AdapterError(f'Civitai 操作失败：{clean_msg}')

    result = packet.get('result')
    return result if isinstance(result, dict) else {}


def _extract_mcp_tool_payload(result: dict, civitai_token: str) -> dict:
    content_blocks = result.get('content') if isinstance(result.get('content'), list) else []
    texts = [
        str(b.get('text') or '').strip()
        for b in content_blocks
        if isinstance(b, dict) and b.get('text') is not None
    ]
    joined_text = '\n'.join(t for t in texts if t)

    if result.get('isError'):
        clean_err = scrub_secrets(joined_text or 'Civitai 工具返回错误', civitai_token)
        low_err = clean_err.lower()
        if any(k in low_err for k in ('unauthorized', 'api key', 'forbidden', 'authentication', 'mediawrite', 'scope', 'not authenticated')):
            raise PermissionError(f'Civitai API Key 鉴权或权限不足：{clean_err[:240]}')
        raise AdapterError(f'Civitai 操作失败：{clean_err[:240]}')

    structured = result.get('structuredContent')
    if isinstance(structured, dict):
        return structured

    for t in texts:
        if t.startswith('{') and t.endswith('}'):
            try:
                parsed = json.loads(t)
                if isinstance(parsed, dict):
                    return parsed
            except ValueError:
                pass

    # Fallback parser for human-formatted text summaries if structured JSON was not returned
    extracted: dict[str, Any] = {'raw_text': scrub_secrets(joined_text, civitai_token)}
    m_uuid = re.search(r'\b([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})\b', joined_text)
    if m_uuid:
        extracted['uuid'] = m_uuid.group(1)
    m_post_url = re.search(r'https://civitai\.com/posts/(\d+)', joined_text)
    if m_post_url:
        extracted['id'] = int(m_post_url.group(1))
        extracted['url'] = m_post_url.group(0)
    else:
        m_id = re.search(r'\b(?:post\s*(?:id|#)?|id)\s*[:=#]?\s*(\d+)\b', joined_text, re.IGNORECASE)
        if m_id:
            extracted['id'] = int(m_id.group(1))
    return extracted


class CivitaiMcpSession:
    """Lightweight Streamable HTTP JSON-RPC client for Civitai official MCP (`https://mcp.civitai.com/mcp`)."""

    def __init__(
        self,
        civitai_token: str,
        *,
        endpoint: str = CIVITAI_MCP_ENDPOINT,
        client_factory: Callable | None = None,
    ):
        tok = str(civitai_token or '').strip()
        if not tok:
            raise LookupError('尚未配置 Civitai API Key，请先在「设置」中配置有效的 Civitai API Key')
        self.token = tok
        self.endpoint = endpoint
        self._client_factory = client_factory or (
            lambda: httpx.AsyncClient(timeout=httpx.Timeout(30.0, write=120.0, read=90.0))
        )
        self._client: httpx.AsyncClient | None = None
        self._session_id: str = ''
        self._protocol_version: str = CIVITAI_MCP_PROTOCOL_VERSION
        self._rpc_id: int = 0
        self._initialized: bool = False

    async def __aenter__(self) -> CivitaiMcpSession:
        self._client = await self._client_factory().__aenter__()
        return self

    async def __aexit__(self, exc_type, exc, tb):
        if self._client is not None:
            return await self._client.__aexit__(exc_type, exc, tb)
        return False

    def _headers(self) -> dict[str, str]:
        hdrs = {
            'Authorization': f'Bearer {self.token}',
            'Content-Type': 'application/json',
            'Accept': 'application/json, text/event-stream',
            'User-Agent': CIVITAI_USER_AGENT,
        }
        if self._initialized and self._protocol_version:
            hdrs['MCP-Protocol-Version'] = self._protocol_version
        if self._session_id:
            hdrs['Mcp-Session-Id'] = self._session_id
        return hdrs

    async def ensure_initialized(self) -> None:
        if self._initialized:
            return
        assert self._client is not None
        self._rpc_id += 1
        payload = {
            'jsonrpc': '2.0',
            'id': self._rpc_id,
            'method': 'initialize',
            'params': {
                'protocolVersion': CIVITAI_MCP_PROTOCOL_VERSION,
                'capabilities': {},
                'clientInfo': {'name': 'drawing-studio', 'version': '1.1.2'},
            },
        }
        try:
            resp = await self._client.post(self.endpoint, headers=self._headers(), json=payload)
        except httpx.HTTPError as exc:
            raise AdapterError(f'连接 Civitai MCP 服务失败：{scrub_secrets(str(exc), self.token)}') from None

        sid = resp.headers.get('mcp-session-id') or resp.headers.get('Mcp-Session-Id') or ''
        if sid:
            self._session_id = sid
        res = _parse_jsonrpc_response(resp, self.token)
        if isinstance(res.get('protocolVersion'), str) and res['protocolVersion']:
            self._protocol_version = res['protocolVersion']
        self._initialized = True

        if self._session_id:
            try:
                await self._client.post(
                    self.endpoint,
                    headers=self._headers(),
                    json={'jsonrpc': '2.0', 'method': 'notifications/initialized', 'params': {}},
                )
            except httpx.HTTPError:
                pass

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        await self.ensure_initialized()
        assert self._client is not None
        self._rpc_id += 1
        payload = {
            'jsonrpc': '2.0',
            'id': self._rpc_id,
            'method': 'tools/call',
            'params': {
                'name': name,
                'arguments': arguments,
            },
        }
        try:
            resp = await self._client.post(self.endpoint, headers=self._headers(), json=payload)
        except httpx.HTTPError as exc:
            raise AdapterError(f'请求 Civitai MCP 工具 {name} 失败：{scrub_secrets(str(exc), self.token)}') from None

        result = _parse_jsonrpc_response(resp, self.token)
        return _extract_mcp_tool_payload(result, self.token)

    async def upload_image(self, image_bytes: bytes) -> dict[str, Any]:
        data_b64 = base64.b64encode(image_bytes).decode('ascii')
        raw = await self.call_tool('upload_image', {'data': data_b64})
        img_uuid = str(raw.get('uuid') or raw.get('id') or raw.get('imageUuid') or '').strip()
        if not img_uuid:
            raise AdapterError('Civitai 图片上传未返回有效的图像 UUID')
        return {
            'uuid': img_uuid,
            'width': raw.get('width'),
            'height': raw.get('height'),
            'url': str(raw.get('url') or '').strip(),
        }

    async def create_post(
        self,
        *,
        images: list[dict[str, Any]],
        title: str = '',
        detail: str = '',
        tags: list[str] | None = None,
        model_version_id: int | None = None,
        collection_id: int | None = None,
        publish: bool = False,
    ) -> dict[str, Any]:
        # Conforms strictly to Civitai MCP `create_post` inputSchema (`additionalProperties: false`).
        clean_images: list[dict[str, Any]] = []
        for img in images:
            item: dict[str, Any] = {'uuid': str(img['uuid']), 'type': 'image'}
            if img.get('width'):
                item['width'] = int(img['width'])
            if img.get('height'):
                item['height'] = int(img['height'])
            if img.get('techniques'):
                item['techniques'] = [str(t) for t in img['techniques'] if str(t).strip()]
            if img.get('hideMeta') is not None:
                item['hideMeta'] = bool(img['hideMeta'])
            clean_images.append(item)

        args: dict[str, Any] = {
            'images': clean_images,
            'publish': bool(publish),
        }
        if str(title or '').strip():
            args['title'] = str(title).strip()
        if str(detail or '').strip():
            args['detail'] = str(detail).strip()
        clean_tags = [str(t).strip() for t in (tags or []) if str(t).strip()]
        if clean_tags:
            args['tags'] = clean_tags
        if model_version_id is not None and int(model_version_id) > 0:
            args['modelVersionId'] = int(model_version_id)
        if collection_id is not None and int(collection_id) > 0:
            args['collectionId'] = int(collection_id)

        return await self.call_tool('create_post', args)

    async def publish_post(self, post_id: int, *, collection_id: int | None = None) -> dict[str, Any]:
        args: dict[str, Any] = {'id': int(post_id)}
        if collection_id is not None and int(collection_id) > 0:
            args['collectionId'] = int(collection_id)
        return await self.call_tool('publish_post', args)

    async def get_post(self, post_id: int) -> dict[str, Any]:
        return await self.call_tool('get_post', {'id': int(post_id)})


def _normalize_post_response(
    raw: dict[str, Any],
    *,
    fallback_id: int | None = None,
    title: str = '',
    detail: str = '',
    tags: list[str] | None = None,
    nsfw: bool = False,
    published_hint: bool = False,
    model_version_id: int | None = None,
    uploaded_images: list[dict] | None = None,
) -> dict[str, Any]:
    post_obj = raw.get('post') if isinstance(raw.get('post'), dict) else raw
    raw_id = post_obj.get('id') or post_obj.get('postId') or raw.get('postId') or raw.get('id') or fallback_id
    post_id = int(raw_id) if str(raw_id or '').isdigit() else (fallback_id or 0)
    published_at = str(
        post_obj.get('publishedAt')
        or raw.get('publishedAt')
        or post_obj.get('published_at')
        or ''
    ).strip()
    is_published = bool(published_at) or (bool(published_hint) and post_obj.get('status') != 'draft')
    status = 'published' if is_published else 'draft'

    author_raw = post_obj.get('user') or post_obj.get('author') or raw.get('author') or ''
    if isinstance(author_raw, dict):
        author = str(author_raw.get('username') or author_raw.get('name') or '').strip()
    else:
        author = str(author_raw or '').strip()

    proc_ids = raw.get('processingImageIds') or post_obj.get('processingImageIds') or []
    image_count = post_obj.get('imageCount')
    if image_count is None:
        if isinstance(post_obj.get('images'), list):
            image_count = len(post_obj['images'])
        elif uploaded_images is not None:
            image_count = len(uploaded_images)
        else:
            image_count = 0

    url = str(post_obj.get('url') or raw.get('url') or (f'https://civitai.com/posts/{post_id}' if post_id else '')).strip()
    out: dict[str, Any] = {
        'ok': True,
        'post_id': post_id,
        'url': url,
        'status': status,
        'published': is_published,
        'published_at': published_at or None,
        'title': str(post_obj.get('title') if post_obj.get('title') is not None else title).strip(),
        'detail': str(post_obj.get('detail') if post_obj.get('detail') is not None else detail).strip(),
        'tags': list(tags if tags is not None else (post_obj.get('tags') or [])),
        'nsfw': bool(nsfw or post_obj.get('nsfw')),
        'model_version_id': post_obj.get('modelVersionId') or model_version_id,
        'image_count': int(image_count or 0),
        'author': author,
        'processing_image_ids': list(proc_ids) if isinstance(proc_ids, list) else [],
    }
    if uploaded_images is not None:
        out['images'] = uploaded_images
    return out


def _normalize_gallery_ids_from_body(body: dict) -> list[str]:
    raw_list = body.get('gallery_ids')
    if raw_list is None and body.get('gallery_id') not in (None, ''):
        raw_list = [body['gallery_id']]
    if isinstance(raw_list, str):
        raw_list = [s.strip() for s in raw_list.split(',') if s.strip()]
    if not isinstance(raw_list, list) or not raw_list:
        raise ValueError('请提供至少 1 个受控图库作品 ID（gallery_ids）')
    if len(raw_list) > MAX_POST_IMAGES:
        raise ValueError(f'单次最多支持上传 {MAX_POST_IMAGES} 张图片作品')

    out: list[str] = []
    seen: set[str] = set()
    for item in raw_list:
        gid = validate_controlled_id(item, 'gallery_id')
        if gid not in seen:
            seen.add(gid)
            out.append(gid)
    return out


def _ensure_within_gallery_root(local_path: Path, gallery_obj) -> Path:
    resolved = local_path.resolve()
    root_attr = getattr(gallery_obj, 'root', None)
    if root_attr is not None:
        gallery_root = Path(root_attr).resolve()
        if not resolved.is_relative_to(gallery_root):
            raise PermissionError('拒绝读取图库受控目录以外的文件')
    return resolved


async def _load_and_prepare_gallery_images(
    gallery_ids: list[str],
    *,
    db,
    gallery,
    embed_metadata: bool = True,
    extra_model_version_id: int | None = None,
) -> list[dict]:
    installed_models = db.list('models') if db else []
    prepared_items: list[dict] = []

    for gid in gallery_ids:
        row = db.get('gallery', gid)
        if not row:
            raise KeyError(f'图库作品不存在：{gid}')
        if row.get('media_type') == 'video':
            raise TypeError(f'作品 {gid} 是视频文件，Civitai 图片上传/发帖仅支持图库图片作品')
        local_file = await gallery.ensure_local_file(row)
        safe_file = _ensure_within_gallery_root(local_file, gallery)
        raw_bytes = await asyncio.to_thread(safe_file.read_bytes)
        img_bytes, mime_type, width, height, meta = await asyncio.to_thread(
            prepare_image_bytes_for_civitai,
            raw_bytes,
            row=row,
            installed_models=installed_models,
            embed_metadata=embed_metadata,
            extra_model_version_id=extra_model_version_id,
        )
        prepared_items.append({
            'gallery_id': gid,
            'filename': row.get('filename') or safe_file.name,
            'bytes': img_bytes,
            'mime_type': mime_type,
            'width': width,
            'height': height,
            'metadata': meta,
        })
    return prepared_items


def register_civitai_publish_routes(
    router: APIRouter,
    *,
    get_db: Callable,
    get_drive: Callable,
    get_settings: Callable,
    get_gallery: Callable,
    client_factory_getter: Callable | None = None,
) -> None:
    """Attach Civitai image upload and post creation/publishing/query routes to the Civitai router."""

    def _client_factory():
        if callable(client_factory_getter):
            return client_factory_getter()
        return None

    def _require_civitai_token() -> str:
        eff = get_effective_tokens(get_drive(), get_settings())
        return eff['civitai_token']

    @router.post('/api/civitai/upload')
    async def civitai_upload_images(request: Request):
        body = await read_json_dict(request)
        try:
            ensure_no_host_path_fields(body)
        except PermissionError as exc:
            return coded_error(400, str(exc), 'forbidden_local_path')

        tok = _require_civitai_token()
        if not tok:
            return coded_error(
                400,
                '尚未配置 Civitai API Key，请先在「设置」中配置具备 MediaWrite / Full 权限的 Civitai API Key',
                'civitai_token_missing',
            )

        db = get_db()
        gallery = get_gallery()
        if db is None or gallery is None:
            raise HTTPException(503, '图库服务尚未就绪')

        try:
            gallery_ids = _normalize_gallery_ids_from_body(body)
            embed_metadata = bool(body.get('embed_metadata', True))
            extra_vid = int(body['model_version_id']) if body.get('model_version_id') not in (None, '') else None
            prepared = await _load_and_prepare_gallery_images(
                gallery_ids,
                db=db,
                gallery=gallery,
                embed_metadata=embed_metadata,
                extra_model_version_id=extra_vid,
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        except KeyError as exc:
            raise HTTPException(404, str(exc.args[0])) from None
        except TypeError as exc:
            return coded_error(400, str(exc), 'media_not_image')
        except FileNotFoundError:
            raise HTTPException(404, '原图不可用') from None
        except PermissionError as exc:
            return coded_error(400, str(exc), 'forbidden_local_path')

        uploaded: list[dict] = []
        try:
            async with CivitaiMcpSession(tok, client_factory=_client_factory()) as mcp_sess:
                for item in prepared:
                    up = await mcp_sess.upload_image(item['bytes'])
                    meta_copy = {k: v for k, v in item['metadata'].items() if k != 'parameters_text'}
                    uploaded.append({
                        'gallery_id': item['gallery_id'],
                        'uuid': up['uuid'],
                        'width': up.get('width') or item['width'],
                        'height': up.get('height') or item['height'],
                        'url': up.get('url') or '',
                        'metadata_embedded': bool(embed_metadata and item['metadata'].get('parameters_text')),
                        'metadata': meta_copy,
                    })
            return {'ok': True, 'images': uploaded}
        except PermissionError as exc:
            return coded_error(403, str(exc), 'civitai_auth_failed')
        except AdapterError as exc:
            raise HTTPException(502, str(exc)) from None

    @router.post('/api/civitai/posts')
    async def civitai_create_post(request: Request):
        body = await read_json_dict(request)
        try:
            ensure_no_host_path_fields(body)
        except PermissionError as exc:
            return coded_error(400, str(exc), 'forbidden_local_path')

        tok = _require_civitai_token()
        if not tok:
            return coded_error(
                400,
                '尚未配置 Civitai API Key，请先在「设置」中配置具备 MediaWrite / Full 权限的 Civitai API Key',
                'civitai_token_missing',
            )

        db = get_db()
        gallery = get_gallery()
        if db is None or gallery is None:
            raise HTTPException(503, '图库服务尚未就绪')

        title = str(body.get('title') or '').strip()[:200]
        detail = str(
            body.get('detail') if body.get('detail') is not None else (body.get('description') or '')
        ).strip()[:10000]
        tags = normalize_trigger_words(body.get('tags'))[:30]
        nsfw = bool(body.get('nsfw', False))
        if nsfw and not any(t.lower() == 'nsfw' for t in tags):
            tags.append('nsfw')
        publish = bool(body.get('publish', False))
        embed_metadata = bool(body.get('embed_metadata', True))
        hide_meta = bool(body.get('hide_meta', False))

        model_version_id = None
        if body.get('model_version_id') not in (None, ''):
            if isinstance(body['model_version_id'], bool) or not str(body['model_version_id']).strip().isdigit():
                raise HTTPException(400, 'model_version_id 须为正整数')
            model_version_id = int(str(body['model_version_id']).strip())
            if model_version_id <= 0:
                raise HTTPException(400, 'model_version_id 须为正整数')

        collection_id = None
        if body.get('collection_id') not in (None, ''):
            if isinstance(body['collection_id'], bool) or not str(body['collection_id']).strip().isdigit():
                raise HTTPException(400, 'collection_id 须为正整数')
            collection_id = int(str(body['collection_id']).strip())
            if collection_id <= 0:
                raise HTTPException(400, 'collection_id 须为正整数')

        try:
            gallery_ids = _normalize_gallery_ids_from_body(body)
            prepared = await _load_and_prepare_gallery_images(
                gallery_ids,
                db=db,
                gallery=gallery,
                embed_metadata=embed_metadata,
                extra_model_version_id=model_version_id,
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        except KeyError as exc:
            raise HTTPException(404, str(exc.args[0])) from None
        except TypeError as exc:
            return coded_error(400, str(exc), 'media_not_image')
        except FileNotFoundError:
            raise HTTPException(404, '原图不可用') from None
        except PermissionError as exc:
            return coded_error(400, str(exc), 'forbidden_local_path')

        uploaded_summaries: list[dict] = []
        post_images_payload: list[dict] = []

        try:
            async with CivitaiMcpSession(tok, client_factory=_client_factory()) as mcp_sess:
                for item in prepared:
                    up = await mcp_sess.upload_image(item['bytes'])
                    w = up.get('width') or item['width']
                    h = up.get('height') or item['height']
                    meta_copy = {k: v for k, v in item['metadata'].items() if k != 'parameters_text'}
                    uploaded_summaries.append({
                        'gallery_id': item['gallery_id'],
                        'uuid': up['uuid'],
                        'width': w,
                        'height': h,
                        'metadata_embedded': bool(embed_metadata and item['metadata'].get('parameters_text')),
                        'resources': meta_copy.get('resources') or [],
                    })
                    post_images_payload.append({
                        'uuid': up['uuid'],
                        'width': w,
                        'height': h,
                        'type': 'image',
                        'techniques': item['metadata'].get('techniques') or ['txt2img'],
                        'hideMeta': hide_meta,
                    })

                post_raw = await mcp_sess.create_post(
                    images=post_images_payload,
                    title=title,
                    detail=detail,
                    tags=tags,
                    model_version_id=model_version_id,
                    collection_id=collection_id,
                    publish=publish,
                )

            return _normalize_post_response(
                post_raw,
                title=title,
                detail=detail,
                tags=tags,
                nsfw=nsfw,
                published_hint=publish,
                model_version_id=model_version_id,
                uploaded_images=uploaded_summaries,
            )
        except PermissionError as exc:
            return coded_error(403, str(exc), 'civitai_auth_failed')
        except AdapterError as exc:
            raise HTTPException(502, str(exc)) from None

    @router.post('/api/civitai/posts/{post_id}/publish')
    async def civitai_publish_post(post_id: int, request: Request):
        if post_id <= 0:
            raise HTTPException(400, 'post_id 须为正整数')
        body = await read_json_dict(request, allow_empty=True)
        tok = _require_civitai_token()
        if not tok:
            return coded_error(
                400,
                '尚未配置 Civitai API Key，请先在「设置」中配置具备 MediaWrite / Full 权限的 Civitai API Key',
                'civitai_token_missing',
            )

        collection_id = None
        if body.get('collection_id') not in (None, ''):
            if isinstance(body['collection_id'], bool) or not str(body['collection_id']).strip().isdigit():
                raise HTTPException(400, 'collection_id 须为正整数')
            collection_id = int(str(body['collection_id']).strip())

        try:
            async with CivitaiMcpSession(tok, client_factory=_client_factory()) as mcp_sess:
                raw = await mcp_sess.publish_post(post_id, collection_id=collection_id)
            return _normalize_post_response(raw, fallback_id=post_id, published_hint=True)
        except PermissionError as exc:
            return coded_error(403, str(exc), 'civitai_auth_failed')
        except AdapterError as exc:
            raise HTTPException(502, str(exc)) from None

    @router.get('/api/civitai/posts/{post_id}')
    async def civitai_get_post(post_id: int):
        if post_id <= 0:
            raise HTTPException(400, 'post_id 须为正整数')
        tok = _require_civitai_token()
        if not tok:
            return coded_error(
                400,
                '尚未配置 Civitai API Key，请先在「设置」中配置有效的 Civitai API Key',
                'civitai_token_missing',
            )

        try:
            async with CivitaiMcpSession(tok, client_factory=_client_factory()) as mcp_sess:
                raw = await mcp_sess.get_post(post_id)
            return _normalize_post_response(raw, fallback_id=post_id, published_hint=False)
        except PermissionError as exc:
            return coded_error(403, str(exc), 'civitai_auth_failed')
        except AdapterError as exc:
            raise HTTPException(502, str(exc)) from None
