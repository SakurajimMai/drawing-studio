"""Manga chapters & Doujinshi bookshelf service, gallery separation, and CBZ import/export."""
from __future__ import annotations

import asyncio
import io
from pathlib import Path
import re
import uuid
import xml.etree.ElementTree as ET
import zipfile

from .database import gallery_summary, resolve_record_project
from .gallery import normalize_project_name
from .studio_engine import MAX_BOOKLET_PAGES, build_cbz_archive_bytes

MANGA_KINDS = {'comic', 'doujinshi', 'webtoon'}
READING_MODES = {'rtl', 'ltr', 'webtoon'}
MANGA_EXCLUSIVE_MODES = {'studio_compose', 'webtoon_strip', 'manga_page'}
MANGA_EXCLUSIVE_TAGS = {'漫画拼版', '条漫长图', '漫画专属', '漫画页'}
MANGA_PROJECT_KEYWORDS = ('漫画', '同人', '条漫', '四格', '分镜', '本子', '新刊', 'manga', 'comic', 'doujin', 'webtoon')
IMAGE_EXTS = {'.png', '.jpg', '.jpeg', '.webp'}
MAX_CBZ_TOTAL_BYTES = 200 * 1024 * 1024
MAX_CBZ_SINGLE_FILE_BYTES = 40 * 1024 * 1024


def natural_sort_key(value: str) -> list[tuple[int, int | str]]:
    return [
        (0, int(part)) if part.isdigit() else (1, part.lower())
        for part in re.split(r'(\d+)', str(value or ''))
        if part
    ]


def default_reading_mode_for_kind(kind: str) -> str:
    clean = str(kind or 'comic').strip().lower()
    if clean == 'webtoon':
        return 'webtoon'
    if clean == 'doujinshi':
        return 'rtl'
    return 'rtl'


def normalize_manga_kind(value) -> str:
    clean = str(value or 'comic').strip().lower()
    return clean if clean in MANGA_KINDS else 'comic'


def normalize_reading_mode(value, *, kind: str = 'comic') -> str:
    clean = str(value or '').strip().lower()
    if clean in READING_MODES:
        return clean
    return default_reading_mode_for_kind(kind)


def collect_hidden_manga_page_ids(db) -> set[str]:
    """Return gallery image IDs belonging to manga/doujinshi volumes hidden from the main gallery."""
    if db is None:
        return set()
    hidden: set[str] = set()
    for book in db.list('manga_books'):
        if book.get('hide_pages_in_gallery', True):
            for pid in book.get('page_ids') or []:
                if pid:
                    hidden.add(str(pid))
    return hidden


def collect_all_book_page_ids(db) -> set[str]:
    if db is None:
        return set()
    out: set[str] = set()
    for book in db.list('manga_books'):
        for pid in book.get('page_ids') or []:
            if pid:
                out.add(str(pid))
    return out


def is_manga_gallery_item(record: dict, hidden_book_page_ids: set[str] | None = None) -> bool:
    """Return True if a gallery record is a completed manga asset or belongs to a separated manga volume."""
    if not isinstance(record, dict):
        return False
    rid = str(record.get('id') or '')
    if hidden_book_page_ids and rid in hidden_book_page_ids:
        return True
    if record.get('manga_only') is True:
        return True
    if record.get('media_type') == 'video':
        return False
    params = record.get('params') or {}
    mode = str(params.get('mode') or '').strip().lower()
    if mode in MANGA_EXCLUSIVE_MODES:
        return True
    tags = {str(t).strip() for t in (record.get('tags') or []) if t}
    if tags & MANGA_EXCLUSIVE_TAGS:
        return True
    return False


def is_candidate_manga_asset(record: dict) -> bool:
    """Return True if an image looks like a composed manga page, multi-panel layout, or comic workflow output."""
    if not isinstance(record, dict) or record.get('media_type') == 'video':
        return False
    if is_manga_gallery_item(record):
        return True
    params = record.get('params') or {}
    wf = str(params.get('workflow_id') or params.get('workflow') or '').strip().lower()
    if wf.startswith(('comic-', 'doujin-', 'compose-', 'studio-webtoon')):
        return True
    prompt = str(params.get('prompt') or '')
    if '<layout>' in prompt and '</box>' in prompt:
        return True
    tags = ' '.join(str(t) for t in (record.get('tags') or [])).lower()
    if any(kw in tags for kw in ('四格', '漫画', '同人', '条漫', '拼版', 'manga', 'comic', 'doujin')):
        return True
    return False


