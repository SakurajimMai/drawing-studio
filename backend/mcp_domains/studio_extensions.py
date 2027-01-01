"""MCP tools for 4-Stage Creative Studio (blueprints, Character Bible, versions, compositor, webtoon strip, multi-page comics) & Extensions."""
from __future__ import annotations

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
    Revision,
    Script,
    _api,
    _page,
    _pick,
    reject_host_paths,
    sanitize_text,
    strip_unsafe_fields,
)


def _comic(job: dict[str, Any], page: int = 1) -> dict[str, Any]:
    result = _pick(
        job,
        'id title project kind status revision use_llm total_pages total_panels ready_pages ready_panels warning error notes',
    )
    if result.get('error'):
        result['error'] = sanitize_text(result['error'])
    if result.get('warning'):
        result['warning'] = sanitize_text(result['warning'])
    result['chapters'] = [_pick(c, 'label start count book_id') for c in job['chapters']]
    if page > len(job['pages']):
        raise ToolError('漫画页码越界')
    current = job['pages'][page - 1]
    result['page'] = {
        'number': page,
        'layout': current['layout'],
        'image_id': current['image_id'],
        'panels': [_pick(p, 'visual dialogue speaker image_id task_id') for p in current['panels']],
    }
    return strip_unsafe_fields(result)


def _sanitized_studio_gallery_item(item: dict[str, Any]) -> dict[str, Any]:
    clean = strip_unsafe_fields(
        _pick(
            item,
            'id filename project media_type width height tags archive_status preview_url thumbnail_url created_at',
        )
    )
    if item.get('id'):
        clean['download_url'] = f"/api/gallery/{item['id']}/download"
    return clean


def _sanitize_extensions_summary(data: dict[str, Any]) -> dict[str, Any]:
    manifests = [
        _pick(m, 'id name version description author enabled loaded counts')
        for m in (data.get('manifests') or [])
        if isinstance(m, dict)
    ]
    plugins = [
        _pick(p, 'id name version description author enabled loaded routers hooks mutators')
        for p in (data.get('plugins') or [])
        if isinstance(p, dict)
    ]
    errors = [
        {
            k: (sanitize_text(err[k]) if k == 'error' else err[k])
            for k in ('kind', 'id', 'section', 'error')
            if k in err
        }
        for err in (data.get('errors') or [])
        if isinstance(err, dict)
    ]
    return {
        'ok': bool(data.get('ok', True)),
        'python_plugins_enabled': bool(data.get('python_plugins_enabled')),
        'manifests': manifests,
        'plugins': plugins,
        'workflow_mutators': strip_unsafe_fields(list(data.get('workflow_mutators') or [])),
        'loader_mappings': strip_unsafe_fields(list(data.get('loader_mappings') or [])),
        'errors': errors,
    }


