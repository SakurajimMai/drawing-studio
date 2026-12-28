/**
 * Pure domain helpers for Manga Series Collections, In-Reader Bookmarks & Webtoon Progress,
 * and Gallery Delete Impact / Video Card Metadata formatting.
 */
import { compareChapterOrder, readMangaProgressMap } from './mangaUtils.js';

export const BOOKMARKS_STORAGE_KEY = 'studio-manga-bookmarks';

export function resolveInitialReadingMode(book) {
  if (!book || typeof book !== 'object') return 'rtl';
  if (
    book.reading_mode === 'webtoon' ||
    book.kind === 'webtoon' ||
    book.reading_direction === 'ttb'
  ) {
    return 'webtoon';
  }
  if (book.reading_mode === 'ltr' || book.reading_direction === 'ltr') return 'ltr';
  return book.reading_mode || 'rtl';
}

export function computeWebtoonProgressState({
  pageIndex = 0,
  totalPages = 1,
  pageOffset = 0,
  scrollTop = 0,
  scrollHeight = 0,
  clientHeight = 0,
} = {}) {
  const total = Math.max(1, Number(totalPages) || 1);
  const clampedIdx = Math.min(total - 1, Math.max(0, Number(pageIndex) || 0));
  const maxScroll = Math.max(0, (Number(scrollHeight) || 0) - (Number(clientHeight) || 0));
  const rawOffset = Math.max(0, Math.min(1, Number(pageOffset) || 0));
  const scrollRatio =
    maxScroll > 0
      ? Math.max(0, Math.min(1, (Number(scrollTop) || 0) / maxScroll))
      : total <= 1
        ? 0
        : rawOffset;

  // Single-image tall webtoons MUST only mark completed when scroll_ratio >= 0.9, never at 0 on open!
  const completed =
    total <= 1
      ? scrollRatio >= 0.9
      : Boolean(clampedIdx >= total - 1 && (scrollRatio >= 0.9 || (maxScroll > 0 && rawOffset >= 0.9)));

  return {
    pageIndex: completed ? total - 1 : clampedIdx,
    scrollRatio: Number(scrollRatio.toFixed(4)),
    offset: Number((total <= 1 ? scrollRatio : rawOffset).toFixed(4)),
    completed,
  };
}

export function normalizeBookmarkEntries(rawBookmarks, pages = []) {
  if (!Array.isArray(rawBookmarks)) return [];
  const pageIds = Array.isArray(pages) ? pages.map(p => (typeof p === 'string' ? p : p?.id || '')) : [];
  const maxPage = Math.max(1, pageIds.length || 9999);
  const out = [];
  const seenKeys = new Set();

  for (const entry of rawBookmarks) {
    if (!entry) continue;
    let page = 1;
    let pageId = '';
    let scrollRatio = 0;
    let label = '';
    let createdAt = '';

    if (typeof entry === 'string') {
      const idx = pageIds.indexOf(entry);
      if (idx === -1 && pageIds.length > 0) continue;
      page = idx >= 0 ? idx + 1 : 1;
      pageId = entry;
    } else if (typeof entry === 'object') {
      if (entry.pageId && pageIds.includes(entry.pageId)) {
        pageId = entry.pageId;
        page = pageIds.indexOf(entry.pageId) + 1;
      } else {
        const parsedPage = Number(entry.page);
        page = Number.isFinite(parsedPage) && parsedPage >= 1 ? Math.min(maxPage, Math.round(parsedPage)) : 1;
        pageId = pageIds[page - 1] || String(entry.pageId || '');
      }
      const rawRatio = Number(entry.scroll_ratio ?? entry.offset ?? 0);
      scrollRatio = Number.isFinite(rawRatio) ? Math.max(0, Math.min(1, Number(rawRatio.toFixed(4)))) : 0;
      label = String(entry.label || '').trim().slice(0, 80);
      createdAt = String(entry.created_at || '');
    } else {
      continue;
    }

    const dedupKey = `${page}:${Math.round(scrollRatio * 100)}`;
    if (seenKeys.has(dedupKey)) continue;
    seenKeys.add(dedupKey);
    out.push({
      page,
      pageId,
      scroll_ratio: scrollRatio,
      label,
      created_at: createdAt || new Date().toISOString(),
    });
    if (out.length >= 30) break;
  }

  out.sort((a, b) => (a.page !== b.page ? a.page - b.page : a.scroll_ratio - b.scroll_ratio));
  return out;
}

