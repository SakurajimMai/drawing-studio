import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { test } from 'node:test';
import {
  buildReaderSpreads,
  chineseNumeralToInt,
  compareChapterOrder,
  computeReaderPageDimensions,
  computeWebtoonColumnWidth,
  extractMangaPageNumber,
  findSpreadIndexForPage,
  formatReadingProgressLabel,
  isCandidateMangaAsset,
  isMangaGalleryItem,
  isMangaNamedProject,
  orderSpreadForDirection,
  readMangaProgressMap,
  resolveKeyNavigation,
  resolvePagedTapZone,
  resolveSwipeNavigation,
  saveMangaReadingProgress,
  sortMangaPages,
} from './mangaUtils.js';
import {
  buildSeriesCollections,
  computeWebtoonProgressState,
  formatVideoSpecMeta,
  normalizeBookmarkEntries,
  parseFallbackDeleteImpactError,
  readRichBookmarksForBook,
  resolveBookSerializationStatus,
  resolveInitialReadingMode,
  saveRichBookmarksForBook,
} from './workbenchHelpers.js';
import { demoApi, resetDemoState } from './demoApi.js';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');

test('buildReaderSpreads handles empty, single-page, cover-alone double-page, and wide 2-page CG spreads', () => {
  assert.deepEqual(buildReaderSpreads([]), []);

  const pages = [
    { id: 'cover', width: 1200, height: 1700 },
    { id: 'p2', width: 1200, height: 1700 },
    { id: 'p3', width: 1200, height: 1700 },
    { id: 'spread-cg', width: 1792, height: 1200 },
    { id: 'p5', width: 1200, height: 1700 },
    { id: 'p6', width: 1200, height: 1700 },
    { id: 'p7', width: 1200, height: 1700 },
  ];

  const single = buildReaderSpreads(pages, { doublePage: false });
  assert.equal(single.length, 7);
  assert.equal(single[0].label, 'P01');
  assert.equal(single[3].isWideSpread, true);

  // Double page with coverAlone=true:
  // [cover], [p2, p3], [spread-cg], [p5, p6], [p7]
  const dblCoverAlone = buildReaderSpreads(pages, { doublePage: true, coverAlone: true });
  assert.equal(dblCoverAlone.length, 5);
  assert.deepEqual(dblCoverAlone[0].pageIndices, [0]);
  assert.equal(dblCoverAlone[0].label, 'P01');
  assert.deepEqual(dblCoverAlone[1].pageIndices, [1, 2]);
  assert.equal(dblCoverAlone[1].label, 'P02–P03');
  assert.deepEqual(dblCoverAlone[2].pageIndices, [3]);
  assert.equal(dblCoverAlone[2].isWideSpread, true);
  assert.deepEqual(dblCoverAlone[3].pageIndices, [4, 5]);
  assert.deepEqual(dblCoverAlone[4].pageIndices, [6]);

  // RTL double-page visual ordering puts earlier story page (P02) on the RIGHT and P03 on the LEFT
  const rtlVisual = orderSpreadForDirection(dblCoverAlone[1].pages, 'rtl');
  assert.deepEqual(rtlVisual.map(p => p.id), ['p3', 'p2']);

  const ltrVisual = orderSpreadForDirection(dblCoverAlone[1].pages, 'ltr');
  assert.deepEqual(ltrVisual.map(p => p.id), ['p2', 'p3']);

  assert.equal(findSpreadIndexForPage(dblCoverAlone, 2), 1);
  assert.equal(findSpreadIndexForPage(dblCoverAlone, 3), 2);
  assert.equal(findSpreadIndexForPage(dblCoverAlone, 99), 4);
});

