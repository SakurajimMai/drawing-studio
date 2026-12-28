import React, { useState, useEffect, useCallback, useMemo, useRef } from 'react';
import {
  BookOpen, BookPlus, ChevronRight, Clock, Download, FileArchive, FolderOpen, Heart,
  Layers, List, Pencil, RefreshCw, Search, Sparkles, Trash2,
} from 'lucide-react';
import { api, list, post, patch, remove, enc, download } from '../api';
import { Button, IconButton, Field, ErrorBox, Modal } from '../ui';
import OrderedAssetChecklist from './studio/OrderedAssetChecklist';
import MangaReader from './MangaReader';
import {
  buildSeriesCollections,
  readRichBookmarksForBook,
  resolveBookSerializationStatus,
  resolveSeriesGroupKey,
} from '../workbenchHelpers';

import {
  MAX_MANGA_PAGES,
  currentProgress,
  compareChapterOrder,
  MANGA_KINDS,
  MANGA_READING_MODES,
  defaultReadingModeForKind,
  formatPageNumber,
  formatReadingProgressLabel,
  mangaKindLabel,
  readMangaProgressMap,
  readingModeBadge,
  sortMangaPages,
} from '../mangaUtils';

function bookWarnings(book) {
  const slots = book.missing_slots || [];
  return [slots.length ? '缺少原图 ' + slots.map(formatPageNumber).join('、') : '', ...(book.issues || [])].filter(Boolean).join(' · ');
}

