"""Manga chapters & Doujinshi bookshelf service, gallery separation, and CBZ import/export."""
from __future__ import annotations

import asyncio
import io
from collections import Counter
from pathlib import Path
import re
import uuid
import xml.etree.ElementTree as ET
import zipfile

from .database import gallery_summary, resolve_record_project
from .gallery import normalize_project_name
from .studio_engine import build_cbz_archive_bytes

MAX_MANGA_PAGES = 300
MANGA_KINDS = {'comic', 'doujinshi', 'webtoon'}
READING_MODES = {'rtl', 'ltr', 'webtoon'}
SERIALIZATION_STATUSES = {'', 'ongoing', 'completed'}
MANGA_EXCLUSIVE_MODES = {'studio_compose', 'webtoon_strip', 'manga_page'}
MANGA_EXCLUSIVE_TAGS = {'漫画拼版', '条漫长图', '漫画专属', '漫画页'}
MANGA_EXCLUSIVE_WORKFLOWS = {'doujinshi', 'comic', 'manga', 'webtoon'}
MANGA_PROJECT_KEYWORDS = ('漫画', '同人', '条漫', '四格', '分镜', '本子', '新刊', 'manga', 'comic', 'doujin', 'webtoon')
IMAGE_EXTS = {'.png', '.jpg', '.jpeg', '.webp'}
MAX_CBZ_TOTAL_BYTES = 200 * 1024 * 1024
MAX_CBZ_SINGLE_FILE_BYTES = 40 * 1024 * 1024
MANGA_SYNC_META_ID = 'manga_auto_sync'

_CN_DIGITS = {
    '零': 0, '〇': 0, '一': 1, '二': 2, '两': 2, '三': 3, '四': 4,
    '五': 5, '六': 6, '七': 7, '八': 8, '九': 9,
}
_CN_UNITS = {'十': 10, '百': 100, '千': 1000}
_UUID32_RE = re.compile(r'^[0-9a-f]{32}$', re.IGNORECASE)
_CHAPTER_PROJECT_RE = re.compile(
    r'(第[零〇一二两三四五六七八九十百千\d]+\s*[话話幕章卷集回篇]|(?:vol|ep|ch|chapter)\.?\s*\d+)',
    re.IGNORECASE,
)
_SERIES_SPLIT_RE = re.compile(
    r'^(.+?)[·・\s/_-]+(第[零〇一二两三四五六七八九十百千\d]+\s*[话話幕章卷集回篇].*|(?:vol|ep|ch|chapter)\.?\s*\d+.*|C\d{2,3}\b.*|全彩同人志|同人志|同人本|新刊|番外.*)$',
    re.IGNORECASE,
)
_EXPLICIT_CN_PAGE_RE = re.compile(r'第\s*(\d{1,4})\s*[页頁]')
_EXPLICIT_P_TOKEN_RE = re.compile(r'(?:^|[\s·・|/_(\[-])(?:page\s*|p)0*(\d{1,4})(?:$|[\s·・|/_\].)-])', re.IGNORECASE)
_MANGA_HEADER_PAGE_RE = re.compile(
    r'(同人志|同人本|漫画|条漫|第[零〇一二两三四五六七八九十百千\d]+\s*[话話幕章卷集回篇]).{0,48}第\s*\d{1,4}\s*[页頁]'
)


def chinese_numeral_to_int(token: str) -> int | None:
    clean = str(token or '').strip()
    if not clean:
        return None
    if all(ch in _CN_DIGITS for ch in clean) and len(clean) > 1:
        val = 0
        for ch in clean:
            val = val * 10 + _CN_DIGITS[ch]
        return val
    total = 0
    current = 0
    matched = False
    for ch in clean:
        if ch in _CN_DIGITS:
            current = _CN_DIGITS[ch]
            matched = True
        elif ch in _CN_UNITS:
            unit = _CN_UNITS[ch]
            total += (current or 1) * unit
            current = 0
            matched = True
        else:
            return None
    return (total + current) if matched else None


def natural_sort_key(value: str) -> list[tuple[int, int | str]]:
    out: list[tuple[int, int | str]] = []
    for part in re.split(r'(\d+|[零〇一二两三四五六七八九十百千]+)', str(value or '')):
        if not part:
            continue
        if part.isdigit():
            out.append((0, int(part)))
            continue
        cn_val = chinese_numeral_to_int(part)
        if cn_val is not None:
            out.append((0, cn_val))
        else:
            out.append((1, part.lower()))
    return out


