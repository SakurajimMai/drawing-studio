/**
 * Pure domain utilities for the Manga & Doujinshi Bookshelf, Gallery/Manga separation,
 * single/double-page spread layout, RTL/LTR/Webtoon navigation, and reading progress persistence.
 */

export const MANGA_KINDS = [
  ['comic', '漫画章节'],
  ['doujinshi', '同人志刊物'],
  ['webtoon', '条漫长卷'],
];

export const MANGA_READING_MODES = [
  ['rtl', '日漫右翻 (右→左)'],
  ['ltr', '国漫左翻 (左→右)'],
  ['webtoon', '条漫卷轴 (竖屏下拉)'],
];

export const READER_BACKGROUNDS = [
  ['#0b0d12', '深夜暗场'],
  ['#1c1f26', '柔和炭灰'],
  ['#f3eee4', '道林纸色'],
];

export const MANGA_EXCLUSIVE_MODES = new Set(['studio_compose', 'webtoon_strip', 'manga_page']);
export const MANGA_EXCLUSIVE_TAGS = new Set(['漫画拼版', '条漫长图', '漫画专属', '漫画页']);
export const MANGA_PROJECT_KEYWORDS = ['漫画', '同人', '条漫', '四格', '分镜', '本子', '新刊', 'manga', 'comic', 'doujin', 'webtoon'];

export const PROGRESS_STORAGE_KEY = 'studio-manga-progress';

export function defaultReadingModeForKind(kind) {
  const clean = String(kind || 'comic').trim().toLowerCase();
  if (clean === 'webtoon') return 'webtoon';
  if (clean === 'doujinshi') return 'rtl';
  return 'rtl';
}

export function mangaKindLabel(kind) {
  const clean = String(kind || 'comic').trim().toLowerCase();
  if (clean === 'doujinshi') return '同人志';
  if (clean === 'webtoon') return '条漫';
  return '漫画章节';
}

export function readingModeBadge(mode) {
  const clean = String(mode || 'rtl').trim().toLowerCase();
  if (clean === 'webtoon') return '竖屏条漫';
  if (clean === 'ltr') return '左翻 →';
  return '日漫右翻 ←';
}

export function isMangaGalleryItem(item, hiddenBookPageIds = null) {
  if (!item || typeof item !== 'object') return false;
  const id = String(item.id || '');
  if (hiddenBookPageIds && hiddenBookPageIds.has(id)) return true;
  if (item.manga_only === true) return true;
  if (item.media_type === 'video') return false;
  const mode = String(item.params?.mode || '').trim().toLowerCase();
  if (MANGA_EXCLUSIVE_MODES.has(mode)) return true;
  const tags = Array.isArray(item.tags) ? item.tags : [];
  return tags.some(t => MANGA_EXCLUSIVE_TAGS.has(String(t || '').trim()));
}

export function isCandidateMangaAsset(item) {
  if (!item || typeof item !== 'object' || item.media_type === 'video') return false;
  if (isMangaGalleryItem(item)) return true;
  const wf = String(item.params?.workflow_id || item.params?.workflow || '').trim().toLowerCase();
  if (wf.startsWith('comic-') || wf.startsWith('doujin-') || wf.startsWith('compose-') || wf.startsWith('studio-webtoon')) {
    return true;
  }
  const prompt = String(item.params?.prompt || '');
  if (prompt.includes('<layout>') && prompt.includes('</box>')) return true;
  const tagText = (Array.isArray(item.tags) ? item.tags : []).join(' ').toLowerCase();
  return ['四格', '漫画', '同人', '条漫', '拼版', 'manga', 'comic', 'doujin'].some(kw => tagText.includes(kw));
}

export function isWideLandscapePage(page) {
  const w = Number(page?.width) || 0;
  const h = Number(page?.height) || 0;
  return w > 0 && h > 0 && w / h >= 1.18;
}

export function formatPageNumber(num) {
  return `P${String(Math.max(1, Number(num) || 1)).padStart(2, '0')}`;
}

/**
 * Group ordered pages into single-page or double-page spreads.
 * Wide landscape pages (e.g. 2-page CG spreads / character turnarounds) and the cover
 * (when `coverAlone` is enabled) automatically occupy a standalone spread.
 */