test('RTL, LTR, and Webtoon tap zones, keyboard navigation, and touch swipe directions behave consistently', () => {
  // RTL: Left = Next, Center = HUD, Right = Prev
  assert.equal(resolvePagedTapZone(0.15, 'rtl'), 'next');
  assert.equal(resolvePagedTapZone(0.5, 'rtl'), 'toggle_hud');
  assert.equal(resolvePagedTapZone(0.85, 'rtl'), 'prev');

  // LTR: Left = Prev, Center = HUD, Right = Next
  assert.equal(resolvePagedTapZone(0.15, 'ltr'), 'prev');
  assert.equal(resolvePagedTapZone(0.5, 'ltr'), 'toggle_hud');
  assert.equal(resolvePagedTapZone(0.85, 'ltr'), 'next');

  // Keyboard shortcuts
  assert.equal(resolveKeyNavigation('ArrowLeft', { readingMode: 'rtl' }), 'next');
  assert.equal(resolveKeyNavigation('ArrowRight', { readingMode: 'rtl' }), 'prev');
  assert.equal(resolveKeyNavigation('ArrowLeft', { readingMode: 'ltr' }), 'prev');
  assert.equal(resolveKeyNavigation('ArrowRight', { readingMode: 'ltr' }), 'next');
  assert.equal(resolveKeyNavigation(' ', { shiftKey: false, readingMode: 'rtl' }), 'next');
  assert.equal(resolveKeyNavigation(' ', { shiftKey: true, readingMode: 'rtl' }), 'prev');
  assert.equal(resolveKeyNavigation('ArrowLeft', { readingMode: 'webtoon' }), null);
  assert.equal(resolveKeyNavigation('Home', { readingMode: 'webtoon' }), 'first');

  // Touch swipes (dx > 0 means dragging finger left->right; dx < 0 means right->left)
  assert.equal(resolveSwipeNavigation(90, 10, 'rtl'), 'next');
  assert.equal(resolveSwipeNavigation(-90, 10, 'rtl'), 'prev');
  assert.equal(resolveSwipeNavigation(90, 10, 'ltr'), 'prev');
  assert.equal(resolveSwipeNavigation(-90, 10, 'ltr'), 'next');
  assert.equal(resolveSwipeNavigation(20, 5, 'rtl'), null, 'Short jitter ignored');
  assert.equal(resolveSwipeNavigation(60, 80, 'rtl'), null, 'Vertical scroll gesture ignored');
  assert.equal(resolveSwipeNavigation(90, 10, 'webtoon'), null, 'Webtoon disables horizontal swipe');
});

test('Reading progress storage clamps bounds, tracks completion, and formats readable status', () => {
  const mem = new Map();
  const fakeStorage = {
    getItem: k => (mem.has(k) ? mem.get(k) : null),
    setItem: (k, v) => mem.set(k, v),
  };

  assert.equal(formatReadingProgressLabel(null, 12), '共 12 页');
  const pMid = saveMangaReadingProgress('book-1', 3, 12, fakeStorage);
  assert.equal(pMid.pageIndex, 3);
  assert.equal(pMid.completed, false);
  assert.equal(formatReadingProgressLabel(pMid, 12), '读至 4 / 12 页');

  const pEnd = saveMangaReadingProgress('book-1', 99, 12, fakeStorage);
  assert.equal(pEnd.pageIndex, 11);
  assert.equal(pEnd.completed, true);
  assert.equal(formatReadingProgressLabel(pEnd, 12), '已读完 · 12 页');

  const reloaded = readMangaProgressMap(fakeStorage);
  assert.equal(reloaded['book-1'].completed, true);
});