def is_manga_named_project(name: str) -> bool:
    low = str(name or '').strip().lower()
    return bool(low) and any(kw in low for kw in MANGA_PROJECT_KEYWORDS)


def hydrate_manga_book(book: dict, *, db, include_pages: bool = True) -> dict:
    """Attach live gallery page summaries, cover URLs, and valid page counts to a manga_books record."""
    raw_ids = [str(pid).strip() for pid in (book.get('page_ids') or []) if str(pid).strip()]
    pages = []
    missing_count = 0
    for idx, pid in enumerate(raw_ids, start=1):
        row = db.get('gallery', pid) if db is not None else None
        if not row or row.get('media_type') == 'video':
            missing_count += 1
            continue
        summary = gallery_summary(row)
        summary['page_number'] = len(pages) + 1
        summary['source_slot'] = idx
        pages.append(summary)

    cover_id = str(book.get('cover_id') or '').strip()
    cover_page = next((p for p in pages if p['id'] == cover_id), None)
    if cover_page is None and cover_id and db is not None:
        cover_row = db.get('gallery', cover_id)
        if cover_row and cover_row.get('media_type') != 'video':
            cover_page = gallery_summary(cover_row)
    if cover_page is None and pages:
        cover_page = pages[0]

    kind = normalize_manga_kind(book.get('kind'))
    reading_mode = normalize_reading_mode(book.get('reading_mode'), kind=kind)
    out = {
        'id': book['id'],
        'title': str(book.get('title') or '未命名漫画').strip(),
        'kind': kind,
        'author': str(book.get('author') or '').strip(),
        'series': str(book.get('series') or '').strip(),
        'chapter_label': str(book.get('chapter_label') or '').strip(),
        'summary': str(book.get('summary') or '').strip(),
        'project': str(book.get('project') or '').strip(),
        'reading_mode': reading_mode,
        'double_page': bool(book.get('double_page', False)),
        'hide_pages_in_gallery': bool(book.get('hide_pages_in_gallery', True)),
        'favorite': bool(book.get('favorite', False)),
        'tags': [str(t) for t in (book.get('tags') or []) if str(t).strip()],
        'cover_id': cover_page['id'] if cover_page else '',
        'cover_thumbnail_url': cover_page.get('thumbnail_url') if cover_page else None,
        'cover_preview_url': cover_page.get('preview_url') if cover_page else None,
        'cover_width': cover_page.get('width') if cover_page else None,
        'cover_height': cover_page.get('height') if cover_page else None,
        'page_ids': [p['id'] for p in pages],
        'page_count': len(pages),
        'missing_page_count': missing_count,
        'created_at': book.get('created_at') or '',
        'updated_at': book.get('updated_at') or book.get('created_at') or '',
    }
    if include_pages:
        out['pages'] = pages
    return out


def resolve_sibling_chapters(book: dict, all_books: list[dict]) -> tuple[dict | None, dict | None]:
    """Find previous and next chapters in the same series (or same project when series is empty)."""
    group_series = str(book.get('series') or '').strip()
    group_project = str(book.get('project') or '').strip()
    if not group_series and not group_project:
        return None, None

    peers = []
    for candidate in all_books:
        if group_series:
            if str(candidate.get('series') or '').strip() == group_series:
                peers.append(candidate)
        elif str(candidate.get('project') or '').strip() == group_project:
            peers.append(candidate)

    if len(peers) < 2:
        return None, None

    peers.sort(
        key=lambda item: (
            natural_sort_key(item.get('chapter_label') or ''),
            str(item.get('created_at') or ''),
            natural_sort_key(item.get('title') or ''),
            str(item.get('id') or ''),
        )
    )
    idx = next((i for i, p in enumerate(peers) if p.get('id') == book.get('id')), -1)
    if idx == -1:
        return None, None

    def _slim_nav(b):
        return {
            'id': b['id'],
            'title': str(b.get('title') or ''),
            'chapter_label': str(b.get('chapter_label') or ''),
            'kind': normalize_manga_kind(b.get('kind')),
        }

    prev_book = _slim_nav(peers[idx - 1]) if idx > 0 else None
    next_book = _slim_nav(peers[idx + 1]) if idx + 1 < len(peers) else None
    return prev_book, next_book


