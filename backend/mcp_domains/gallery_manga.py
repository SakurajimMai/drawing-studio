"""MCP tools for Gallery assets, Drive projects, video splicing/frame extraction, and Manga/Doujinshi bookshelf."""
from __future__ import annotations

from typing import Annotated, Any, Literal
from urllib.parse import quote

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
    _pick,
    reject_host_paths,
    strip_unsafe_fields,
)

_GALLERY_CARD_FIELDS = (
    'id filename project media_type width height duration favorite tags '
    'archive_status preview_url thumbnail_url created_at'
)

_MANGA_BOOK_FIELDS = (
    'id title series chapter_label kind author summary project publication '
    'serialization_status reading_mode double_page hide_pages_in_gallery favorite '
    'tags cover_id cover_thumbnail_url cover_preview_url page_ids page_count '
    'missing_page_count missing_slots issues auto_managed progress prev_book next_book '
    'created_at updated_at'
)


def _gallery_card(row: dict[str, Any]) -> dict[str, Any]:
    out = strip_unsafe_fields(_pick(row, _GALLERY_CARD_FIELDS))
    if row.get('id'):
        out.setdefault('download_url', f"/api/gallery/{row['id']}/download")
    return out


def _gallery_detail(row: dict[str, Any]) -> dict[str, Any]:
    image_id = str(row.get('id') or '')
    raw_params = row.get('params') if isinstance(row.get('params'), dict) else {}
    safe_params = dict(raw_params)
    safe_params.pop('api_workflow', None)
    safe_params.pop('model_snapshot', None)
    safe_params = strip_unsafe_fields(safe_params)

    out = strip_unsafe_fields(
        _pick(
            row,
            'id task_id filename project media_type mime_type width height duration '
            'favorite tags parent_id archive_status archive_error created_at updated_at',
        )
    )
    out['download_url'] = f'/api/gallery/{image_id}/download'
    out['preview_url'] = row.get('preview_url') or f'/api/gallery/{image_id}/preview'
    out['thumbnail_url'] = row.get('thumbnail_url') or f'/api/gallery/{image_id}/thumbnail'
    out['prompt'] = str(safe_params.get('prompt') or '')
    out['negative_prompt'] = str(safe_params.get('negative_prompt') or '')
    out['model'] = str(safe_params.get('model') or '')
    out['loras'] = list(safe_params.get('loras') or [])
    out['params'] = safe_params
    out['related'] = [
        _gallery_card(rel)
        for rel in (row.get('related') or [])
        if isinstance(rel, dict)
    ]
    return out


def _manga_book_payload(book: dict[str, Any], *, include_pages: bool = False) -> dict[str, Any]:
    out = strip_unsafe_fields(_pick(book, _MANGA_BOOK_FIELDS))
    if book.get('id'):
        out['cbz_url'] = f"/api/manga/{book['id']}/cbz"
    if include_pages and isinstance(book.get('pages'), list):
        out['pages'] = [
            strip_unsafe_fields(
                _pick(
                    p,
                    'id slot page_number filename width height missing preview_url thumbnail_url url created_at',
                )
            )
            for p in book['pages']
            if isinstance(p, dict)
        ]
    return out


def _validate_project_segment(name: str) -> str:
    clean = str(name or '').strip()
    if not clean or '/' in clean or '\\' in clean or clean in {'.', '..', '__none__'}:
        raise ToolError('无效的项目名称')
    return clean


