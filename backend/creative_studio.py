"""Creative Studio FastAPI router & public facade for Comic, Doujinshi, and AI Short Drama workflows.

Decomposed into focused submodules under `backend.studio_engine` (`blueprints`, `storyboard`,
`compositor`, `exporters`) while re-exporting all public constants, functions, and extension hooks.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import re
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response

from .civitai import read_json_dict
from .database import gallery_summary
from .gallery import normalize_project_name
from .studio_engine import (  # noqa: F401
    ASPECT_DIMENSIONS, BUBBLE_STYLES, CREATIVE_PIPELINES, MAX_BOOKLET_PAGES, MAX_CANVAS_DIM,
    MAX_WEBTOON_HEIGHT, MIN_CANVAS_DIM, PAGE_TEMPLATES, SHOT_TYPES, STUDIO_BLUEPRINTS, STYLE_PRESETS,
    _draw_speech_bubble, _load_font, _parse_hex_color, _safe_upload_path, _wrap_bubble_text,
    align_h3_frames, apply_manga_tone, breakdown_storyboard, build_cbz_archive_bytes,
    build_character_anchor_phrase, build_comic_info_xml, clear_custom_studio_presets,
    compose_page_from_paths, get_studio_blueprints_payload, normalize_character_bible,
    register_page_template, register_studio_blueprint, render_composed_page_bytes,
    render_webtoon_strip_bytes, resolve_compose_template, safe_upload_path,
    stage_gallery_image_to_uploads,
)


def _summarize_version_draft(draft: dict | None) -> dict:
    data = draft if isinstance(draft, dict) else {}
    chars = data.get('characters') if isinstance(data.get('characters'), list) else []
    shots = data.get('shots') if isinstance(data.get('shots'), list) else []
    panels = data.get('panelSlots') if isinstance(data.get('panelSlots'), list) else []
    character_count = sum(
        1 for c in chars
        if isinstance(c, dict) and (str(c.get('name') or '').strip() or str(c.get('appearance') or '').strip())
    )
    shot_count = sum(1 for s in shots if isinstance(s, dict))
    filled_panel_count = sum(
        1 for p in panels
        if isinstance(p, dict) and (
            str(p.get('imageId') or p.get('image_id') or '').strip()
            or str(p.get('text') or p.get('dialogue') or '').strip()
        )
    )
    return {
        'character_count': character_count,
        'shot_count': shot_count,
        'filled_panel_count': filled_panel_count,
    }


def _format_version_summary(row: dict) -> dict:
    draft_obj = row.get('draft') if isinstance(row.get('draft'), dict) else {}
    fallback = _summarize_version_draft(draft_obj)
    raw_note = row['note'] if ('note' in row and row['note'] is not None) else draft_obj.get('note', '')
    return {
        'id': row['id'],
        'project': row.get('project', ''),
        'chapter': row.get('chapter', ''),
        'pipeline': row.get('pipeline', ''),
        'note': str(raw_note or '').strip()[:160],
        'character_count': int(row['character_count']) if row.get('character_count') is not None else fallback['character_count'],
        'shot_count': int(row['shot_count']) if row.get('shot_count') is not None else fallback['shot_count'],
        'filled_panel_count': int(row['filled_panel_count']) if row.get('filled_panel_count') is not None else fallback['filled_panel_count'],
        'created_at': row.get('created_at', ''),
        'updated_at': row.get('updated_at', row.get('created_at', '')),
    }


_OPTIONAL_CHAR_KEYS = ('gender_tag', 'lora_id', 'lora_name', 'lora_weight', 'trigger_words')


def _format_character_record(row: dict) -> dict:
    tags = row.get('tags') if isinstance(row.get('tags'), list) else []
    out = {
        'id': str(row.get('id') or ''),
        'name': str(row.get('name') or '')[:60],
        'appearance': str(row.get('appearance') or '')[:500],
        'outfit': str(row.get('outfit') or '')[:500],
        'ref_image_id': str(row.get('ref_image_id') or '')[:120],
        'tags': [str(t).strip()[:40] for t in tags if str(t or '').strip()][:12],
        'notes': str(row.get('notes') or '')[:400],
        'created_at': str(row.get('created_at') or ''),
        'updated_at': str(row.get('updated_at') or row.get('created_at') or ''),
    }
    for key in _OPTIONAL_CHAR_KEYS:
        if key in row and row[key] not in (None, '', []):
            out[key] = row[key]
    return out


def _normalize_character_payload(data: dict, *, existing: dict | None = None) -> dict:
    if not isinstance(data, dict):
        raise HTTPException(400, '角色数据必须是 JSON 对象')
    base = dict(existing or {})

    if existing is None or 'name' in data:
        raw_name = data.get('name')
        name = str(raw_name if raw_name is not None else '').strip()
        if not name:
            raise HTTPException(400, '请填写角色名称')
        if len(name) > 60:
            raise HTTPException(400, '角色名称不能超过 60 个字符')
    else:
        name = str(base.get('name') or '').strip()[:60]
        if not name:
            raise HTTPException(400, '请填写角色名称')

    def _str_field(key: str, limit: int) -> str:
        val = data.get(key) if key in data else base.get(key, '')
        return str(val if val is not None else '').strip()[:limit]

    if 'ref_image_id' in data:
        raw_ref = data.get('ref_image_id')
    elif 'refImageId' in data:
        raw_ref = data.get('refImageId')
    elif 'reference' in data:
        raw_ref = data.get('reference')
    else:
        raw_ref = base.get('ref_image_id', '')
    ref_image_id = str(raw_ref if raw_ref is not None else '').strip()[:120]

    if 'notes' in data:
        raw_notes = data.get('notes')
    elif 'note' in data:
        raw_notes = data.get('note')
    else:
        raw_notes = base.get('notes', '')
    notes = str(raw_notes if raw_notes is not None else '').strip()[:400]

    if 'tags' in data:
        raw_tags = data.get('tags')
        if raw_tags is None or raw_tags == '':
            tags: list[str] = []
        elif isinstance(raw_tags, str):
            tags = [t.strip()[:40] for t in re.split(r'[,，]+', raw_tags) if t.strip()]
        elif isinstance(raw_tags, list):
            if any(isinstance(t, (dict, list)) for t in raw_tags):
                raise HTTPException(400, '角色标签必须是字符串列表')
            tags = [str(t).strip()[:40] for t in raw_tags if str(t if t is not None else '').strip()]
        else:
            raise HTTPException(400, '角色标签必须是字符串列表')
        tags = list(dict.fromkeys(tags))[:12]
    else:
        prev_tags = base.get('tags') if isinstance(base.get('tags'), list) else []
        tags = [str(t).strip()[:40] for t in prev_tags if str(t or '').strip()][:12]

    record: dict = {
        **{k: v for k, v in base.items() if k in ('id', 'created_at', *_OPTIONAL_CHAR_KEYS)},
        'name': name,
        'appearance': _str_field('appearance', 500),
        'outfit': _str_field('outfit', 500),
        'ref_image_id': ref_image_id,
        'tags': tags,
        'notes': notes,
    }

    if existing is None and data.get('id') is not None:
        clean_id = re.sub(r'[\x00-\x1f]+', '', str(data.get('id') or '').strip())[:120]
        if clean_id:
            record['id'] = clean_id

    if 'gender_tag' in data:
        gt = str(data.get('gender_tag') or '').strip()[:40]
        if gt:
            record['gender_tag'] = gt
        else:
            record.pop('gender_tag', None)
    if 'lora_id' in data:
        lid = str(data.get('lora_id') or '').strip()[:120]
        if lid:
            record['lora_id'] = lid
        else:
            record.pop('lora_id', None)
    if 'lora_name' in data:
        lname = str(data.get('lora_name') or '').strip()[:160]
        if lname:
            record['lora_name'] = lname
        else:
            record.pop('lora_name', None)
    if 'lora_weight' in data:
        raw_lw = data.get('lora_weight')
        if raw_lw in (None, ''):
            record.pop('lora_weight', None)
        else:
            try:
                lw = float(raw_lw)
            except (TypeError, ValueError):
                raise HTTPException(400, 'lora_weight 必须是数字') from None
            record['lora_weight'] = round(max(0.0, min(2.0, lw)), 2)
    if 'trigger_words' in data:
        raw_tw = data.get('trigger_words')
        if raw_tw is None or raw_tw == '':
            record.pop('trigger_words', None)
        elif isinstance(raw_tw, str):
            tw = [s.strip()[:80] for s in re.split(r'[,，]+', raw_tw) if s.strip()][:16]
            if tw:
                record['trigger_words'] = tw
            else:
                record.pop('trigger_words', None)
        elif isinstance(raw_tw, list):
            tw = [str(s).strip()[:80] for s in raw_tw if str(s or '').strip()][:16]
            if tw:
                record['trigger_words'] = tw
            else:
                record.pop('trigger_words', None)

    return record


def create_creative_studio_router(
    *, get_db, get_gallery, get_workflows, get_llm_runtime, get_data_dir,
) -> APIRouter:
    router = APIRouter()

    @router.get('/api/studio/characters')
    async def list_studio_characters():
        rows = [_format_character_record(row) for row in get_db().list('studio_characters')]
        rows.sort(key=lambda r: str(r.get('updated_at') or r.get('created_at') or ''), reverse=True)
        return rows

    @router.post('/api/studio/characters', status_code=201)
    async def create_or_import_studio_characters(request: Request):
        body = await read_json_dict(request)
        db = get_db()
        if 'items' in body:
            items = body.get('items')
            if not isinstance(items, list):
                raise HTTPException(400, 'items 必须是角色数组')
            if len(items) > 200:
                raise HTTPException(400, '单次最多批量导入 200 个角色')
            saved_items = []
            for item in items:
                if not isinstance(item, dict):
                    raise HTTPException(400, '批量导入的每一项必须是角色对象')
                raw_id = re.sub(r'[\x00-\x1f]+', '', str(item.get('id') or '').strip())[:120]
                prev = db.get('studio_characters', raw_id) if raw_id else None
                normalized = _normalize_character_payload(item, existing=prev)
                if raw_id:
                    normalized['id'] = raw_id
                saved_items.append(_format_character_record(db.save('studio_characters', normalized)))
            return {'ok': True, 'items': saved_items, 'count': len(saved_items)}

        raw_id = re.sub(r'[\x00-\x1f]+', '', str(body.get('id') or '').strip())[:120]
        prev = db.get('studio_characters', raw_id) if raw_id else None
        normalized = _normalize_character_payload(body, existing=prev)
        if raw_id:
            normalized['id'] = raw_id
        saved = db.save('studio_characters', normalized)
        return _format_character_record(saved)

    @router.patch('/api/studio/characters/{char_id}')
    async def update_studio_character(char_id: str, request: Request):
        db = get_db()
        existing = db.get('studio_characters', char_id)
        if not existing:
            raise HTTPException(404, '角色不存在')
        body = await read_json_dict(request)
        normalized = _normalize_character_payload(body, existing=existing)
        saved = db.save('studio_characters', normalized)
        return _format_character_record(saved)

    @router.delete('/api/studio/characters/{char_id}')
    async def delete_studio_character(char_id: str):
        get_db().delete('studio_characters', char_id)
        return {'ok': True}

    @router.get('/api/studio/versions')
    async def studio_versions():
        return [_format_version_summary(row) for row in get_db().list('studio_versions')]

    @router.get('/api/studio/versions/{version_id}')
    async def load_version(version_id: str):
        row = get_db().get('studio_versions', version_id)
        if not row:
            raise HTTPException(404, '版本不存在')
        return row

    @router.post('/api/studio/versions', status_code=201)
    async def save_version(request: Request):
        draft = await read_json_dict(request)
        if len(json.dumps(draft, ensure_ascii=False).encode()) > 2 * 1024 * 1024:
            raise HTTPException(413, '项目版本超过 2 MB')
        project = normalize_project_name(draft.get('project'))
        pipeline = str(draft.get('pipelineId', '')).strip()
        if not project or not pipeline or not isinstance(draft.get('script'), str):
            raise HTTPException(400, '请填写项目名并选择创作类型')
        for field in ('shots', 'characters', 'panelSlots'):
            items = draft.get(field)
            if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
                raise HTTPException(400, '角色、分镜或拼版数据无效')
        counts = _summarize_version_draft(draft)
        note = str(draft.get('note') or '').strip()[:160]
        return get_db().save('studio_versions', {
            'project': project,
            'chapter': str(draft.get('chapter', ''))[:40],
            'pipeline': pipeline,
            'note': note,
            **counts,
            'draft': draft,
        })

    @router.delete('/api/studio/versions/{version_id}')
    async def remove_version(version_id: str):
        get_db().delete('studio_versions', version_id)
        return {'ok': True}

    @router.get('/api/studio/blueprints')
    async def studio_blueprints():
        return get_studio_blueprints_payload(get_workflows())

    @router.post('/api/studio/storyboard')
    async def studio_storyboard(request: Request):
        body = await read_json_dict(request)
        try:
            return await breakdown_storyboard(body, llm_runtime=get_llm_runtime())
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    async def _resolve_image_sources(refs: list) -> list[Path | None]:
        db, gal = get_db(), get_gallery()
        uploads_dir = Path(get_data_dir()) / 'uploads'
        resolved: list[Path | None] = []
        for ref in refs:
            if not ref:
                resolved.append(None)
                continue
            ref_str = str(ref).strip()
            row = db.get('gallery', ref_str) if db is not None else None
            if row:
                if row.get('media_type') == 'video':
                    raise HTTPException(400, f'素材 {ref_str} 是视频，漫画拼版仅支持图片作品')
                try:
                    resolved.append(await gal.ensure_local_file(row, trim=False))
                except FileNotFoundError as exc:
                    raise HTTPException(404, f'作品原图不可用：{ref_str}') from exc
                continue
            up_path = _safe_upload_path(uploads_dir, ref_str)
            if up_path is not None:
                resolved.append(up_path)
                continue
            raise HTTPException(404, f'找不到图片素材：{ref_str}')
        return resolved

    @router.post('/api/studio/stage-upload')
    async def studio_stage_upload(request: Request):
        gal, db = get_gallery(), get_db()
        if gal is None or db is None:
            raise HTTPException(503, '图库服务尚未就绪')
        body = await read_json_dict(request)
        ref_str = str(body.get('gallery_id') or body.get('id') or '').strip()
        if not ref_str:
            raise HTTPException(400, '缺少 gallery_id')
        try:
            return await stage_gallery_image_to_uploads(Path(get_data_dir()) / 'uploads', ref_str, db=db, gallery=gal)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from None
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @router.post('/api/studio/compose-page')
    async def studio_compose_page(request: Request):
        gal = get_gallery()
        if gal is None:
            raise HTTPException(503, '图库服务尚未就绪')
        body = await read_json_dict(request)
        try:
            template = resolve_compose_template(body, PAGE_TEMPLATES)
            project = normalize_project_name(body.get('project'))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

        panel_refs = body.get('panel_images')
        if not isinstance(panel_refs, list) or not any(bool(x) for x in panel_refs):
            raise HTTPException(400, '请至少为一个分格选择图片')
        if len(panel_refs) > 12:
            raise HTTPException(400, '单页最多支持 12 个分格图片')

        tone_mode = str(body.get('tone_mode') or 'color').strip().lower()
        if tone_mode not in {'color', 'manga_ink', 'screentone'}:
            raise HTTPException(400, 'tone_mode 仅支持 color、manga_ink 或 screentone')

        paths = await _resolve_image_sources(panel_refs[:len(template['panels'])])
        try:
            png_bytes = await asyncio.to_thread(
                compose_page_from_paths, paths, template=template, body=body, tone_mode=tone_mode
            )
        except (ValueError, TypeError) as exc:
            raise HTTPException(400, str(exc)) from None
        except OSError as exc:
            raise HTTPException(400, f'图片素材无法解码或已损坏：{exc}') from None
        finally:
            if hasattr(gal, 'should_prune_local') and gal.should_prune_local():
                gal._schedule_trim()

        meta_params = {
            'mode': 'studio_compose',
            'chapter': str(body.get('chapter') or '')[:40],
            'workflow_id': f'compose-{template["id"]}',
            'prompt': f'漫画拼版合成（{template["name"]} · {tone_mode}）',
            'template_id': template['id'],
            'tone_mode': tone_mode,
            'reading_order': template.get('reading_order', 'rtl'),
            'source_panel_ids': [str(r) for r in panel_refs if r],
            **({'project': project} if project else {}),
        }
        saved = await gal.archive(
            'studio-compose', png_bytes, f'manga_page_{template["id"]}.png', meta_params,
            parent_id=next((str(r) for r in panel_refs if r and get_db().get('gallery', str(r))), None),
            project=project,
            tags=['漫画拼版', tone_mode],
        )
        return {'ok': True, 'item': gallery_summary(saved)}

    @router.post('/api/studio/export-booklet')
    async def studio_export_booklet(request: Request):
        gal, db = get_gallery(), get_db()
        if gal is None or db is None:
            raise HTTPException(503, '图库服务尚未就绪')
        body = await read_json_dict(request)
        item_ids = body.get('item_ids')
        if not isinstance(item_ids, list) or not item_ids:
            raise HTTPException(400, '请至少选择 1 页图片用于导出成册')
        if len(item_ids) > MAX_BOOKLET_PAGES:
            raise HTTPException(400, f'单册最多支持打包 {MAX_BOOKLET_PAGES} 页')
        clean_ids = [str(x).strip() for x in item_ids if str(x).strip()]
        if not clean_ids:
            raise HTTPException(400, '请至少选择 1 页有效图片')

        paths = [p for p in (await _resolve_image_sources(clean_ids)) if p is not None]
        if not paths:
            raise HTTPException(400, '未找到可导出的图片文件')

        fmt = str(body.get('format') or 'cbz').strip().lower()
        title = str(body.get('title') or body.get('project') or 'DrawingStudio_Booklet').strip()[:80]
        reading_direction = str(body.get('reading_direction') or 'rtl').strip().lower()
        if reading_direction not in {'rtl', 'ltr'}:
            reading_direction = 'rtl'

        try:
            if fmt == 'webtoon_strip':
                try:
                    project = normalize_project_name(body.get('project'))
                except ValueError as exc:
                    raise HTTPException(400, str(exc)) from None
                tone_mode = str(body.get('tone_mode') or 'color').strip().lower()
                if tone_mode not in {'color', 'manga_ink', 'screentone'}:
                    tone_mode = 'color'
                try:
                    raw_tw, raw_gap = body.get('target_width'), body.get('gap')
                    strip_bytes = await asyncio.to_thread(
                        render_webtoon_strip_bytes, paths,
                        target_width=960 if raw_tw in (None, '') else int(raw_tw),
                        gap=0 if raw_gap in (None, '') else int(raw_gap),
                        background=str(body.get('background') or '#ffffff'),
                        tone_mode=tone_mode,
                    )
                except (ValueError, TypeError) as exc:
                    raise HTTPException(400, str(exc)) from None
                except OSError as exc:
                    raise HTTPException(400, f'图片素材无法解码或已损坏：{exc}') from None
                saved = await gal.archive(
                    'studio-webtoon-strip', strip_bytes, 'webtoon_long_strip.png',
                    {
                        'mode': 'webtoon_strip', 'workflow_id': 'studio-webtoon-strip',
                        'prompt': f'{title} · 条漫长图拼接（共 {len(paths)} 页）',
                        'source_page_ids': clean_ids,
                        **({'project': project} if project else {}),
                    },
                    parent_id=clean_ids[0], project=project,
                    tags=['条漫长图'],
                )
                return {'ok': True, 'format': 'webtoon_strip', 'item': gallery_summary(saved)}

            if fmt != 'cbz':
                raise HTTPException(400, 'format 仅支持 cbz 或 webtoon_strip')

            cbz_bytes = await asyncio.to_thread(
                build_cbz_archive_bytes, paths, title=title,
                chapter_label=str(body.get('chapter_label') or '')[:40],
                kind=str(body.get('kind') or 'comic')[:20],
                author=str(body.get('author') or '').strip()[:80],
                series=str(body.get('series') or '').strip()[:80],
                summary=str(body.get('summary') or '').strip()[:600],
                reading_direction=reading_direction,
            )
        finally:
            if hasattr(gal, 'should_prune_local') and gal.should_prune_local():
                gal._schedule_trim()
        safe_ascii = re.sub(r'[^A-Za-z0-9._-]+', '_', title).strip('_') or 'doujinshi_booklet'
        utf8_name = quote(f'{title}.cbz')
        return Response(
            content=cbz_bytes,
            media_type='application/vnd.comicbook+zip',
            headers={'Content-Disposition': f'attachment; filename="{safe_ascii}.cbz"; filename*=UTF-8\'\'{utf8_name}'},
        )

    return router