export default function MangaBookshelf({
  active = true,
  galleryProjects = { projects: [] },
  refreshProjects,
  setNotice,
  onCountsChange,
  pendingDraft = null,
  onConsumeDraft,
  pendingOpenBookId = '',
  onConsumeOpenBookId,
  onOpenCreativeStudio,
}) {
  const [books, setBooks] = useState([]);
  const [uncollectedPages, setUncollectedPages] = useState([]);
  const [suggestedProjects, setSuggestedProjects] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [q, setQ] = useState('');
  const [kindFilter, setKindFilter] = useState('');
  const [favoriteOnly, setFavoriteOnly] = useState(false);
  const [shelfView, setShelfView] = useState('');
  const [collectionView, setCollectionView] = useState('books'); // 'books' | 'series'
  const [seriesDrawerKey, setSeriesDrawerKey] = useState('');
  const [editorModal, setEditorModal] = useState(null); // null | { mode: 'create' | 'edit', book?: object }
  const [cbzModalOpen, setCbzModalOpen] = useState(false);
  const [readingBook, setReadingBook] = useState(null);
  const [progressTick, setProgressTick] = useState(0);
  const [progressMap, setProgressMap] = useState(() => readMangaProgressMap());
  const seqRef = useRef(0);

  const refreshProgress = useCallback(() => {
    setProgressMap(readMangaProgressMap());
    setProgressTick(t => t + 1);
  }, []);

  const loadBooks = useCallback(async () => {
    const reqId = ++seqRef.current;
    setLoading(true);
    try {
      const params = new URLSearchParams({
        q,
        kind: kindFilter,
        favorite: String(favoriteOnly),
      });
      const res = await api(`/api/manga?${params}`);
      if (seqRef.current !== reqId) return;
      const items = Array.isArray(res?.items) ? res.items : list(res);
      const uncollected = Array.isArray(res?.uncollected_pages) ? res.uncollected_pages : [];
      const suggested = Array.isArray(res?.suggested_projects) ? res.suggested_projects : [];
      setBooks(items);
      setUncollectedPages(uncollected);
      setSuggestedProjects(suggested);
      onCountsChange?.({
        booksCount: items.length,
        uncollectedCount: uncollected.length,
        suggestedCount: suggested.length,
      });
      setError('');
    } catch (e) {
      if (seqRef.current === reqId) setError(e.message);
    } finally {
      if (seqRef.current === reqId) setLoading(false);
    }
  }, [q, kindFilter, favoriteOnly, onCountsChange]);

  useEffect(() => {
    if (!active) return;
    const id = setTimeout(() => {
      loadBooks();
    }, q ? 180 : 0);
    return () => clearTimeout(id);
  }, [active, loadBooks, q]);

  useEffect(() => {
    const onDirty = () => {
      if (active) loadBooks();
    };
    window.addEventListener('studio:gallery-dirty', onDirty);
    window.addEventListener('studio:gallery-changed', onDirty);
    window.addEventListener('studio:refresh', onDirty);
    return () => {
      window.removeEventListener('studio:gallery-dirty', onDirty);
      window.removeEventListener('studio:gallery-changed', onDirty);
      window.removeEventListener('studio:refresh', onDirty);
    };
  }, [active, loadBooks]);

  const openBookReader = useCallback(async bookOrId => {
    try {
      const id = typeof bookOrId === 'string' ? bookOrId : bookOrId?.id;
      if (!id) return;
      if (typeof bookOrId === 'object' && Array.isArray(bookOrId.pages) && String(id).startsWith('adhoc-')) {
        setReadingBook(bookOrId);
        return;
      }
      const full = await api(`/api/manga/${enc(id)}`);
      setReadingBook(full);
    } catch (e) {
      setError(e.message);
    }
  }, []);

  useEffect(() => {
    if (!pendingDraft) return;
    setEditorModal({ mode: 'create', initial: pendingDraft });
    onConsumeDraft?.();
  }, [pendingDraft, onConsumeDraft]);

  useEffect(() => {
    if (!pendingOpenBookId) return;
    openBookReader(pendingOpenBookId);
    onConsumeOpenBookId?.();
  }, [pendingOpenBookId, openBookReader, onConsumeOpenBookId]);

  const handleToggleFavorite = async book => {
    try {
      const updated = await patch(`/api/manga/${enc(book.id)}`, { favorite: !book.favorite });
      setBooks(old => old.map(b => (b.id === book.id ? updated : b)));
    } catch (e) {
      setError(e.message);
    }
  };

  const handleDeleteBook = async book => {
    const msg = book.auto_managed
      ? `确定将《${book.title}》从漫画书架隐藏？\n（不会删除 ${book.page_count} 张原图文件；后续可在下方「待成册漫画项目」随时重新成册）`
      : book.hide_pages_in_gallery
        ? `确定将《${book.title}》移出漫画书架？\n（仅解除成册编排，${book.page_count} 张原图不会删除）`
        : `确定将《${book.title}》移出漫画书架？（不会删除原图文件）`;
    if (!confirm(msg)) return;
    try {
      await remove(`/api/manga/${enc(book.id)}`);
      setNotice?.(`已将「${book.title}」移出漫画书架`);
      window.dispatchEvent(new Event('studio:gallery-dirty'));
      await loadBooks();
    } catch (e) {
      setError(e.message);
    }
  };

  const handleDownloadCbz = async book => {
    try {
      const safeName = `${book.title || 'doujinshi'}.cbz`;
      const warning = bookWarnings(book);
      if (warning && !confirm(warning + '\n仍要仅导出可用的 ' + book.page_count + ' 页吗？')) return;
      await download(`/api/manga/${enc(book.id)}/cbz` + (warning ? '?allow_incomplete=true' : ''), safeName);
      setNotice?.(`正在下载 CBZ 漫画包：${safeName}`);
    } catch (e) {
      setError(e.message);
    }
  };

  const handleQuickReadProject = async projInfo => {
    try {
      const ids = (projInfo.page_ids || []).slice(0, MAX_MANGA_PAGES);
      if (!ids.length) throw new Error('未找到本话页序，请刷新书架');
      const remaining = new Set(ids);
      const byId = new Map();
      for (let page = 1; remaining.size; page++) {
        const res = await api(`/api/gallery?project=${enc(projInfo.project)}&media_type=image&order=asc&page=${page}&limit=200&paginated=true`);
        const rows = list(res);
        for (const row of rows) {
          if (remaining.delete(row.id)) byId.set(row.id, row);
        }
        if (!res.has_more || !rows.length || (res.page && res.page !== page)) break;
      }
      if (remaining.size) throw new Error(`本话有 ${remaining.size} 页不可用，请刷新书架并核对页序`);
      const pagesSlice = ids.map(id => byId.get(id));
      setReadingBook({
        id: `adhoc-proj-${projInfo.project}-${projInfo.chapter_label || ''}`,
        title: projInfo.title || projInfo.project,
        kind: projInfo.inferred_kind || 'comic',
        reading_mode: projInfo.reading_mode || 'rtl',
        double_page: false,
        pages: pagesSlice,
        page_count: pagesSlice.length,
      });
    } catch (e) {
      setError(e.message);
    }
  };

  const orderedUncollectedPages = useMemo(() => sortMangaPages(uncollectedPages), [uncollectedPages]);

  const progressFor = useCallback(
    b => {
      if (!b?.id) return null;
      const baseProg = currentProgress(b, progressMap[b.id]);
      const rawRemote = b.progress || b.reading_state || null;
      const rawLocal = progressMap[b.id] || null;
      const latestRaw =
        rawRemote && (!rawLocal || (Number(rawRemote.updatedAt) || 0) >= (Number(rawLocal.updatedAt) || 0))
          ? rawRemote
          : rawLocal;
      const richBms = readRichBookmarksForBook(b);
      if (!baseProg && !latestRaw && !richBms.length) return null;
      const pageIndex =
        typeof baseProg?.pageIndex === 'number'
          ? baseProg.pageIndex
          : typeof latestRaw?.pageIndex === 'number'
            ? latestRaw.pageIndex
            : Math.max(0, (Number(latestRaw?.current_page) || 1) - 1);
      const currentPage = pageIndex + 1;
      const scrollRatio = Number(latestRaw?.scroll_ratio ?? baseProg?.offset ?? latestRaw?.offset ?? 0) || 0;
      const completed = Boolean(baseProg ? baseProg.completed : latestRaw?.completed);
      const updatedAt = Number(latestRaw?.updatedAt || baseProg?.updatedAt || 0);
      return {
        ...(latestRaw || {}),
        ...(baseProg || {}),
        pageIndex,
        currentPage,
        scrollRatio,
        offset: scrollRatio,
        completed,
        updatedAt,
        richBookmarks: richBms,
        bookmarksCount: Math.max(richBms.length, baseProg?.bookmarks?.length || 0),
      };
    },
    [progressMap, progressTick],
  );

  const series = [...new Set(books.map(b => b.series).filter(Boolean))];
  const visibleBooks =
    shelfView === 'recent'
      ? books.filter(progressFor).sort((a, b) => (progressFor(b)?.updatedAt || 0) - (progressFor(a)?.updatedAt || 0))
      : shelfView === 'marked'
        ? books.filter(b => (progressFor(b)?.bookmarksCount || 0) > 0)
        : shelfView === 'updates'
          ? books.filter(b => !progressFor(b)?.completed)
          : shelfView
            ? books.filter(b => 'series:' + b.series === shelfView).sort(compareChapterOrder)
            : books;

  const allSeriesGroups = useMemo(
    () => buildSeriesCollections(books, progressFor),
    [books, progressFor],
  );
  const visibleSeriesGroups = useMemo(
    () => buildSeriesCollections(visibleBooks, progressFor),
    [visibleBooks, progressFor],
  );
  const groupByKey = useMemo(() => {
    const m = new Map();
    for (const g of allSeriesGroups) m.set(g.key, g);
    return m;
  }, [allSeriesGroups]);

  const activeSeriesDrawerGroup = seriesDrawerKey ? groupByKey.get(seriesDrawerKey) || null : null;

  // Continue Reading Strip candidates: books with reading progress (current_page > 1 or scroll_ratio > 0.02 or recently read)
  const continueReadingItems = useMemo(() => {
    const entries = [];
    for (const book of books) {
      if (!book?.page_count) continue;
      const prog = progressFor(book);
      if (!prog) continue;
      const hasProgress =
        prog.currentPage > 1 || prog.scrollRatio > 0.02 || prog.completed || prog.updatedAt > 0;
      if (!hasProgress) continue;
      const grp = groupByKey.get(resolveSeriesGroupKey(book));
      let nextChapter = null;
      if (grp && grp.chapters.length > 1) {
        const idx = grp.chapters.findIndex(c => c.id === book.id);
        if (idx !== -1 && idx + 1 < grp.chapters.length) {
          nextChapter = grp.chapters[idx + 1];
        }
      }
      const isWebtoonBook = book.reading_mode === 'webtoon' || book.kind === 'webtoon';
      const pct = prog.completed
        ? 100
        : isWebtoonBook && book.page_count <= 1
          ? Math.min(99, Math.max(2, Math.round(prog.scrollRatio * 100)))
          : Math.min(
              99,
              Math.max(
                4,
                Math.round(
                  ((prog.pageIndex + (isWebtoonBook ? prog.scrollRatio : 1)) / Math.max(1, book.page_count)) * 100,
                ),
              ),
            );
      const progressText = isWebtoonBook
        ? prog.completed
          ? '条漫已读完 · 100%'
          : `条漫进度 ${pct}%${book.page_count > 1 ? ` (${formatPageNumber(prog.currentPage)}/${book.page_count})` : ''}`
        : prog.completed
          ? `已读完 · 共 ${book.page_count} 页`
          : `已读 ${formatPageNumber(prog.currentPage)} / 共 ${book.page_count} 页`;

      entries.push({
        book,
        prog,
        pct,
        progressText,
        nextChapter,
      });
    }
    entries.sort((a, b) => (b.prog.updatedAt || 0) - (a.prog.updatedAt || 0));
    return entries.slice(0, 3);
  }, [books, progressFor, groupByKey]);

  const readingSeriesBooks = useMemo(() => {
    if (!readingBook?.id || String(readingBook.id).startsWith('adhoc-')) return [];
    const grp = groupByKey.get(resolveSeriesGroupKey(readingBook));
    return grp ? grp.chapters : [readingBook];
  }, [readingBook, groupByKey]);

  const handleQuickReadUncollected = () => {
    if (!orderedUncollectedPages.length) return;
    setReadingBook({
      id: 'adhoc-uncollected-pages',
      title: `待整编漫画原稿（${orderedUncollectedPages.length} 页）`,
      kind: 'comic',
      reading_mode: orderedUncollectedPages[0]?.params?.reading_order === 'ltr' ? 'ltr' : 'rtl',
      double_page: false,
      pages: orderedUncollectedPages,
      page_count: orderedUncollectedPages.length,
    });
  };

  const handlePersistReaderSettings = useCallback(async patchData => {
    setReadingBook(prev => (prev ? { ...prev, ...patchData } : prev));
    if (!readingBook?.id || String(readingBook.id).startsWith('adhoc-')) return;
    try {
      const updated = await patch(`/api/manga/${enc(readingBook.id)}`, patchData);
      setBooks(old => old.map(b => (b.id === updated.id ? updated : b)));
    } catch {}
  }, [readingBook?.id]);

  const hasDiscovery = suggestedProjects.length > 0 || orderedUncollectedPages.length > 0;

  const discoverySection = hasDiscovery ? (
    <section className="manga-discovery-panel">
      <div className="row between wrap" style={{ gap: '8px' }}>
        <div>
          <h3>待成册漫画项目与散页原稿</h3>
          <p className="muted small">
            检测到尚未编入书架的漫画项目文件夹或散页，可直接开启阅读模式或一键上架成册。
          </p>
        </div>
        {orderedUncollectedPages.length > 0 && (
          <div className="row wrap" style={{ gap: '6px' }}>
            <Button className="mini-btn" onClick={handleQuickReadUncollected}>
              <BookOpen size={13} />
              速读散页 ({orderedUncollectedPages.length} 页)
            </Button>
            <Button
              className="mini-btn"
              onClick={() =>
                setEditorModal({
                  mode: 'create',
                  initial: {
                    title: orderedUncollectedPages[0]?.project || '漫画新章节',
                    project: orderedUncollectedPages[0]?.project || '',
                    kind: 'comic',
                    reading_mode: orderedUncollectedPages[0]?.params?.reading_order === 'ltr' ? 'ltr' : 'rtl',
                    page_ids: orderedUncollectedPages.map(p => p.id),
                    seedItems: orderedUncollectedPages,
                  },
                })
              }
            >
              <BookPlus size={13} />
              将 {orderedUncollectedPages.length} 页打包上架
            </Button>
          </div>
        )}
      </div>

      {orderedUncollectedPages.length > 0 && (
        <div className="manga-loose-preview-strip" aria-label="待整编漫画散页预览">
          {orderedUncollectedPages.slice(0, 6).map((pg, idx) => (
            <button
              key={pg.id}
              type="button"
              className="manga-loose-thumb"
              onClick={handleQuickReadUncollected}
              title={pg.params?.title || pg.params?.prompt || formatPageNumber(idx + 1)}
            >
              <img src={pg.thumbnail_url || pg.preview_url || pg.url} alt={formatPageNumber(idx + 1)} loading="lazy" />
              <span>{formatPageNumber(idx + 1)}</span>
            </button>
          ))}
          {orderedUncollectedPages.length > 6 && (
            <button type="button" className="manga-loose-more" onClick={handleQuickReadUncollected}>
              +{orderedUncollectedPages.length - 6} 页
            </button>
          )}
        </div>
      )}

      {suggestedProjects.length > 0 && (
        <div className="manga-suggested-grid">
          {suggestedProjects.map(proj => (
            <div key={JSON.stringify([proj.project, proj.chapter_label])} className="manga-suggested-card">
              <div className="manga-suggested-info">
                {proj.cover_thumbnail_url ? (
                  <img src={proj.cover_thumbnail_url} alt={proj.project} loading="lazy" />
                ) : (
                  <div className="manga-suggested-icon">
                    <FolderOpen size={20} />
                  </div>
                )}
                <div className="manga-suggested-meta">
                  <strong title={proj.project}>{proj.title || proj.project}</strong>
                  {proj.issues?.length > 0 && <small className="book-alert">{proj.issues.join(' · ')}</small>}
                  <small className="muted">
                    {mangaKindLabel(proj.inferred_kind)} · 共 {proj.page_count} 页未成册图片
                  </small>
                </div>
              </div>
              <div className="manga-suggested-actions">
                <Button className="mini-btn" onClick={() => handleQuickReadProject(proj)}>
                  直接阅读{proj.page_count > MAX_MANGA_PAGES ? `前 ${MAX_MANGA_PAGES} 页` : ''}
                </Button>
                <Button
                  primary
                  className="mini-btn"
                  onClick={() =>
                    setEditorModal({
                      mode: 'create',
                      initial: {
                        title: proj.title || proj.project,
                        project: proj.project,
                        series: proj.series || '',
                        chapter_label: proj.chapter_label || '',
                        kind: proj.inferred_kind || 'comic',
                        reading_mode: proj.reading_mode || 'rtl',
                        page_ids: proj.page_ids,
                      },
                    })
                  }
                >
                  {proj.issues?.length ? '核对页序' : '一键成册'}
                </Button>
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  ) : null;

  return (
    <div className="stack">
      {/* 继续阅读 (Continue Reading) Top Strip */}
      {continueReadingItems.length > 0 && (
        <section className="manga-continue-strip" aria-label="继续阅读">
          <div className="manga-continue-head">
            <span className="manga-continue-title">
              <Clock size={15} />
              <span>继续阅读</span>
            </span>
            <small className="muted">自动同步跨端阅读进度与书签</small>
          </div>
          <div className="manga-continue-cards">
            {continueReadingItems.map(({ book, prog, pct, progressText, nextChapter }) => (
              <div key={book.id} className="manga-continue-card">
                <button
                  type="button"
                  className="manga-continue-thumb"
                  onClick={() => openBookReader(book.id)}
                  aria-label={`继续阅读《${book.title}》`}
                >
                  {book.cover_thumbnail_url || book.cover_preview_url ? (
                    <img
                      src={book.cover_thumbnail_url || book.cover_preview_url}
                      alt={book.title}
                      loading="lazy"
                    />
                  ) : (
                    <BookOpen size={18} />
                  )}
                </button>
                <div className="manga-continue-info">
                  <div className="manga-continue-badges">
                    {book.series && <span className="manga-vol-chip">{book.series}</span>}
                    {book.chapter_label && <span className="manga-vol-chip">{book.chapter_label}</span>}
                  </div>
                  <strong className="manga-continue-name" title={book.title}>
                    {book.title}
                  </strong>
                  <div className="manga-continue-prog-row">
                    <div className={`manga-continue-bar ${prog.completed ? 'is-done' : ''}`} aria-hidden="true">
                      <i style={{ width: `${pct}%` }} />
                    </div>
                    <span className="manga-continue-pct">{progressText}</span>
                  </div>
                </div>
                <div className="manga-continue-ctas">
                  {prog.completed && nextChapter ? (
                    <>
                      <Button className="mini-btn" onClick={() => openBookReader(book.id)}>
                        重读本话
                      </Button>
                      <Button primary className="mini-btn" onClick={() => openBookReader(nextChapter.id)}>
                        读下一话
                        <ChevronRight size={13} />
                      </Button>
                    </>
                  ) : (
                    <Button primary className="mini-btn" onClick={() => openBookReader(book.id)}>
                      <BookOpen size={13} />
                      继续阅读
                    </Button>
                  )}
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* Search & Primary Creation Actions */}
      <div className="toolbar">
        <div className="search">
          <Search size={17} />
          <input
            value={q}
            onChange={e => setQ(e.target.value)}
            placeholder="搜索漫画章节、同人志标题、社团或系列"
          />
        </div>
        <select className="shelf-view" aria-label="系列与阅读记录" value={shelfView} onChange={e => setShelfView(e.target.value)}>
          <option value="">全部系列</option>
          <option value="recent">最近阅读</option>
          <option value="marked">我的书签</option>
          <option value="updates">未读完与更新</option>
          {series.map(name => <option key={name} value={'series:' + name}>{name} · {books.filter(b => b.series === name).length} 话</option>)}
        </select>
        <IconButton icon={RefreshCw} label="刷新漫画书架" onClick={loadBooks} />
      </div>

      <div className="manga-toolbar-row">
        <div className="manga-view-segment" role="tablist" aria-label="书架展示视图">
          <button
            type="button"
            role="tab"
            aria-selected={collectionView === 'books'}
            className={collectionView === 'books' ? 'active' : ''}
            onClick={() => setCollectionView('books')}
          >
            <BookOpen size={14} />
            <span>全部刊物</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={collectionView === 'series'}
            className={collectionView === 'series' ? 'active' : ''}
            onClick={() => setCollectionView('series')}
          >
            <Layers size={14} />
            <span>系列合集 ({allSeriesGroups.length})</span>
          </button>
        </div>

        <div className="chips scroll" role="tablist" aria-label="刊物类型筛选">
          <button
            type="button"
            className={!kindFilter && !favoriteOnly ? 'selected' : ''}
            onClick={() => {
              setKindFilter('');
              setShelfView('');
              setFavoriteOnly(false);
            }}
          >
            全部类型
          </button>
          {MANGA_KINDS.map(([id, label]) => (
            <button
              key={id}
              type="button"
              className={kindFilter === id ? 'selected' : ''}
              onClick={() => setKindFilter(prev => (prev === id ? '' : id))}
            >
              {label}
            </button>
          ))}
          <button
            type="button"
            className={favoriteOnly ? 'selected' : ''}
            onClick={() => setFavoriteOnly(v => !v)}
          >
            <Heart size={13} />
            收藏
          </button>
        </div>

        <div className="manga-toolbar-actions">
          <Button onClick={() => setCbzModalOpen(true)}>
            <FileArchive size={15} />
            导入 CBZ
          </Button>
          <Button primary onClick={() => setEditorModal({ mode: 'create' })}>
            <BookPlus size={15} />
            新建章节 / 同人志
          </Button>
        </div>
      </div>

      <ErrorBox error={error} retry={loadBooks} />
      {loading && !books.length && <p className="muted small">正在读取漫画与同人志书架…</p>}

      {/* Published Manga Chapters & Doujinshi Bookshelf Grid */}
      {!books.length && !loading && !error ? (
        <>
          {discoverySection}
          <div className="manga-empty-shelf">
            <BookOpen size={32} className="muted" />
            <strong>{hasDiscovery ? '书架尚无正式成册刊物，可一键上架上方待成册作品' : '漫画与同人志书架暂无成册作品'}</strong>
            <p className="muted small">
              完成的漫画章节与同人志与单图「画廊」独立分开管理。你可以点击「新建章节 / 同人志」编排已有原稿、直接导入 .CBZ 漫画包，或在「绘图 → 创作工坊」合成后一键上架阅读。
            </p>
            {!hasDiscovery && (
              <div className="row wrap" style={{ gap: '8px', justifyContent: 'center', marginTop: '4px' }}>
                <Button primary onClick={() => setEditorModal({ mode: 'create' })}>
                  <BookPlus size={15} />
                  新建漫画章节 / 同人志
                </Button>
                <Button onClick={() => setCbzModalOpen(true)}>
                  <FileArchive size={15} />
                  导入 .CBZ 漫画包
                </Button>
                {onOpenCreativeStudio && (
                  <Button onClick={onOpenCreativeStudio}>
                    <Sparkles size={15} />
                    前往绘图创作工坊
                  </Button>
                )}
              </div>
            )}
          </div>
        </>
      ) : collectionView === 'series' ? (
        <>
          <div className="manga-series-grid">
            {!visibleSeriesGroups.length && <span className="muted">当前筛选没有匹配系列</span>}
            {visibleSeriesGroups.map(group => {
              const isDone = group.serializationStatus === 'completed';
              const targetProg = group.activeChapter ? progressFor(group.activeChapter) : null;
              return (
                <article key={group.key} className="manga-series-card">
                  <div className="manga-series-top">
                    <button
                      type="button"
                      className="manga-series-stack-cover"
                      onClick={() => setSeriesDrawerKey(group.key)}
                      aria-label={`打开《${group.name}》章节目录`}
                    >
                      {group.coverUrl ? (
                        <img src={group.coverUrl} alt={group.name} loading="lazy" />
                      ) : (
                        <div className="manga-cover-fallback">
                          <Layers size={22} />
                        </div>
                      )}
                    </button>
                    <div className="manga-series-meta">
                      <div className="row wrap" style={{ gap: '6px' }}>
                        <span className={`manga-serial-badge ${isDone ? 'is-completed' : 'is-ongoing'}`}>
                          {isDone ? '已完结' : '连载中'}
                        </span>
                        <span className={`manga-unread-pill ${group.unreadChapters === 0 ? 'all-read' : ''}`}>
                          {group.unreadChapters === 0 ? '全部已读' : `未读 ${group.unreadChapters} 话`}
                        </span>
                      </div>
                      <h3 className="manga-series-title" title={group.name}>
                        {group.name}
                      </h3>
                      <div className="manga-series-stats">
                        <span>共 {group.totalChapters} 话</span>
                        <span>· {mangaKindLabel(group.kind)}</span>
                        {group.author && <span className="truncate">· {group.author}</span>}
                      </div>
                    </div>
                  </div>

                  <div className="manga-series-preview-chapters">
                    {group.chapters.slice(0, 4).map((ch, idx) => {
                      const chP = progressFor(ch);
                      return (
                        <button
                          key={ch.id}
                          type="button"
                          className={`manga-chapter-mini-pill ${chP?.completed ? 'is-read' : ''}`}
                          onClick={() => openBookReader(ch.id)}
                          title={ch.title}
                        >
                          <span>{ch.chapter_label || `第${idx + 1}话`}</span>
                        </button>
                      );
                    })}
                    {group.chapters.length > 4 && (
                      <button
                        type="button"
                        className="manga-chapter-mini-pill"
                        onClick={() => setSeriesDrawerKey(group.key)}
                      >
                        +{group.chapters.length - 4} 话…
                      </button>
                    )}
                  </div>

                  <div className="manga-series-actions">
                    <Button
                      primary
                      disabled={!group.activeChapter?.page_count}
                      onClick={() => group.activeChapter && openBookReader(group.activeChapter.id)}
                    >
                      <BookOpen size={14} />
                      {targetProg && !targetProg.completed && (targetProg.currentPage > 1 || targetProg.scrollRatio > 0.02)
                        ? `继续读 ${group.activeChapter.chapter_label || '当前话'}`
                        : `阅读 ${group.activeChapter?.chapter_label || '第1话'}`}
                    </Button>
                    <Button onClick={() => setSeriesDrawerKey(group.key)}>
                      <List size={14} />
                      目录 ({group.totalChapters}话)
                    </Button>
                  </div>
                </article>
              );
            })}
          </div>
          {discoverySection}
        </>
      ) : (
        <>
          <div className="manga-shelf-grid">
            {!visibleBooks.length && <span className="muted">当前筛选没有匹配刊物</span>}
            {visibleBooks.map(book => {
              const prog = progressFor(book);
              const isWebtoonBook = book.reading_mode === 'webtoon' || book.kind === 'webtoon';
              const progLabel =
                isWebtoonBook && book.page_count <= 1 && prog
                  ? prog.completed
                    ? '已读完 · 条漫'
                    : prog.scrollRatio > 0.02
                      ? `条漫进度 ${Math.round(prog.scrollRatio * 100)}%`
                      : formatReadingProgressLabel(prog, book.page_count)
                  : formatReadingProgressLabel(prog, book.page_count);
              const progPct =
                book.page_count > 0 && prog
                  ? prog.completed
                    ? 100
                    : isWebtoonBook && book.page_count <= 1
                      ? Math.min(100, Math.round(prog.scrollRatio * 100))
                      : Math.min(
                          100,
                          Math.round(
                            ((prog.pageIndex + (isWebtoonBook ? prog.scrollRatio : 1)) / book.page_count) * 100,
                          ),
                        )
                  : 0;
              const isRtlBook = book.reading_mode === 'rtl';
              const serStatus = resolveBookSerializationStatus(book);
              const grpKey = resolveSeriesGroupKey(book);
              const seriesGroup = groupByKey.get(grpKey);
              const showSeriesTocBtn = Boolean(
                seriesGroup && (seriesGroup.totalChapters > 1 || String(book.series || '').trim()),
              );

              return (
                <article
                  key={book.id}
                  className={`manga-book-card kind-${book.kind} ${isRtlBook ? 'spine-right' : 'spine-left'}`}
                >
                  <div className="manga-cover-wrap">
                    <button
                      type="button"
                      className="manga-cover-btn"
                      disabled={!book.page_count}
                      onClick={() => openBookReader(book.id)}
                      aria-label={`阅读《${book.title}》`}
                    >
                      {book.cover_thumbnail_url || book.cover_preview_url ? (
                        <img
                          src={book.cover_thumbnail_url || book.cover_preview_url}
                          alt={`${book.title} 封面`}
                          loading="lazy"
                        />
                      ) : (
                        <div className="manga-cover-fallback">
                          <BookOpen size={28} />
                          <span>{!book.page_count && book.missing_page_count > 0 ? '原图已移除' : mangaKindLabel(book.kind)}</span>
                        </div>
                      )}
                      <span className="manga-spine-crease" aria-hidden="true" />
                    </button>

                    <div className="manga-cover-top">
                      <span className={`manga-badge-kind is-${book.kind}`}>
                        {mangaKindLabel(book.kind)} · {readingModeBadge(book.reading_mode)}
                      </span>
                      <button
                        type="button"
                        className={`manga-fav-btn ${book.favorite ? 'filled' : ''}`}
                        aria-label={book.favorite ? '取消收藏刊物' : '收藏刊物'}
                        onClick={() => handleToggleFavorite(book)}
                      >
                        <Heart size={15} />
                      </button>
                    </div>

                    <div className="manga-cover-bottom">
                      <span className="manga-page-pill">{book.page_count} 页</span>
                    </div>

                    {progPct > 0 && (
                      <div className="manga-cover-progress" aria-hidden="true">
                        <i style={{ width: `${progPct}%` }} />
                      </div>
                    )}
                  </div>

                  <div className="manga-book-body">
                    <div className="manga-book-meta-top">
                      {book.chapter_label && book.chapter_label !== mangaKindLabel(book.kind) && (
                        <span className="manga-vol-chip">{book.chapter_label}</span>
                      )}
                      {book.series && (
                        <button
                          type="button"
                          className="shelf-series truncate"
                          onClick={() => setSeriesDrawerKey(grpKey)}
                        >
                          {book.series}
                        </button>
                      )}
                      {showSeriesTocBtn && (
                        <button
                          type="button"
                          className="manga-toc-chip-btn"
                          style={{ marginLeft: 'auto' }}
                          onClick={() => setSeriesDrawerKey(grpKey)}
                        >
                          <List size={11} />
                          <span>目录 ({seriesGroup.totalChapters}话)</span>
                        </button>
                      )}
                    </div>
                    <h3 className="manga-book-title" title={book.title}>
                      {book.title}
                    </h3>
                    {bookWarnings(book) && <small className="book-alert">{bookWarnings(book)}</small>}
                    <div className="row wrap" style={{ gap: '6px' }}>
                      {serStatus ? (
                        <span className={`manga-serial-badge ${serStatus === 'completed' ? 'is-completed' : 'is-ongoing'}`}>
                          {serStatus === 'completed' ? '已完结' : '连载中'}
                        </span>
                      ) : null}
                      <small className="muted">
                        {(book.auto_sync || book.auto_managed) ? '自动追更' : ''}
                        {prog && book.page_count > prog.totalPages && (
                          <strong className="shelf-update"> · 新增 {book.page_count - prog.totalPages} 页</strong>
                        )}
                        {!!prog?.bookmarksCount && ` · ★ ${prog.bookmarksCount} 个书签`}
                      </small>
                    </div>
                    <div className="manga-book-sub muted small">
                      {(() => {
                        const subMeta =
                          book.author ||
                          (book.project && book.project !== book.title && book.project !== book.series
                            ? book.project
                            : '');
                        return subMeta ? (
                          <>
                            <span className="truncate">{subMeta}</span>
                            <span>· {progLabel}</span>
                          </>
                        ) : (
                          <span>{progLabel}</span>
                        );
                      })()}
                    </div>

                    <div className="manga-book-actions">
                      <Button
                        primary
                        className="manga-read-btn"
                        disabled={!book.page_count}
                        onClick={() => openBookReader(book.id)}
                      >
                        <BookOpen size={14} />
                        {prog && !prog.completed && (prog.currentPage > 1 || prog.scrollRatio > 0.02) ? '继续阅读' : '阅读'}
                      </Button>
                      <IconButton
                        icon={Pencil}
                        label="编辑章节信息与页序"
                        onClick={() => setEditorModal({ mode: 'edit', book })}
                      />
                      <IconButton
                        icon={Download}
                        label="下载标准 .CBZ 漫画包"
                        disabled={!book.page_count}
                        onClick={() => handleDownloadCbz(book)}
                      />
                      <IconButton
                        icon={Trash2}
                        label="移出漫画书架"
                        onClick={() => handleDeleteBook(book)}
                      />
                    </div>
                  </div>
                </article>
              );
            })}
          </div>
          {discoverySection}
        </>
      )}

      {/* Series Chapter Directory Modal / Drawer */}
      {activeSeriesDrawerGroup && (
        <Modal
          wide
          title={`系列章节目录 · 《${activeSeriesDrawerGroup.name}》`}
          onClose={() => setSeriesDrawerKey('')}
        >
          <div className="stack">
            <div className="manga-toc-summary-bar">
              <div className="row wrap" style={{ gap: '8px' }}>
                <span
                  className={`manga-serial-badge ${activeSeriesDrawerGroup.serializationStatus === 'completed' ? 'is-completed' : 'is-ongoing'}`}
                >
                  {activeSeriesDrawerGroup.serializationStatus === 'completed' ? '已完结' : '连载中'}
                </span>
                <strong>共 {activeSeriesDrawerGroup.totalChapters} 话</strong>
                <span
                  className={`manga-unread-pill ${activeSeriesDrawerGroup.unreadChapters === 0 ? 'all-read' : ''}`}
                >
                  {activeSeriesDrawerGroup.unreadChapters === 0
                    ? '全部已读'
                    : `未读 ${activeSeriesDrawerGroup.unreadChapters} 话`}
                </span>
              </div>
              {activeSeriesDrawerGroup.activeChapter && (
                <Button
                  primary
                  onClick={() => {
                    const targetId = activeSeriesDrawerGroup.activeChapter.id;
                    setSeriesDrawerKey('');
                    openBookReader(targetId);
                  }}
                >
                  <BookOpen size={14} />
                  立即阅读 {activeSeriesDrawerGroup.activeChapter.chapter_label || activeSeriesDrawerGroup.activeChapter.title}
                </Button>
              )}
            </div>

            <div className="manga-toc-list" role="list">
              {activeSeriesDrawerGroup.chapters.map((ch, idx) => {
                const chProg = progressFor(ch);
                const isRead = Boolean(chProg?.completed);
                const inProgress =
                  !isRead && Boolean(chProg && (chProg.currentPage > 1 || chProg.scrollRatio > 0.02));
                const statusBadge = isRead
                  ? '已读完'
                  : inProgress
                    ? ch.reading_mode === 'webtoon' && ch.page_count <= 1
                      ? `条漫 ${Math.round(chProg.scrollRatio * 100)}%`
                      : `读至 ${formatPageNumber(chProg.currentPage)}`
                    : '未读';

                return (
                  <div key={ch.id} className="manga-toc-row" role="listitem">
                    <div className="manga-toc-row-left">
                      <span className="manga-toc-idx">#{String(idx + 1).padStart(2, '0')}</span>
                      <div className="manga-toc-row-title">
                        <div className="row wrap" style={{ gap: '6px' }}>
                          <span className="manga-vol-chip">{ch.chapter_label || `第 ${idx + 1} 话`}</span>
                          <strong>{ch.title}</strong>
                        </div>
                        <small className="muted">
                          {mangaKindLabel(ch.kind)} · 共 {ch.page_count} 页
                          {chProg?.bookmarksCount ? ` · ★ ${chProg.bookmarksCount} 书签` : ''}
                        </small>
                      </div>
                    </div>
                    <div className="manga-toc-row-right">
                      <span
                        className={`manga-serial-badge ${isRead ? 'is-completed' : inProgress ? 'is-ongoing' : 'is-unmarked'}`}
                      >
                        {statusBadge}
                      </span>
                      <Button
                        primary={inProgress || (!isRead && ch.id === activeSeriesDrawerGroup.activeChapter?.id)}
                        className="mini-btn"
                        disabled={!ch.page_count}
                        onClick={() => {
                          setSeriesDrawerKey('');
                          openBookReader(ch.id);
                        }}
                      >
                        <BookOpen size={13} />
                        {inProgress ? '继续阅读' : '阅读'}
                      </Button>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        </Modal>
      )}

      {editorModal && (
        <MangaEditorModal
          mode={editorModal.mode}
          book={editorModal.book || null}
          initial={editorModal.initial || null}
          projects={galleryProjects?.projects || []}
          onClose={() => setEditorModal(null)}
          onSaved={async (savedBook, openImmediately) => {
            setEditorModal(null);
            window.dispatchEvent(new Event('studio:gallery-dirty'));
            await refreshProjects?.();
            await loadBooks();
            setNotice?.(
              editorModal.mode === 'edit'
                ? `已更新《${savedBook.title}》（共 ${savedBook.page_count} 页）`
                : `《${savedBook.title}》已上架至漫画书架（共 ${savedBook.page_count} 页）`,
            );
            if (openImmediately) {
              openBookReader(savedBook.id);
            }
          }}
        />
      )}

      {cbzModalOpen && (
        <CbzImportModal
          projects={galleryProjects?.projects || []}
          onClose={() => setCbzModalOpen(false)}
          onImported={async (importedBook, openImmediately) => {
            setCbzModalOpen(false);
            window.dispatchEvent(new Event('studio:gallery-dirty'));
            await refreshProjects?.();
            await loadBooks();
            setNotice?.(`已导入《${importedBook.title}》（共 ${importedBook.page_count} 页）`);
            if (openImmediately) {
              openBookReader(importedBook.id);
            }
          }}
        />
      )}

      {readingBook && (
        <MangaReader
          key={readingBook.id}
          book={readingBook}
          seriesBooks={readingSeriesBooks}
          onClose={() => {
            setReadingBook(null);
            refreshProgress();
            loadBooks();
          }}
          onSelectBook={nextId => openBookReader(nextId)}
          onPersistSettings={handlePersistReaderSettings}
          onDownloadCbz={handleDownloadCbz}
          onProgressSaved={refreshProgress}
        />
      )}
    </div>
  );
}

export function MangaEditorModal({
  mode = 'create',
  book = null,
  initial = null,
  projects = [],
  onClose,
  onSaved,
}) {
  const seed = book || initial || {};
  const [title, setTitle] = useState(seed.title || '');
  const [kind, setKind] = useState(seed.kind || 'comic');
  const [readingMode, setReadingMode] = useState(
    seed.reading_mode || defaultReadingModeForKind(seed.kind || 'comic'),
  );
  const [chapterLabel, setChapterLabel] = useState(seed.chapter_label || '');
  const [series, setSeries] = useState(seed.series || '');
  const [author, setAuthor] = useState(seed.author || '');
  const [summary, setSummary] = useState(seed.summary || '');
  const [project, setProject] = useState(seed.project || '');
  const [filterProject, setFilterProject] = useState(seed.project || '');
  const [poolOrder, setPoolOrder] = useState(() => (seed.project ? 'asc' : 'desc'));
  const [doublePage, setDoublePage] = useState(Boolean(seed.double_page));
  const [serializationStatus, setSerializationStatus] = useState(() => {
    if (seed.serialization_status !== undefined) return String(seed.serialization_status || '');
    if (seed.publication === 'complete') return 'completed';
    if (seed.publication === 'serial' && mode === 'edit') return 'ongoing';
    return '';
  });
  const [autoSync, setAutoSync] = useState(() =>
    seed.auto_sync !== undefined ? Boolean(seed.auto_sync) : Boolean(seed.auto_managed),
  );
  const [autoSyncTouched, setAutoSyncTouched] = useState(false);
  const [hideInGallery, setHideInGallery] = useState(
    seed.hide_pages_in_gallery !== undefined ? Boolean(seed.hide_pages_in_gallery) : true,
  );
  const [pageIds, setPageIds] = useState(() => {
    if (Array.isArray(book?.pages)) {
      return Array.from(new Set(book.pages.map(p => p?.id).filter(Boolean)));
    }
    return Array.isArray(seed.page_ids) ? Array.from(new Set(seed.page_ids.filter(Boolean))) : [];
  });
  const [coverId, setCoverId] = useState(seed.cover_id || '');
  const [candidatePool, setCandidatePool] = useState(() =>
    Array.isArray(book?.pages) ? book.pages : [],
  );
  const [loadingPool, setLoadingPool] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const cacheRef = useRef(new Map());

  useEffect(() => {
    if (Array.isArray(book?.pages)) {
      for (const p of book.pages) if (p?.id) cacheRef.current.set(p.id, p);
    }
    if (Array.isArray(initial?.seedItems)) {
      for (const p of initial.seedItems) if (p?.id) cacheRef.current.set(p.id, p);
    }
  }, [book, initial]);

  const loadCandidates = useCallback(async (targetProj, sortOrder) => {
    setLoadingPool(true);
    try {
      const qProj = targetProj ? `&project=${enc(targetProj)}` : '';
      const fetchOrder = sortOrder === 'asc' ? 'asc' : 'desc';
      const res = await api(`/api/gallery?media_type=image&order=${fetchOrder}&page=1&limit=200&paginated=true${qProj}`);
      let rows = (Array.isArray(res?.items) ? res.items : list(res)).filter(x => x.media_type !== 'video');
      if (targetProj && res?.has_more && rows.length < MAX_MANGA_PAGES) {
        const res2 = await api(`/api/gallery?media_type=image&order=${fetchOrder}&page=2&limit=200&paginated=true${qProj}`);
        const more = (Array.isArray(res2?.items) ? res2.items : list(res2)).filter(x => x.media_type !== 'video');
        rows = [...rows, ...more];
      }
      if (sortOrder === 'asc') {
        rows = sortMangaPages(rows);
      }
      for (const item of rows) if (item?.id) cacheRef.current.set(item.id, item);
      setCandidatePool(rows);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoadingPool(false);
    }
  }, []);

  useEffect(() => {
    loadCandidates(filterProject, poolOrder);
  }, [filterProject, poolOrder, loadCandidates]);

  useEffect(() => {
    const missing = pageIds.filter(id => !cacheRef.current.has(id));
    if (!missing.length) return;
    let alive = true;
    Promise.all(missing.map(id => api(`/api/gallery/${enc(id)}`).catch(() => null))).then(fetched => {
      if (!alive) return;
      let added = false;
      for (const item of fetched) {
        if (item?.id && item.media_type !== 'video') {
          cacheRef.current.set(item.id, item);
          added = true;
        }
      }
      if (added) setCandidatePool(prev => [...prev]);
    });
    return () => {
      alive = false;
    };
  }, [pageIds]);

  const orderedChecklistItems = useMemo(() => {
    const selectedSet = new Set(pageIds);
    const pinned = pageIds.map(id => cacheRef.current.get(id) || candidatePool.find(x => x.id === id)).filter(Boolean);
    const rest = candidatePool.filter(x => x?.id && !selectedSet.has(x.id));
    return [...pinned, ...rest];
  }, [pageIds, candidatePool]);

  const handleKindChange = nextKind => {
    setKind(nextKind);
    if (mode === 'create') {
      setReadingMode(defaultReadingModeForKind(nextKind));
    }
  };

  const handleLoadWholeProject = () => {
    if (!candidatePool.length) return;
    const ids = candidatePool.slice(0, MAX_MANGA_PAGES).map(x => x.id);
    setPageIds(ids);
    if (!coverId || !ids.includes(coverId)) setCoverId(ids[0] || '');
    if (filterProject && !project) setProject(filterProject);
    if (filterProject && !title.trim()) setTitle(filterProject);
  };

  const submitBook = async openImmediately => {
    const pagesChanged = !book || JSON.stringify(book.page_ids || []) !== JSON.stringify(pageIds);
    const projectChanged = Boolean(book && String(project || '') !== String(book.project || ''));
    if (pagesChanged && !pageIds.length) {
      setError('请至少勾选 1 页图片编入本册');
      return;
    }
    setBusy(true);
    setError('');
    try {
      const publication = serializationStatus === 'completed' ? 'complete' : 'serial';
      const payload = {
        title: title.trim() || project || (kind === 'doujinshi' ? '同人志新刊' : '漫画新章节'),
        kind,
        reading_mode: readingMode,
        chapter_label: chapterLabel.trim(),
        series: series.trim(),
        author: author.trim(),
        summary: summary.trim(),
        project,
        double_page: doublePage,
        hide_pages_in_gallery: hideInGallery,
        serialization_status: serializationStatus,
        publication,
        // Keep auto_sync untouched on metadata-only edits unless explicitly toggled by the user!
        ...(autoSyncTouched ? { auto_sync: autoSync, auto_managed: autoSync } : {}),
        ...(pagesChanged ? { page_ids: pageIds } : {}),
        ...(pagesChanged || book?.cover_id !== coverId
          ? { cover_id: pageIds.includes(coverId) ? coverId : pageIds[0] }
          : {}),
      };
      if (projectChanged && !autoSyncTouched && book?.auto_managed && !project) {
        payload.auto_sync = false;
      }
      const saved =
        mode === 'edit' && book?.id
          ? await patch(`/api/manga/${enc(book.id)}`, payload)
          : await post('/api/manga', payload);
      await onSaved?.(saved, openImmediately);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      wide
      title={mode === 'edit' ? `编辑刊物《${book?.title || ''}》` : '新建漫画章节 / 同人志刊物'}
      onClose={onClose}
    >
      <div className="stack">
        <div className="grid-two">
          <Field label="作品 / 章节标题">
            <input
              value={title}
              onChange={e => setTitle(e.target.value)}
              placeholder="例如：星屑残响 Vol.1 / 第 1 话 深夜机房"
              autoFocus
            />
          </Field>
          <div className="grid-two">
            <Field label="刊物形态">
              <select value={kind} onChange={e => handleKindChange(e.target.value)}>
                {MANGA_KINDS.map(([v, label]) => (
                  <option key={v} value={v}>{label}</option>
                ))}
              </select>
            </Field>
            <Field label="默认阅读模式">
              <select value={readingMode} onChange={e => setReadingMode(e.target.value)}>
                {MANGA_READING_MODES.map(([v, label]) => (
                  <option key={v} value={v}>{label}</option>
                ))}
              </select>
            </Field>
          </div>
        </div>

        <div className="grid-two">
          <div className="grid-two">
            <Field label="卷号 / 话数标签（选填）">
              <input
                value={chapterLabel}
                onChange={e => setChapterLabel(e.target.value)}
                placeholder="如 第1话 / Vol.1 / C107"
              />
            </Field>
            <Field label="所属系列（同系列自动聚合合集与目录）">
              <input
                value={series}
                onChange={e => setSeries(e.target.value)}
                placeholder="如 星屑残响"
              />
            </Field>
          </div>
          <div className="grid-two">
            <Field label="作者 / 同人社团（选填）">
              <input
                value={author}
                onChange={e => setAuthor(e.target.value)}
                placeholder="如 Drawing Studio Circle"
              />
            </Field>
            <Field label="连载状态标记">
              <select
                aria-label="连载状态"
                value={serializationStatus}
                onChange={e => setSerializationStatus(e.target.value)}
              >
                <option value="">未标记</option>
                <option value="ongoing">连载中 (ongoing)</option>
                <option value="completed">已完结 (completed)</option>
              </select>
            </Field>
          </div>
        </div>

        <Field label="关联项目文件夹（选填）">
          <select value={project} onChange={e => setProject(e.target.value)}>
            <option value="">不绑定特定项目</option>
            {projects.map(p => (
              <option key={p.name} value={p.name}>{p.name}（{p.count}）</option>
            ))}
          </select>
        </Field>

        {book && bookWarnings(book) && <div className="book-alert">{bookWarnings(book)}</div>}

        <div className="manga-editor-toggles">
          <label className="manga-check-option">
            <input
              type="checkbox"
              checked={autoSync}
              disabled={!project && !book?.auto_project}
              onChange={e => {
                setAutoSync(e.target.checked);
                setAutoSyncTouched(true);
              }}
            />
            <div>
              <strong>自动追更同步</strong>
              <small className="muted">
                {project || book?.auto_project
                  ? '开启后自动吸纳关联项目新增编号页（仅修改标题/系列/连载状态不会中断自动追更）。'
                  : '先在上方选择关联项目文件夹，即可启用自动追更同步新增页。'}
              </small>
            </div>
          </label>

          <label className="manga-check-option">
            <input
              type="checkbox"
              checked={hideInGallery}
              onChange={e => setHideInGallery(e.target.checked)}
            />
            <div>
              <strong>与「画廊」单图分开展示（推荐）</strong>
              <small className="muted">开启后，本册内的漫画页仅在「漫画 · 同人志」书架中阅读，不再混入单图画廊列表。</small>
            </div>
          </label>

          {readingMode !== 'webtoon' && (
            <label className="manga-check-option">
              <input
                type="checkbox"
                checked={doublePage}
                onChange={e => setDoublePage(e.target.checked)}
              />
              <div>
                <strong>宽屏默认开启双页跨页并排</strong>
                <small className="muted">阅读器内随时可一键切换单页 / 双页及封面独立偏移。</small>
              </div>
            </label>
          )}
        </div>

        <div className="studio-char-card">
          <div className="row between wrap" style={{ gap: '8px' }}>
            <div>
              <h3>页码编排与封面指定（已选 {pageIds.length} 页）</h3>
              <small className="muted">
                已勾选页面置顶按阅读页序排列，可通过右侧上下箭头调整 P01..Pn 顺序。
              </small>
            </div>
            <div className="row wrap" style={{ gap: '6px' }}>
              <select
                aria-label="按项目筛选候选图片"
                value={filterProject}
                onChange={e => {
                  const nextProj = e.target.value;
                  setFilterProject(nextProj);
                  setPoolOrder(nextProj ? 'asc' : 'desc');
                }}
                style={{ height: '34px', padding: '4px 9px', fontSize: '12px', width: 'auto', minWidth: '130px' }}
              >
                <option value="">全部图片素材</option>
                {projects.map(p => (
                  <option key={p.name} value={p.name}>项目：{p.name}（{p.count}）</option>
                ))}
              </select>
              <select
                aria-label="候选图片时间排序"
                value={poolOrder}
                onChange={e => setPoolOrder(e.target.value)}
                style={{ height: '34px', padding: '4px 9px', fontSize: '12px', width: 'auto' }}
              >
                <option value="desc">最新优先</option>
                <option value="asc">智能页序 (P01→Pn)</option>
              </select>
              <Button className="mini-btn" disabled={!candidatePool.length} onClick={handleLoadWholeProject}>
                载入当前列表全部 ({Math.min(MAX_MANGA_PAGES, candidatePool.length)} 页)
              </Button>
              {pageIds.length > 0 && (
                <Button className="mini-btn" onClick={() => setPageIds([])}>
                  清空已选
                </Button>
              )}
            </div>
          </div>

          {pageIds.length > 1 && (
            <Field label="指定书架封面页">
              <select
                value={coverId && pageIds.includes(coverId) ? coverId : pageIds[0]}
                onChange={e => setCoverId(e.target.value)}
              >
                {pageIds.map((pid, idx) => {
                  const asset = cacheRef.current.get(pid);
                  return (
                    <option key={pid} value={pid}>
                      第 {idx + 1} 页{idx === 0 ? '（默认首页封面）' : ''} · {(asset?.params?.prompt || asset?.filename || pid).slice(0, 36)}
                    </option>
                  );
                })}
              </select>
            </Field>
          )}

          {loadingPool && <p className="muted small">正在加载候选图片…</p>}
          <OrderedAssetChecklist
            items={orderedChecklistItems}
            selectedIds={pageIds}
            onChangeIds={setPageIds}
            unitWord="页"
            moveLabelPrefix="页码"
            emptyText="当前筛选下暂无图片素材，请先生成或导入漫画分格 / 页面。"
          />
        </div>

        <ErrorBox error={error} />

        <div className="row between wrap" style={{ gap: '8px' }}>
          <Button onClick={onClose}>取消</Button>
          <div className="row wrap" style={{ gap: '8px' }}>
            <Button disabled={busy || !pageIds.length} onClick={() => submitBook(false)}>
              {busy ? '保存中…' : mode === 'edit' ? '保存修改' : '上架至书架'}
            </Button>
            <Button primary disabled={busy || !pageIds.length} onClick={() => submitBook(true)}>
              <BookOpen size={15} />
              {busy ? '处理中…' : '保存并立即阅读'}
            </Button>
          </div>
        </div>
      </div>
    </Modal>
  );
}

function CbzImportModal({ projects = [], onClose, onImported }) {
  const [file, setFile] = useState(null);
  const [title, setTitle] = useState('');
  const [kind, setKind] = useState('');
  const [readingMode, setReadingMode] = useState('');
  const [project, setProject] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const handleSubmit = async openImmediately => {
    if (!file) {
      setError('请先选择 .cbz 或 .zip 漫画包文件');
      return;
    }
    setBusy(true);
    setError('');
    try {
      const form = new FormData();
      form.append('file', file);
      if (title.trim()) form.append('title', title.trim());
      form.append('kind', kind);
      if (readingMode) form.append('reading_mode', readingMode);
      if (project) form.append('project', project);
      form.append('hide_pages_in_gallery', 'true');
      const created = await api('/api/manga/import-cbz', { method: 'POST', body: form });
      await onImported?.(created, openImmediately);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal title="导入标准 .CBZ / .ZIP 漫画包" onClose={onClose}>
      <div className="stack">
        <p className="muted small">
          自动解析包内 <code>ComicInfo.xml</code> 标题、作者与日漫右翻元数据，按自然页码顺序提取图片并直接上架至「漫画 · 同人志」书架。
        </p>

        <Field label="选择 .cbz 或 .zip 漫画压缩包">
          <input
            type="file"
            accept=".cbz,.zip,application/vnd.comicbook+zip,application/zip"
            onChange={e => setFile(e.target.files?.[0] || null)}
          />
        </Field>

        <Field label="自定义标题（留空则读取 ComicInfo.xml 或文件名）">
          <input
            value={title}
            onChange={e => setTitle(e.target.value)}
            placeholder="选填：自定义刊物标题"
          />
        </Field>

        <div className="grid-two">
          <Field label="刊物分类">
            <select value={kind} onChange={e => setKind(e.target.value)}>
              <option value="">自动识别</option>
              {MANGA_KINDS.map(([v, label]) => (
                <option key={v} value={v}>{label}</option>
              ))}
            </select>
          </Field>
          <Field label="阅读翻页方向">
            <select value={readingMode} onChange={e => setReadingMode(e.target.value)}>
              <option value="">自动识别 (ComicInfo / 默认右翻)</option>
              {MANGA_READING_MODES.map(([v, label]) => (
                <option key={v} value={v}>{label}</option>
              ))}
            </select>
          </Field>
        </div>

        <Field label="归档项目文件夹（选填）">
          <select value={project} onChange={e => setProject(e.target.value)}>
            <option value="">不指定项目文件夹</option>
            {projects.map(p => (
              <option key={p.name} value={p.name}>{p.name}</option>
            ))}
          </select>
        </Field>

        <ErrorBox error={error} />

        <div className="row between wrap" style={{ gap: '8px' }}>
          <Button onClick={onClose}>取消</Button>
          <div className="row wrap" style={{ gap: '8px' }}>
            <Button disabled={busy || !file} onClick={() => handleSubmit(false)}>
              {busy ? '导入中…' : '导入至书架'}
            </Button>
            <Button primary disabled={busy || !file} onClick={() => handleSubmit(true)}>
              <BookOpen size={15} />
              {busy ? '解析导入中…' : '导入并立即阅读'}
            </Button>
          </div>
        </div>
      </div>
    </Modal>
  );
}