def register_gallery_and_manga_tools(server: MCPServer) -> None:
    # --- Domain 5: Gallery, Projects, Drive Sync & Video Post-Processing ---

    @server.tool(annotations=READ)
    async def list_gallery(
        ctx: Context,
        project: str = '',
        q: str = '',
        page: Page = 1,
        limit: Limit = 20,
        favorite: bool = False,
        model: str = '',
        lora: str = '',
        media_type: Literal['', 'image', 'video'] = '',
        date: str = '',
        tag: str = '',
        order: Literal['desc', 'asc'] = 'desc',
        exclude_manga: bool = False,
    ) -> dict[str, Any]:
        """Find gallery images and videos with project, favorite, model, LoRA, media_type, date, tag, order and manga-isolation filters. Original files use Bearer auth on `GET /api/gallery/{id}/download`."""
        query: dict[str, Any] = {'project': project, 'q': q, 'page': page, 'limit': limit}
        if favorite:
            query['favorite'] = True
        if model:
            query['model'] = model
        if lora:
            query['lora'] = lora
        if media_type:
            query['media_type'] = media_type
        if date:
            query['date'] = date
        if tag:
            query['tag'] = tag
        if order != 'desc':
            query['order'] = order
        if exclude_manga:
            query['exclude_manga'] = True
        rows = await _api(ctx, '/api/gallery', query=query)
        return {
            'total': rows['total'],
            'page': rows.get('page', page),
            'items': [
                strip_unsafe_fields(_pick(r, _GALLERY_CARD_FIELDS))
                for r in (rows.get('items') or [])
            ],
        }

    @server.tool(annotations=READ)
    async def get_gallery_item(ctx: Context, image_id: Identifier) -> dict[str, Any]:
        """Inspect a gallery artwork or video's full generation `params`, prompt, model, LoRAs, tags, related items and `/api/gallery/{id}/download` relative URL."""
        return _gallery_detail(await _api(ctx, f'/api/gallery/{image_id}'))

    @server.tool(annotations=EDIT)
    async def update_gallery_item(
        ctx: Context,
        image_id: Identifier,
        project: Annotated[str, Field(max_length=80)] | None = None,
        favorite: bool | None = None,
        tags: list[Annotated[str, Field(min_length=1, max_length=48)]] | None = None,
    ) -> dict[str, Any]:
        """Move a gallery item to a project (`""` for unassigned), toggle `favorite`, or replace its `tags`."""
        if project is None and favorite is None and tags is None:
            raise ToolError('请至少提供 project、favorite 或 tags 中的一项')
        body: dict[str, Any] = {}
        if project is not None:
            if project != '':
                _validate_project_segment(project)
            body['project'] = project
        if favorite is not None:
            body['favorite'] = favorite
        if tags is not None:
            body['tags'] = tags
        return _gallery_detail(await _api(ctx, f'/api/gallery/{image_id}', body=body, method='PATCH'))

    @server.tool(annotations=EDIT)
    async def batch_gallery_items(
        ctx: Context,
        image_ids: Annotated[list[Identifier], Field(min_length=1, max_length=200)],
        action: Literal['project', 'favorite', 'tag', 'delete'],
        project: Annotated[str, Field(max_length=80)] | None = None,
        favorite: bool | None = None,
        tags: list[Annotated[str, Field(min_length=1, max_length=48)]] | None = None,
        confirm_manga: bool = False,
    ) -> dict[str, Any]:
        """Batch-update gallery items: move to `project`, set `favorite`, replace `tags`, or `delete` (guarded against breaking manga volumes unless `confirm_manga=True`)."""
        body: dict[str, Any] = {'ids': image_ids, 'action': action}
        if action == 'project':
            if project is None:
                raise ToolError('action="project" 时需提供 project（传空字符串移回未分类）')
            if project != '':
                _validate_project_segment(project)
            body['value'] = project
        elif action == 'favorite':
            body['value'] = True if favorite is None else bool(favorite)
        elif action == 'tag':
            if tags is None:
                raise ToolError('action="tag" 时需提供 tags 列表')
            body['value'] = tags
        elif action == 'delete':
            body['confirm_manga'] = confirm_manga
        res = await _api(ctx, '/api/gallery/batch', body=body)
        return strip_unsafe_fields(res)

    @server.tool(annotations=EDIT)
    async def delete_gallery_item(
        ctx: Context,
        image_id: Identifier,
        confirm_manga: bool = False,
    ) -> dict[str, Any]:
        """Delete a gallery item (and move its Drive backup to trash). Returns a protective HTTP 409 error if bound to a manga volume unless `confirm_manga=True`."""
        res = await _api(
            ctx,
            f'/api/gallery/{image_id}',
            query={'confirm_manga': confirm_manga},
            method='DELETE',
        )
        return strip_unsafe_fields(res)

    @server.tool(annotations=WRITE)
    async def sync_gallery_drive(
        ctx: Context,
        project: Annotated[str, Field(max_length=80)] = '',
    ) -> dict[str, Any]:
        """Reconcile and import gallery metadata sidecars from Google Drive (`DrawingStudio/outputs/*`) without downloading heavy media files."""
        body: dict[str, Any] = {}
        if project.strip():
            body['project'] = _validate_project_segment(project)
        return strip_unsafe_fields(await _api(ctx, '/api/gallery/sync', body=body))

    @server.tool(annotations=WRITE)
    async def retry_gallery_archive(ctx: Context, image_id: Identifier) -> dict[str, Any]:
        """Retry archiving a pending or failed local gallery item to Google Drive."""
        res = await _api(ctx, f'/api/gallery/{image_id}/archive', body={})
        return _gallery_card(res) if isinstance(res, dict) and res.get('id') else strip_unsafe_fields(res)

    @server.tool(annotations=READ)
    async def list_projects(ctx: Context) -> dict[str, Any]:
        """List gallery project folders with total and manga-isolated (`gallery_only`) item counts."""
        data = await _api(ctx, '/api/gallery/projects')
        proj_fields = 'name count latest_at cover_thumbnail_url'
        gal_only = data.get('gallery_only') if isinstance(data.get('gallery_only'), dict) else {}
        return {
            'total': data.get('total', 0),
            'unassigned_count': data.get('unassigned_count', 0),
            'projects': [_pick(p, proj_fields) for p in (data.get('projects') or [])],
            'gallery_only': {
                'total': gal_only.get('total', 0),
                'unassigned_count': gal_only.get('unassigned_count', 0),
                'projects': [_pick(p, proj_fields) for p in (gal_only.get('projects') or [])],
            },
        }

    @server.tool(annotations=WRITE)
    async def create_project(
        ctx: Context,
        name: Annotated[str, Field(min_length=1, max_length=80)],
    ) -> dict[str, Any]:
        """Create a gallery project folder (and its Google Drive folder when Drive is configured)."""
        clean = _validate_project_segment(name)
        res = await _api(ctx, '/api/gallery/projects', body={'name': clean})
        return _pick(res, 'name count latest_at cover_thumbnail_url')

    @server.tool(annotations=EDIT)
    async def rename_project(
        ctx: Context,
        project_name: Annotated[str, Field(min_length=1, max_length=80)],
        new_name: Annotated[str, Field(min_length=1, max_length=80)],
    ) -> dict[str, Any]:
        """Rename an existing gallery project across local records, manga volumes, and Google Drive."""
        old_clean = _validate_project_segment(project_name)
        new_clean = _validate_project_segment(new_name)
        res = await _api(
            ctx,
            f'/api/gallery/projects/{quote(old_clean, safe="")}',
            body={'name': new_clean},
            method='PATCH',
        )
        return _pick(res, 'name count latest_at cover_thumbnail_url')

    @server.tool(annotations=EDIT)
    async def delete_project(
        ctx: Context,
        project_name: Annotated[str, Field(min_length=1, max_length=80)],
        unassign: bool = False,
    ) -> dict[str, Any]:
        """Delete a gallery project folder. Set `unassign=True` to move any contained items back to unassigned first."""
        clean = _validate_project_segment(project_name)
        res = await _api(
            ctx,
            f'/api/gallery/projects/{quote(clean, safe="")}',
            query={'unassign': unassign},
            method='DELETE',
        )
        return strip_unsafe_fields(res)

    @server.tool(annotations=WRITE)
    async def concat_gallery_videos(
        ctx: Context,
        video_ids: Annotated[list[Identifier], Field(min_length=2, max_length=50)],
        project: Annotated[str, Field(max_length=80)] | None = None,
        title: Annotated[str, Field(max_length=160)] = '',
        trim_overlap_frames: Annotated[int, Field(ge=0, le=240)] = 0,
        video_crf: Annotated[int, Field(ge=0, le=30)] = 15,
        clips: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Concatenate multiple gallery video clips via FFmpeg into a finished short-drama video archived in the gallery."""
        reject_host_paths(clips)
        body: dict[str, Any] = {
            'ids': video_ids,
            'trim_overlap_frames': trim_overlap_frames,
            'video_crf': video_crf,
        }
        if project is not None:
            if project != '':
                _validate_project_segment(project)
            body['project'] = project
        if title.strip():
            body['title'] = title.strip()
        if clips is not None:
            body['clips'] = clips
        res = await _api(ctx, '/api/gallery/concat', body=body)
        card = _gallery_card(res)
        return {'gallery_id': res['id'], **card}

    @server.tool(annotations=WRITE)
    async def extract_video_frame(
        ctx: Context,
        video_id: Identifier,
        position: Literal['first', 'last'] = 'last',
    ) -> dict[str, Any]:
        """Extract the first or last frame of a gallery video into upload staging for H3 continuation or img2img."""
        res = await _api(ctx, f'/api/gallery/{video_id}/extract-frame', body={'position': position})
        return {
            'upload_id': res['id'],
            'url': res['url'],
            'position': res.get('position', position),
            'source_video_id': res.get('source_video_id', video_id),
        }

    # --- Domain 6: Manga Bookshelf & Doujinshi Volumes ---

    @server.tool(annotations=READ)
    async def list_manga_books(
        ctx: Context,
        q: str = '',
        kind: Literal['', 'comic', 'doujinshi', 'webtoon'] = '',
        favorite: bool = False,
        project: str = '',
        order: Literal['desc', 'asc'] = 'desc',
        page: Page = 1,
        limit: Limit = 20,
    ) -> dict[str, Any]:
        """List manga chapters, doujinshi booklets, and webtoon volumes on the bookshelf, plus uncollected page discovery."""
        query: dict[str, Any] = {'q': q, 'kind': kind, 'project': project, 'order': order}
        if favorite:
            query['favorite'] = True
        data = await _api(ctx, '/api/manga', query=query)
        all_items = data.get('items') or []
        offset = (page - 1) * limit
        sliced = [_manga_book_payload(b, include_pages=False) for b in all_items[offset:offset + limit]]
        return {
            'total': int(data.get('total', len(all_items))),
            'page': page,
            'items': sliced,
            'uncollected_pages': [
                _gallery_card(p)
                for p in (data.get('uncollected_pages') or [])[:24]
                if isinstance(p, dict)
            ],
            'suggested_projects': [
                strip_unsafe_fields(
                    _pick(
                        sp,
                        'project title series chapter_label inferred_kind reading_mode page_count page_ids issues latest_at',
                    )
                )
                for sp in (data.get('suggested_projects') or [])[:16]
                if isinstance(sp, dict)
            ],
        }

    @server.tool(annotations=READ)
    async def get_manga_book(ctx: Context, book_id: Identifier) -> dict[str, Any]:
        """Fetch full manga/doujinshi volume details, ordered pages, missing-page diagnostics, prev/next sibling chapters, and reading progress."""
        return _manga_book_payload(await _api(ctx, f'/api/manga/books/{book_id}'), include_pages=True)

    @server.tool(annotations=WRITE)
    async def save_manga_book(
        ctx: Context,
        book_id: Identifier | None = None,
        title: Annotated[str, Field(max_length=100)] | None = None,
        series: Annotated[str, Field(max_length=80)] | None = None,
        chapter_label: Annotated[str, Field(max_length=40)] | None = None,
        kind: Literal['comic', 'doujinshi', 'webtoon'] | None = None,
        author: Annotated[str, Field(max_length=80)] | None = None,
        summary: Annotated[str, Field(max_length=800)] | None = None,
        project: Annotated[str, Field(max_length=80)] | None = None,
        reading_mode: Literal['rtl', 'ltr', 'webtoon'] | None = None,
        page_ids: Annotated[list[Identifier], Field(max_length=300)] | None = None,
        from_project: Annotated[str, Field(max_length=80)] | None = None,
        cover_id: Identifier | None = None,
        favorite: bool | None = None,
        tags: list[Annotated[str, Field(min_length=1, max_length=48)]] | None = None,
        double_page: bool | None = None,
        hide_pages_in_gallery: bool | None = None,
        publication: Literal['serial', 'complete'] | None = None,
    ) -> dict[str, Any]:
        """Create a new manga/doujinshi volume (`book_id=None`, requires `page_ids` or `from_project`) or update an existing volume (`book_id` set)."""
        candidates = {
            'title': title,
            'series': series,
            'chapter_label': chapter_label,
            'kind': kind,
            'author': author,
            'summary': summary,
            'project': project,
            'reading_mode': reading_mode,
            'page_ids': page_ids,
            'from_project': from_project,
            'cover_id': cover_id,
            'favorite': favorite,
            'tags': tags,
            'double_page': double_page,
            'hide_pages_in_gallery': hide_pages_in_gallery,
            'publication': publication,
        }
        body = {k: v for k, v in candidates.items() if v is not None}
        if book_id is None:
            if not page_ids and not (from_project and from_project.strip()):
                raise ToolError('新建漫画册请提供 page_ids（图库图片 ID 列表）或 from_project（从项目自动收集页面）')
            saved = await _api(ctx, '/api/manga', body=body)
        else:
            if not body:
                raise ToolError('更新漫画册请至少提供一个要修改的字段')
            saved = await _api(ctx, f'/api/manga/books/{book_id}', body=body, method='PATCH')
        return _manga_book_payload(saved, include_pages=True)

    @server.tool(annotations=EDIT)
    async def update_manga_progress(
        ctx: Context,
        book_id: Identifier,
        current_page: Annotated[int, Field(ge=1, le=300)] | None = None,
        page_id: Identifier | None = None,
        scroll_ratio: Annotated[float, Field(ge=0.0, le=1.0)] | None = None,
        completed: bool | None = None,
        bookmarks: list[Any] | None = None,
    ) -> dict[str, Any]:
        """Sync reading page position (1-based `current_page` or `page_id`), webtoon `scroll_ratio`, completion flag, and bookmarks (up to 30)."""
        if current_page is None and page_id is None and scroll_ratio is None and completed is None and bookmarks is None:
            raise ToolError('请至少提供 current_page、page_id、scroll_ratio、completed 或 bookmarks 中的一项')
        reject_host_paths(bookmarks)
        body: dict[str, Any] = {}
        if page_id is not None:
            body['pageId'] = page_id
        if current_page is not None:
            body['current_page'] = current_page
        if scroll_ratio is not None:
            body['scroll_ratio'] = scroll_ratio
        if completed is not None:
            body['completed'] = completed
        if bookmarks is not None:
            body['bookmarks'] = bookmarks
        res = await _api(ctx, f'/api/manga/books/{book_id}/progress', body=body, method='PUT')
        return strip_unsafe_fields(
            _pick(
                res,
                'id pageId pageIndex current_page scroll_ratio total_pages completed bookmarks updatedAt',
            )
        )

    @server.tool(annotations=EDIT)
    async def delete_manga_book(
        ctx: Context,
        book_id: Identifier,
        delete_pages: bool = False,
    ) -> dict[str, Any]:
        """Remove a manga/doujinshi volume from the bookshelf. Keeps underlying gallery page images unless `delete_pages=True`."""
        res = await _api(
            ctx,
            f'/api/manga/books/{book_id}',
            query={'delete_pages': delete_pages},
            method='DELETE',
        )
        return strip_unsafe_fields(res)