def register_studio_and_extension_tools(server: MCPServer) -> None:
    # --- Domain 7: 4-Stage Creative Studio & Multi-Page Comics ---

    @server.tool(annotations=READ)
    async def list_studio_blueprints(ctx: Context) -> dict[str, Any]:
        """List Creative Studio pipelines, storyboard blueprints, comic page templates, bubble styles, shot types, and style presets (0 CU)."""
        data = await _api(ctx, '/api/studio/blueprints')
        return {
            'pipelines': strip_unsafe_fields(data.get('pipelines') or []),
            'blueprints': strip_unsafe_fields(data.get('blueprints') or {}),
            'page_templates': strip_unsafe_fields(data.get('page_templates') or []),
            'shot_types': strip_unsafe_fields(data.get('shot_types') or []),
            'style_presets': strip_unsafe_fields(data.get('style_presets') or []),
            'bubble_styles': strip_unsafe_fields(data.get('bubble_styles') or []),
            'creative_workflows': [
                _pick(w, 'id name mode builtin category badges')
                for w in (data.get('creative_workflows') or [])
                if isinstance(w, dict)
            ],
        }

    @server.tool(annotations=READ)
    async def list_studio_characters(ctx: Context) -> dict[str, Any]:
        """List shared Character Bible entries (appearance anchors, outfits, reference gallery IDs, bound LoRAs & trigger words)."""
        rows = await _api(ctx, '/api/studio/characters')
        items = [strip_unsafe_fields(r) for r in (rows or []) if isinstance(r, dict)]
        return {'total': len(items), 'items': items}

    @server.tool(annotations=WRITE)
    async def save_studio_character(
        ctx: Context,
        name: Annotated[str, Field(max_length=60)] = '',
        character_id: Identifier | None = None,
        appearance: Annotated[str, Field(max_length=500)] | None = None,
        outfit: Annotated[str, Field(max_length=500)] | None = None,
        gender_tag: Annotated[str, Field(max_length=40)] | None = None,
        ref_image_id: Identifier | None = None,
        lora_id: Annotated[str, Field(max_length=120)] | None = None,
        lora_name: Annotated[str, Field(max_length=160)] | None = None,
        lora_weight: Annotated[float, Field(ge=0.0, le=2.0)] | None = None,
        trigger_words: list[Annotated[str, Field(min_length=1, max_length=80)]] | None = None,
        tags: list[Annotated[str, Field(min_length=1, max_length=40)]] | None = None,
        notes: Annotated[str, Field(max_length=400)] | None = None,
    ) -> dict[str, Any]:
        """Create or update a Character Bible entry (`/api/studio/characters*`) with appearance, outfit, `ref_image_id`, character LoRA and trigger words."""
        if lora_id and ('/' in lora_id or '\\' in lora_id or '..' in lora_id):
            raise ToolError('lora_id 仅支持模型 ID 或文件名，禁止包含路径')
        if lora_name and ('/' in lora_name or '\\' in lora_name or '..' in lora_name):
            raise ToolError('lora_name 仅支持模型名称或文件名，禁止包含路径')
        candidates: dict[str, Any] = {
            'appearance': appearance,
            'outfit': outfit,
            'gender_tag': gender_tag,
            'ref_image_id': ref_image_id,
            'lora_id': lora_id,
            'lora_name': lora_name,
            'lora_weight': lora_weight,
            'trigger_words': trigger_words,
            'tags': tags,
            'notes': notes,
        }
        body = {k: v for k, v in candidates.items() if v is not None}
        if name.strip():
            body['name'] = name.strip()
        if character_id is not None and not name.strip():
            if not body:
                raise ToolError('更新角色请至少提供一个要修改的字段')
            saved = await _api(ctx, f'/api/studio/characters/{character_id}', body=body, method='PATCH')
        else:
            if not name.strip():
                raise ToolError('新建角色必须提供 name')
            if character_id is not None:
                body['id'] = character_id
            saved = await _api(ctx, '/api/studio/characters', body=body)
        return strip_unsafe_fields(saved)

    @server.tool(annotations=EDIT)
    async def delete_studio_character(ctx: Context, character_id: Identifier) -> dict[str, Any]:
        """Delete a Character Bible entry by ID."""
        return strip_unsafe_fields(await _api(ctx, f'/api/studio/characters/{character_id}', method='DELETE'))

    @server.tool(annotations=READ)
    async def list_studio_versions(
        ctx: Context,
        project: str = '',
        page: Page = 1,
        limit: Limit = 20,
    ) -> dict[str, Any]:
        """List saved Creative Studio project version snapshots."""
        rows = await _api(ctx, '/api/studio/versions')
        filtered = [
            strip_unsafe_fields(r)
            for r in (rows or [])
            if isinstance(r, dict) and (not project.strip() or r.get('project') == project.strip())
        ]
        offset = (page - 1) * limit
        return {'total': len(filtered), 'page': page, 'items': filtered[offset:offset + limit]}

    @server.tool(annotations=READ)
    async def get_studio_version(ctx: Context, version_id: Identifier) -> dict[str, Any]:
        """Load a saved Creative Studio version snapshot (`draft` characters, shots, script and panel slots) by ID."""
        return strip_unsafe_fields(await _api(ctx, f'/api/studio/versions/{version_id}'))

    @server.tool(annotations=WRITE)
    async def save_studio_version(
        ctx: Context,
        project: Annotated[str, Field(min_length=1, max_length=80)],
        pipeline: Annotated[str, Field(min_length=1, max_length=60)] = 'comic',
        script: Annotated[str, Field(max_length=100000)] = '',
        chapter: Annotated[str, Field(max_length=40)] = '',
        note: Annotated[str, Field(max_length=160)] = '',
        characters: list[dict[str, Any]] | None = None,
        shots: list[dict[str, Any]] | None = None,
        panel_slots: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Save a server-side Creative Studio project version snapshot (`/api/studio/versions`)."""
        draft = {
            'project': project.strip(),
            'pipelineId': pipeline.strip(),
            'chapter': chapter.strip(),
            'note': note.strip(),
            'script': script,
            'characters': characters or [],
            'shots': shots or [],
            'panelSlots': panel_slots or [],
        }
        reject_host_paths(draft)
        saved = await _api(ctx, '/api/studio/versions', body=draft)
        return strip_unsafe_fields(
            _pick(
                saved,
                'id project chapter pipeline note character_count shot_count filled_panel_count created_at updated_at',
            )
        )

    @server.tool(annotations=EDIT)
    async def delete_studio_version(ctx: Context, version_id: Identifier) -> dict[str, Any]:
        """Delete a Creative Studio project version snapshot by ID."""
        return strip_unsafe_fields(await _api(ctx, f'/api/studio/versions/{version_id}', method='DELETE'))

    @server.tool(annotations=WRITE)
    async def compose_manga_page(
        ctx: Context,
        panel_images: Annotated[list[Identifier | None], Field(min_length=1, max_length=12)],
        template_id: Annotated[str, Field(min_length=1, max_length=80)] = 'manga-rtl-4',
        tone_mode: Literal['color', 'manga_ink', 'screentone'] = 'color',
        bubbles: list[dict[str, Any]] | None = None,
        panels: list[dict[str, Any]] | None = None,
        project: Annotated[str, Field(max_length=80)] = '',
        chapter: Annotated[str, Field(max_length=40)] = '',
        page_footer: Annotated[str, Field(max_length=60)] = '',
        gutter: Annotated[int, Field(ge=0, le=100)] = 20,
        margin: Annotated[int, Field(ge=0, le=160)] = 36,
        border_width: Annotated[int, Field(ge=0, le=16)] = 4,
        background: Annotated[str, Field(max_length=16)] = '#ffffff',
        canvas_width: Annotated[int, Field(ge=320, le=4096)] | None = None,
        canvas_height: Annotated[int, Field(ge=320, le=4096)] | None = None,
    ) -> dict[str, Any]:
        """Typeset controlled gallery `panel_images` with a page template, halftone `tone_mode` (`color`/`manga_ink`/`screentone`) and speech `bubbles` at 0 CU, archiving the composed page into the gallery."""
        if not any(bool(pid) for pid in panel_images):
            raise ToolError('panel_images 至少需要包含 1 个有效的图库图片 ID')
        reject_host_paths({'bubbles': bubbles, 'panels': panels})
        body: dict[str, Any] = {
            'panel_images': panel_images,
            'template_id': template_id,
            'tone_mode': tone_mode,
            'gutter': gutter,
            'margin': margin,
            'border_width': border_width,
            'background': background,
        }
        if bubbles is not None:
            body['bubbles'] = bubbles
        if panels is not None:
            body['panels'] = panels
        if project.strip():
            body['project'] = project.strip()
        if chapter.strip():
            body['chapter'] = chapter.strip()
        if page_footer.strip():
            body['page_footer'] = page_footer.strip()
        if canvas_width is not None:
            body['canvas_width'] = canvas_width
        if canvas_height is not None:
            body['canvas_height'] = canvas_height
        res = await _api(ctx, '/api/studio/compose-page', body=body)
        item = res.get('item') if isinstance(res, dict) and isinstance(res.get('item'), dict) else {}
        clean_item = _sanitized_studio_gallery_item(item)
        return {'ok': True, 'gallery_id': clean_item.get('id', ''), 'item': clean_item}

    @server.tool(annotations=WRITE)
    async def export_webtoon_strip(
        ctx: Context,
        item_ids: Annotated[list[Identifier], Field(min_length=1, max_length=300)],
        project: Annotated[str, Field(max_length=80)] = '',
        title: Annotated[str, Field(max_length=80)] = '',
        target_width: Annotated[int, Field(ge=480, le=1600)] = 960,
        gap: Annotated[int, Field(ge=0, le=160)] = 0,
        background: Annotated[str, Field(max_length=16)] = '#ffffff',
        tone_mode: Literal['color', 'manga_ink', 'screentone'] = 'color',
    ) -> dict[str, Any]:
        """Stitch controlled gallery page images vertically into a seamless long webtoon strip (`format='webtoon_strip'`) at 0 CU and archive it in the gallery."""
        body: dict[str, Any] = {
            'item_ids': item_ids,
            'format': 'webtoon_strip',
            'target_width': target_width,
            'gap': gap,
            'background': background,
            'tone_mode': tone_mode,
        }
        if project.strip():
            body['project'] = project.strip()
        if title.strip():
            body['title'] = title.strip()
        res = await _api(ctx, '/api/studio/export-booklet', body=body)
        item = res.get('item') if isinstance(res, dict) and isinstance(res.get('item'), dict) else {}
        clean_item = _sanitized_studio_gallery_item(item)
        return {
            'ok': True,
            'format': 'webtoon_strip',
            'gallery_id': clean_item.get('id', ''),
            'item': clean_item,
        }

    @server.tool(annotations=READ)
    async def storyboard(
        ctx: Context,
        script: Script,
        pipeline: Literal['comic', 'doujinshi', 'short_drama'] = 'comic',
        shot_count: Annotated[int, Field(ge=1, le=16)] = 4,
        use_llm: bool = False,
        characters: list[dict[str, Any]] | None = None,
        style_preset: Annotated[str, Field(max_length=60)] = '',
        aspect_ratio: Annotated[str, Field(max_length=16)] = '',
    ) -> dict[str, Any]:
        """Split a script into structured shots using 0-CU local rules (`use_llm=False`) or Colab LLM Studio (`use_llm=True`), optionally injecting `characters` from the Character Bible."""
        reject_host_paths(characters)
        body: dict[str, Any] = {
            'script': script,
            'pipeline': pipeline,
            'shot_count': shot_count,
            'use_llm': use_llm,
        }
        if characters is not None:
            body['characters'] = characters
        if style_preset.strip():
            body['style_preset'] = style_preset.strip()
        if aspect_ratio.strip():
            body['aspect_ratio'] = aspect_ratio.strip()
        result = await _api(ctx, '/api/studio/storyboard', body=body)
        shot_fields = (
            'id title shot_type visual prompt negative_prompt dialogue speaker '
            'bubble_style declared_characters recommended_workflow_id loras width height duration_seconds'
        )
        out: dict[str, Any] = {
            'pipeline': result['pipeline'],
            'llm_used': bool(result.get('llm_used')),
            'shots': [strip_unsafe_fields(_pick(s, shot_fields)) for s in result['shots']],
        }
        if result.get('note'):
            out['note'] = sanitize_text(result['note'])
        return out

    @server.tool(annotations=WRITE)
    async def create_comic(
        ctx: Context,
        title: str,
        script: Script,
        project: str = '',
        kind: Literal['comic', 'doujinshi'] = 'comic',
        reading_order: Literal['rtl', 'ltr'] = 'rtl',
        style_preset: Literal['webtoon_color', 'manga_bw', 'doujin_b5'] = 'webtoon_color',
        target_pages: Annotated[int, Field(ge=0, le=300)] = 0,
        panels_per_page: Annotated[int, Field(ge=0, le=5)] = 0,
        use_llm: bool = False,
        characters: list[dict[str, Any]] | None = None,
        author: Annotated[str, Field(max_length=80)] = '',
        pages_per_chapter: Annotated[int, Field(ge=0, le=300)] = 0,
    ) -> dict[str, Any]:
        """Save a multi-page comic/doujinshi draft (or run LLM page-by-page storyboard direction when `use_llm=True`) without starting image GPU tasks. Inspect with `get_comic` before calling `start_comic`."""
        reject_host_paths(characters)
        body: dict[str, Any] = {
            'title': title,
            'project': project or title,
            'script': script,
            'kind': kind,
            'start': False,
            'reading_order': reading_order,
            'target_pages': target_pages,
            'panels_per_page': panels_per_page,
            'style_preset': style_preset,
            'use_llm': use_llm,
        }
        if characters is not None:
            body['characters'] = characters
        if author.strip():
            body['author'] = author.strip()
        if pages_per_chapter > 0:
            body['pages_per_chapter'] = pages_per_chapter
        return _comic(await _api(ctx, '/api/studio/comics', body=body))

    @server.tool(annotations=READ)
    async def list_comics(ctx: Context, project: str = '', page: Page = 1, limit: Limit = 20) -> dict[str, Any]:
        """List multi-page production jobs, including drafts in the web workshop."""
        data = await _api(ctx, '/api/studio/comics', query={'project': project})
        return _page(data['items'], page, limit, 'id title project kind status total_pages ready_pages total_panels ready_panels')

    @server.tool(annotations=READ)
    async def get_comic(ctx: Context, comic_id: Identifier, page: Page = 1) -> dict[str, Any]:
        """Get production progress, revision, published book IDs and one page's panels. Pages are one-based."""
        return _comic(await _api(ctx, '/api/studio/comics/' + comic_id), page)

    @server.tool(annotations=WRITE)
    async def start_comic(
        ctx: Context,
        comic_id: Identifier,
        revision: Revision,
        redraw_page: Page | None = None,
        redraw_panel: Annotated[int, Field(ge=1, le=5)] | None = None,
        new_edition_chapter: Annotated[int, Field(ge=1, le=300)] | None = None,
    ) -> dict[str, Any]:
        """Start or resume multi-page comic production, redraw a single 1-based panel (`redraw_page` + `redraw_panel`), or publish a 1-based chapter as a new bookshelf edition (`new_edition_chapter`)."""
        if (redraw_page is None) != (redraw_panel is None):
            raise ToolError('单格重绘需同时提供 1-based 的 redraw_page 与 redraw_panel')
        body: dict[str, Any] = {'revision': revision}
        if redraw_page is not None and redraw_panel is not None:
            body['redraw'] = [redraw_page - 1, redraw_panel - 1]
        if new_edition_chapter is not None:
            body['new_edition'] = new_edition_chapter - 1
        return _comic(
            await _api(ctx, f'/api/studio/comics/{comic_id}/start', body=body),
            page=redraw_page or 1,
        )

    @server.tool(annotations=EDIT)
    async def edit_comic_panel(
        ctx: Context,
        comic_id: Identifier,
        revision: Revision,
        page: Page,
        panel: Annotated[int, Field(ge=1, le=5)],
        image_id: Identifier | None = None,
        dialogue: str | None = None,
        visual: Annotated[str, Field(max_length=1200)] | None = None,
        speaker: Annotated[str, Field(max_length=60)] | None = None,
    ) -> dict[str, Any]:
        """Attach a gallery image or modify `dialogue`, `visual` prompt description, or `speaker` on a 1-based `page` and `panel`. Guarded by optimistic `revision`."""
        if image_id is None and dialogue is None and visual is None and speaker is None:
            raise ToolError('请至少提供 image_id、dialogue、visual 或 speaker 中的一项')
        changes = {
            'image_id': image_id,
            'dialogue': dialogue,
            'visual': visual,
            'speaker': speaker,
        }
        body = {'revision': revision, **{k: v for k, v in changes.items() if v is not None}}
        path = f'/api/studio/comics/{comic_id}/panels/{page - 1}/{panel - 1}'
        return _comic(await _api(ctx, path, body=body, method='PATCH'), page)

    @server.tool(annotations=EDIT)
    async def pause_comic(ctx: Context, comic_id: Identifier) -> dict[str, Any]:
        """Pause the specified comic after its current step. Resume with start_comic."""
        return _comic(await _api(ctx, f'/api/studio/comics/{comic_id}/pause', body={}))

    @server.tool(annotations=EDIT)
    async def delete_comic(
        ctx: Context,
        comic_id: Identifier,
        revision: Revision,
    ) -> dict[str, Any]:
        """Delete a non-running multi-page comic job (`DELETE /api/studio/comics/{comic_id}?revision=...`)."""
        await _api(
            ctx,
            f'/api/studio/comics/{comic_id}',
            query={'revision': revision},
            method='DELETE',
        )
        return {'ok': True, 'deleted_id': comic_id}

    # --- Domain 8: Plugins & Declarative Extensions ---

    @server.tool(annotations=READ)
    async def list_extensions(ctx: Context) -> dict[str, Any]:
        """List loaded declarative JSON extension manifests, Python plugins, workflow mutators, and loader mappings (host paths stripped)."""
        return _sanitize_extensions_summary(await _api(ctx, '/api/extensions'))

    @server.tool(annotations=EDIT)
    async def reload_extensions(ctx: Context) -> dict[str, Any]:
        """Hot-reload declarative JSON extension manifests (`extensions/*.json` and `data/extensions/*.json`) without restarting the server."""
        return _sanitize_extensions_summary(await _api(ctx, '/api/extensions/reload', body={}))
