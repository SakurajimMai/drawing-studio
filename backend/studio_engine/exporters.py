"""CBZ (ComicInfo.xml) booklet packager and local upload staging helpers."""
from __future__ import annotations

import asyncio
import io
from pathlib import Path
import re
import shutil
from xml.sax.saxutils import escape as xml_escape
import zipfile


def build_comic_info_xml(
    *,
    title: str,
    author: str = '',
    series: str = '',
    summary: str = '',
    page_count: int = 1,
    reading_direction: str = 'rtl',
    chapter_label: str = '', kind: str = '', reading_mode: str = '',
) -> str:
    number = re.search(r'\d+(?:\.\d+)?', chapter_label)
    extra = f'  <Number>{number.group()}</Number>\n' if number else ''
    if chapter_label:
        extra += f'  <StudioChapter>{xml_escape(chapter_label)}</StudioChapter>\n'
    if kind:
        extra += f'  <StudioKind>{xml_escape(kind)}</StudioKind>\n'
    if reading_mode:
        extra += f'  <StudioReadingMode>{xml_escape(reading_mode)}</StudioReadingMode>\n'
    manga_tag = 'YesAndRightToLeft' if str(reading_direction or 'rtl').lower() == 'rtl' else 'No'
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<ComicInfo xmlns:xsd="http://www.w3.org/2001/XMLSchema" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">\n'
        f'  <Title>{xml_escape(title or "Drawing Studio Booklet")}</Title>\n'
        f'  <Series>{xml_escape(series or title or "Drawing Studio")}</Series>\n'
        f'  <Writer>{xml_escape(author or "Drawing Studio Creator")}</Writer>\n'
        f'  <Summary>{xml_escape(summary or "")}</Summary>\n'
        f'  <PageCount>{int(page_count)}</PageCount>\n'
        f'  <Manga>{manga_tag}</Manga>\n'
        f'{extra}'
        '</ComicInfo>\n'
    )


def build_cbz_archive_bytes(
    paths: list[Path],
    *,
    title: str,
    author: str = '',
    series: str = '',
    summary: str = '',
    reading_direction: str = 'rtl',
    chapter_label: str = '', kind: str = '', reading_mode: str = '',
) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            'ComicInfo.xml',
            build_comic_info_xml(
                title=title,
                author=author,
                series=series,
                summary=summary,
                page_count=len(paths),
                reading_direction=reading_direction,
                chapter_label=chapter_label, kind=kind, reading_mode=reading_mode,
            ).encode('utf-8'),
        )
        for idx, p in enumerate(paths, start=1):
            ext = p.suffix.lower() if p.suffix.lower() in {'.png', '.jpg', '.jpeg', '.webp'} else '.png'
            zf.write(p, arcname=f'{idx:03d}{ext}')
    return buf.getvalue()


def _safe_upload_path(uploads_dir: Path, raw_ref: str) -> Path | None:
    clean = str(raw_ref or '').strip().replace('\\', '/')
    if clean.startswith('/api/uploads/'):
        clean = clean[len('/api/uploads/'):]
    elif clean.startswith('uploads/'):
        clean = clean[len('uploads/'):]
    if not clean or '/' in clean or '..' in clean or '\x00' in clean:
        return None
    candidate = (uploads_dir / clean).resolve()
    if candidate.parent != uploads_dir.resolve() or not candidate.is_file():
        return None
    return candidate


safe_upload_path = _safe_upload_path


async def stage_gallery_image_to_uploads(
    uploads_dir: Path,
    ref_str: str,
    *,
    db,
    gallery,
) -> dict:
    """Stage a gallery image into `uploads/` for ComfyUI keyframe/reference input nodes."""
    uploads_dir.mkdir(parents=True, exist_ok=True)
    existing_upload = _safe_upload_path(uploads_dir, ref_str)
    if existing_upload is not None:
        fname = existing_upload.name
        return {'ok': True, 'id': fname, 'path': fname, 'url': f'/api/uploads/{fname}'}

    row = db.get('gallery', ref_str)
    if not row:
        raise LookupError(f'作品不存在：{ref_str}')
    if row.get('media_type') == 'video':
        raise ValueError(f'素材 {ref_str} 是视频，关键帧仅支持图片作品')
    try:
        src_path = await gallery.ensure_local_file(row)
    except FileNotFoundError as exc:
        raise LookupError(f'作品原图不可用：{ref_str}') from exc

    ext = Path(row.get('filename') or src_path.name).suffix.lower()
    if ext not in {'.png', '.jpg', '.jpeg', '.webp'}:
        ext = src_path.suffix.lower() if src_path.suffix.lower() in {'.png', '.jpg', '.jpeg', '.webp'} else '.png'
    safe_stem = re.sub(r'[^A-Za-z0-9_-]+', '_', ref_str).strip('_')[:48] or 'frame'
    staged_name = f'studio-{safe_stem}{ext}'
    dest_path = uploads_dir / staged_name

    def _copy_if_needed():
        if dest_path.is_file():
            try:
                if dest_path.stat().st_size == src_path.stat().st_size and dest_path.stat().st_size > 0:
                    return
            except OSError:
                pass
        shutil.copyfile(src_path, dest_path)

    await asyncio.to_thread(_copy_if_needed)
    return {'ok': True, 'id': staged_name, 'path': staged_name, 'url': f'/api/uploads/{staged_name}'}