export function buildReaderSpreads(pages, { doublePage = false, coverAlone = true } = {}) {
  const list = Array.isArray(pages) ? pages.filter(Boolean) : [];
  if (!list.length) return [];

  if (!doublePage) {
    return list.map((p, idx) => ({
      index: idx,
      pages: [p],
      pageIndices: [idx],
      startPage: idx + 1,
      endPage: idx + 1,
      label: formatPageNumber(idx + 1),
      isWideSpread: isWideLandscapePage(p),
    }));
  }

  const spreads = [];
  let i = 0;
  while (i < list.length) {
    const current = list[i];
    const currentWide = isWideLandscapePage(current);
    const soloCover = coverAlone && i === 0;

    if (soloCover || currentWide || i + 1 >= list.length || isWideLandscapePage(list[i + 1])) {
      spreads.push({
        index: spreads.length,
        pages: [current],
        pageIndices: [i],
        startPage: i + 1,
        endPage: i + 1,
        label: formatPageNumber(i + 1),
        isWideSpread: currentWide,
      });
      i += 1;
    } else {
      const next = list[i + 1];
      spreads.push({
        index: spreads.length,
        pages: [current, next],
        pageIndices: [i, i + 1],
        startPage: i + 1,
        endPage: i + 2,
        label: `${formatPageNumber(i + 1)}–${formatPageNumber(i + 2)}`,
        isWideSpread: false,
      });
      i += 2;
    }
  }
  return spreads;
}

/**
 * Order a spread's pages from left-to-right visual slots on screen.
 * In Japanese Manga / Doujinshi RTL mode, the earlier story page sits on the RIGHT
 * and the subsequent story page sits on the LEFT.
 */
export function orderSpreadForDirection(spreadPages, readingMode = 'rtl') {
  const arr = Array.isArray(spreadPages) ? spreadPages : [];
  if (arr.length === 2 && String(readingMode || 'rtl').toLowerCase() === 'rtl') {
    return [arr[1], arr[0]];
  }
  return [...arr];
}

export function findSpreadIndexForPage(spreads, pageIndex) {
  if (!Array.isArray(spreads) || !spreads.length) return 0;
  const target = Math.max(0, Number(pageIndex) || 0);
  const exact = spreads.findIndex(sp => sp.pageIndices.includes(target));
  if (exact !== -1) return exact;
  if (target >= spreads[spreads.length - 1].pageIndices[0]) return spreads.length - 1;
  return 0;
}

export function resolvePagedTapZone(relX, readingMode = 'rtl') {
  const x = Number(relX);
  if (!Number.isFinite(x)) return 'toggle_hud';
  const isRtl = String(readingMode || 'rtl').toLowerCase() === 'rtl';
  if (x < 0.32) return isRtl ? 'next' : 'prev';
  if (x > 0.68) return isRtl ? 'prev' : 'next';
  return 'toggle_hud';
}

export function resolveKeyNavigation(key, { shiftKey = false, readingMode = 'rtl' } = {}) {
  const mode = String(readingMode || 'rtl').toLowerCase();
  if (mode === 'webtoon') {
    if (key === 'Home') return 'first';
    if (key === 'End') return 'last';
    return null;
  }
  const isRtl = mode === 'rtl';
  if (key === 'ArrowLeft') return isRtl ? 'next' : 'prev';
  if (key === 'ArrowRight') return isRtl ? 'prev' : 'next';
  if (key === 'PageDown' || (key === ' ' && !shiftKey)) return 'next';
  if (key === 'PageUp' || (key === ' ' && shiftKey)) return 'prev';
  if (key === 'Home') return 'first';
  if (key === 'End') return 'last';
  return null;
}

export function resolveSwipeNavigation(deltaX, deltaY, readingMode = 'rtl', threshold = 48) {
  const mode = String(readingMode || 'rtl').toLowerCase();
  if (mode === 'webtoon') return null;
  const dx = Number(deltaX) || 0;
  const dy = Number(deltaY) || 0;
  if (Math.abs(dx) < threshold || Math.abs(dy) > Math.abs(dx) * 0.85) return null;
  const isRtl = mode === 'rtl';
  if (dx > 0) return isRtl ? 'next' : 'prev';
  return isRtl ? 'prev' : 'next';
}

