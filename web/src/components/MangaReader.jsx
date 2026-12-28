import React, { useState, useEffect, useMemo, useRef, useCallback } from 'react';
import {
  ArrowLeft, BookOpen, Bookmark, Columns2, Download, Grid, List, Maximize2, Minimize2,
  RotateCcw, ScrollText, SlidersHorizontal, Star, Trash2, X, ZoomIn, ZoomOut,
  ChevronLeft, ChevronRight,
} from 'lucide-react';
import { resolveMediaSources } from '../galleryPagination';
import { api, enc, list } from '../api';
import {
  READER_BACKGROUNDS,
  compareChapterOrder,
  currentProgress,
  buildReaderSpreads,
  clampReaderZoom,
  computeReaderPageDimensions,
  computeWebtoonColumnWidth,
  findSpreadIndexForPage,
  formatPageNumber,
  mangaKindLabel,
  orderSpreadForDirection,
  readMangaProgressMap,
  resolveKeyNavigation,
  resolvePagedTapZone,
  resolveSwipeNavigation,
  saveMangaReadingProgress,
} from '../mangaUtils';

import {
  BOOKMARKS_STORAGE_KEY,
  computeWebtoonProgressState,
  normalizeBookmarkEntries,
  readLocalBookmarksStore,
  readRichBookmarksForBook,
  resolveInitialReadingMode,
  saveRichBookmarksForBook,
} from '../workbenchHelpers';

export {
  BOOKMARKS_STORAGE_KEY,
  computeWebtoonProgressState,
  normalizeBookmarkEntries,
  readLocalBookmarksStore,
  readRichBookmarksForBook,
  resolveInitialReadingMode,
  saveRichBookmarksForBook,
};

function ReaderPageImage({ page, label, fitMode, zoom, slotCount = 1, stageSize = null, webtoon = false }) {
  const { baseSrc, targetSrc, fallbackSrc } = resolveMediaSources(page, { preferOriginal: false });
  const [src, setSrc] = useState(targetSrc || baseSrc);
  const [loaded, setLoaded] = useState(false);
  const [naturalDims, setNaturalDims] = useState(() => ({
    w: Number(page?.width) || 0,
    h: Number(page?.height) || 0,
  }));

  useEffect(() => {
    setSrc(targetSrc || baseSrc);
    setLoaded(false);
    setNaturalDims({
      w: Number(page?.width) || 0,
      h: Number(page?.height) || 0,
    });
  }, [page?.id, page?.width, page?.height, targetSrc, baseSrc]);

  const frameStyle = useMemo(() => {
    if (webtoon) return undefined;
    const dims = computeReaderPageDimensions({
      stageWidth: stageSize?.width,
      stageHeight: stageSize?.height,
      naturalWidth: naturalDims.w,
      naturalHeight: naturalDims.h,
      fitMode,
      zoom,
      slotCount,
    });
    return {
      width: `${dims.width}px`,
      height: `${dims.height}px`,
    };
  }, [webtoon, stageSize?.width, stageSize?.height, naturalDims.w, naturalDims.h, fitMode, zoom, slotCount]);

  return (
    <div
      className={`manga-page-frame fit-${fitMode} ${webtoon ? 'is-webtoon-frame' : 'is-paged-frame'}`}
      style={frameStyle}
    >
      {!loaded && baseSrc && baseSrc !== src && (
        <img
          src={baseSrc}
          alt=""
          aria-hidden="true"
          className="manga-page-img is-placeholder"
        />
      )}
      <img
        src={src}
        alt={`${label} · ${page?.params?.prompt || page?.filename || '漫画页面'}`}
        className={`manga-page-img ${loaded ? 'is-ready' : ''}`}
        width={page?.width || undefined}
        height={page?.height || undefined}
        loading={webtoon ? 'lazy' : 'eager'}
        draggable={false}
        onLoad={e => {
          setLoaded(true);
          const nw = e.currentTarget?.naturalWidth || 0;
          const nh = e.currentTarget?.naturalHeight || 0;
          if (nw > 0 && nh > 0) {
            setNaturalDims(prev => (prev.w === nw && prev.h === nh ? prev : { w: nw, h: nh }));
          }
        }}
        onError={() => {
          if (fallbackSrc && src !== fallbackSrc) setSrc(fallbackSrc);
          else if (baseSrc && src !== baseSrc) setSrc(baseSrc);
          setLoaded(true);
        }}
      />
    </div>
  );
}