def discover_uncollected_manga(*, db) -> dict:
    """Surface standalone composed manga pages and manga-oriented projects not yet bound into a volume."""
    if db is None:
        return {'uncollected_pages': [], 'suggested_projects': []}

    collected_ids = collect_all_book_page_ids(db)
    book_projects = {str(b.get('project') or '').strip() for b in db.list('manga_books') if b.get('project')}
    rows = [r for r in db.list('gallery') if r.get('media_type') != 'video']
    rows.sort(key=lambda r: (str(r.get('created_at') or ''), str(r.get('id') or '')), reverse=True)

    uncollected_pages = []
    by_project: dict[str, list[dict]] = {}
    for row in rows:
        proj = resolve_record_project(row)
        if proj:
            by_project.setdefault(proj, []).append(row)
        if row['id'] not in collected_ids and is_candidate_manga_asset(row):
            uncollected_pages.append(gallery_summary(row))

    suggested_projects = []
    for proj_name, proj_rows in by_project.items():
        uncollected_in_proj = [r for r in proj_rows if r['id'] not in collected_ids]
        if not uncollected_in_proj:
            continue
        has_manga_signal = is_manga_named_project(proj_name) or any(is_candidate_manga_asset(r) for r in uncollected_in_proj)
        if not has_manga_signal and len(uncollected_in_proj) < 3:
            continue
        if proj_name in book_projects and not has_manga_signal:
            continue
        ordered = sorted(uncollected_in_proj, key=lambda r: (str(r.get('created_at') or ''), str(r.get('id') or '')))
        cover = gallery_summary(ordered[0])
        inferred_kind = 'doujinshi' if ('同人' in proj_name or 'doujin' in proj_name.lower()) else (
            'webtoon' if ('条漫' in proj_name or 'webtoon' in proj_name.lower()) else 'comic'
        )
        suggested_projects.append({
            'project': proj_name,
            'inferred_kind': inferred_kind,
            'reading_mode': default_reading_mode_for_kind(inferred_kind),
            'page_count': len(ordered),
            'page_ids': [r['id'] for r in ordered[:MAX_BOOKLET_PAGES]],
            'cover_thumbnail_url': cover.get('thumbnail_url'),
            'cover_preview_url': cover.get('preview_url'),
            'is_manga_project': has_manga_signal,
            'latest_at': proj_rows[0].get('created_at') or '',
        })

    suggested_projects.sort(key=lambda item: (1 if item['is_manga_project'] else 0, item['latest_at']), reverse=True)
    return {
        'uncollected_pages': uncollected_pages[:36],
        'suggested_projects': suggested_projects[:12],
    }


def _validate_and_normalize_page_ids(raw_page_ids, *, from_project: str = '', db) -> list[str]:
    if (not raw_page_ids) and from_project:
        clean_proj = normalize_project_name(from_project)
        if clean_proj:
            proj_rows = [
                r for r in db.list('gallery')
                if r.get('media_type') != 'video' and resolve_record_project(r) == clean_proj
            ]
            proj_rows.sort(key=lambda r: (str(r.get('created_at') or ''), str(r.get('id') or '')))
            raw_page_ids = [r['id'] for r in proj_rows[:MAX_BOOKLET_PAGES]]

    if not isinstance(raw_page_ids, list) or not raw_page_ids:
        raise ValueError('请至少选择 1 页图片编入漫画章节或同人志')
    if len(raw_page_ids) > MAX_BOOKLET_PAGES:
        raise ValueError(f'单册最多支持编排 {MAX_BOOKLET_PAGES} 页图片')

    valid_ids: list[str] = []
    seen_ids: set[str] = set()
    for raw in raw_page_ids:
        pid = str(raw or '').strip()
        if not pid or pid in seen_ids:
            continue
        row = db.get('gallery', pid)
        if not row:
            raise LookupError(f'找不到图片作品：{pid}')
        if row.get('media_type') == 'video':
            raise ValueError(f'素材 {pid} 是视频，漫画阅读模式仅支持图片页面')
        seen_ids.add(pid)
        valid_ids.append(pid)

    if not valid_ids:
        raise ValueError('请至少选择 1 页有效图片')
    return valid_ids