def has_explicit_page_param(params: dict | None) -> int | None:
    if not isinstance(params, dict):
        return None
    for key in ('page', 'page_number'):
        val = params.get(key)
        if isinstance(val, bool) or val is None:
            continue
        if isinstance(val, int) and 1 <= val <= 9999:
            return val
        s = str(val).strip()
        if s.isdigit():
            num = int(s)
            if 1 <= num <= 9999:
                return num
    return None


def extract_manga_page_number(record: dict | None) -> int | None:
    """Extract 1-based reading page number from record params/prompt/title when explicitly present."""
    if not isinstance(record, dict) or record.get('media_type') == 'video':
        return None
    params = record.get('params') or {}
    explicit = has_explicit_page_param(params)
    if explicit is not None:
        return explicit

    for field in ('prompt', 'title'):
        text = str(params.get(field) or '').strip()
        if not text:
            continue
        first_line = text.splitlines()[0][:120]
        m_cn = _EXPLICIT_CN_PAGE_RE.search(first_line)
        if m_cn:
            num = int(m_cn.group(1))
            if 1 <= num <= 9999:
                return num
        m_p = _EXPLICIT_P_TOKEN_RE.search(first_line)
        if m_p:
            num = int(m_p.group(1))
            if 1 <= num <= 9999:
                return num
    return None


def manga_page_sort_key(record: dict) -> tuple:
    """Sort manga pages by explicit page number -> human filename natural order -> chronological timestamp."""
    created = str(record.get('created_at') or '')
    rid = str(record.get('id') or '')
    page_num = extract_manga_page_number(record)
    if page_num is not None:
        return (0, page_num, created, rid)

    params = record.get('params') or {}
    for candidate_name in (params.get('source_filename'), record.get('filename')):
        raw_name = str(candidate_name or '').strip()
        if not raw_name:
            continue
        stem = Path(raw_name).stem
        if stem and not _UUID32_RE.match(stem):
            return (1, natural_sort_key(stem), created, rid)

    return (2, created, rid)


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
    if clean in {'ttb', 'vertical', 'scroll'}:
        return 'webtoon'
    if clean in READING_MODES:
        return clean
    return default_reading_mode_for_kind(kind)


def normalize_serialization_status(value, *, strict: bool = False) -> str:
    if value is None:
        return ''
    clean = str(value).strip().lower()
    if clean == 'serial':
        return 'ongoing'
    if clean == 'complete':
        return 'completed'
    if clean in SERIALIZATION_STATUSES:
        return clean
    if strict:
        raise ValueError('连载状态无效（仅支持 ongoing、completed 或空字符串）')
    return ''


def collect_book_visibility_ids(db) -> tuple[set[str], set[str]]:
    """Return (hidden_page_ids, explicitly_visible_page_ids) across all manga_books."""
    if db is None:
        return set(), set()
    hidden: set[str] = set()
    visible: set[str] = set()
    for book in db.list('manga_books'):
        pids = [str(pid) for pid in (book.get('page_ids') or []) if pid]
        if book.get('hide_pages_in_gallery', True):
            hidden.update(pids)
        else:
            visible.update(pids)
    visible -= hidden
    return hidden, visible


def collect_hidden_manga_page_ids(db) -> set[str]:
    """Return gallery image IDs belonging to manga/doujinshi volumes hidden from the main gallery."""
    hidden, _ = collect_book_visibility_ids(db)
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


def is_intrinsic_manga_item(record: dict) -> bool:
    """Return True if a gallery record itself carries manga/doujinshi page metadata."""
    if not isinstance(record, dict):
        return False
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
    if has_explicit_page_param(params) is not None:
        return True
    wf = str(params.get('workflow_id') or params.get('workflow') or '').strip().lower()
    if wf in MANGA_EXCLUSIVE_WORKFLOWS:
        return True
    header_text = f"{params.get('title') or ''} {(str(params.get('prompt') or '').splitlines() or [''])[0]}"
    if _MANGA_HEADER_PAGE_RE.search(header_text):
        return True
    return False


