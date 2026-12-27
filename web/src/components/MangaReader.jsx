import React, { useState, useEffect, useMemo, useRef, useCallback } from 'react';
import {
  ArrowLeft, BookOpen, Bookmark, Columns2, Download, Grid, Maximize2, Minimize2,
  RotateCcw, ScrollText, SlidersHorizontal, ZoomIn, ZoomOut, ChevronLeft, ChevronRight,
} from 'lucide-react';
import { resolveMediaSources } from '../galleryPagination';
import { api, enc, IS_DEMO } from '../api';
import {
  READER_BACKGROUNDS,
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
  initialPageIndex = null,
  onClose,
  onSelectBook,
  onPersistSettings,
  onDownloadCbz,
  onProgressSaved,
}) {
  const pages = useMemo(() => (Array.isArray(book?.pages) ? book.pages.filter(Boolean) : []), [book?.pages]);
  const totalPages = pages.length;

  const [readingMode, setReadingMode] = useState(() => book?.reading_mode || 'rtl');
  const [doublePage, setDoublePage] = useState(() => Boolean(book?.double_page));
  const [coverAlone, setCoverAlone] = useState(true);
  const [fitMode, setFitMode] = useState('contain'); // 'contain' | 'width'
  const [zoom, setZoom] = useState(1);
  const [bgTone, setBgTone] = useState('#0b0d12');
  const [webtoonGap, setWebtoonGap] = useState(0);
  const [hudVisible, setHudVisible] = useState(true);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [thumbsOpen, setThumbsOpen] = useState(false);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [endToast, setEndToast] = useState(false);

  const resolveStartPage = useCallback(
    targetBook => {
      const list = Array.isArray(targetBook?.pages) ? targetBook.pages : [];
      if (!list.length) return 0;
      if (typeof initialPageIndex === 'number' && initialPageIndex >= 0) {
        return Math.min(list.length - 1, initialPageIndex);
      }
      if (targetBook?.id) {
        const saved = currentProgress(targetBook, readMangaProgressMap()[targetBook.id]);
        if (saved && typeof saved.pageIndex === 'number' && !saved.completed) {
          return Math.min(list.length - 1, Math.max(0, saved.pageIndex));
        }
      }
      return 0;
    },
    [initialPageIndex],
  );

  const [loadedBookId, setLoadedBookId] = useState(() => book?.id);
  const [pageIndex, setPageIndex] = useState(() => resolveStartPage(book));
  const start = useMemo(() => currentProgress(book, readMangaProgressMap()[book.id]), [book.id]);
  const [bookmarks, setBookmarks] = useState(() => start?.bookmarks || []);
  const [syncError, setSyncError] = useState(false);
  const pending = useRef(null);
  const saveTimer = useRef();
  const flushProgress = useCallback(() => {
    clearTimeout(saveTimer.current);
    const value = pending.current;
    pending.current = null;
    if (value && !IS_DEMO && !book.id.startsWith('adhoc-')) {
      api(`/api/manga/${enc(book.id)}/progress`, {
        method: 'POST', keepalive: true, body: JSON.stringify(value),
      }).then(() => setSyncError(false)).catch(() => setSyncError(true));
    }
  }, [book.id]);
  useEffect(() => {
    window.addEventListener('pagehide', flushProgress);
    return () => {
      window.removeEventListener('pagehide', flushProgress);
      flushProgress();
    };
  }, [flushProgress]);
  if (book?.id !== loadedBookId) {
    setLoadedBookId(book?.id);
    setReadingMode(book?.reading_mode || 'rtl');
    setDoublePage(Boolean(book?.double_page));
    setZoom(1);
    setEndToast(false);
    setPageIndex(resolveStartPage(book));
  }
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
    const frame = requestAnimationFrame(() => {
      if ((book?.reading_mode || 'rtl') === 'webtoon' && webtoonRefs.current[startIdx]) {
        const el = webtoonRefs.current[startIdx];
        el.scrollIntoView({ block: 'start' });
        if (start && !start.completed && stageRef.current) {
          stageRef.current.scrollTop += el.offsetHeight * (start.offset || 0);
        }
      } else if (stageRef.current) {
        stageRef.current.scrollTo?.({ top: 0, left: 0 });
      }
    });
    return () => cancelAnimationFrame(frame);
  }, [book?.id, resolveStartPage]);

  const isWebtoon = readingMode === 'webtoon';
  const isWebtoonRef = useRef(isWebtoon);
  isWebtoonRef.current = isWebtoon;
  const isRtl = readingMode === 'rtl';
  const isLightPaper = bgTone === '#f3eee4';

  const spreads = useMemo(
    () => buildReaderSpreads(pages, { doublePage: !isWebtoon && doublePage, coverAlone }),
    [pages, isWebtoon, doublePage, coverAlone],
  );

  const spreadIndex = useMemo(() => findSpreadIndexForPage(spreads, pageIndex), [spreads, pageIndex]);
  const activeSpread = spreads[spreadIndex] || null;

  const persist = useCallback((idx, offset, completed) => {
    if (!pages[idx]) return;
    pending.current = saveMangaReadingProgress(book.id, idx, totalPages, undefined, {
      pageId: pages[idx].id, offset, completed, bookmarks,
    });
    clearTimeout(saveTimer.current);
    saveTimer.current = setTimeout(flushProgress, 500);
  }, [book.id, pages, totalPages, bookmarks, flushProgress]);

  const trackStrip = useCallback(() => {
    const container = stageRef.current;
    const nodes = webtoonRefs.current;
    if (!container || !nodes[0]) return;
    const top = container.getBoundingClientRect().top;
    let idx = nodes.findIndex(el => el && el.getBoundingClientRect().bottom > top + 1);
    if (idx < 0) idx = totalPages - 1;
    const rect = nodes[idx]?.getBoundingClientRect();
    if (!rect?.height) return;
    const last = nodes[totalPages - 1]?.getBoundingClientRect();
    const finished = Boolean(last?.height && last.bottom <= top + container.clientHeight + 2);
    if (finished) idx = totalPages - 1;
    setPageIndex(idx);
    persist(idx, finished ? 1 : Math.max(0, Math.min(1, (top - rect.top) / rect.height)), finished);
  }, [totalPages, persist]);

  useEffect(() => {
    if (!book?.id || book.id !== loadedBookId || !totalPages) return;
    if (isWebtoon) {
      const frame = requestAnimationFrame(trackStrip);
      return () => cancelAnimationFrame(frame);
    }
    const spreadIndices = activeSpread?.pageIndices || [pageIndex];
    const reachedEnd = spreadIndices.includes(totalPages - 1);
    const effectiveIdx = reachedEnd ? totalPages - 1 : spreadIndices[0];
    persist(effectiveIdx, 0, reachedEnd);
    onProgressSaved?.();
  }, [book?.id, loadedBookId, pageIndex, activeSpread, totalPages, isWebtoon, persist, trackStrip]);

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
    nextPageIdx => {
      if (!totalPages) return;
      const clamped = Math.min(totalPages - 1, Math.max(0, nextPageIdx));
      setEndToast(false);
      setPageIndex(clamped);
      if (isWebtoon) {
        const node = webtoonRefs.current[clamped];
        if (node) {
          programmaticScrollRef.current = true;
          node.scrollIntoView({ behavior: 'smooth', block: 'start' });
          setTimeout(() => {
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
        if (settingsOpen) {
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
  }, [readingMode, settingsOpen, thumbsOpen, onClose, toggleFullscreen, stepSpread, jumpToPage, totalPages]);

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
    const start = pointerStartRef.current;
    if (!start || start.pointerType !== 'mouse' || zoom <= 1.01) return;
    const dx = e.clientX - start.x;
    const dy = e.clientY - start.y;
    if (!start.dragged && Math.hypot(dx, dy) > 6) {
      start.dragged = true;
      setIsDraggingPan(true);
    }
    if (start.dragged && stageRef.current) {
      stageRef.current.scrollLeft = start.scrollLeft - dx;
      stageRef.current.scrollTop = start.scrollTop - dy;
    }
  };

  const handleStagePointerUp = e => {
    const start = pointerStartRef.current;
    pointerStartRef.current = null;
    if (isDraggingPan) setIsDraggingPan(false);
    if (!start) return;
    if (Date.now() < pinchCooldownUntilRef.current) return;
    if (start.dragged) return;
    if (e.target?.closest?.('button, a, input, select, .manga-end-card')) return;

    const dx = e.clientX - start.x;
    const dy = e.clientY - start.y;
    const elapsed = Date.now() - start.time;

    // 1. Horizontal touch/mouse swipe in paged mode (when unzoomed)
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

    // 2. Clean tap (no drag/scroll)
    const moved = Math.hypot(dx, dy);
    const scrolledX = Math.abs((stageRef.current?.scrollLeft || 0) - start.scrollLeft);
    const scrolledY = Math.abs((stageRef.current?.scrollTop || 0) - start.scrollTop);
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
    : isWebtoon
      ? `${formatPageNumber(pageIndex + 1)} / ${totalPages}`
      : `${activeSpread?.label || formatPageNumber(pageIndex + 1)} / ${totalPages}`;

  const thumbOrder = useMemo(() => {
    const indexed = pages.map((p, idx) => ({ page: p, idx }));
    return isRtl && !isWebtoon ? [...indexed].reverse() : indexed;
  }, [pages, isRtl, isWebtoon]);

  const hasChapterNav = Boolean((book?.prev_book || book?.next_book) && onSelectBook);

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
            onClick={onClose}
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
          <div className="manga-mode-pills" role="group" aria-label="阅读翻页模式">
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
            onClick={() => setSettingsOpen(v => !v)}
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

      {/* Reader Settings Popover */}
      {settingsOpen && (
        <aside className="manga-settings-popover" aria-label="漫画阅读偏好设置">
          {syncError && <small role="status">仅保存在本机，未能同步</small>}
          {pages[pageIndex] && <div className="row wrap">
            <button type="button" className="manga-hud-btn" aria-pressed={bookmarks.includes(pages[pageIndex].id)}
              onClick={() => {
                const id = pages[pageIndex].id;
                setBookmarks(old => old.includes(id) ? old.filter(p => p !== id) : [...old, id]);
              }}>
              <Bookmark size={15} />{bookmarks.includes(pages[pageIndex].id) ? '取消书签' : '添加书签'}
            </button>
            {pages.map((p, i) => bookmarks.includes(p.id) && <button type="button" key={p.id}
              className="manga-hud-btn" onClick={() => { jumpToPage(i); setSettingsOpen(false); }}>{formatPageNumber(i + 1)}</button>)}
          </div>}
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
                <button type="button" className="manga-hud-btn" onClick={() => jumpToPage(0)}>
                  <RotateCcw size={15} />
                  回到第一页
                </button>
                {book?.prev_book && onSelectBook && (
                  <button
                    type="button"
                    className="manga-hud-btn"
                    onClick={() => onSelectBook(book.prev_book.id)}
                  >
                    上一话：{book.prev_book.chapter_label || book.prev_book.title}
                  </button>
                )}
                {book?.next_book && onSelectBook && (
                  <button
                    type="button"
                    className="manga-hud-btn is-primary"
                    onClick={() => onSelectBook(book.next_book.id)}
                  >
                    阅读下一话：{book.next_book.chapter_label || book.next_book.title}
                  </button>
                )}
                <button type="button" className="manga-hud-btn" onClick={onClose}>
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
                      onClick={() => onSelectBook(book.next_book.id)}
                    >
                      下一话：{book.next_book.chapter_label || book.next_book.title}
                    </button>
                  )}
                  <button type="button" className="manga-hud-btn" onClick={onClose}>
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
                  onClick={() => onSelectBook(book.prev_book.id)}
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
                  onClick={() => onSelectBook(book.next_book.id)}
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
                onClick={() => onSelectBook(book.prev_book.id)}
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
              aria-label="展开或收起缩略图目录"
              aria-expanded={thumbsOpen}
              onClick={() => setThumbsOpen(v => !v)}
            >
              <Grid size={15} />
              <span className="hide-xs">目录</span>
            </button>

            {book?.next_book && onSelectBook && (
              <button
                type="button"
                className="manga-hud-btn mini is-primary hide-xs"
                onClick={() => onSelectBook(book.next_book.id)}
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