test('isMangaGalleryItem & demoApi cleanly separate Artwork Gallery from Manga Bookshelf', async () => {
  resetDemoState('/');

  const composed = { id: 'c1', media_type: 'image', tags: ['漫画拼版'], params: { mode: 'studio_compose' } };
  const normalIllust = { id: 'i1', media_type: 'image', tags: ['MOSS-SFT'], params: { workflow_id: 'moss-sft' } };
  const mossLayout = { id: 'm1', media_type: 'image', tags: ['四格'], params: { prompt: '<layout><box yxyx="0,0,500,500">a</box></layout>' } };

  assert.equal(isMangaGalleryItem(composed), true);
  assert.equal(isMangaGalleryItem(normalIllust), false);
  assert.equal(isMangaGalleryItem(normalIllust, new Set(['i1'])), true);
  assert.equal(isCandidateMangaAsset(mossLayout), true);

  // Separated gallery excludes the 4 showcase Doujinshi pages
  const separated = await demoApi('/api/gallery?exclude_manga=true&paginated=true&page=1&limit=50');
  const allItems = await demoApi('/api/gallery?paginated=true&page=1&limit=50');
  assert.ok(allItems.total > separated.total);
  assert.ok(!separated.items.some(i => i.id.startsWith('demo-doujin-')));

  // Manga bookshelf returns the showcase Doujinshi volume + suggested project discovery
  const shelf = await demoApi('/api/manga');
  assert.equal(shelf.total, 1);
  assert.equal(shelf.items[0].id, 'demo-manga-vol1');
  assert.equal(shelf.items[0].page_count, 4);
  assert.equal(shelf.items[0].reading_mode, 'rtl');

  // Create a new chapter in the same series and verify prev_book / next_book chapter chaining
  const ch2 = await demoApi('/api/manga', {
    method: 'POST',
    body: JSON.stringify({
      title: '星屑残响 Vol.2',
      kind: 'doujinshi',
      series: '星屑残响',
      chapter_label: 'Vol.2',
      page_ids: ['demo-gal-2'],
    }),
  });
  assert.equal(ch2.page_count, 1);

  const vol1Detail = await demoApi('/api/manga/demo-manga-vol1');
  assert.equal(vol1Detail.next_book?.id, ch2.id);

  // Separated gallery now also hides demo-gal-2 because it was packaged into Vol.2
  const separatedAfter = await demoApi('/api/gallery?exclude_manga=true&paginated=true&page=1&limit=50');
  assert.ok(!separatedAfter.items.some(i => i.id === 'demo-gal-2'));

  // Renaming project updates mangaBooks.project too
  await demoApi('/api/gallery/projects/星屑残响同人本', {
    method: 'PATCH',
    body: JSON.stringify({ name: '星屑残响新刊夹' }),
  });
  const renamedVol1 = await demoApi('/api/manga/demo-manga-vol1');
  assert.equal(renamedVol1.project, '星屑残响新刊夹');

  // Deleting all underlying pages of ch2 leaves page_ids=[] (no dead IDs) and metadata PATCH succeeds
  await assert.rejects(demoApi('/api/gallery/batch', {
    method: 'POST',
    body: JSON.stringify({ ids: ['demo-gal-2'], action: 'delete' }),
  }), /Vol.2.*P01/);
  await demoApi('/api/gallery/batch', {
    method: 'POST',
    body: JSON.stringify({ ids: ['demo-gal-2'], action: 'delete', confirm_manga: true }),
  });
  const emptyCh2 = await demoApi(`/api/manga/${ch2.id}`);
  assert.equal(emptyCh2.page_count, 0);
  assert.deepEqual(emptyCh2.page_ids, []);
  assert.equal(emptyCh2.cover_id, '');
  const patchedEmpty = await demoApi(`/api/manga/${ch2.id}`, {
    method: 'PATCH',
    body: JSON.stringify({ favorite: true }),
  });
  assert.equal(patchedEmpty.favorite, true);
  assert.deepEqual(patchedEmpty.missing_slots, [1]);
  resetDemoState('/');
});

test('computeReaderPageDimensions & computeWebtoonColumnWidth scale real layout boxes without clipping or overlap', () => {
  // Single page on 360x640 mobile at 100% and 225% zoom
  const mob1x = computeReaderPageDimensions({
    stageWidth: 360,
    stageHeight: 640,
    naturalWidth: 1200,
    naturalHeight: 1700,
    fitMode: 'contain',
    zoom: 1,
    slotCount: 1,
  });
  assert.equal(mob1x.width, 360);
  assert.equal(mob1x.height, 510);

  const mob225x = computeReaderPageDimensions({
    stageWidth: 360,
    stageHeight: 640,
    naturalWidth: 1200,
    naturalHeight: 1700,
    fitMode: 'contain',
    zoom: 2.25,
    slotCount: 1,
  });
  assert.equal(mob225x.width, 810);
  assert.equal(mob225x.height, 1148);

  // Double-page spread on 1280x860 desktop at 100% and 200% zoom
  const deskDbl1x = computeReaderPageDimensions({
    stageWidth: 1280,
    stageHeight: 860,
    naturalWidth: 1200,
    naturalHeight: 1700,
    fitMode: 'contain',
    zoom: 1,
    slotCount: 2,
  });
  assert.equal(deskDbl1x.width, 607);
  assert.equal(deskDbl1x.height, 860);

  const deskDbl2x = computeReaderPageDimensions({
    stageWidth: 1280,
    stageHeight: 860,
    naturalWidth: 1200,
    naturalHeight: 1700,
    fitMode: 'contain',
    zoom: 2,
    slotCount: 2,
  });
  assert.equal(deskDbl2x.width, 1214);
  assert.equal(deskDbl2x.height, 1720);

  // Webtoon column width scales on both 360px mobile and 1280px desktop
  assert.equal(computeWebtoonColumnWidth(360, 1), 360);
  assert.equal(computeWebtoonColumnWidth(360, 2), 720);
  assert.equal(computeWebtoonColumnWidth(1280, 1), 860);
  assert.equal(computeWebtoonColumnWidth(1280, 2), 1720);
});