def is_manga_gallery_item(
    record: dict,
    hidden_book_page_ids: set[str] | None = None,
    visible_book_page_ids: set[str] | None = None,
) -> bool:
    """Return True if a gallery record is a completed manga asset or belongs to a separated manga volume."""
    if not isinstance(record, dict):
        return False
    rid = str(record.get('id') or '')
    if hidden_book_page_ids and rid in hidden_book_page_ids:
        return True
    if visible_book_page_ids and rid in visible_book_page_ids:
        return False
    return is_intrinsic_manga_item(record)


def is_candidate_manga_asset(record: dict) -> bool:
    """Return True if an image looks like a composed manga page, multi-panel layout, or comic workflow output."""
    if not isinstance(record, dict) or record.get('media_type') == 'video':
        return False
    if is_intrinsic_manga_item(record):
        return True
    if extract_manga_page_number(record) is not None:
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
    clean = str(name or '').strip()
    low = clean.lower()
    if not low:
        return False
    if any(kw in low for kw in MANGA_PROJECT_KEYWORDS):
        return True
    return bool(_CHAPTER_PROJECT_RE.search(clean))


def infer_series_and_chapter(project_name: str, ordered_pages: list[dict] | None = None) -> tuple[str, str]:
    clean = str(project_name or '').strip()
    if clean:
        m = _SERIES_SPLIT_RE.match(clean)
        if m:
            return m.group(1).strip()[:80], m.group(2).strip()[:40]
    for page in ordered_pages or []:
        params = page.get('params') or {}
        for field in ('prompt', 'title'):
            text = str(params.get(field) or '').strip()
            m_book = re.search(
                r'《([^》]{1,60})》\s*(第[零〇一二两三四五六七八九十百千\d]+\s*[话話幕章卷集回篇]|全彩同人志|同人志)?',
                text,
            )
            if m_book:
                series = m_book.group(1).strip()[:80]
                chap = (m_book.group(2) or '').strip()[:40]
                return series, chap
    return '', ''


def infer_manga_kind(project_name: str, pages: list[dict] | None = None) -> str:
    probe_parts = [str(project_name or '')]
    for page in (pages or [])[:3]:
        params = page.get('params') or {}
        probe_parts.append(str(params.get('workflow_id') or params.get('workflow') or ''))
        probe_parts.append((str(params.get('prompt') or '').splitlines() or [''])[0][:80])
    joined = ' '.join(probe_parts)
    low = joined.lower()
    if '同人' in joined or 'doujin' in low:
        return 'doujinshi'
    if '条漫' in joined or 'webtoon' in low:
        return 'webtoon'
    return 'comic'


def _read_gallery_image_summaries(db) -> list[dict]:
    if db is None:
        return []
    if hasattr(db, 'list_gallery_summaries'):
        return [r for r in db.list_gallery_summaries(exclude_video=True)]
    return [gallery_summary(r) for r in db.list('gallery') if r.get('media_type') != 'video']


def _get_dismissed_auto_projects(db) -> set[str]:
    if db is None:
        return set()
    meta = db.get('settings', MANGA_SYNC_META_ID) or {}
    return {str(p).strip() for p in (meta.get('dismissed_projects') or []) if str(p).strip()}


def dismiss_auto_manga_project(db, project_name: str) -> None:
    clean = str(project_name or '').strip()
    if db is None or not clean:
        return
    dismissed = _get_dismissed_auto_projects(db)
    if clean not in dismissed:
        dismissed.add(clean)
        db.save('settings', {'id': MANGA_SYNC_META_ID, 'dismissed_projects': sorted(dismissed)})


def undismiss_auto_manga_project(db, project_name: str) -> None:
    clean = str(project_name or '').strip()
    if db is None or not clean:
        return
    dismissed = _get_dismissed_auto_projects(db)
    if clean in dismissed:
        dismissed.discard(clean)
        db.save('settings', {'id': MANGA_SYNC_META_ID, 'dismissed_projects': sorted(dismissed)})


def _chapter(row):
    params = row.get('params') or {}
    chapter = str(params.get('chapter') or params.get('chapter_label') or '').strip()
    if not chapter:
        header = str(params.get('title') or params.get('prompt') or '').strip().split('\n')[0][:120]
        match = _CHAPTER_PROJECT_RE.search(header)
        chapter = match.group(1) if match else ''
    return chapter[:40]


