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


def create_creative_studio_router(
    *, get_db, get_gallery, get_workflows, get_llm_runtime, get_data_dir,
) -> APIRouter:
    router = APIRouter()

    @router.get('/api/studio/versions')
    async def studio_versions():
        return [{k: row[k] for k in ('id', 'project', 'chapter', 'pipeline', 'created_at')}
                for row in get_db().list('studio_versions')]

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
        return get_db().save('studio_versions', {
            'project': project, 'chapter': str(draft.get('chapter', ''))[:40],
            'pipeline': pipeline, 'draft': draft,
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
