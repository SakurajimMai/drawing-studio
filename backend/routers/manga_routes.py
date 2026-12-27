"""Manga chapters & Doujinshi bookshelf and CBZ import/export routes (`/api/manga*`)."""
from __future__ import annotations

from pathlib import Path
import re
import time
import math
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response

from ..civitai import read_json_dict
from ..gallery import normalize_project_name
from ..manga import (
    _group_key,
    MAX_CBZ_TOTAL_BYTES,
    create_or_update_manga_book,
    discover_uncollected_manga,
    dismiss_auto_manga_project,
    export_manga_book_cbz,
    extract_cbz_entries,
    hydrate_manga_book,
    normalize_manga_kind,
    normalize_reading_mode,
    resolve_sibling_chapters,
    sync_completed_paged_projects,
)
from . import get_main
from .gallery_routes import delete_image

router = APIRouter()


def _require_manga_book(book_id: str) -> dict:
    row = get_main().db.get('manga_books', book_id)
    if not row:
        raise HTTPException(404, '找不到该漫画章节或同人志')
    return row


@router.get('/api/manga')
async def list_manga_books(
    q: str = '',
    kind: str = '',
    favorite: bool = False,
    project: str = '',
    order: str = 'desc',
):
    m = get_main()
    sync_completed_paged_projects(db=m.db)
    summary_rows = (
        m.db.list_gallery_summaries(exclude_video=True)
        if hasattr(m.db, 'list_gallery_summaries')
        else None
    )
    summary_map = {r['id']: r for r in summary_rows} if summary_rows is not None else None
    raw_books = m.db.list('manga_books')
    progress = {p['id']: p for p in m.db.list('reading_progress')}
    hydrated = [hydrate_manga_book(b, db=m.db, include_pages=True, summary_map=summary_map) for b in raw_books]

    clean_kind = kind.strip().lower()
    clean_proj = normalize_project_name(project) if project else ''
    clean_q = q.strip().lower()

    filtered = []
    for item in hydrated:
        item['progress'] = progress.get(item['id'])
        if clean_kind and item['kind'] != clean_kind:
            continue
        if favorite and not item['favorite']:
            continue
        if clean_proj and item['project'] != clean_proj:
            continue
        if clean_q:
            hay = ' '.join([
                item['title'],
                item['author'],
                item['series'],
                item['chapter_label'],
                item['summary'],
                item['project'],
                *item['tags'],
            ]).lower()
            if clean_q not in hay:
                continue
        filtered.append(item)

    filtered.sort(
        key=lambda item: (item.get('updated_at') or item.get('created_at') or '', item['id']),
        reverse=(order != 'asc'),
    )
    discovery = discover_uncollected_manga(db=m.db, summary_rows=summary_rows)
    return {
        'items': filtered,
        'total': len(filtered),
        'uncollected_pages': discovery['uncollected_pages'],
        'suggested_projects': discovery['suggested_projects'],
    }


@router.post('/api/manga', status_code=201)
async def create_manga_book(request: Request):
    m = get_main()
    body = await read_json_dict(request)
    try:
        return create_or_update_manga_book(body, db=m.db)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@router.post('/api/manga/import-cbz', status_code=201)
async def import_manga_cbz(request: Request):
    m = get_main()
    if m.gallery is None:
        raise HTTPException(503, '图库服务尚未就绪')
    form = await request.form()
    upload = form.get('file')
    if not upload or not hasattr(upload, 'read'):
        raise HTTPException(400, '请选择要导入的 .cbz 或 .zip 漫画包文件')

    try:
        raw_bytes = await upload.read(MAX_CBZ_TOTAL_BYTES + 1)
    finally:
        await upload.close()
    try:
        comic_meta, pages = extract_cbz_entries(raw_bytes)
        raw_project = form.get('project')
        project_name = normalize_project_name(str(raw_project)) if raw_project is not None else ''
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None

    stem_title = Path(str(getattr(upload, 'filename', '') or '导入漫画.cbz')).stem.strip()
    title = (
        str(form.get('title') or '').strip()
        or comic_meta.get('title')
        or project_name
        or stem_title
        or '导入同人志'
    )[:100]
    kind = normalize_manga_kind(form.get('kind') or comic_meta.get('kind') or ('doujinshi' if comic_meta.get('reading_mode') == 'rtl' else 'comic'))
    reading_mode = normalize_reading_mode(
        form.get('reading_mode') or comic_meta.get('reading_mode') or '',
        kind=kind,
    )

    archived_ids: list[str] = []
    try:
        for idx, (fname, img_bytes) in enumerate(pages, start=1):
            meta_params = {
                'mode': 'manga_page',
                'source': 'cbz_import',
                'page': idx,
                'source_filename': fname,
                'prompt': f'{title} · P{idx:02d}',
                **({'project': project_name} if project_name else {}),
            }
            saved_img = await m.gallery.archive(
                'manga-cbz-import',
                img_bytes,
                fname,
                meta_params,
                project=project_name,
                tags=['漫画页', kind],
                manga_only=True,
            )
            archived_ids.append(saved_img['id'])
    except Exception as exc:
        for created_id in archived_ids:
            try:
                await delete_image(created_id)
            except Exception:
                pass
        raise HTTPException(400, f'CBZ 内图片无法解析或已损坏：{exc}') from None

    book_payload = {
        'title': title,
        'kind': kind,
        'author': str(form.get('author') or comic_meta.get('author') or '').strip(),
        'series': str(form.get('series') or comic_meta.get('series') or '').strip(),
        'chapter_label': str(form.get('chapter_label') or comic_meta.get('chapter_label') or '').strip(),
        'summary': str(form.get('summary') or comic_meta.get('summary') or '').strip(),
        'project': project_name,
        'reading_mode': reading_mode,
        'hide_pages_in_gallery': str(form.get('hide_pages_in_gallery', 'true')).lower() not in {'false', '0', 'no'},
        'page_ids': archived_ids,
        'cover_id': archived_ids[0],
        'tags': ['CBZ导入'],
    }
    return create_or_update_manga_book(book_payload, db=m.db)