test('UI styling guards: buttons prevent vertical CJK character wrapping and Gallery/Tasks/Reader expose responsive layouts', () => {
  const mainJsx = fs.readFileSync(path.join(ROOT, 'web/src/main.jsx'), 'utf8');
  const studioIdx = mainJsx.indexOf('./creative-studio.css');
  const mangaIdx = mainJsx.indexOf('./manga-reader.css');
  assert.ok(studioIdx >= 0 && mangaIdx > studioIdx, 'manga-reader.css must load after creative-studio.css');

  const mangaCss = fs.readFileSync(path.join(ROOT, 'web/src/manga-reader.css'), 'utf8');
  assert.match(mangaCss, /\.button,\s*\.primary\s*\{[\s\S]*?white-space:\s*nowrap;/);
  assert.match(mangaCss, /\.library-mode-switch/);
  assert.match(mangaCss, /\.manga-reader-overlay/);
  assert.match(mangaCss, /\.tasks-filter-bar/);

  const readerJsx = fs.readFileSync(path.join(ROOT, 'web/src/components/MangaReader.jsx'), 'utf8');
  assert.ok(!readerJsx.includes('transform: `scale('), 'MangaReader must not use CSS transform: scale() which clips negative scroll bounds');
  assert.match(readerJsx, /loadedBookId/, 'MangaReader must guard cross-chapter progress effect with synchronous loadedBookId tracking');

  const galleryJsx = fs.readFileSync(path.join(ROOT, 'web/src/pages/Gallery.jsx'), 'utf8');
  assert.match(galleryJsx, /插画与视频/);
  assert.match(galleryJsx, /章节与同人志/);
  assert.match(galleryJsx, /exclude_manga/);

  const tasksJsx = fs.readFileSync(path.join(ROOT, 'web/src/pages/Tasks.jsx'), 'utf8');
  assert.match(tasksJsx, /tasks-filter-bar/);
});

test('sortMangaPages, Chinese numeral chapter ordering, and explicit params.page separation handle reverse-timestamp imports', () => {
  assert.equal(chineseNumeralToInt('一'), 1);
  assert.equal(chineseNumeralToInt('二'), 2);
  assert.equal(chineseNumeralToInt('三'), 3);
  assert.equal(chineseNumeralToInt('十'), 10);
  assert.equal(chineseNumeralToInt('十二'), 12);
  assert.equal(chineseNumeralToInt('二十四'), 24);

  // Reverse-timestamp pages (Page 32 imported earliest, Page 1 imported latest) must sort P01 -> P32
  const reversedPages = [
    { id: 'back', created_at: '2026-12-26T03:48:44Z', params: { page: 32, title: '同人志 · 第14话 · 第2页', prompt: '《测试》全彩同人志 第32页' } },
    { id: 'mid', created_at: '2026-12-26T03:51:49Z', params: { page: 7, title: '同人志 · 第3话 · 第1页', prompt: '《测试》全彩同人志 第7页' } },
    { id: 'cover', created_at: '2026-12-26T03:52:20Z', params: { page: 1, title: '同人志 · 封面', prompt: '《测试》全彩同人志 第1页' } },
  ];
  assert.equal(extractMangaPageNumber(reversedPages[1]), 7);
  assert.deepEqual(sortMangaPages(reversedPages).map(p => p.id), ['cover', 'mid', 'back']);

  // Prompt-only page numbers without params.page
  const promptNumbered = [
    { id: 'p3', created_at: '2026-12-26T08:07:16Z', params: { prompt: '《长篇漫画》第一幕 第24页' } },
    { id: 'p1', created_at: '2026-12-26T08:08:12Z', params: { prompt: '《长篇漫画》第一幕 第1页' } },
    { id: 'p2', created_at: '2026-12-26T08:08:09Z', params: { prompt: '《长篇漫画》第一幕 第2页' } },
  ];
  assert.deepEqual(sortMangaPages(promptNumbered).map(p => p.id), ['p1', 'p2', 'p3']);

  // Explicit params.page items are classified as manga, while hide_pages_in_gallery=false (visibleBookIds) overrides
  assert.equal(isMangaGalleryItem(reversedPages[2]), true);
  assert.equal(isMangaGalleryItem(reversedPages[2], new Set(), new Set(['cover'])), false);
  assert.equal(isMangaNamedProject('少妇故事·第一幕'), true);
  assert.equal(isMangaNamedProject('人物立绘合集'), false);

  // Chinese numeral chapter sorting (Unicode '三' < '二', but numeric order must be 第一幕 < 第二幕 < 第三幕 < 第十幕)
  const chapters = [
    { id: 'c10', chapter_label: '第十幕', created_at: '2026-12-26T01:00:00Z' },
    { id: 'c3', chapter_label: '第三幕', created_at: '2026-12-26T02:00:00Z' },
    { id: 'c2', chapter_label: '第二幕', created_at: '2026-12-26T03:00:00Z' },
    { id: 'c1', chapter_label: '第一幕', created_at: '2026-12-26T04:00:00Z' },
  ];
  assert.deepEqual([...chapters].sort(compareChapterOrder).map(c => c.id), ['c1', 'c2', 'c3', 'c10']);
});

test('Single-image long webtoons only mark completed when scroll_ratio >= 0.9, never at initial open', () => {
  assert.equal(resolveInitialReadingMode({ kind: 'webtoon', reading_mode: 'rtl' }), 'webtoon');
  assert.equal(resolveInitialReadingMode({ kind: 'comic', reading_direction: 'ttb' }), 'webtoon');
  assert.equal(resolveInitialReadingMode({ kind: 'doujinshi', reading_mode: 'rtl' }), 'rtl');

  // Initial open at scrollTop=0 (or before tall image dimensions expand scrollHeight) must stay completed=false
  const onOpenUnloaded = computeWebtoonProgressState({
    pageIndex: 0,
    totalPages: 1,
    pageOffset: 0,
    scrollTop: 0,
    scrollHeight: 800,
    clientHeight: 800,
  });
  assert.equal(onOpenUnloaded.scrollRatio, 0);
  assert.equal(onOpenUnloaded.completed, false);

  const midScroll = computeWebtoonProgressState({
    pageIndex: 0,
    totalPages: 1,
    scrollTop: 2200,
    scrollHeight: 5800,
    clientHeight: 800,
  });
  assert.equal(midScroll.scrollRatio, 0.44);
  assert.equal(midScroll.completed, false);

  const nearEnd = computeWebtoonProgressState({
    pageIndex: 0,
    totalPages: 1,
    scrollTop: 4600,
    scrollHeight: 5800,
    clientHeight: 800,
  });
  assert.equal(nearEnd.scrollRatio, 0.92);
  assert.equal(nearEnd.completed, true);
});

test('Rich bookmarks, series collections, metadata-only auto_sync preservation, and delete-impact preflight work end-to-end', async () => {
  resetDemoState('/');
  const mem = new Map();
  const fakeStorage = {
    getItem: k => (mem.has(k) ? mem.get(k) : null),
    setItem: (k, v) => mem.set(k, v),
  };

  // Rich bookmarks localStorage + remote newest-wins resolution
  const pages = [{ id: 'demo-doujin-1' }, { id: 'demo-doujin-2' }, { id: 'demo-doujin-3' }, { id: 'demo-doujin-4' }];
  const savedLocal = saveRichBookmarksForBook(
    'demo-manga-vol1',
    [{ page: 3, scroll_ratio: 0.42, label: '跨页高燃分镜' }, 'demo-doujin-1'],
    fakeStorage,
    pages,
  );
  assert.equal(savedLocal.length, 2);
  assert.equal(savedLocal[0].page, 1);
  assert.equal(savedLocal[1].page, 3);
  assert.equal(savedLocal[1].label, '跨页高燃分镜');

  const syncedProg = await demoApi('/api/manga/books/demo-manga-vol1/progress', {
    method: 'PUT',
    body: JSON.stringify({
      pageId: 'demo-doujin-3',
      current_page: 3,
      total_pages: 4,
      scroll_ratio: 0.5,
      completed: false,
      updatedAt: Date.now() + 5000,
      bookmarks: [{ page: 2, scroll_ratio: 0.25, label: '伏笔回收', created_at: '2026-12-27T01:00:00Z' }],
    }),
  });
  assert.equal(syncedProg.current_page, 3);
  assert.equal(syncedProg.bookmarks.length, 1);
  assert.equal(syncedProg.bookmarks[0].label, '伏笔回收');

  const hydratedAfterProg = await demoApi('/api/manga/demo-manga-vol1');
  const resolvedBms = readRichBookmarksForBook(hydratedAfterProg, fakeStorage);
  assert.equal(resolvedBms.length, 1);
  assert.equal(resolvedBms[0].page, 2);
  assert.equal(resolvedBms[0].label, '伏笔回收');

  // Create auto_sync chapter 2 and verify metadata-only PATCH keeps auto_sync=true
  const ch2 = await demoApi('/api/manga', {
    method: 'POST',
    body: JSON.stringify({
      title: '星屑残响 第2话',
      kind: 'doujinshi',
      series: '星屑残响',
      chapter_label: '第2话',
      project: '星屑残响同人本',
      serialization_status: 'ongoing',
      auto_sync: true,
      page_ids: ['demo-gal-2'],
    }),
  });
  assert.equal(ch2.auto_sync, true);
  assert.equal(ch2.serialization_status, 'ongoing');

  const metaEdited = await demoApi(`/api/manga/${ch2.id}`, {
    method: 'PATCH',
    body: JSON.stringify({
      title: '星屑残响 第2话（精修版）',
      serialization_status: 'completed',
    }),
  });
  assert.equal(metaEdited.auto_sync, true, 'Metadata-only edit must not disable auto_sync');
  assert.equal(metaEdited.serialization_status, 'completed');
  assert.equal(resolveBookSerializationStatus(metaEdited), 'completed');

  // Series collection grouping orders chapters and counts unread chapters accurately
  const shelf = await demoApi('/api/manga');
  const groups = buildSeriesCollections(shelf.items, b => (b.id === 'demo-manga-vol1' ? { completed: true } : null));
  const mainSeries = groups.find(g => g.name === '星屑残响');
  assert.ok(mainSeries);
  assert.equal(mainSeries.totalChapters, 2);
  assert.equal(mainSeries.unreadChapters, 1);
  assert.equal(mainSeries.serializationStatus, 'completed');

  // Structured Gallery Delete Impact Preflight
  const impact = await demoApi('/api/gallery/delete-impact', {
    method: 'POST',
    body: JSON.stringify({ ids: ['demo-doujin-p1', 'demo-gal-2'] }),
  });
  assert.equal(impact.affected, true);
  assert.equal(impact.books.length, 2);
  const vol1Impact = impact.books.find(b => b.id === 'demo-manga-vol1');
  assert.deepEqual(vol1Impact.slots, ['P02']);

  const safeImpact = await demoApi('/api/gallery/delete-impact', {
    method: 'POST',
    body: JSON.stringify({ ids: ['non-existent-id'] }),
  });
  assert.equal(safeImpact.affected, false);
  assert.deepEqual(safeImpact.books, []);

  // Fallback 409 parser & video spec formatter
  const fallbackParsed = parseFallbackDeleteImpactError('删除会造成以下刊物缺页：\n《星屑残响 Vol.1》P02、P04');
  assert.equal(fallbackParsed?.affected, true);
  assert.deepEqual(fallbackParsed?.books[0].slots, ['P02', 'P04']);
  assert.equal(formatVideoSpecMeta({ width: 1280, height: 720, duration: 5, params: { fps: 24 } }), '1280×720 · 24fps · 5.0s');

  // Workbench UX wiring assertions
  const mainJsx = fs.readFileSync(path.join(ROOT, 'web/src/main.jsx'), 'utf8');
  assert.ok(
    mainJsx.indexOf('./workbench-ux.css') > mainJsx.indexOf('./manga-reader.css'),
    'workbench-ux.css must load right after manga-reader.css',
  );
  const drawJsx = fs.readFileSync(path.join(ROOT, 'web/src/pages/Draw.jsx'), 'utf8');
  assert.match(drawJsx, /tasks=\{tasks\}/);
  assert.match(drawJsx, /DrawRecentStrip/);

  const galleryJsx = fs.readFileSync(path.join(ROOT, 'web/src/pages/Gallery.jsx'), 'utf8');
  assert.match(galleryJsx, /\/api\/gallery\/delete-impact/);
  assert.match(galleryJsx, /确认删除并保留缺页标记/);

  const oauthJsx = fs.readFileSync(path.join(ROOT, 'web/src/components/OAuthPanel.jsx'), 'utf8');
  assert.match(oauthJsx, /当前为远程访问环境 · 智能授权引导/);
  assert.match(oauthJsx, /从剪贴板一键读取并完成绑定/);

  resetDemoState('/');
});