export default function MangaReader({
  book,
  seriesBooks = [],
  initialPageIndex = null,
  onClose,
  onSelectBook,
  onPersistSettings,
  onDownloadCbz,
  onProgressSaved,
}) {
  const pages = useMemo(() => (Array.isArray(book?.pages) ? book.pages.filter(Boolean) : []), [book?.pages]);
  const totalPages = pages.length;

  const [readingMode, setReadingMode] = useState(() => resolveInitialReadingMode(book));
  const [doublePage, setDoublePage] = useState(() => Boolean(book?.double_page));
  const [coverAlone, setCoverAlone] = useState(true);
  const [fitMode, setFitMode] = useState('contain'); // 'contain' | 'width'
  const [zoom, setZoom] = useState(1);
  const [bgTone, setBgTone] = useState('#0b0d12');
  const [webtoonGap, setWebtoonGap] = useState(0);
  const [hudVisible, setHudVisible] = useState(true);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [thumbsOpen, setThumbsOpen] = useState(false);
  const [drawerTab, setDrawerTab] = useState(null); // null | 'toc' | 'bookmarks'
  const [bookmarkNote, setBookmarkNote] = useState('');
  const [fetchedPeers, setFetchedPeers] = useState([]);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [endToast, setEndToast] = useState(false);

  const resolveStartPage = useCallback(
    targetBook => {
      const pageList = Array.isArray(targetBook?.pages) ? targetBook.pages : [];
      if (!pageList.length) return 0;
      if (typeof initialPageIndex === 'number' && initialPageIndex >= 0) {
        return Math.min(pageList.length - 1, initialPageIndex);
      }
      if (targetBook?.id) {
        const saved = currentProgress(targetBook, readMangaProgressMap()[targetBook.id]);
        if (saved && typeof saved.pageIndex === 'number' && !saved.completed) {
          return Math.min(pageList.length - 1, Math.max(0, saved.pageIndex));
        }
      }
      return 0;
    },
    [initialPageIndex],
  );

  const [loadedBookId, setLoadedBookId] = useState(() => book?.id);
  const [pageIndex, setPageIndex] = useState(() => resolveStartPage(book));
  const start = useMemo(() => currentProgress(book, readMangaProgressMap()[book?.id]), [book]);
  const [scrollRatio, setScrollRatio] = useState(() =>
    Number(start?.scroll_ratio ?? start?.offset ?? 0) || 0,
  );
  const [richBookmarks, setRichBookmarks] = useState(() => readRichBookmarksForBook(book));
  const [syncError, setSyncError] = useState(false);

  const richBookmarksRef = useRef(richBookmarks);
  richBookmarksRef.current = richBookmarks;
  const scrollRatioRef = useRef(scrollRatio);
  scrollRatioRef.current = scrollRatio;

  const pending = useRef(null);
  const saveTimer = useRef();

  const flushProgress = useCallback(() => {
    clearTimeout(saveTimer.current);
    const value = pending.current;
    pending.current = null;
    if (value && book?.id && !String(book.id).startsWith('adhoc-')) {
      api(`/api/manga/books/${enc(book.id)}/progress`, {
        method: 'PUT',
        keepalive: true,
        body: JSON.stringify(value),
      })
        .then(() => setSyncError(false))
        .catch(() => {
          api(`/api/manga/${enc(book.id)}/progress`, {
            method: 'POST',
            keepalive: true,
            body: JSON.stringify(value),
          })
            .then(() => setSyncError(false))
            .catch(() => setSyncError(true));
        });
    }
  }, [book?.id]);

  useEffect(() => {
    window.addEventListener('pagehide', flushProgress);
    return () => {
      window.removeEventListener('pagehide', flushProgress);
      flushProgress();
    };
  }, [flushProgress]);

  if (book?.id !== loadedBookId) {
    setLoadedBookId(book?.id);
    setReadingMode(resolveInitialReadingMode(book));
    setDoublePage(Boolean(book?.double_page));
    setZoom(1);
    setEndToast(false);
    setBookmarkNote('');
    setPageIndex(resolveStartPage(book));
    const nextStart = currentProgress(book, readMangaProgressMap()[book?.id]);
    setScrollRatio(Number(nextStart?.scroll_ratio ?? nextStart?.offset ?? 0) || 0);
    setRichBookmarks(readRichBookmarksForBook(book));
  }

  // Ensure series chapter TOC has peer books even if opened directly
  useEffect(() => {
    if (Array.isArray(seriesBooks) && seriesBooks.length > 0) return undefined;
    const groupSeries = String(book?.series || '').trim();
    const groupProj = String(book?.project || '').trim();
    if (!groupSeries && !groupProj) {
      setFetchedPeers([]);
      return undefined;
    }
    let alive = true;
    api('/api/manga')
      .then(res => {
        if (!alive) return;
        const rows = Array.isArray(res?.items) ? res.items : list(res);
        const matched = rows
          .filter(b =>
            groupSeries
              ? String(b.series || '').trim() === groupSeries
              : String(b.project || '').trim() === groupProj,
          )
          .sort(compareChapterOrder);
        setFetchedPeers(matched);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [book?.id, book?.series, book?.project, seriesBooks]);

  const chapterList = useMemo(() => {
    const base =
      Array.isArray(seriesBooks) && seriesBooks.length > 0
        ? seriesBooks
        : fetchedPeers.length > 0
          ? fetchedPeers
          : book
            ? [book]
            : [];
    const hasCurrent = book?.id && base.some(b => b.id === book.id);
    const merged = hasCurrent || !book ? [...base] : [...base, book];
    return merged.sort(compareChapterOrder);
  }, [seriesBooks, fetchedPeers, book]);

  const [stageSize, setStageSize] = useState(() => ({
    width: typeof window !== 'undefined' ? window.innerWidth : 360,
    height: typeof window !== 'undefined' ? window.innerHeight : 640,
  }));
  const [isDraggingPan, setIsDraggingPan] = useState(false);

  const stageRef = useRef(null);
  const webtoonRefs = useRef([]);
  const pointerStartRef = useRef(null);
  const pinchStateRef = useRef(null);
  const pinchCooldownUntilRef = useRef(0);
  const programmaticScrollRef = useRef(false);

  useEffect(() => {
    const el = stageRef.current;
    if (!el) return undefined;
    const syncSize = () => {
      const rawW = el.clientWidth || (typeof window !== 'undefined' ? window.innerWidth : 360);
      const rawH = el.clientHeight || (typeof window !== 'undefined' ? window.innerHeight : 640);
      const isWideDesktop = rawW >= 769;
      const w = isWideDesktop ? Math.max(320, rawW - 20) : rawW;
      const h = isWideDesktop ? Math.max(240, rawH - 124) : rawH;
      setStageSize(prev => (prev.width === w && prev.height === h ? prev : { width: w, height: h }));
    };
    syncSize();
    let ro = null;
    if (typeof ResizeObserver !== 'undefined') {
      ro = new ResizeObserver(syncSize);
      ro.observe(el);
    }
    window.addEventListener('resize', syncSize);
    return () => {
      ro?.disconnect();
      window.removeEventListener('resize', syncSize);
    };
  }, []);

  const applyZoom = useCallback(updater => {
    const el = stageRef.current;
    const centerRatioX =
      el && el.scrollWidth > 0 ? (el.scrollLeft + el.clientWidth / 2) / el.scrollWidth : 0.5;
    const centerRatioY =
      el && el.scrollHeight > 0 ? (el.scrollTop + el.clientHeight / 2) / el.scrollHeight : 0.5;

    setZoom(prev => {
      const rawNext = typeof updater === 'function' ? updater(prev) : updater;
      const next = clampReaderZoom(rawNext);
      if (next !== prev && el) {
        requestAnimationFrame(() => {
          if (!stageRef.current) return;
          const s = stageRef.current;
          if (next <= 1) {
            if (!isWebtoonRef.current) s.scrollTo?.({ top: 0, left: 0 });
            else s.scrollLeft = 0;
          } else {
            s.scrollLeft = Math.max(0, Math.round(centerRatioX * s.scrollWidth - s.clientWidth / 2));
            s.scrollTop = Math.max(0, Math.round(centerRatioY * s.scrollHeight - s.clientHeight / 2));
          }
        });
      }
      return next;
    });
  }, []);

  useEffect(() => {
    const startIdx = resolveStartPage(book);
    const mode = resolveInitialReadingMode(book);
    const frame = requestAnimationFrame(() => {
      if (mode === 'webtoon' && stageRef.current) {
        const savedRatio = Number(start?.scroll_ratio ?? start?.offset ?? 0) || 0;
        if (totalPages <= 1 && savedRatio > 0 && !start?.completed) {
          const maxScroll = Math.max(0, stageRef.current.scrollHeight - stageRef.current.clientHeight);
          stageRef.current.scrollTop = Math.round(maxScroll * savedRatio);
        } else if (webtoonRefs.current[startIdx]) {
          const el = webtoonRefs.current[startIdx];
          el.scrollIntoView({ block: 'start' });
          if (start && !start.completed && savedRatio > 0) {
            stageRef.current.scrollTop += el.offsetHeight * savedRatio;
          }
        }
      } else if (stageRef.current) {
        stageRef.current.scrollTo?.({ top: 0, left: 0 });
      }
    });
    return () => cancelAnimationFrame(frame);
  }, [book?.id, resolveStartPage, totalPages]);

  const isWebtoon = readingMode === 'webtoon';
  const isWebtoonRef = useRef(isWebtoon);
  isWebtoonRef.current = isWebtoon;
  const isSingleTallWebtoon =
    totalPages <= 1 &&
    (isWebtoon || book?.kind === 'webtoon' || book?.reading_direction === 'ttb');
  const isRtl = readingMode === 'rtl';
  const isLightPaper = bgTone === '#f3eee4';

  const spreads = useMemo(
    () => buildReaderSpreads(pages, { doublePage: !isWebtoon && doublePage, coverAlone }),
    [pages, isWebtoon, doublePage, coverAlone],
  );

  const spreadIndex = useMemo(() => findSpreadIndexForPage(spreads, pageIndex), [spreads, pageIndex]);
  const activeSpread = spreads[spreadIndex] || null;

  const persist = useCallback(
    (idx, offsetVal, completedVal, ratioOverride = null, customBookmarks = null) => {
      if (!pages[idx] || !book?.id) return;
      const activeBookmarks = customBookmarks || richBookmarksRef.current || [];
      const effectiveRatio =
        ratioOverride !== null ? Number(ratioOverride) || 0 : Number(offsetVal) || 0;
      const stamp = Date.now();
      const pageBookmarkIds = Array.from(
        new Set(
          activeBookmarks
            .map(bm => bm.pageId || pages[(bm.page || 1) - 1]?.id)
            .filter(Boolean),
        ),
      );
      saveMangaReadingProgress(book.id, idx, totalPages, undefined, {
        pageId: pages[idx].id,
        current_page: idx + 1,
        total_pages: totalPages,
        offset: Number(offsetVal) || 0,
        scroll_ratio: Number(effectiveRatio.toFixed(4)),
        completed: Boolean(completedVal),
        bookmarks: pageBookmarkIds,
        updatedAt: stamp,
      });
      pending.current = {
        pageId: pages[idx].id,
        pageIndex: idx,
        current_page: idx + 1,
        totalPages,
        total_pages: totalPages,
        offset: Number(offsetVal) || 0,
        scroll_ratio: Number(effectiveRatio.toFixed(4)),
        completed: Boolean(completedVal),
        updatedAt: stamp,
        bookmarks: activeBookmarks.slice(0, 30).map(bm => ({
          page: bm.page,
          scroll_ratio: Number((bm.scroll_ratio || 0).toFixed(4)),
          label: String(bm.label || '').trim().slice(0, 80),
          created_at: bm.created_at || new Date().toISOString(),
        })),
      };
      clearTimeout(saveTimer.current);
      saveTimer.current = setTimeout(flushProgress, 450);
    },
    [book?.id, pages, totalPages, flushProgress],
  );

  const trackStrip = useCallback(() => {
    const container = stageRef.current;
    const nodes = webtoonRefs.current;
    if (!container || !nodes[0] || !totalPages) return;
    const top = container.getBoundingClientRect().top;
    let idx = nodes.findIndex(el => el && el.getBoundingClientRect().bottom > top + 1);
    if (idx < 0) idx = totalPages - 1;
    const rect = nodes[idx]?.getBoundingClientRect();
    const pageOffset = rect?.height ? Math.max(0, Math.min(1, (top - rect.top) / rect.height)) : 0;

    const state = computeWebtoonProgressState({
      pageIndex: idx,
      totalPages,
      pageOffset,
      scrollTop: container.scrollTop,
      scrollHeight: container.scrollHeight,
      clientHeight: container.clientHeight,
    });
    setPageIndex(state.pageIndex);
    setScrollRatio(state.scrollRatio);
    persist(state.pageIndex, state.offset, state.completed, state.scrollRatio);
    onProgressSaved?.();
  }, [totalPages, persist, onProgressSaved]);

  useEffect(() => {
    if (!book?.id || book.id !== loadedBookId || !totalPages) return;
    if (isWebtoon) {
      const frame = requestAnimationFrame(trackStrip);
      return () => cancelAnimationFrame(frame);
    }
    const spreadIndices = activeSpread?.pageIndices || [pageIndex];
    const reachedEnd = isSingleTallWebtoon
      ? scrollRatioRef.current >= 0.9
      : spreadIndices.includes(totalPages - 1);
    const effectiveIdx = reachedEnd ? totalPages - 1 : spreadIndices[0];
    const pagedRatio = totalPages > 1 ? effectiveIdx / (totalPages - 1) : (reachedEnd ? 1 : 0);
    setScrollRatio(pagedRatio);
    persist(effectiveIdx, 0, reachedEnd, pagedRatio);
    onProgressSaved?.();
  }, [
    book?.id,
    loadedBookId,
    pageIndex,
    activeSpread,
    totalPages,
    isWebtoon,
    isSingleTallWebtoon,
    persist,
    trackStrip,
    onProgressSaved,
  ]);

  const handleAddOrUpdateBookmark = useCallback(
    (noteText = bookmarkNote) => {
      if (!totalPages || !book?.id) return;
      const currentPage = pageIndex + 1;
      const currentRatio = isWebtoon ? Number(scrollRatioRef.current.toFixed(4)) : 0;
      const cleanLabel = String(noteText || '').trim().slice(0, 80);
      const nextEntry = {
        page: currentPage,
        pageId: pages[pageIndex]?.id || '',
        scroll_ratio: currentRatio,
        label: cleanLabel,
        created_at: new Date().toISOString(),
      };
      const filtered = richBookmarksRef.current.filter(
        bm => !(bm.page === currentPage && Math.abs((bm.scroll_ratio || 0) - currentRatio) < 0.02),
      );
      const updated = saveRichBookmarksForBook(book.id, [...filtered, nextEntry], undefined, pages);
      setRichBookmarks(updated);
      setBookmarkNote('');

      const completedNow = isWebtoon || isSingleTallWebtoon
        ? scrollRatioRef.current >= 0.9 && pageIndex >= totalPages - 1
        : pageIndex >= totalPages - 1;
      persist(pageIndex, isWebtoon ? currentRatio : 0, completedNow, currentRatio, updated);
      flushProgress();
      onProgressSaved?.();
    },
    [book?.id, bookmarkNote, isSingleTallWebtoon, isWebtoon, onProgressSaved, pageIndex, pages, persist, flushProgress, totalPages],
  );

  const handleDeleteBookmark = useCallback(
    targetBm => {
      if (!book?.id) return;
      const remaining = richBookmarksRef.current.filter(
        bm => !(bm.page === targetBm.page && Math.abs((bm.scroll_ratio || 0) - (targetBm.scroll_ratio || 0)) < 0.005),
      );
      const updated = saveRichBookmarksForBook(book.id, remaining, undefined, pages);
      setRichBookmarks(updated);
      const currentRatio = isWebtoon ? Number(scrollRatioRef.current.toFixed(4)) : 0;
      const completedNow = isWebtoon || isSingleTallWebtoon
        ? scrollRatioRef.current >= 0.9 && pageIndex >= totalPages - 1
        : pageIndex >= totalPages - 1;
      persist(pageIndex, isWebtoon ? currentRatio : 0, completedNow, currentRatio, updated);
      flushProgress();
      onProgressSaved?.();
    },
    [book?.id, isSingleTallWebtoon, isWebtoon, onProgressSaved, pageIndex, pages, persist, flushProgress, totalPages],
  );

  // Preload upcoming 2 spreads/pages for instant zero-flicker page turns
  useEffect(() => {
    if (isWebtoon || !totalPages || typeof Image === 'undefined') return;
    const nextStart = (activeSpread?.pageIndices?.[activeSpread.pageIndices.length - 1] ?? pageIndex) + 1;
    for (let offset = 0; offset < 3; offset++) {
      const target = pages[nextStart + offset];
      if (!target) continue;
      const { targetSrc } = resolveMediaSources(target);
      if (targetSrc) {
        const preload = new Image();
        preload.src = targetSrc;
      }
    }
  }, [isWebtoon, activeSpread, pageIndex, pages, totalPages]);

  // Lock background page scroll while reader is mounted
  useEffect(() => {
    const prevBody = document.body.style.overflow;
    const prevHtml = document.documentElement.style.overflow;
    document.body.style.overflow = 'hidden';
    document.documentElement.style.overflow = 'hidden';
    return () => {
      document.body.style.overflow = prevBody;
      document.documentElement.style.overflow = prevHtml;
    };
  }, []);

  useEffect(() => {
    const onFsChange = () => setIsFullscreen(Boolean(document.fullscreenElement));
    document.addEventListener('fullscreenchange', onFsChange);
    return () => document.removeEventListener('fullscreenchange', onFsChange);
  }, []);

  const toggleFullscreen = useCallback(async () => {
    try {
      if (document.fullscreenElement) {
        await document.exitFullscreen();
      } else {
        await document.documentElement.requestFullscreen?.();
      }
    } catch {}
  }, []);

  const jumpToPage = useCallback(
    (nextPageIdx, targetScrollRatio = null) => {
      if (!totalPages) return;
      const clamped = Math.min(totalPages - 1, Math.max(0, nextPageIdx));
      setEndToast(false);
      setPageIndex(clamped);
      if (isWebtoon) {
        const container = stageRef.current;
        if (container && totalPages <= 1 && typeof targetScrollRatio === 'number') {
          programmaticScrollRef.current = true;
          const maxScroll = Math.max(0, container.scrollHeight - container.clientHeight);
          container.scrollTo?.({ top: Math.round(maxScroll * targetScrollRatio), behavior: 'smooth' });
          setTimeout(() => {
            programmaticScrollRef.current = false;
            trackStrip();
          }, 380);
          return;
        }
        const node = webtoonRefs.current[clamped];
        if (node) {
          programmaticScrollRef.current = true;
          node.scrollIntoView({ behavior: 'smooth', block: 'start' });
          setTimeout(() => {
            if (container && typeof targetScrollRatio === 'number' && targetScrollRatio > 0 && totalPages > 1) {
              const maxScroll = Math.max(0, container.scrollHeight - container.clientHeight);
              container.scrollTop = Math.round(maxScroll * targetScrollRatio);
            }
            programmaticScrollRef.current = false;
            trackStrip();
          }, 420);
        }
      } else if (stageRef.current) {
        stageRef.current.scrollTo?.({ top: 0, left: 0 });
      }
    },
    [totalPages, isWebtoon, trackStrip],
  );

  const stepSpread = useCallback(
    delta => {
      if (!spreads.length) return;
      const nextSpreadIdx = spreadIndex + delta;
      if (nextSpreadIdx < 0) return;
      if (nextSpreadIdx >= spreads.length) {
        setEndToast(true);
        setHudVisible(true);
        return;
      }
      setEndToast(false);
      setPageIndex(spreads[nextSpreadIdx].pageIndices[0]);
      if (stageRef.current) {
        stageRef.current.scrollTo?.({ top: 0, left: 0 });
      }
    },
    [spreads, spreadIndex],
  );

  // Keyboard navigation
  useEffect(() => {
    const onKey = e => {
      if (['INPUT', 'SELECT', 'TEXTAREA'].includes(e.target?.tagName)) return;
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        if (drawerTab) {
          setDrawerTab(null);
        } else if (settingsOpen) {
          setSettingsOpen(false);
        } else if (thumbsOpen) {
          setThumbsOpen(false);
        } else {
          onClose?.();
        }
        return;
      }
      if (e.key === 'f' || e.key === 'F') {
        e.preventDefault();
        toggleFullscreen();
        return;
      }
      const action = resolveKeyNavigation(e.key, { shiftKey: e.shiftKey, readingMode });
      if (!action) return;
      e.preventDefault();
      if (action === 'next') stepSpread(1);
      else if (action === 'prev') stepSpread(-1);
      else if (action === 'first') jumpToPage(0);
      else if (action === 'last') jumpToPage(totalPages - 1);
    };
    document.addEventListener('keydown', onKey, true);
    return () => document.removeEventListener('keydown', onKey, true);
  }, [readingMode, drawerTab, settingsOpen, thumbsOpen, onClose, toggleFullscreen, stepSpread, jumpToPage, totalPages]);

  const changeReadingMode = nextMode => {
    setReadingMode(nextMode);
    setZoom(1);
    onPersistSettings?.({ reading_mode: nextMode });
    if (nextMode === 'webtoon') {
      requestAnimationFrame(() => {
        webtoonRefs.current[pageIndex]?.scrollIntoView({ block: 'start' });
      });
    }
  };

  const toggleDoublePage = () => {
    const next = !doublePage;
    setDoublePage(next);
    onPersistSettings?.({ double_page: next });
  };

  const handleStagePointerDown = e => {
    if (e.button && e.button !== 0) return;
    if (pinchStateRef.current) return;
    const el = stageRef.current;
    pointerStartRef.current = {
      pointerId: e.pointerId,
      pointerType: e.pointerType || 'mouse',
      x: e.clientX,
      y: e.clientY,
      time: Date.now(),
      scrollLeft: el?.scrollLeft || 0,
      scrollTop: el?.scrollTop || 0,
      dragged: false,
    };
  };

  const handleStagePointerMove = e => {
    const startPt = pointerStartRef.current;
    if (!startPt || startPt.pointerType !== 'mouse' || zoom <= 1.01) return;
    const dx = e.clientX - startPt.x;
    const dy = e.clientY - startPt.y;
    if (!startPt.dragged && Math.hypot(dx, dy) > 6) {
      startPt.dragged = true;
      setIsDraggingPan(true);
    }
    if (startPt.dragged && stageRef.current) {
      stageRef.current.scrollLeft = startPt.scrollLeft - dx;
      stageRef.current.scrollTop = startPt.scrollTop - dy;
    }
  };

  const handleStagePointerUp = e => {
    const startPt = pointerStartRef.current;
    pointerStartRef.current = null;
    if (isDraggingPan) setIsDraggingPan(false);
    if (!startPt) return;
    if (Date.now() < pinchCooldownUntilRef.current) return;
    if (startPt.dragged) return;
    if (e.target?.closest?.('button, a, input, select, .manga-end-card')) return;

    const dx = e.clientX - startPt.x;
    const dy = e.clientY - startPt.y;
    const elapsed = Date.now() - startPt.time;

    if (!isWebtoon && zoom <= 1.02 && elapsed < 700) {
      const swipeAct = resolveSwipeNavigation(dx, dy, readingMode);
      if (swipeAct === 'next') {
        stepSpread(1);
        return;
      }
      if (swipeAct === 'prev') {
        stepSpread(-1);
        return;
      }
    }

    const moved = Math.hypot(dx, dy);
    const scrolledX = Math.abs((stageRef.current?.scrollLeft || 0) - startPt.scrollLeft);
    const scrolledY = Math.abs((stageRef.current?.scrollTop || 0) - startPt.scrollTop);
    if (moved > 14 || scrolledX > 10 || scrolledY > 10 || elapsed > 450) return;

    if (settingsOpen) {
      setSettingsOpen(false);
      return;
    }

    if (isWebtoon || zoom > 1.02) {
      setHudVisible(v => !v);
      return;
    }

    const rect = stageRef.current?.getBoundingClientRect();
    const relX = rect && rect.width > 0 ? (e.clientX - rect.left) / rect.width : 0.5;
    const zoneAction = resolvePagedTapZone(relX, readingMode);
    if (zoneAction === 'next') stepSpread(1);
    else if (zoneAction === 'prev') stepSpread(-1);
    else setHudVisible(v => !v);
  };

  const handleStageTouchStart = e => {
    if (e.touches?.length === 2) {
      const [t0, t1] = [e.touches[0], e.touches[1]];
      const dist = Math.hypot(t1.clientX - t0.clientX, t1.clientY - t0.clientY);
      if (dist > 12) {
        pointerStartRef.current = null;
        pinchStateRef.current = { startDist: dist, startZoom: zoom };
      }
    }
  };

  const handleStageTouchMove = e => {
    const pinch = pinchStateRef.current;
    if (!pinch || e.touches?.length !== 2) return;
    if (e.cancelable) e.preventDefault();
    const [t0, t1] = [e.touches[0], e.touches[1]];
    const dist = Math.hypot(t1.clientX - t0.clientX, t1.clientY - t0.clientY);
    if (dist > 8) {
      applyZoom(pinch.startZoom * (dist / pinch.startDist));
    }
  };

  const handleStageTouchEnd = e => {
    if (pinchStateRef.current && (!e.touches || e.touches.length < 2)) {
      pinchStateRef.current = null;
      pinchCooldownUntilRef.current = Date.now() + 260;
    }
  };

  const handleWebtoonScroll = () => {
    if (isWebtoon && !programmaticScrollRef.current) trackStrip();
  };

  const orderedSpreadPages = useMemo(
    () => (activeSpread ? orderSpreadForDirection(activeSpread.pages, readingMode) : []),
    [activeSpread, readingMode],
  );

  const pageCounterText = !totalPages
    ? '0 / 0'
    : isWebtoon && totalPages <= 1
      ? `${Math.round(scrollRatio * 100)}%`
      : isWebtoon
        ? `${formatPageNumber(pageIndex + 1)} / ${totalPages} (${Math.round(scrollRatio * 100)}%)`
        : `${activeSpread?.label || formatPageNumber(pageIndex + 1)} / ${totalPages}`;

  const thumbOrder = useMemo(() => {
    const indexed = pages.map((p, idx) => ({ page: p, idx }));
    return isRtl && !isWebtoon ? [...indexed].reverse() : indexed;
  }, [pages, isRtl, isWebtoon]);

  const hasChapterNav = Boolean((book?.prev_book || book?.next_book) && onSelectBook);
  const currentPositionHasBookmark = richBookmarks.some(
    bm =>
      bm.page === pageIndex + 1 &&
      (!isWebtoon || Math.abs((bm.scroll_ratio || 0) - scrollRatio) < 0.04),
  );
  const progressMapSnapshot = useMemo(
    () => (drawerTab === 'toc' ? readMangaProgressMap() : {}),
    [drawerTab],
  );

  return (
    <div
      className={`manga-reader-overlay ${isLightPaper ? 'is-paper-light' : 'is-paper-dark'} ${hudVisible ? 'hud-open' : 'hud-hidden'} ${hasChapterNav ? 'has-chapter-nav' : ''}`}
      role="dialog"
      aria-modal="true"
      aria-label={`漫画阅读器：${book?.title || '阅读模式'}`}
      style={{ '--reader-bg': bgTone }}
    >
      {/* Top Floating HUD */}
      <header className="manga-reader-topbar">
        <div className="manga-reader-top-left">
          <button
            type="button"
            className="manga-hud-btn is-back"
            onClick={() => {
              flushProgress();
              onClose?.();
            }}
            aria-label="退出漫画阅读器返回书架"
          >
            <ArrowLeft size={18} />
            <span className="hide-xs">返回书架</span>
          </button>
          <div className="manga-reader-title-block">
            <div className="row" style={{ gap: '6px', minWidth: 0 }}>
              <span className="manga-kind-tag hide-xs">{mangaKindLabel(book?.kind)}</span>
              {book?.chapter_label && book.chapter_label !== mangaKindLabel(book?.kind) && (
                <span className="manga-chapter-tag">{book.chapter_label}</span>
              )}
              <strong className="truncate">{book?.title || '漫画阅读'}</strong>
            </div>
            <span className="manga-page-indicator">{pageCounterText}</span>
          </div>
        </div>

        <div className="manga-reader-top-actions">
          <button
            type="button"
            className={`manga-hud-btn ${drawerTab === 'toc' ? 'active' : ''}`}
            aria-label="打开章节目录抽屉"
            aria-expanded={drawerTab === 'toc'}
            onClick={() => {
              setSettingsOpen(false);
              setDrawerTab(prev => (prev === 'toc' ? null : 'toc'));
            }}
          >
            <List size={15} />
            <span>目录</span>
          </button>

          <button
            type="button"
            className={`manga-hud-btn ${drawerTab === 'bookmarks' || currentPositionHasBookmark ? 'active' : ''}`}
            aria-label="打开书签抽屉"
            aria-expanded={drawerTab === 'bookmarks'}
            onClick={() => {
              setSettingsOpen(false);
              setDrawerTab(prev => (prev === 'bookmarks' ? null : 'bookmarks'));
            }}
          >
            <Star size={14} />
            <span>★ 书签{richBookmarks.length > 0 ? ` (${richBookmarks.length})` : ''}</span>
          </button>

          <div className="manga-mode-pills hide-xs" role="group" aria-label="阅读翻页模式">
            <button
              type="button"
              className={readingMode === 'rtl' ? 'active' : ''}
              onClick={() => changeReadingMode('rtl')}
              title="日漫 / 同人志右起翻页 (点击左侧翻下一页)"
            >
              右翻
            </button>
            <button
              type="button"
              className={readingMode === 'ltr' ? 'active' : ''}
              onClick={() => changeReadingMode('ltr')}
              title="国漫 / 美漫左起翻页 (点击右侧翻下一页)"
            >
              左翻
            </button>
            <button
              type="button"
              className={readingMode === 'webtoon' ? 'active' : ''}
              onClick={() => changeReadingMode('webtoon')}
              title="条漫竖屏无缝下拉卷轴"
            >
              <ScrollText size={13} />
              <span>条漫</span>
            </button>
          </div>

          {!isWebtoon && (
            <button
              type="button"
              className={`manga-hud-btn hide-mobile-narrow ${doublePage ? 'active' : ''}`}
              onClick={toggleDoublePage}
              aria-pressed={doublePage}
              title="切换单页 / 双页跨页并排视图"
            >
              <Columns2 size={16} />
              <span className="hide-sm">{doublePage ? '双页' : '单页'}</span>
            </button>
          )}

          <button
            type="button"
            className={`manga-hud-btn ${settingsOpen ? 'active' : ''}`}
            aria-label="阅读器显示设置"
            aria-expanded={settingsOpen}
            onClick={() => {
              setDrawerTab(null);
              setSettingsOpen(v => !v);
            }}
          >
            <SlidersHorizontal size={16} />
          </button>

          <button
            type="button"
            className="manga-hud-btn hide-xs"
            aria-label={isFullscreen ? '退出全屏' : '进入全屏阅读'}
            onClick={toggleFullscreen}
          >
            {isFullscreen ? <Minimize2 size={16} /> : <Maximize2 size={16} />}
          </button>
        </div>
      </header>

      {/* Slide-Over Chapter TOC & Bookmarks Drawer */}
      {drawerTab && (
        <div
          className="manga-drawer-backdrop"
          onClick={e => {
            if (e.target === e.currentTarget) setDrawerTab(null);
          }}
        >
          <aside
            className="manga-reader-drawer"
            role="dialog"
            aria-label={drawerTab === 'toc' ? '章节目录' : '阅读书签'}
          >
            <div className="manga-drawer-header">
              <div className="stack" style={{ gap: '2px', minWidth: 0 }}>
                <strong className="truncate">
                  {book?.series || book?.project || book?.title || '当前刊物'}
                </strong>
                <small style={{ color: '#94a3b8' }}>
                  {drawerTab === 'toc'
                    ? `共 ${chapterList.length} 话 · ${book?.serialization_status === 'completed' || book?.publication === 'complete' ? '已完结' : '连载中'}`
                    : `已保存 ${richBookmarks.length} 个书签（自动跨端同步）`}
                </small>
              </div>
              <button
                type="button"
                className="manga-hud-btn mini"
                aria-label="关闭抽屉"
                onClick={() => setDrawerTab(null)}
              >
                <X size={16} />
              </button>
            </div>

            <div className="manga-drawer-tabs" role="tablist">
              <button
                type="button"
                role="tab"
                aria-selected={drawerTab === 'toc'}
                className={drawerTab === 'toc' ? 'active' : ''}
                onClick={() => setDrawerTab('toc')}
              >
                <List size={14} />
                <span>目录 ({chapterList.length})</span>
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={drawerTab === 'bookmarks'}
                className={drawerTab === 'bookmarks' ? 'active' : ''}
                onClick={() => setDrawerTab('bookmarks')}
              >
                <Bookmark size={14} />
                <span>★ 书签 ({richBookmarks.length})</span>
              </button>
            </div>

            <div className="manga-drawer-body">
              {drawerTab === 'toc' ? (
                chapterList.map((ch, idx) => {
                  const isCurrent = ch.id === book?.id;
                  const chProg = currentProgress(ch, progressMapSnapshot[ch.id]);
                  const statusText = isCurrent
                    ? '当前阅读'
                    : chProg?.completed
                      ? '已读完'
                      : chProg && ((chProg.pageIndex || 0) > 0 || (chProg.scroll_ratio || chProg.offset || 0) > 0.02)
                        ? `读至 ${formatPageNumber((chProg.pageIndex || 0) + 1)}`
                        : '未读';
                  return (
                    <button
                      key={ch.id}
                      type="button"
                      className={`manga-drawer-chapter-item ${isCurrent ? 'is-current' : ''}`}
                      onClick={() => {
                        if (!isCurrent && onSelectBook) {
                          flushProgress();
                          onSelectBook(ch.id);
                        }
                        setDrawerTab(null);
                      }}
                    >
                      <div className="stack" style={{ gap: '3px', minWidth: 0, flex: 1 }}>
                        <div className="row" style={{ gap: '6px', minWidth: 0 }}>
                          <span className="manga-chapter-tag">
                            {ch.chapter_label || `第 ${idx + 1} 话`}
                          </span>
                          <strong className="truncate" style={{ fontSize: '13px' }}>
                            {ch.title}
                          </strong>
                        </div>
                        <small style={{ color: '#94a3b8' }}>
                          {ch.page_count ? `共 ${ch.page_count} 页` : mangaKindLabel(ch.kind)}
                        </small>
                      </div>
                      <span
                        className="manga-kind-tag"
                        style={
                          isCurrent
                            ? { background: '#2563eb', color: '#fff', borderColor: '#60a5fa' }
                            : chProg?.completed
                              ? { background: 'rgba(22, 163, 74, 0.25)', color: '#86efac', borderColor: 'rgba(74, 222, 128, 0.35)' }
                              : undefined
                        }
                      >
                        {statusText}
                      </span>
                    </button>
                  );
                })
              ) : (
                <>
                  <div className="manga-bookmark-composer">
                    <div className="row between" style={{ gap: '6px' }}>
                      <strong style={{ fontSize: '12.5px' }}>
                        当前位置：{formatPageNumber(pageIndex + 1)}
                        {isWebtoon ? ` · 卷轴 ${Math.round(scrollRatio * 100)}%` : ''}
                      </strong>
                      {syncError && <small style={{ color: '#fbbf24' }}>仅本地缓存</small>}
                    </div>
                    <input
                      value={bookmarkNote}
                      onChange={e => setBookmarkNote(e.target.value)}
                      maxLength={80}
                      placeholder="备注（选填，如：跨页名场面 / 伏笔）"
                      aria-label="书签备注"
                      onKeyDown={e => {
                        if (e.key === 'Enter') {
                          e.preventDefault();
                          handleAddOrUpdateBookmark();
                        }
                      }}
                    />
                    <button
                      type="button"
                      className="manga-hud-btn is-primary"
                      disabled={!totalPages}
                      onClick={() => handleAddOrUpdateBookmark()}
                    >
                      <Star size={14} />
                      <span>{currentPositionHasBookmark ? '更新当前位置书签' : '★ 一键添加当前书签'}</span>
                    </button>
                  </div>

                  {!richBookmarks.length ? (
                    <p style={{ color: '#94a3b8', fontSize: '12.5px', textAlign: 'center', padding: '18px 8px' }}>
                      暂无书签。阅读到精彩分镜或长条漫中途时，点击上方按钮即可保存页码与滚动进度。
                    </p>
                  ) : (
                    richBookmarks.map((bm, i) => (
                      <div key={`${bm.page}-${bm.scroll_ratio}-${i}`} className="manga-bookmark-item">
                        <button
                          type="button"
                          className="manga-bookmark-jump"
                          onClick={() => {
                            jumpToPage(bm.page - 1, bm.scroll_ratio);
                            setDrawerTab(null);
                          }}
                        >
                          <strong>
                            ★ {formatPageNumber(bm.page)}
                            {isWebtoon || bm.scroll_ratio > 0.01
                              ? ` · 进度 ${Math.round((bm.scroll_ratio || 0) * 100)}%`
                              : ''}
                          </strong>
                          <span>{bm.label || '阅读书签标记'}</span>
                        </button>
                        <button
                          type="button"
                          className="manga-bookmark-del"
                          aria-label={`删除 ${formatPageNumber(bm.page)} 书签`}
                          onClick={() => handleDeleteBookmark(bm)}
                        >
                          <Trash2 size={14} />
                        </button>
                      </div>
                    ))
                  )}
                </>
              )}
            </div>
          </aside>
        </div>
      )}

      {/* Reader Settings Popover */}
      {settingsOpen && (
        <aside className="manga-settings-popover" aria-label="漫画阅读偏好设置">
          {syncError && <small role="status">仅保存在本机，未能同步</small>}
          <div className="manga-setting-row">
            <span>翻页模式</span>
            <div className="manga-seg-mini">
              <button type="button" className={readingMode === 'rtl' ? 'active' : ''} onClick={() => changeReadingMode('rtl')}>
                右翻
              </button>
              <button type="button" className={readingMode === 'ltr' ? 'active' : ''} onClick={() => changeReadingMode('ltr')}>
                左翻
              </button>
              <button type="button" className={readingMode === 'webtoon' ? 'active' : ''} onClick={() => changeReadingMode('webtoon')}>
                条漫
              </button>
            </div>
          </div>

          {!isWebtoon && (
            <div className="manga-setting-row">
              <span>跨页排版</span>
              <div className="manga-seg-mini">
                <button type="button" className={!doublePage ? 'active' : ''} onClick={() => { if (doublePage) toggleDoublePage(); }}>
                  单页模式
                </button>
                <button type="button" className={doublePage ? 'active' : ''} onClick={() => { if (!doublePage) toggleDoublePage(); }}>
                  双页并排
                </button>
              </div>
            </div>
          )}

          {!isWebtoon && doublePage && (
            <div className="manga-setting-row">
              <span>封面跨页</span>
              <div className="manga-seg-mini">
                <button type="button" className={coverAlone ? 'active' : ''} onClick={() => setCoverAlone(true)}>
                  首页独立封面
                </button>
                <button type="button" className={!coverAlone ? 'active' : ''} onClick={() => setCoverAlone(false)}>
                  P1-P2 直接拼
                </button>
              </div>
            </div>
          )}

          {!isWebtoon && (
            <div className="manga-setting-row">
              <span>画面适配</span>
              <div className="manga-seg-mini">
                <button type="button" className={fitMode === 'contain' ? 'active' : ''} onClick={() => setFitMode('contain')}>
                  整页适屏
                </button>
                <button type="button" className={fitMode === 'width' ? 'active' : ''} onClick={() => setFitMode('width')}>
                  撑满宽度
                </button>
              </div>
            </div>
          )}

          <div className="manga-setting-row">
            <span>画面缩放</span>
            <div className="row" style={{ gap: '6px' }}>
              <button
                type="button"
                className="manga-hud-btn mini"
                aria-label="缩小"
                disabled={zoom <= 1}
                onClick={() => applyZoom(z => Math.max(1, Number((z - 0.25).toFixed(2))))}
              >
                <ZoomOut size={14} />
              </button>
              <span className="manga-zoom-val">{Math.round(zoom * 100)}%</span>
              <button
                type="button"
                className="manga-hud-btn mini"
                aria-label="放大"
                disabled={zoom >= 2.25}
                onClick={() => applyZoom(z => Math.min(2.25, Number((z + 0.25).toFixed(2))))}
              >
                <ZoomIn size={14} />
              </button>
              {zoom !== 1 && (
                <button type="button" className="manga-hud-btn mini" onClick={() => applyZoom(1)}>
                  重置
                </button>
              )}
            </div>
          </div>

          {isWebtoon && (
            <div className="manga-setting-row">
              <span>条漫间距</span>
              <div className="manga-seg-mini">
                <button type="button" className={webtoonGap === 0 ? 'active' : ''} onClick={() => setWebtoonGap(0)}>
                  无缝 0px
                </button>
                <button type="button" className={webtoonGap === 12 ? 'active' : ''} onClick={() => setWebtoonGap(12)}>
                  分页 12px
                </button>
              </div>
            </div>
          )}

          <div className="manga-setting-row">
            <span>底色护眼</span>
            <div className="manga-seg-mini">
              {READER_BACKGROUNDS.map(([hex, label]) => (
                <button
                  key={hex}
                  type="button"
                  className={bgTone === hex ? 'active' : ''}
                  onClick={() => setBgTone(hex)}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>

          {onDownloadCbz && book?.id && !String(book.id).startsWith('adhoc-') && (
            <button
              type="button"
              className="manga-cbz-export-btn"
              onClick={() => {
                setSettingsOpen(false);
                onDownloadCbz(book);
              }}
            >
              <Download size={15} />
              <span>下载本册标准 .CBZ 漫画包</span>
            </button>
          )}
        </aside>
      )}

      {/* Main Reading Stage */}
      <div
        ref={stageRef}
        className={`manga-reader-stage mode-${readingMode} ${doublePage && !isWebtoon ? 'is-double' : 'is-single'} ${zoom > 1 ? 'is-zoomed' : ''} ${isDraggingPan ? 'is-panning' : ''}`}
        onPointerDown={handleStagePointerDown}
        onPointerMove={handleStagePointerMove}
        onPointerUp={handleStagePointerUp}
        onPointerCancel={() => {
          pointerStartRef.current = null;
          if (isDraggingPan) setIsDraggingPan(false);
        }}
        onTouchStart={handleStageTouchStart}
        onTouchMove={handleStageTouchMove}
        onTouchEnd={handleStageTouchEnd}
        onScroll={isWebtoon ? handleWebtoonScroll : undefined}
      >
        {!totalPages ? (
          <div className="manga-empty-stage">
            <BookOpen size={36} />
            <p>当前章节暂无有效图片页面</p>
            <button type="button" className="manga-hud-btn" onClick={onClose}>
              返回漫画书架
            </button>
          </div>
        ) : isWebtoon ? (
          <div
            className="manga-webtoon-column"
            style={{
              gap: `${webtoonGap}px`,
              width: `${computeWebtoonColumnWidth(stageSize.width, zoom)}px`,
            }}
          >
            {pages.map((page, idx) => (
              <div
                key={`${page.id}-${idx}`}
                ref={el => {
                  webtoonRefs.current[idx] = el;
                }}
                className="manga-webtoon-item"
              >
                <ReaderPageImage page={page} label={formatPageNumber(idx + 1)} fitMode="width" zoom={zoom} webtoon />
              </div>
            ))}

            <footer className="manga-end-card">
              <strong>已读至本话末尾（共 {totalPages} 页）</strong>
              <div className="row wrap" style={{ gap: '8px', justifyContent: 'center' }}>
                <button type="button" className="manga-hud-btn" onClick={() => jumpToPage(0, 0)}>
                  <RotateCcw size={15} />
                  回到顶部
                </button>
                {book?.prev_book && onSelectBook && (
                  <button
                    type="button"
                    className="manga-hud-btn"
                    onClick={() => {
                      flushProgress();
                      onSelectBook(book.prev_book.id);
                    }}
                  >
                    上一话：{book.prev_book.chapter_label || book.prev_book.title}
                  </button>
                )}
                {book?.next_book && onSelectBook && (
                  <button
                    type="button"
                    className="manga-hud-btn is-primary"
                    onClick={() => {
                      flushProgress();
                      onSelectBook(book.next_book.id);
                    }}
                  >
                    阅读下一话：{book.next_book.chapter_label || book.next_book.title}
                  </button>
                )}
                <button
                  type="button"
                  className="manga-hud-btn"
                  onClick={() => {
                    flushProgress();
                    onClose?.();
                  }}
                >
                  返回书架
                </button>
              </div>
            </footer>
          </div>
        ) : (
          <div className="manga-paged-canvas">
            <div className={`manga-spread-box ${orderedSpreadPages.length === 2 ? 'has-two-pages' : 'has-one-page'}`}>
              {orderedSpreadPages.map((page, slotIdx) => (
                <ReaderPageImage
                  key={`${page.id}-${slotIdx}`}
                  page={page}
                  label={activeSpread?.label || formatPageNumber(pageIndex + 1)}
                  fitMode={fitMode}
                  zoom={zoom}
                  slotCount={orderedSpreadPages.length}
                  stageSize={stageSize}
                />
              ))}
            </div>

            {hudVisible && !thumbsOpen && zoom <= 1.02 && (
              <div className="manga-tap-zone-hint" aria-hidden="true">
                <span>{isRtl ? '← 点击左区：下一页' : '← 点击左区：上一页'}</span>
                <span>点中央显隐菜单</span>
                <span>{isRtl ? '点击右区：上一页 →' : '点击右区：下一页 →'}</span>
              </div>
            )}

            {endToast && (
              <div className="manga-end-card is-floating" role="status">
                <strong>已读完最后一页（{totalPages} / {totalPages}）</strong>
                <div className="row wrap" style={{ gap: '8px', justifyContent: 'center' }}>
                  <button type="button" className="manga-hud-btn" onClick={() => jumpToPage(0)}>
                    <RotateCcw size={14} />
                    从头再读
                  </button>
                  {book?.next_book && onSelectBook && (
                    <button
                      type="button"
                      className="manga-hud-btn is-primary"
                      onClick={() => {
                        flushProgress();
                        onSelectBook(book.next_book.id);
                      }}
                    >
                      下一话：{book.next_book.chapter_label || book.next_book.title}
                    </button>
                  )}
                  <button
                    type="button"
                    className="manga-hud-btn"
                    onClick={() => {
                      flushProgress();
                      onClose?.();
                    }}
                  >
                    返回书架
                  </button>
                </div>
              </div>
            )}
          </div>
        )}
      </div>

      {/* Bottom Floating Control Dock */}
      {totalPages > 0 && (
        <footer className="manga-reader-bottombar">
          {thumbsOpen && (
            <div className="manga-thumb-strip" role="listbox" aria-label="页面缩略图导航">
              {thumbOrder.map(({ page, idx }) => {
                const isActive = isWebtoon
                  ? idx === pageIndex
                  : Boolean(activeSpread?.pageIndices.includes(idx));
                return (
                  <button
                    key={`${page.id}-${idx}`}
                    type="button"
                    role="option"
                    aria-selected={isActive}
                    className={`manga-thumb-item ${isActive ? 'active' : ''}`}
                    onClick={() => jumpToPage(idx)}
                  >
                    <img src={page.thumbnail_url || page.preview_url || page.url} alt={formatPageNumber(idx + 1)} loading="lazy" />
                    <span>{idx + 1}</span>
                  </button>
                );
              })}
            </div>
          )}

          {(book?.prev_book || book?.next_book) && onSelectBook && (
            <div className="manga-mobile-chapters show-xs-flex">
              {book?.prev_book ? (
                <button
                  type="button"
                  className="manga-hud-btn mini"
                  onClick={() => {
                    flushProgress();
                    onSelectBook(book.prev_book.id);
                  }}
                >
                  <ChevronLeft size={14} />
                  <span className="truncate">上一话：{book.prev_book.chapter_label || book.prev_book.title}</span>
                </button>
              ) : (
                <span />
              )}
              {book?.next_book ? (
                <button
                  type="button"
                  className="manga-hud-btn mini is-primary"
                  onClick={() => {
                    flushProgress();
                    onSelectBook(book.next_book.id);
                  }}
                >
                  <span className="truncate">下一话：{book.next_book.chapter_label || book.next_book.title}</span>
                  <ChevronRight size={14} />
                </button>
              ) : (
                <span />
              )}
            </div>
          )}

          <div className="manga-scrubber-row">
            {book?.prev_book && onSelectBook && (
              <button
                type="button"
                className="manga-hud-btn mini hide-xs"
                onClick={() => {
                  flushProgress();
                  onSelectBook(book.prev_book.id);
                }}
                title={`上一话：${book.prev_book.title}`}
              >
                上一话
              </button>
            )}

            <button
              type="button"
              className="manga-hud-btn mini"
              aria-label={isRtl && !isWebtoon ? '下一页' : '上一页'}
              disabled={isWebtoon ? pageIndex <= 0 : (isRtl ? spreadIndex >= spreads.length - 1 : spreadIndex <= 0)}
              onClick={() => (isWebtoon ? jumpToPage(pageIndex - 1) : stepSpread(isRtl ? 1 : -1))}
            >
              <ChevronLeft size={16} />
            </button>

            <div className="manga-slider-wrap">
              <input
                type="range"
                aria-label="漫画页码进度条"
                dir={isRtl && !isWebtoon ? 'rtl' : 'ltr'}
                min={1}
                max={totalPages}
                value={Math.min(totalPages, Math.max(1, pageIndex + 1))}
                onChange={e => jumpToPage(Number(e.target.value) - 1)}
              />
            </div>

            <button
              type="button"
              className="manga-hud-btn mini"
              aria-label={isRtl && !isWebtoon ? '上一页' : '下一页'}
              disabled={isWebtoon ? pageIndex >= totalPages - 1 : (isRtl ? spreadIndex <= 0 : spreadIndex >= spreads.length - 1)}
              onClick={() => (isWebtoon ? jumpToPage(pageIndex + 1) : stepSpread(isRtl ? -1 : 1))}
            >
              <ChevronRight size={16} />
            </button>

            <span className="manga-bottom-count">{pageCounterText}</span>

            <button
              type="button"
              className={`manga-hud-btn mini ${thumbsOpen ? 'active' : ''}`}
              aria-label="展开或收起页序缩略图"
              aria-expanded={thumbsOpen}
              onClick={() => setThumbsOpen(v => !v)}
            >
              <Grid size={15} />
              <span className="hide-xs">页序</span>
            </button>

            {book?.next_book && onSelectBook && (
              <button
                type="button"
                className="manga-hud-btn mini is-primary hide-xs"
                onClick={() => {
                  flushProgress();
                  onSelectBook(book.next_book.id);
                }}
                title={`下一话：${book.next_book.title}`}
              >
                下一话
              </button>
            )}
          </div>
        </footer>
      )}
    </div>
  );
}