export function readLocalBookmarksStore(storage = typeof localStorage !== 'undefined' ? localStorage : null) {
  if (!storage) return {};
  try {
    const parsed = JSON.parse(storage.getItem(BOOKMARKS_STORAGE_KEY) || '{}');
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : {};
  } catch {
    return {};
  }
}

export function saveRichBookmarksForBook(
  bookId,
  bookmarks,
  storage = typeof localStorage !== 'undefined' ? localStorage : null,
  pages = [],
) {
  const cleanId = String(bookId || '').trim();
  const normalized = normalizeBookmarkEntries(bookmarks, pages);
  if (!storage || !cleanId) return normalized;
  const store = readLocalBookmarksStore(storage);
  store[cleanId] = {
    updatedAt: Date.now(),
    items: normalized,
  };
  const trimmed = Object.fromEntries(
    Object.entries(store)
      .filter(([k, v]) => k && v && typeof v === 'object')
      .sort((a, b) => (Number(b[1]?.updatedAt) || 0) - (Number(a[1]?.updatedAt) || 0))
      .slice(0, 120),
  );
  try {
    storage.setItem(BOOKMARKS_STORAGE_KEY, JSON.stringify(trimmed));
  } catch {}
  return normalized;
}

export function readRichBookmarksForBook(
  book,
  storage = typeof localStorage !== 'undefined' ? localStorage : null,
) {
  if (!book?.id) return [];
  const pages = Array.isArray(book.pages) && book.pages.length ? book.pages : book.page_ids || [];
  const store = readLocalBookmarksStore(storage);
  const localRec = store[book.id];
  const remoteProg = book.progress || book.reading_state || null;
  const remoteStamp = Number(remoteProg?.updatedAt) || 0;
  const localStamp = Number(localRec?.updatedAt) || 0;

  if (remoteProg && Array.isArray(remoteProg.bookmarks) && remoteStamp > localStamp) {
    return normalizeBookmarkEntries(remoteProg.bookmarks, pages);
  }
  if (localRec && Array.isArray(localRec.items)) {
    return normalizeBookmarkEntries(localRec.items, pages);
  }
  if (remoteProg && Array.isArray(remoteProg.bookmarks)) {
    return normalizeBookmarkEntries(remoteProg.bookmarks, pages);
  }
  const fallbackLocalProg = readMangaProgressMap(storage)[book.id];
  return normalizeBookmarkEntries(fallbackLocalProg?.bookmarks || [], pages);
}

export function resolveBookSerializationStatus(book) {
  const explicit = String(book?.serialization_status ?? '').trim().toLowerCase();
  if (explicit === 'completed') return 'completed';
  if (explicit === 'ongoing') return 'ongoing';
  if (book?.serialization_status === '') {
    if (book?.publication === 'complete') return 'completed';
    return '';
  }
  if (book?.publication === 'complete') return 'completed';
  if (book?.publication === 'serial') return 'ongoing';
  return '';
}

export function resolveSeriesGroupKey(book) {
  return (
    String(book?.series || '').trim() ||
    String(book?.project || '').trim() ||
    String(book?.title || '').trim() ||
    String(book?.id || '')
  );
}