export function readMangaProgressMap(storage = typeof localStorage !== 'undefined' ? localStorage : null) {
  if (!storage) return {};
  try {
    const parsed = JSON.parse(storage.getItem(PROGRESS_STORAGE_KEY) || '{}');
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : {};
  } catch {
    return {};
  }
}

export function saveMangaReadingProgress(
  bookId,
  pageIndex,
  totalPages,
  storage = typeof localStorage !== 'undefined' ? localStorage : null,
) {
  const id = String(bookId || '').trim();
  const total = Math.max(1, Number(totalPages) || 1);
  const clamped = Math.min(total - 1, Math.max(0, Number(pageIndex) || 0));
  const map = readMangaProgressMap(storage);
  map[id] = {
    pageIndex: clamped,
    totalPages: total,
    completed: clamped >= total - 1,
    updatedAt: Date.now(),
  };
  const entries = Object.entries(map)
    .filter(([k, v]) => k && v && typeof v === 'object')
    .sort((a, b) => (Number(b[1].updatedAt) || 0) - (Number(a[1].updatedAt) || 0))
    .slice(0, 120);
  const trimmed = Object.fromEntries(entries);
  if (storage && id) {
    try {
      storage.setItem(PROGRESS_STORAGE_KEY, JSON.stringify(trimmed));
    } catch {}
  }
  return trimmed[id];
}

export function formatReadingProgressLabel(progress, totalPages) {
  const total = Math.max(0, Number(totalPages) || 0);
  if (!total) return '暂无页面';
  if (!progress || typeof progress.pageIndex !== 'number') {
    return `共 ${total} 页`;
  }
  const current = Math.min(total, Math.max(1, progress.pageIndex + 1));
  if (progress.completed && current >= total) {
    return `已读完 · ${total} 页`;
  }
  return `读至 ${current} / ${total} 页`;
}

export function clampReaderZoom(zoom) {
  const num = Number(zoom);
  if (!Number.isFinite(num) || num <= 1) return 1;
  return Math.min(2.5, Math.round(num * 100) / 100);
}

/**
 * Compute real layout box dimensions (in CSS px) for a manga page inside the scroll stage.
 * True layout sizing + flex `margin: auto` prevents CSS `transform: scale()` negative-coordinate
 * clipping on narrow phones and prevents left/right pages in double-page spreads from overlapping.
 */
export function computeReaderPageDimensions({
  stageWidth = 360,
  stageHeight = 640,
  naturalWidth = 1200,
  naturalHeight = 1700,
  fitMode = 'contain',
  zoom = 1,
  slotCount = 1,
} = {}) {
  const slots = slotCount === 2 ? 2 : 1;
  const sw = Math.max(160, Number(stageWidth) || 360);
  const sh = Math.max(160, Number(stageHeight) || 640);
  const nw = Number(naturalWidth) > 0 && Number(naturalHeight) > 0 ? Number(naturalWidth) : 1200;
  const nh = Number(naturalWidth) > 0 && Number(naturalHeight) > 0 ? Number(naturalHeight) : 1700;
  const availW = sw / slots;
  const z = clampReaderZoom(zoom);

  let baseW;
  let baseH;
  if (fitMode === 'width') {
    const maxCol = slots === 2 ? 720 : 920;
    baseW = Math.min(availW, maxCol);
    baseH = (baseW * nh) / nw;
  } else {
    const fitByWidthH = (availW * nh) / nw;
    if (fitByWidthH <= sh) {
      baseW = availW;
      baseH = fitByWidthH;
    } else {
      baseH = sh;
      baseW = (sh * nw) / nh;
    }
  }

  return {
    width: Math.max(1, Math.round(baseW * z)),
    height: Math.max(1, Math.round(baseH * z)),
  };
}

export function computeWebtoonColumnWidth(stageWidth = 360, zoom = 1) {
  const sw = Math.max(160, Number(stageWidth) || 360);
  const baseW = Math.min(sw, 860);
  return Math.max(160, Math.round(baseW * clampReaderZoom(zoom)));
}