def create_or_update_manga_book(body: dict, *, db, existing_id: str | None = None) -> dict:
    existing = db.get('manga_books', existing_id) if (existing_id and db is not None) else None
    if existing_id and not existing:
        raise LookupError('找不到该漫画章节或同人志')

    base = dict(existing or {})
    kind = normalize_manga_kind(body.get('kind', base.get('kind') or 'comic'))
    if 'reading_mode' in body and body.get('reading_mode'):
        reading_mode = normalize_reading_mode(body.get('reading_mode'), kind=kind)
    elif base.get('reading_mode') and 'kind' not in body:
        reading_mode = normalize_reading_mode(base.get('reading_mode'), kind=kind)
    else:
        reading_mode = default_reading_mode_for_kind(kind)

    project = normalize_project_name(body.get('project')) if 'project' in body else str(base.get('project') or '')

    if 'page_ids' in body or not existing:
        page_ids = _validate_and_normalize_page_ids(
            body.get('page_ids'),
            from_project=str(body.get('from_project') or ''),
            db=db,
        )
    else:
        seen_existing: set[str] = set()
        page_ids = []
        for raw_pid in (base.get('page_ids') or []):
            pid = str(raw_pid or '').strip()
            if not pid or pid in seen_existing:
                continue
            row = db.get('gallery', pid) if db is not None else None
            if row and row.get('media_type') != 'video':
                seen_existing.add(pid)
                page_ids.append(pid)

    raw_title = str(body.get('title') if 'title' in body else (base.get('title') or '')).strip()
    if not raw_title:
        raw_title = project or ('同人志新刊' if kind == 'doujinshi' else '条漫新章' if kind == 'webtoon' else '漫画新章节')
    title = raw_title[:100]

    cover_id = str(body.get('cover_id') if 'cover_id' in body else (base.get('cover_id') or '')).strip()
    if not cover_id or cover_id not in page_ids:
        cover_id = page_ids[0] if page_ids else ''

    raw_tags = body.get('tags') if 'tags' in body else base.get('tags')
    if isinstance(raw_tags, str):
        tags = [t.strip() for t in raw_tags.split(',') if t.strip()]
    elif isinstance(raw_tags, list):
        tags = [str(t).strip() for t in raw_tags if str(t).strip()]
    else:
        tags = []

    record = {
        **base,
        'id': existing['id'] if existing else f'manga-{uuid.uuid4().hex[:16]}',
        'title': title,
        'kind': kind,
        'author': str(body.get('author') if 'author' in body else (base.get('author') or '')).strip()[:80],
        'series': str(body.get('series') if 'series' in body else (base.get('series') or '')).strip()[:80],
        'chapter_label': str(body.get('chapter_label') if 'chapter_label' in body else (base.get('chapter_label') or '')).strip()[:40],
        'summary': str(body.get('summary') if 'summary' in body else (base.get('summary') or '')).strip()[:800],
        'project': project,
        'reading_mode': reading_mode,
        'double_page': bool(body.get('double_page') if 'double_page' in body else base.get('double_page', False)),
        'hide_pages_in_gallery': bool(
            body.get('hide_pages_in_gallery') if 'hide_pages_in_gallery' in body else base.get('hide_pages_in_gallery', True)
        ),
        'favorite': bool(body.get('favorite') if 'favorite' in body else base.get('favorite', False)),
        'tags': tags[:20],
        'cover_id': cover_id,
        'page_ids': page_ids,
    }
    saved = db.save('manga_books', record)
    return hydrate_manga_book(saved, db=db, include_pages=True)


def parse_comic_info_xml_safe(xml_bytes: bytes) -> dict:
    """Safely extract Title, Writer, Series, Summary, and Manga direction from ComicInfo.xml."""
    if not xml_bytes or len(xml_bytes) > 512 * 1024:
        return {}
    text = xml_bytes.decode('utf-8', errors='replace')
    # Reject DOCTYPE / ENTITY declarations to prevent XML entity expansion attacks
    if '<!DOCTYPE' in text.upper() or '<!ENTITY' in text.upper():
        return {}
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return {}

    def _find_text(tag_name: str) -> str:
        for child in root:
            local = child.tag.split('}')[-1] if '}' in child.tag else child.tag
            if local.lower() == tag_name.lower() and child.text:
                return child.text.strip()
        return ''

    manga_val = _find_text('Manga').lower()
    reading_mode = 'rtl' if manga_val in {'yes', 'yesandrighttoleft', 'rtl'} else ('ltr' if manga_val == 'no' else '')
    return {
        'title': _find_text('Title')[:100],
        'author': (_find_text('Writer') or _find_text('Penciller'))[:80],
        'series': _find_text('Series')[:80],
        'chapter_label': (f"#{_find_text('Number')}" if _find_text('Number') else '')[:40],
        'summary': _find_text('Summary')[:800],
        **({'reading_mode': reading_mode} if reading_mode else {}),
    }