def _group_key(project, chapter):
    return f'{project}\x1f{chapter}' if chapter else project


def _grouped(rows):
    groups = {}
    for row in rows:
        # The multi-page workshop publishes explicit editions, including redraws.
        if (row.get('params') or {}).get('studio_comic_id'):
            continue
        project = resolve_record_project(row)
        if project:
            groups.setdefault((project, _chapter(row)), []).append(row)
    return groups


def page_issues(rows):
    counts = Counter(n for r in rows if (n := extract_manga_page_number(r)) is not None)
    issues = []
    if len(rows) > MAX_MANGA_PAGES:
        issues.append(f'超过 {MAX_MANGA_PAGES} 页，请分册')
    if counts:
        missing = [i for i in range(1, max(counts)) if i not in counts]
        repeated = sorted(n for n, count in counts.items() if count > 1)
        for label, nums in [('缺页', missing), ('重号', repeated)]:
            if nums:
                issues.append(label + ' ' + '、'.join(f'P{i:02}' for i in nums[:8]) + ('…' if len(nums) > 8 else ''))
        if sum(counts.values()) < len(rows):
            issues.append('含未编号图片')
    return issues


def _numbered_pages(rows):
    numbered = [r for r in rows if has_explicit_page_param(r.get('params')) is not None
                or (is_intrinsic_manga_item(r) and extract_manga_page_number(r))]
    if len(numbered) < 2 or len(numbered) * 4 < len(rows) * 3 or page_issues(numbered):
        return []
    return sorted(numbered, key=manga_page_sort_key)


def sync_completed_paged_projects(*, db) -> bool:
    """Append unambiguous numbered pages. Never silently replace an existing edition."""
    if db is None:
        return False
    groups = _grouped(_read_gallery_image_summaries(db))
    existing = db.list('manga_books')
    dismissed = _get_dismissed_auto_projects(db)
    changed = False
    for (project, chapter), rows in groups.items():
        key = _group_key(project, chapter)
        if key in dismissed or project in dismissed:
            continue
        ordered = _numbered_pages(rows)
        if not ordered:
            continue
        ids = [row['id'] for row in ordered]
        project_books = [b for b in existing if b.get('project') == project]
        match = next((b for b in project_books if b.get('auto_managed') and
                      (b.get('auto_chapter') == chapter or
                       ('auto_chapter' not in b and set(b['page_ids']).intersection(ids)))), None)
        latest = max(str(r.get('created_at') or '') for r in ordered)
        if match:
            old = match['page_ids']
            if ids[:len(old)] != old:
                continue
            if old != ids or 'auto_chapter' not in match:
                db.save('manga_books', {'id': match['id'], 'page_ids': ids,
                                        'auto_chapter': chapter, 'project_latest_at': latest})
                changed = True
            continue
        if any(set(b.get('page_ids', [])).intersection(ids) or
               (not chapter and not b.get('auto_chapter')) for b in project_books):
            continue
        if any(b.get('id') == _auto_id(key) for b in existing):
            continue
        kind = infer_manga_kind(project, ordered)
        series, label = infer_series_and_chapter(project, ordered)
        first = ordered[0].get('params') or {}
        title = project if not chapter or chapter in project else f'{project} · {chapter}'
        db.save('manga_books', {
            'id': _auto_id(key), 'title': title[:100], 'kind': kind,
            'series': str(first.get('series') or series or (project if chapter else ''))[:80],
            'chapter_label': chapter or label, 'project': project, 'auto_project': project,
            'auto_chapter': chapter, 'auto_managed': True,
            'reading_mode': normalize_reading_mode(first.get('reading_order'), kind=kind),
            'hide_pages_in_gallery': True, 'tags': ['自动成册'], 'cover_id': ids[0],
            'page_ids': ids, 'project_latest_at': latest,
            **({'created_at': latest} if latest else {}),
        })
        changed = True
    return changed


def _auto_id(key):
    return f'manga-auto-{uuid.uuid5(uuid.NAMESPACE_URL, key).hex[:16]}'