export function buildSeriesCollections(books, getProgress) {
  const map = new Map();
  for (const book of Array.isArray(books) ? books : []) {
    if (!book?.id) continue;
    const key = resolveSeriesGroupKey(book);
    if (!map.has(key)) {
      map.set(key, {
        key,
        name: String(book.series || '').trim() || String(book.project || '').trim() || book.title || '未命名系列',
        hasExplicitSeries: Boolean(String(book.series || '').trim()),
        chapters: [],
      });
    }
    map.get(key).chapters.push(book);
  }

  const groups = [];
  for (const group of map.values()) {
    group.chapters.sort(compareChapterOrder);
    const statuses = group.chapters.map(resolveBookSerializationStatus).filter(Boolean);
    const serializationStatus = statuses.includes('completed')
      ? 'completed'
      : statuses.includes('ongoing')
        ? 'ongoing'
        : group.chapters.some(b => b.publication === 'complete')
          ? 'completed'
          : 'ongoing';

    let unreadCount = 0;
    let latestUpdated = '';
    for (const ch of group.chapters) {
      const p = getProgress?.(ch);
      if (!p?.completed) unreadCount += 1;
      const ts = String(ch.updated_at || ch.created_at || '');
      if (ts > latestUpdated) latestUpdated = ts;
    }

    const activeChapter =
      group.chapters.find(ch => {
        const p = getProgress?.(ch);
        return p && !p.completed && (p.currentPage > 1 || p.scrollRatio > 0.02);
      }) ||
      group.chapters.find(ch => !getProgress?.(ch)?.completed) ||
      group.chapters[0];

    const coverBook =
      group.chapters.find(ch => ch.cover_thumbnail_url || ch.cover_preview_url) || group.chapters[0];

    groups.push({
      ...group,
      serializationStatus,
      totalChapters: group.chapters.length,
      unreadChapters: unreadCount,
      activeChapter,
      coverUrl: coverBook?.cover_thumbnail_url || coverBook?.cover_preview_url || null,
      author: group.chapters.find(ch => ch.author)?.author || '',
      kind: group.chapters[0]?.kind || 'comic',
      latestUpdated,
    });
  }

  groups.sort((a, b) => {
    if (b.totalChapters !== a.totalChapters && (a.totalChapters === 1 || b.totalChapters === 1)) {
      if (b.totalChapters > 1 && a.totalChapters === 1) return 1;
      if (a.totalChapters > 1 && b.totalChapters === 1) return -1;
    }
    return String(b.latestUpdated).localeCompare(String(a.latestUpdated));
  });
  return groups;
}

export function parseFallbackDeleteImpactError(message) {
  const text = String(message || '');
  if (!text.includes('删除会造成') && !text.includes('缺页')) return null;
  const books = [];
  for (const line of text.split(/\r?\n/)) {
    const m = line.match(/《([^》]+)》\s*(.*)/);
    if (!m) continue;
    const slots = (m[2].match(/P\d{2,4}/gi) || []).map(s => s.toUpperCase());
    books.push({
      id: m[1],
      title: m[1],
      series: '',
      chapter_label: '',
      slots: slots.length ? slots : ['关联页'],
    });
  }
  return books.length
    ? { affected: true, books }
    : {
        affected: true,
        books: [{ id: 'manga', title: '已成册漫画刊物', series: '', chapter_label: '', slots: ['关联页'] }],
      };
}

export function formatVideoSpecMeta(item) {
  const w = Number(item?.width || item?.params?.width) || 0;
  const h = Number(item?.height || item?.params?.height) || 0;
  const fps = Number(item?.params?.fps) || 0;
  const dur =
    Number(item?.duration ?? item?.params?.actual_duration_seconds ?? item?.params?.duration_seconds) || 0;
  const parts = [];
  if (w > 0 && h > 0) parts.push(`${w}×${h}`);
  if (fps > 0) parts.push(`${fps}fps`);
  if (dur > 0) parts.push(`${dur.toFixed(1)}s`);
  return parts.join(' · ');
}