@router.get('/api/manga/{book_id}')
async def get_manga_book(book_id: str):
    m = get_main()
    row = _require_manga_book(book_id)
    hydrated = hydrate_manga_book(row, db=m.db, include_pages=True)
    prev_book, next_book = resolve_sibling_chapters(row, m.db.list('manga_books'))
    hydrated['prev_book'] = prev_book
    hydrated['next_book'] = next_book
    hydrated['progress'] = m.db.get('reading_progress', book_id)
    return hydrated


@router.post('/api/manga/{book_id}/progress')
async def save_progress(book_id: str, request: Request):
    db = get_main().db
    data = await read_json_dict(request)
    book = hydrate_manga_book(_require_manga_book(book_id), db=db, include_pages=False)
    ids = book['page_ids']
    previous = db.get('reading_progress', book_id) or {}
    page = data.get('pageId')
    bookmarks = data.get('bookmarks', [])
    if page not in ids or not isinstance(bookmarks, list) or any(p not in ids for p in bookmarks):
        raise HTTPException(409, '页序已变化，请刷新后继续阅读')
    try:
        offset = float(data.get('offset', 0))
        stamp = int(data.get('updatedAt', 0))
    except (ValueError, TypeError, OverflowError):
        raise HTTPException(400, '无效的阅读进度') from None
    if not math.isfinite(offset) or not 0 <= offset <= 1 or stamp <= 0:
        raise HTTPException(400, '无效的阅读位置')
    stamp = min(stamp, round(time.time() * 1000) + 60000)
    if previous.get('updatedAt', 0) > stamp:
        return previous
    return db.save('reading_progress', {
        'id': book_id, 'pageId': page, 'pageIndex': ids.index(page), 'offset': offset,
        'totalPages': len(ids), 'completed': page == ids[-1] and data.get('completed') is True,
        'bookmarks': list(dict.fromkeys(bookmarks)), 'updatedAt': stamp,
    })


@router.patch('/api/manga/{book_id}')
async def update_manga_book(book_id: str, request: Request):
    m = get_main()
    _require_manga_book(book_id)
    body = await read_json_dict(request)
    try:
        updated = create_or_update_manga_book(body, db=m.db, existing_id=book_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    prev_book, next_book = resolve_sibling_chapters(updated, m.db.list('manga_books'))
    updated['prev_book'] = prev_book
    updated['next_book'] = next_book
    return updated


@router.delete('/api/manga/{book_id}')
async def delete_manga_book(book_id: str, delete_pages: bool = False):
    m = get_main()
    row = _require_manga_book(book_id)
    page_ids = [str(pid) for pid in (row.get('page_ids') or []) if pid]
    auto_proj = str(row.get('auto_project') or (row.get('project') if row.get('auto_managed') else '') or '').strip()
    m.db.delete('manga_books', book_id)
    m.db.delete('reading_progress', book_id)
    if auto_proj and not delete_pages:
        dismiss_auto_manga_project(m.db, _group_key(auto_proj, row.get('auto_chapter')))
    deleted_pages = 0
    if delete_pages:
        other_used = {
            str(pid)
            for other in m.db.list('manga_books')
            for pid in (other.get('page_ids') or [])
            if pid
        }
        for pid in page_ids:
            if pid not in other_used and m.db.get('gallery', pid):
                await delete_image(pid)
                deleted_pages += 1
    return {'ok': True, 'deleted_pages': deleted_pages}


@router.get('/api/manga/{book_id}/cbz')
async def download_manga_book_cbz(book_id: str, allow_incomplete: bool = False):
    m = get_main()
    if m.gallery is None:
        raise HTTPException(503, '图库服务尚未就绪')
    row = _require_manga_book(book_id)
    info = hydrate_manga_book(row, db=m.db)
    if not allow_incomplete and (info['missing_slots'] or info['issues']):
        raise HTTPException(409, '刊物有缺页或页序异常，请核对后再导出')
    try:
        cbz_bytes = await export_manga_book_cbz(row, db=m.db, gallery=m.gallery)
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None

    title = str(row.get('title') or 'manga_booklet').strip()[:80]
    safe_ascii = re.sub(r'[^A-Za-z0-9._-]+', '_', title).strip('_') or 'manga_booklet'
    utf8_name = quote(f'{title}.cbz')
    return Response(
        content=cbz_bytes,
        media_type='application/vnd.comicbook+zip',
        headers={'Content-Disposition': f'attachment; filename="{safe_ascii}.cbz"; filename*=UTF-8\'\'{utf8_name}'},
    )