def hydrate_manga_book(book: dict, *, db, include_pages: bool = True, summary_map: dict[str, dict] | None = None) -> dict:
    """Attach live gallery page summaries, cover URLs, and valid page counts to a manga_books record."""
    raw_ids = [str(pid).strip() for pid in (book.get('page_ids') or []) if str(pid).strip()]
    pages = []
    missing_slots = []
    for idx, pid in enumerate(raw_ids, start=1):
        if summary_map is not None:
            base_summary = summary_map.get(pid)
            if not base_summary or base_summary.get('media_type') == 'video':
                missing_slots.append(idx)
                continue
            summary = dict(base_summary)
        else:
            row = db.get('gallery', pid) if db is not None else None
            if not row or row.get('media_type') == 'video':
                missing_slots.append(idx)
                continue
            summary = gallery_summary(row)
        summary['page_number'] = len(pages) + 1
        summary['source_slot'] = idx
        pages.append(summary)

    cover_id = str(book.get('cover_id') or '').strip()
    cover_page = next((p for p in pages if p['id'] == cover_id), None)
    if cover_page is None and cover_id and db is not None:
        if summary_map is not None and cover_id in summary_map and summary_map[cover_id].get('media_type') != 'video':
            cover_page = dict(summary_map[cover_id])
        else:
            cover_row = db.get('gallery', cover_id)
            if cover_row and cover_row.get('media_type') != 'video':
                cover_page = gallery_summary(cover_row)
    if cover_page is None and pages:
        cover_page = pages[0]

    kind = normalize_manga_kind(book.get('kind'))
    reading_mode = normalize_reading_mode(book.get('reading_mode'), kind=kind)
    auto_flag = bool(book.get('auto_managed', book.get('auto_sync', False)))
    cover_resolved = cover_page['id'] if cover_page else ''
    ser_status = normalize_serialization_status(book.get('serialization_status'), strict=False)
    pub_val = book.get('publication') or ('complete' if ser_status == 'completed' else 'serial')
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
        'reading_direction': 'ttb' if reading_mode == 'webtoon' else reading_mode,
        'double_page': bool(book.get('double_page', False)),
        'hide_pages_in_gallery': bool(book.get('hide_pages_in_gallery', True)),
        'favorite': bool(book.get('favorite', False)),
        'auto_managed': auto_flag,
        'auto_sync': auto_flag,
        'tags': [str(t) for t in (book.get('tags') or []) if str(t).strip()],
        'cover_id': cover_resolved,
        'cover_image_id': cover_resolved,
        'cover_thumbnail_url': cover_page.get('thumbnail_url') if cover_page else None,
        'cover_preview_url': cover_page.get('preview_url') if cover_page else None,
        'cover_width': cover_page.get('width') if cover_page else None,
        'cover_height': cover_page.get('height') if cover_page else None,
        'page_ids': [p['id'] for p in pages],
        'page_count': len(pages),
        'missing_page_count': len(missing_slots),
        'missing_slots': missing_slots,
        'issues': page_issues(pages) if auto_flag else [],
        'auto_project': book.get('auto_project') or '',
        'publication': pub_val,
        'serialization_status': ser_status,
        'created_at': book.get('created_at') or '',
        'updated_at': (book.get('project_latest_at') if auto_flag and book.get('project_latest_at') else None)
        or book.get('updated_at')
        or book.get('created_at')
        or '',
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