def extract_cbz_entries(raw_bytes: bytes) -> tuple[dict, list[tuple[str, bytes]]]:
    """Validate and extract ComicInfo.xml metadata + naturally sorted image pages from a CBZ/ZIP archive."""
    if not raw_bytes:
        raise ValueError('上传的 CBZ 文件为空')
    if len(raw_bytes) > MAX_CBZ_TOTAL_BYTES:
        raise ValueError('CBZ 文件体积超出上限（200 MB）')
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw_bytes), 'r')
    except zipfile.BadZipFile as exc:
        raise ValueError('不是有效的 CBZ / ZIP 压缩包文件') from exc

    comic_meta: dict = {}
    image_infos: list[zipfile.ZipInfo] = []
    with zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            norm_name = info.filename.replace('\\', '/')
            parts = [p for p in norm_name.split('/') if p]
            if not parts or any(p in {'..', '__MACOSX'} or p.startswith('.') for p in parts):
                continue
            leaf = parts[-1]
            if leaf.lower() == 'comicinfo.xml':
                if info.file_size <= 512 * 1024:
                    with zf.open(info, 'r') as fp:
                        comic_meta = parse_comic_info_xml_safe(fp.read(512 * 1024 + 1))
                continue
            ext = Path(leaf).suffix.lower()
            if ext in IMAGE_EXTS:
                image_infos.append(info)

        if not image_infos:
            raise ValueError('CBZ 包内未找到有效图片页面（支持 PNG / JPG / WEBP）')
        if len(image_infos) > MAX_BOOKLET_PAGES:
            raise ValueError(f'单册最多支持导入 {MAX_BOOKLET_PAGES} 页图片（当前包内含 {len(image_infos)} 页）')

        image_infos.sort(key=lambda inf: natural_sort_key(inf.filename.replace('\\', '/')))
        pages: list[tuple[str, bytes]] = []
        total_uncompressed = 0
        for info in image_infos:
            with zf.open(info, 'r') as fp:
                data = fp.read(MAX_CBZ_SINGLE_FILE_BYTES + 1)
            if len(data) > MAX_CBZ_SINGLE_FILE_BYTES:
                raise ValueError(f'单页图片体积超出 40 MB 上限：{info.filename}')
            total_uncompressed += len(data)
            if total_uncompressed > MAX_CBZ_TOTAL_BYTES:
                raise ValueError('CBZ 解压后总大小超出 200 MB 安全上限')
            leaf = Path(info.filename.replace('\\', '/')).name
            pages.append((leaf, data))

    return comic_meta, pages


async def export_manga_book_cbz(book: dict, *, db, gallery) -> bytes:
    hydrated = hydrate_manga_book(book, db=db, include_pages=True)
    if not hydrated['pages']:
        raise ValueError('该漫画册内没有可导出的有效图片页面')
    rows = [r for page in hydrated['pages'] if (r := db.get('gallery', page['id']))]
    if not rows:
        raise ValueError('未找到可导出的原图文件')

    sem = asyncio.Semaphore(4)

    async def _fetch_one(row: dict) -> Path:
        async with sem:
            return await gallery.ensure_local_file(row, trim=False)

    direction = 'rtl' if hydrated['reading_mode'] == 'rtl' else 'ltr'
    try:
        paths = list(await asyncio.gather(*(_fetch_one(r) for r in rows)))
        return await asyncio.to_thread(
            build_cbz_archive_bytes,
            paths,
            title=hydrated['title'],
            author=hydrated['author'],
            series=hydrated['series'] or hydrated['project'] or hydrated['title'],
            summary=hydrated['summary'],
            reading_direction=direction,
        )
    finally:
        if hasattr(gallery, 'should_prune_local') and gallery.should_prune_local():
            gallery._schedule_trim()