def discover_uncollected_manga(*, db, summary_rows: list[dict] | None = None) -> dict:
    """Surface standalone composed manga pages and manga-oriented projects not yet bound into a volume."""
    if db is None:
        return {'uncollected_pages': [], 'suggested_projects': []}

    collected_ids = collect_all_book_page_ids(db)
    book_projects = {str(b.get('project') or '').strip() for b in db.list('manga_books') if b.get('project')}
    rows = list(summary_rows) if summary_rows is not None else _read_gallery_image_summaries(db)
    rows.sort(key=lambda r: (str(r.get('created_at') or ''), str(r.get('id') or '')), reverse=True)

    uncollected_candidates = []
    by_project = _grouped(rows)
    for row in rows:
        if (not (row.get('params') or {}).get('studio_comic_id')
                and row['id'] not in collected_ids and is_candidate_manga_asset(row)):
            uncollected_candidates.append(row)

    uncollected_sorted = sorted(uncollected_candidates, key=manga_page_sort_key)

    suggested_projects = []
    for (proj_name, chapter), proj_rows in by_project.items():
        uncollected_in_proj = [r for r in proj_rows if r['id'] not in collected_ids]
        if not uncollected_in_proj:
            continue
        has_manga_signal = is_manga_named_project(proj_name) or any(is_candidate_manga_asset(r) for r in uncollected_in_proj)
        if not has_manga_signal:
            continue
        if proj_name in book_projects and not any(is_candidate_manga_asset(r) for r in uncollected_in_proj):
            continue
        ordered = sorted(uncollected_in_proj, key=manga_page_sort_key)
        cover = ordered[0]
        inferred_kind = infer_manga_kind(proj_name, ordered)
        series, chapter_label = infer_series_and_chapter(proj_name, ordered)
        suggested_projects.append({
            'project': proj_name,
            'inferred_kind': inferred_kind,
            'series': series or (proj_name if chapter else ''),
            'chapter_label': chapter or chapter_label,
            'issues': page_issues(proj_rows),
            'title': proj_name if not chapter or chapter in proj_name else f'{proj_name} · {chapter}',
            'reading_mode': default_reading_mode_for_kind(inferred_kind),
            'page_count': len(ordered),
            'page_ids': [r['id'] for r in ordered[:MAX_MANGA_PAGES]],
            'cover_thumbnail_url': cover.get('thumbnail_url'),
            'cover_preview_url': cover.get('preview_url'),
            'is_manga_project': True,
            'latest_at': proj_rows[0].get('created_at') or '',
        })

    suggested_projects.sort(key=lambda item: (item['latest_at'], item['project']), reverse=True)
    return {
        'uncollected_pages': uncollected_sorted[:48],
        'suggested_projects': suggested_projects[:16],
    }


def _validate_and_normalize_page_ids(raw_page_ids, *, from_project: str = '', db) -> list[str]:
    if (not raw_page_ids) and from_project:
        clean_proj = normalize_project_name(from_project)
        if clean_proj:
            proj_rows = [
                r for r in _read_gallery_image_summaries(db)
                if resolve_record_project(r) == clean_proj
            ]
            proj_rows.sort(key=manga_page_sort_key)
            raw_page_ids = [r['id'] for r in proj_rows]

    if not isinstance(raw_page_ids, list) or not raw_page_ids:
        raise ValueError('请至少选择 1 页图片编入漫画章节或同人志')
    if len(raw_page_ids) > MAX_MANGA_PAGES:
        raise ValueError(f'单册最多支持编排 {MAX_MANGA_PAGES} 页图片')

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
    elif 'reading_direction' in body and body.get('reading_direction'):
        reading_mode = normalize_reading_mode(body.get('reading_direction'), kind=kind)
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
        page_ids = list(base.get('page_ids') or [])

    raw_title = str(body.get('title') if 'title' in body else (base.get('title') or '')).strip()
    if not raw_title:
        raw_title = project or ('同人志新刊' if kind == 'doujinshi' else '条漫新章' if kind == 'webtoon' else '漫画新章节')
    title = raw_title[:100]

    inferred_series, inferred_chapter = infer_series_and_chapter(project or title)
    series_val = str(body.get('series') if 'series' in body else (base.get('series') or inferred_series)).strip()[:80]
    chapter_val = str(body.get('chapter_label') if 'chapter_label' in body else (base.get('chapter_label') or inferred_chapter)).strip()[:40]

    has_explicit_cover = 'cover_id' in body or 'cover_image_id' in body
    if 'cover_id' in body:
        raw_cover = body.get('cover_id')
    elif 'cover_image_id' in body:
        raw_cover = body.get('cover_image_id')
    else:
        raw_cover = base.get('cover_id') or base.get('cover_image_id') or ''
    cover_id = str(raw_cover or '').strip()
    if not cover_id:
        cover_id = page_ids[0] if page_ids else ''
    elif cover_id not in page_ids:
        if has_explicit_cover and db is not None:
            cover_row = db.get('gallery', cover_id)
            if not cover_row or cover_row.get('media_type') == 'video':
                cover_id = page_ids[0] if page_ids else ''
        else:
            cover_id = page_ids[0] if page_ids else ''

    raw_tags = body.get('tags') if 'tags' in body else base.get('tags')
    if isinstance(raw_tags, str):
        tags = [t.strip() for t in raw_tags.split(',') if t.strip()]
    elif isinstance(raw_tags, list):
        tags = [str(t).strip() for t in raw_tags if str(t).strip()]
    else:
        tags = []

    has_explicit_auto = ('auto_managed' in body) or ('auto_sync' in body)
    req_auto = body.get('auto_managed') if 'auto_managed' in body else body.get('auto_sync')
    if existing:
        prev_auto = bool(base.get('auto_managed', base.get('auto_sync', False)))
        page_ids_changed = ('page_ids' in body) and (page_ids != list(base.get('page_ids') or []))
        project_changed = ('project' in body) and (project != str(base.get('project') or ''))
        structural_edit = page_ids_changed or project_changed
        if structural_edit:
            auto_managed = False
        elif has_explicit_auto:
            if req_auto is False:
                auto_managed = False
            elif req_auto is True:
                if base.get('auto_project'):
                    auto_managed = project == base.get('auto_project')
                    if not prev_auto:
                        groups = _grouped(_read_gallery_image_summaries(db))
                        rows = _numbered_pages(groups.get((project, base.get('auto_chapter', '')), []))
                        if not auto_managed or not rows or [r['id'] for r in rows[:len(page_ids)]] != page_ids:
                            raise ValueError('无法恢复同步，请先核对原项目、话号和页码，将本册恢复到与原项目一致的页序')
                else:
                    auto_managed = True
            else:
                auto_managed = prev_auto
        else:
            auto_managed = prev_auto
    else:
        auto_managed = bool(req_auto is True) if has_explicit_auto else False
        if auto_managed and project and not base.get('auto_project'):
            base['auto_project'] = project

    if 'serialization_status' in body:
        serialization_status = normalize_serialization_status(body.get('serialization_status'), strict=True)
        if 'publication' in body:
            publication = body.get('publication')
        elif serialization_status == 'completed':
            publication = 'complete'
        elif serialization_status == 'ongoing':
            publication = 'serial'
        else:
            publication = base.get('publication', 'serial')
    else:
        publication = body.get('publication', base.get('publication', 'serial'))
        if 'publication' in body and 'serialization_status' not in base:
            serialization_status = 'completed' if publication == 'complete' else ''
        elif 'publication' in body and base.get('serialization_status'):
            serialization_status = 'completed' if publication == 'complete' else 'ongoing'
        else:
            serialization_status = normalize_serialization_status(base.get('serialization_status'), strict=False)

    if publication not in ('serial', 'complete'):
        raise ValueError('刊物状态无效')

    record = {
        **base,
        'id': existing['id'] if existing else f'manga-{uuid.uuid4().hex[:16]}',
        'title': title,
        'kind': kind,
        'author': str(body.get('author') if 'author' in body else (base.get('author') or '')).strip()[:80],
        'series': series_val,
        'chapter_label': chapter_val,
        'summary': str(body.get('summary') if 'summary' in body else (base.get('summary') or '')).strip()[:800],
        'project': project,
        'auto_managed': auto_managed,
        'auto_sync': auto_managed,
        'publication': publication,
        'serialization_status': serialization_status,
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
    custom_mode = _find_text('StudioReadingMode')
    custom_kind = _find_text('StudioKind')
    number = _find_text('Number')
    return {
        **({'kind': custom_kind} if custom_kind in MANGA_KINDS else {}),
        'title': _find_text('Title')[:100],
        'author': (_find_text('Writer') or _find_text('Penciller'))[:80],
        'series': _find_text('Series')[:80],
        'chapter_label': (_find_text('StudioChapter') or (f'#{number}' if number else ''))[:40],
        'summary': _find_text('Summary')[:800],
        **({'reading_mode': custom_mode} if custom_mode in READING_MODES else
           {'reading_mode': reading_mode} if reading_mode else {}),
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
        if len(image_infos) > MAX_MANGA_PAGES:
            raise ValueError(f'单册最多支持导入 {MAX_MANGA_PAGES} 页图片（当前包内含 {len(image_infos)} 页）')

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
            chapter_label=hydrated['chapter_label'], kind=hydrated['kind'], reading_mode=hydrated['reading_mode'],
        )
    finally:
        if hasattr(gallery, 'should_prune_local') and gallery.should_prune_local():
            gallery._schedule_trim()
