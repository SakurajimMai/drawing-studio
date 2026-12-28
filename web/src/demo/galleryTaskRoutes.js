import { makeDemoArtworkSvg } from '../demoData.js';
import { UNASSIGNED_PROJECT } from '../galleryPagination.js';
import {
  MAX_MANGA_PAGES,
  compareChapterOrder,
  defaultReadingModeForKind,
  isCandidateMangaAsset,
  isMangaGalleryItem,
  isMangaNamedProject,
  sortMangaPages,
} from '../mangaUtils.js';
import { isVideoTask, taskTypeBadge } from '../taskData.js';

function buildDemoGalleryItem({
  id,
  filename,
  project = '',
  media_type = 'image',
  width = 896,
  height = 1280,
  duration = null,
  favorite = false,
  parent_id = null,
  tags = [],
  params = {},
  svgOpts = {},
  media_url = null,
  offsetMinutes = 0,
}) {
  const thumb = makeDemoArtworkSvg({ width, height, ...svgOpts });
  return {
    id,
    filename,
    project,
    album: project,
    media_type,
    width,
    height,
    duration,
    favorite,
    parent_id,
    tags,
    archive_status: 'saved',
    local_cached: true,
    created_at: new Date(Date.now() - offsetMinutes * 60000).toISOString(),
    url: media_url || thumb,
    preview_url: thumb,
    thumbnail_url: thumb,
    ...(media_url ? { media_url } : {}),
    params: { ...params, project },
  };
}

function projectSummaries(state) {
  const counts = new Map();
  const galCounts = new Map();
  let unassigned = 0;
  let galUnassigned = 0;
  let galTotal = 0;
  const hiddenIds = new Set(
    (state.mangaBooks || [])
      .filter(b => b.hide_pages_in_gallery !== false)
      .flatMap(b => b.page_ids || []),
  );
  const visibleIds = new Set(
    (state.mangaBooks || [])
      .filter(b => b.hide_pages_in_gallery === false)
      .flatMap(b => b.page_ids || [])
      .filter(id => !hiddenIds.has(id)),
  );
  for (const name of state.customProjects) counts.set(name, 0);
  for (const item of state.gallery) {
    const p = (item.project || '').trim();
    if (!p) unassigned += 1;
    else counts.set(p, (counts.get(p) || 0) + 1);

    if (!isMangaGalleryItem(item, hiddenIds, visibleIds)) {
      galTotal += 1;
      if (!p) galUnassigned += 1;
      else galCounts.set(p, (galCounts.get(p) || 0) + 1);
    }
  }
  const projects = Array.from(counts.entries())
    .sort((a, b) => a[0].localeCompare(b[0], 'zh-CN'))
    .map(([name, count]) => ({ name, count }));
  const galProjects = projects
    .filter(p => galCounts.has(p.name) || p.count === 0)
    .map(p => ({ name: p.name, count: galCounts.get(p.name) || 0 }));
  return {
    projects,
    total: state.gallery.length,
    unassigned_count: unassigned,
    gallery_only: {
      projects: galProjects,
      total: galTotal,
      unassigned_count: galUnassigned,
    },
  };
}

function buildTasksPage(state, searchParams, clone) {
  const page = Math.max(1, Number(searchParams.get('page')) || 1);
  const limit = Math.max(1, Math.min(100, Number(searchParams.get('limit')) || 20));
  const statusFilter = searchParams.get('status') || '';
  const kindFilter = searchParams.get('kind') || '';
  const modelFilter = searchParams.get('model') || '';
  const dateFilter = searchParams.get('date') || '';
  const includeActive = searchParams.get('include_active') === 'true';

  const terminal = new Set(['completed', 'failed', 'cancelled', 'interrupted', 'error']);
  const activeItems = state.tasks.filter(t => !terminal.has(t.status));
  const filtered = state.tasks.filter(t => {
    if (statusFilter === 'active' && terminal.has(t.status)) return false;
    if (statusFilter && statusFilter !== 'active' && t.status !== statusFilter) return false;
    if (kindFilter) {
      const b = taskTypeBadge(t);
      if (kindFilter === 'video' && b.kind !== 'video') return false;
      if (kindFilter === 'image' && !['image', 'img2img', 'inpaint', 'hires'].includes(b.kind)) return false;
      if (kindFilter === 'refine' && !['video_refine', 'image_refine'].includes(b.kind)) return false;
    }
    if (modelFilter && t.params?.model !== modelFilter) return false;
    if (dateFilter && !(t.finished_at || t.created_at || '').startsWith(dateFilter)) return false;
    return true;
  });

  const total = filtered.length;
  const totalPages = Math.max(1, Math.ceil(total / limit));
  const clampedPage = Math.min(page, totalPages);
  const offset = (clampedPage - 1) * limit;
  const completedCount = state.tasks.filter(t => t.status === 'completed').length;
  const failedCount = state.tasks.filter(t => ['failed', 'error', 'interrupted'].includes(t.status)).length;
  const totalCu = state.tasks.reduce((sum, t) => sum + (Number(t.cu_cost) || 0), 0);
  const models = Array.from(new Set(state.tasks.map(t => t.params?.model).filter(Boolean)));

  return {
    items: clone(filtered.slice(offset, offset + limit)),
    ...(includeActive ? { active_items: clone(activeItems) } : {}),
    total,
    page: clampedPage,
    limit,
    total_pages: totalPages,
    has_more: clampedPage < totalPages,
    stats: { active: activeItems.length, completed: completedCount, failed: failedCount, total_cu: Number(totalCu.toFixed(2)), has_cu: true },
    models,
  };
}

function buildGalleryPage(state, searchParams, clone) {
  const page = Math.max(1, Number(searchParams.get('page')) || 1);
  const limit = Math.max(1, Math.min(200, Number(searchParams.get('limit')) || 36));
  const q = (searchParams.get('q') || '').trim().toLowerCase();
  const favorite = searchParams.get('favorite') === 'true';
  const project = searchParams.get('project') || '';
  const mediaType = searchParams.get('media_type') || '';
  const model = (searchParams.get('model') || '').trim().toLowerCase();
  const lora = (searchParams.get('lora') || '').trim().toLowerCase();
  const date = searchParams.get('date') || '';
  const tag = (searchParams.get('tag') || '').trim().toLowerCase();
  const order = searchParams.get('order') === 'asc' ? 'asc' : 'desc';
  const excludeManga = searchParams.get('exclude_manga') === 'true';
  const hiddenBookIds = excludeManga
    ? new Set(
        (state.mangaBooks || [])
          .filter(b => b.hide_pages_in_gallery !== false)
          .flatMap(b => b.page_ids || []),
      )
    : null;
  const visibleBookIds = excludeManga
    ? new Set(
        (state.mangaBooks || [])
          .filter(b => b.hide_pages_in_gallery === false)
          .flatMap(b => b.page_ids || [])
          .filter(id => !hiddenBookIds.has(id)),
      )
    : null;

  const filtered = state.gallery.filter(item => {
    if (excludeManga && isMangaGalleryItem(item, hiddenBookIds, visibleBookIds)) return false;
    if (favorite && !item.favorite) return false;
    if (project === UNASSIGNED_PROJECT && (item.project || '').trim() !== '') return false;
    if (project && project !== UNASSIGNED_PROJECT && item.project !== project) return false;
    if (mediaType && item.media_type !== mediaType) return false;
    if (model && !String(item.params?.model || '').toLowerCase().includes(model)) return false;
    if (lora && !(item.params?.loras || []).some(l => JSON.stringify(l).toLowerCase().includes(lora))) return false;
    if (date && !String(item.created_at || '').startsWith(date)) return false;
    if (tag && !(item.tags || []).some(t => String(t).toLowerCase().includes(tag))) return false;
    if (q && !JSON.stringify(item).toLowerCase().includes(q)) return false;
    return true;
  });

  filtered.sort((a, b) => {
    const cmp = String(a.created_at || '').localeCompare(String(b.created_at || ''));
    return order === 'asc' ? cmp : -cmp;
  });

  const total = filtered.length;
  const totalPages = Math.max(1, Math.ceil(total / limit));
  const clampedPage = Math.min(page, totalPages);
  const offset = (clampedPage - 1) * limit;

  return {
    items: clone(filtered.slice(offset, offset + limit)),
    total,
    page: clampedPage,
    limit,
    total_pages: totalPages,
    has_more: clampedPage < totalPages,
  };
}

function scheduleTaskProgress(state, timers, clone, dispatchBrowserEvent, taskId) {
  const schedule = (delay, fn) => {
    const id = setTimeout(() => { timers.delete(id); fn(); }, delay);
    timers.add(id);
  };

  schedule(450, () => {
    const t = state.tasks.find(x => x.id === taskId);
    if (!t || t.status === 'cancelled') return;
    t.status = 'running';
    t.stage = 'running';
    const maxSteps = Number(t.params?.steps) || 28;
    t.progress = { value: Math.max(1, Math.round(maxSteps * 0.25)), max: maxSteps };
    dispatchBrowserEvent('studio:task-event', clone(t));
  });

  schedule(950, () => {
    const t = state.tasks.find(x => x.id === taskId);
    if (!t || t.status === 'cancelled') return;
    const maxSteps = Number(t.params?.steps) || 28;
    t.progress = { value: Math.max(1, Math.round(maxSteps * 0.68)), max: maxSteps };
    dispatchBrowserEvent('studio:task-event', clone(t));
  });

  schedule(1550, () => {
    const t = state.tasks.find(x => x.id === taskId);
    if (!t || t.status === 'cancelled') return;
    t.stage = 'archiving';
    const maxSteps = Number(t.params?.steps) || 28;
    t.progress = { value: maxSteps, max: maxSteps };
    dispatchBrowserEvent('studio:task-event', clone(t));
  });

  schedule(2200, () => {
    const t = state.tasks.find(x => x.id === taskId);
    if (!t || t.status === 'cancelled') return;
    const n = ++state.seq;
    const isVid = isVideoTask(t);
    const w = Number(t.params?.width) || (isVid ? 1280 : 896);
    const h = Number(t.params?.height) || (isVid ? 736 : 1280);
    const proj = (t.params?.project || '').trim();
    if (proj && !state.customProjects.includes(proj)) state.customProjects.push(proj);

    const thumb = makeDemoArtworkSvg({
      title: String(t.params?.prompt || 'Demo 生成作品').slice(0, 26) || 'Demo 生成作品',
      subtitle: `${t.params?.workflow_id || t.params?.model || 'Drawing Studio'} · ${w}×${h}`,
      badge: isVid ? 'DEMO VIDEO' : 'DEMO OUTPUT',
      width: w,
      height: h,
      palette: isVid ? 'arctic' : n % 2 === 0 ? 'emerald' : 'courtyard',
      style: isVid ? 'video' : 'poster',
    });

    const newItem = {
      id: `demo-gal-${n}`,
      filename: `demo_${n}.${isVid ? 'mp4' : 'png'}`,
      project: proj,
      album: proj,
      media_type: isVid ? 'video' : 'image',
      width: w,
      height: h,
      duration: isVid ? 3.0 : null,
      favorite: false,
      parent_id: null,
      tags: ['Demo生成', isVid ? '视频' : '图片'],
      archive_status: 'saved',
      local_cached: true,
      created_at: new Date().toISOString(),
      url: isVid ? `${state.baseUrl}demo/h3-sample.mp4` : thumb,
      preview_url: thumb,
      thumbnail_url: thumb,
      ...(isVid ? { media_url: `${state.baseUrl}demo/h3-sample.mp4` } : {}),
      params: clone(t.params),
    };

    state.gallery.unshift(newItem);
    state.runtime.queue_count = Math.max(0, state.runtime.queue_count - 1);
    t.status = 'completed';
    t.stage = 'completed';
    t.finished_at = new Date().toISOString();
    t.sync_seconds = 0;
    t.gen_seconds = isVid ? 18.6 : 12.4;
    t.duration_seconds = t.gen_seconds;
    t.cu_cost = isVid ? 0.05 : 0.02;
    state.runtime.quota.balance = Number(Math.max(0, state.runtime.quota.balance - t.cu_cost).toFixed(2));
    t.cu_balance_end = state.runtime.quota.balance;
    t.results = [clone(newItem)];

    dispatchBrowserEvent('studio:task-event', clone(t));
    dispatchBrowserEvent('studio:gallery-dirty');
    dispatchBrowserEvent('studio:gallery-changed');
  });
}

export function registerGalleryAndTaskDemoRoutes(router) {
  router.register('GET', '/api/presets', ({ state, clone }) => clone(state.presets));
  router.register('POST', '/api/presets', ({ state, body, clone }) => {
    const next = { id: `preset-${++state.seq}`, name: body.name || '自定义预设', params: clone(body.params || {}) };
    state.presets.unshift(next);
    return clone(next);
  });
  router.register('DELETE', '/api/presets/:id', ({ state, params }) => {
    state.presets = state.presets.filter(p => p.id !== params.id);
    return { ok: true };
  });

  router.register('GET', '/api/tasks', ({ state, search, clone }) => buildTasksPage(state, search, clone));
  router.register('POST', '/api/tasks', ({ state, timers, clone, dispatchBrowserEvent, body }) => {
    const n = ++state.seq;
    const id = `demo-task-${n}`;
    const isVid = isVideoTask({ params: body });
    const task = {
      id,
      status: 'queued',
      stage: 'queued',
      gpu: state.runtime.gpu || 'G4',
      actual_gpu: state.runtime.actual_gpu || 'NVIDIA G4 (96 GB)',
      created_at: new Date().toISOString(),
      finished_at: null,
      sync_seconds: 0,
      gen_seconds: null,
      duration_seconds: null,
      cu_cost: isVid ? 0.05 : 0.02,
      progress: { value: 0, max: Number(body.steps) || 28 },
      params: clone({ ...body, seed: body.seed === -1 || body.seed == null ? 100000 + n : body.seed }),
      results: [],
    };
    state.tasks.unshift(task);
    state.runtime.queue_count += 1;
    scheduleTaskProgress(state, timers, clone, dispatchBrowserEvent, id);
    return clone(task);
  });
  router.register('POST', '/api/tasks/:id/cancel', ({ state, params, clone, dispatchBrowserEvent }) => {
    const task = state.tasks.find(t => t.id === params.id);
    if (!task) throw new Error(`找不到任务 ${params.id}`);
    task.status = 'cancelled';
    task.stage = 'cancelled';
    task.finished_at = new Date().toISOString();
    state.runtime.queue_count = Math.max(0, state.runtime.queue_count - 1);
    dispatchBrowserEvent('studio:task-event', clone(task));
    return clone(task);
  });
  router.register('GET', '/api/tasks/:id', ({ state, params, clone }) => {
    const task = state.tasks.find(t => t.id === params.id);
    if (!task) throw new Error(`找不到任务 ${params.id}`);
    return clone(task);
  });

  router.register('GET', '/api/gallery/projects', ({ state }) => projectSummaries(state));
  router.register('POST', '/api/gallery/projects', ({ state, body }) => {
    const clean = String(body.name || '').trim();
    if (clean && !state.customProjects.includes(clean)) state.customProjects.push(clean);
    return projectSummaries(state);
  });
  router.register('PATCH', '/api/gallery/projects/:projectName', ({ state, params, body }) => {
    const proj = params.projectName;
    const nextName = String(body.name || '').trim();
    if (!nextName) throw new Error('项目名称不能为空');
    state.customProjects = state.customProjects.map(p => (p === proj ? nextName : p));
    if (!state.customProjects.includes(nextName)) state.customProjects.push(nextName);
    for (const item of state.gallery) if (item.project === proj) { item.project = nextName; item.album = nextName; }
    for (const book of state.mangaBooks || []) if (book.project === proj) { book.project = nextName; }
    return projectSummaries(state);
  });
  router.register('DELETE', '/api/gallery/projects/:projectName', ({ state, params }) => {
    const proj = params.projectName;
    state.customProjects = state.customProjects.filter(p => p !== proj);
    for (const item of state.gallery) if (item.project === proj) { item.project = ''; item.album = ''; }
    for (const book of state.mangaBooks || []) if (book.project === proj) { book.project = ''; }
    return { ok: true };
  });

  router.register('GET', '/api/gallery', ({ state, search, clone }) => buildGalleryPage(state, search, clone));
  router.register('POST', '/api/gallery/prune-local', () => ({ ok: true, pruned: 2, freed_bytes: 18432000 }));
  router.register('POST', '/api/gallery/sync', ({ state }) => ({ ok: true, projects_found: state.customProjects.length, added: 0, moved: 0 }));
  const computeDeleteImpact = (state, ids) => {
    const idSet = new Set((Array.isArray(ids) ? ids : []).map(String));
    const books = [];
    for (const book of state.mangaBooks || []) {
      const slots = (book.page_ids || []).flatMap((id, i) =>
        idSet.has(String(id)) ? ['P' + String(i + 1).padStart(2, '0')] : [],
      );
      if (slots.length) {
        books.push({
          id: book.id,
          title: book.title || '未命名刊物',
          series: book.series || '',
          chapter_label: book.chapter_label || '',
          slots,
        });
      }
    }
    return { affected: books.length > 0, books };
  };
  const guardPages = (state, ids) => {
    const impact = computeDeleteImpact(state, ids);
    if (impact.affected) {
      const lines = impact.books.map(b => `《${b.title}》${b.slots.join('、')}`);
      throw new Error('删除会造成以下刊物缺页：\n' + lines.join('\n'));
    }
  };
  router.register('POST', '/api/gallery/delete-impact', ({ state, body }) =>
    computeDeleteImpact(state, body?.ids),
  );
  router.register('POST', '/api/gallery/batch', ({ state, body }) => {
    const ids = Array.isArray(body.ids) ? body.ids : [];
    if (body.action === 'delete' && body.confirm_manga !== true) guardPages(state, ids);
    if (body.action === 'delete') state.gallery = state.gallery.filter(i => !ids.includes(i.id));
    else if (body.action === 'favorite') for (const i of state.gallery) if (ids.includes(i.id)) i.favorite = Boolean(body.value);
    else if (body.action === 'project' || body.action === 'album') {
      const p = String(body.value || '').trim();
      if (p && !state.customProjects.includes(p)) state.customProjects.push(p);
      for (const i of state.gallery) if (ids.includes(i.id)) { i.project = p; i.album = p; }
    } else if (body.action === 'tags') {
      const tags = Array.isArray(body.value) ? body.value : [];
      for (const i of state.gallery) if (ids.includes(i.id)) i.tags = Array.from(new Set([...(i.tags || []), ...tags]));
    }
    return { ok: true, updated: ids.length };
  });
  router.register('POST', '/api/gallery/concat', ({ state, body, clone }) => {
    const proj = String(body.project || '视频镜头').trim();
    if (proj && !state.customProjects.includes(proj)) state.customProjects.push(proj);
    const created = buildDemoGalleryItem({
      id: `demo-gal-${++state.seq}`,
      filename: `h3_concat_${state.seq}.mp4`,
      project: proj,
      media_type: 'video',
      width: 720,
      height: 400,
      duration: 3.0,
      media_url: `${state.baseUrl}demo/h3-sample.mp4`,
      tags: ['MiniMax-H3', '无痕拼接', ...(body.clips ? ['短剧成片'] : [])],
      svgOpts: { title: 'MiniMax H3 无痕拼接成片', subtitle: 'Demo 视频合成样片 · 720×400', badge: 'CONCAT MP4', palette: 'arctic', style: 'video' },
      params: { workflow_id: 'h3-fl2va-continue-8step-int8', width: 720, height: 400, steps: 8 },
    });
    state.gallery.unshift(created);
    return clone(created);
  });
  router.register('POST', '/api/gallery/import', ({ state, options, clone }) => {
    const proj = String(options?.body?.get?.('project') || '').trim();
    if (proj && !state.customProjects.includes(proj)) state.customProjects.push(proj);
    const imported = buildDemoGalleryItem({
      id: `demo-gal-${++state.seq}`,
      filename: options?.body?.get?.('file')?.name || `imported_${state.seq}.png`,
      project: proj,
      tags: ['导入作品'],
      svgOpts: { title: '用户导入参考作品', subtitle: 'Demo 本地上传模拟归档', badge: 'IMPORTED', palette: 'emerald', style: 'poster' },
    });
    state.gallery.unshift(imported);
    return clone(imported);
  });
  router.register('POST', '/api/gallery/:id/archive', ({ state, params, clone }) => {
    const item = state.gallery.find(i => i.id === params.id);
    if (!item) throw new Error(`找不到作品 ${params.id}`);
    item.archive_status = 'saved';
    return clone(item);
  });
  router.register('POST', '/api/gallery/:id/extract-frame', ({ state, params }) => {
    const item = state.gallery.find(i => i.id === params.id);
    if (!item) throw new Error(`找不到作品 ${params.id}`);
    const thumb = makeDemoArtworkSvg({ title: '提取尾帧 · 路线 A 首帧', subtitle: `源视频 ${item.filename}`, badge: 'LAST FRAME', width: item.width, height: item.height, palette: 'twilight', style: 'courtyard' });
    return { path: thumb, url: thumb };
  });
  router.register('PATCH', '/api/gallery/:id', ({ state, params, body, clone }) => {
    const item = state.gallery.find(i => i.id === params.id);
    if (!item) throw new Error(`找不到作品 ${params.id}`);
    Object.assign(item, body);
    if ('project' in body) {
      const clean = String(body.project || '').trim();
      item.project = clean;
      item.album = clean;
      if (clean && !state.customProjects.includes(clean)) state.customProjects.push(clean);
    }
    return clone(item);
  });
  router.register('DELETE', '/api/gallery/:id', ({ state, params, search }) => {
    if (search.get('confirm_manga') !== 'true') guardPages(state, [params.id]);
    if (!state.gallery.some(i => i.id === params.id)) throw new Error(`找不到作品 ${params.id}`);
    state.gallery = state.gallery.filter(i => i.id !== params.id);
    return { ok: true };
  });
  router.register('GET', '/api/gallery/:id', ({ state, params, clone }) => {
    const item = state.gallery.find(i => i.id === params.id);
    if (!item) throw new Error(`找不到作品 ${params.id}`);
    return {
      ...clone(item),
      related: clone(state.gallery.filter(r => r.id !== item.id && (r.parent_id === item.id || r.id === item.parent_id || (item.parent_id && r.parent_id === item.parent_id)))),
    };
  });
  router.register('POST', '/api/uploads', ({ state, options }) => {
    const name = options?.body?.get?.('file')?.name || `upload_${++state.seq}.png`;
    const thumb = makeDemoArtworkSvg({ title: name, subtitle: 'Demo 参考图 / 蒙版输入', badge: 'UPLOAD', width: 896, height: 1152, palette: 'amber', style: 'poster' });
    return { path: thumb, filename: name, url: thumb };
  });

  const hydrateDemoBook = (book, cloneFn) => {
    const rawIds = Array.isArray(book.page_ids) ? book.page_ids : [];
    const pages = [];
    const missing = [];
    for (let i = 0; i < rawIds.length; i++) {
      const row = stateRefGalleryFind(rawIds[i]);
      if (row && row.media_type !== 'video') {
        pages.push({ ...cloneFn(row), page_number: pages.length + 1 });
      } else {
        missing.push(i + 1);
      }
    }
    function stateRefGalleryFind(id) {
      return book.__galleryRef?.find(x => x.id === id);
    }
    const cover = pages.find(p => p.id === book.cover_id) || pages[0] || null;
    const savedProgress = book.__progressMap?.[book.id] || null;
    const serStatus =
      book.serialization_status !== undefined
        ? String(book.serialization_status || '')
        : book.publication === 'complete'
          ? 'completed'
          : '';
    const autoSyncVal =
      book.auto_sync !== undefined ? Boolean(book.auto_sync) : Boolean(book.auto_managed);
    return {
      ...cloneFn(book),
      __galleryRef: undefined,
      __progressMap: undefined,
      serialization_status: serStatus,
      auto_sync: autoSyncVal,
      auto_managed: autoSyncVal,
      cover_id: cover?.id || '',
      cover_thumbnail_url: cover?.thumbnail_url || null,
      cover_preview_url: cover?.preview_url || null,
      cover_width: cover?.width || null,
      cover_height: cover?.height || null,
      page_ids: pages.map(p => p.id),
      page_count: pages.length,
      missing_page_count: missing.length,
      missing_slots: missing,
      ...(savedProgress ? { progress: cloneFn(savedProgress), reading_state: cloneFn(savedProgress) } : {}),
      pages,
    };
  };

  const withSiblings = (hydratedBook, allRawBooks) => {
    const groupSeries = (hydratedBook.series || '').trim();
    const groupProj = (hydratedBook.project || '').trim();
    if (!groupSeries && !groupProj) return { ...hydratedBook, prev_book: null, next_book: null };
    const peers = (allRawBooks || [])
      .filter(b => (groupSeries ? (b.series || '').trim() === groupSeries : (b.project || '').trim() === groupProj))
      .sort(compareChapterOrder);
    const idx = peers.findIndex(p => p.id === hydratedBook.id);
    const slim = b => (b ? { id: b.id, title: b.title, chapter_label: b.chapter_label || '', kind: b.kind || 'comic' } : null);
    return {
      ...hydratedBook,
      prev_book: idx > 0 ? slim(peers[idx - 1]) : null,
      next_book: idx !== -1 && idx + 1 < peers.length ? slim(peers[idx + 1]) : null,
    };
  };

  router.register('GET', '/api/manga', ({ state, search, clone }) => {
    const books = (state.mangaBooks || []).map(b =>
      hydrateDemoBook({ ...b, __galleryRef: state.gallery, __progressMap: state.mangaProgress }, clone),
    );
    const kind = (search.get('kind') || '').trim().toLowerCase();
    const fav = search.get('favorite') === 'true';
    const proj = (search.get('project') || '').trim();
    const q = (search.get('q') || '').trim().toLowerCase();
    const filtered = books.filter(b => {
      if (kind && b.kind !== kind) return false;
      if (fav && !b.favorite) return false;
      if (proj && b.project !== proj) return false;
      if (q && !JSON.stringify(b).toLowerCase().includes(q)) return false;
      return true;
    });
    const collected = new Set((state.mangaBooks || []).flatMap(b => b.page_ids || []));
    const uncollectedPages = clone(
      sortMangaPages(
        state.gallery.filter(g => g.media_type !== 'video' && !g.params?.studio_comic_id && !collected.has(g.id) && isCandidateMangaAsset(g)),
      ),
    );
    const byProj = new Map();
    for (const g of state.gallery) {
      if (g.media_type === 'video' || g.params?.studio_comic_id || collected.has(g.id) || !g.project) continue;
      if (!byProj.has(g.project)) byProj.set(g.project, []);
      byProj.get(g.project).push(g);
    }
    const suggestedProjects = [];
    for (const [pName, pRows] of byProj.entries()) {
      const hasSig = isMangaNamedProject(pName) || pRows.some(isCandidateMangaAsset);
      if (!hasSig) continue;
      const ordered = sortMangaPages(pRows).slice(0, MAX_MANGA_PAGES);
      const inferredKind = pName.includes('同人') ? 'doujinshi' : pName.includes('条漫') ? 'webtoon' : 'comic';
      suggestedProjects.push({
        project: pName,
        inferred_kind: inferredKind,
        reading_mode: defaultReadingModeForKind(inferredKind),
        page_count: ordered.length,
        page_ids: ordered.map(r => r.id),
        cover_thumbnail_url: ordered[0]?.thumbnail_url || null,
        cover_preview_url: ordered[0]?.preview_url || null,
        is_manga_project: true,
      });
    }
    return {
      items: filtered,
      total: filtered.length,
      uncollected_pages: uncollectedPages,
      suggested_projects: suggestedProjects,
    };
  });

  router.register('POST', '/api/manga', ({ state, body, clone }) => {
    if (!state.mangaBooks) state.mangaBooks = [];
    let pageIds = Array.isArray(body.page_ids) ? Array.from(new Set(body.page_ids.filter(Boolean))) : [];
    if (!pageIds.length && body.from_project) {
      pageIds = sortMangaPages(
        state.gallery.filter(g => g.media_type !== 'video' && g.project === body.from_project),
      )
        .slice(0, MAX_MANGA_PAGES)
        .map(g => g.id);
    }
    pageIds = pageIds.filter(id => state.gallery.some(g => g.id === id && g.media_type !== 'video'));
    if (!pageIds.length) throw new Error('请至少选择 1 页图片编入漫画章节或同人志');
    if (pageIds.length > MAX_MANGA_PAGES) throw new Error('每册最多 ' + MAX_MANGA_PAGES + ' 页');
    const kind = ['comic', 'doujinshi', 'webtoon'].includes(body.kind) ? body.kind : 'comic';
    const now = new Date().toISOString();
    const serStatus = ['ongoing', 'completed', ''].includes(body.serialization_status)
      ? body.serialization_status
      : body.publication === 'complete'
        ? 'completed'
        : '';
    const pubVal =
      body.publication || (serStatus === 'completed' ? 'complete' : 'serial');
    const autoSyncInit =
      body.auto_sync !== undefined
        ? Boolean(body.auto_sync)
        : Boolean(body.auto_managed);
    const rec = {
      id: `demo-manga-${++state.seq}`,
      title: String(body.title || body.project || '新建漫画章节').trim(),
      publication: pubVal,
      serialization_status: serStatus,
      auto_sync: autoSyncInit,
      auto_managed: autoSyncInit,
      kind,
      author: String(body.author || '').trim(),
      series: String(body.series || '').trim(),
      chapter_label: String(body.chapter_label || '').trim(),
      summary: String(body.summary || '').trim(),
      project: String(body.project || body.from_project || '').trim(),
      reading_mode: body.reading_mode || defaultReadingModeForKind(kind),
      double_page: Boolean(body.double_page),
      hide_pages_in_gallery: body.hide_pages_in_gallery !== false,
      favorite: Boolean(body.favorite),
      tags: Array.isArray(body.tags) ? body.tags : [],
      cover_id: body.cover_id && pageIds.includes(body.cover_id) ? body.cover_id : pageIds[0],
      page_ids: pageIds,
      created_at: now,
      updated_at: now,
    };
    state.mangaBooks.unshift(rec);
    return hydrateDemoBook({ ...rec, __galleryRef: state.gallery, __progressMap: state.mangaProgress }, clone);
  });

  router.register('POST', '/api/manga/import-cbz', ({ state, options, clone }) => {
    if (!state.mangaBooks) state.mangaBooks = [];
    const file = options?.body?.get?.('file');
    const rawName = String(file?.name || '导入同人志.cbz').replace(/\.(cbz|zip)$/i, '');
    const title = String(options?.body?.get?.('title') || rawName || '导入同人志').trim();
    const kind = String(options?.body?.get?.('kind') || 'doujinshi');
    const proj = String(options?.body?.get?.('project') || title).trim();
    if (proj && !state.customProjects.includes(proj)) state.customProjects.push(proj);
    const createdPages = [1, 2, 3].map(num => {
      const item = buildDemoGalleryItem({
        id: `demo-cbz-${++state.seq}`,
        filename: `cbz_p0${num}.png`,
        project: proj,
        width: 1200,
        height: 1700,
        tags: ['漫画页', kind],
        svgOpts: { title: `${title} · P0${num}`, subtitle: 'Demo CBZ 导入页面预览', badge: `CBZ · P0${num}`, palette: num === 1 ? 'twilight' : 'editorial', style: 'comic' },
        params: { mode: 'manga_page', source: 'cbz_import', prompt: `${title} · P0${num}` },
      });
      item.manga_only = true;
      state.gallery.unshift(item);
      return item.id;
    });
    const now = new Date().toISOString();
    const rec = {
      id: `demo-manga-${++state.seq}`,
      title,
      kind,
      author: String(options?.body?.get?.('author') || 'CBZ 导入').trim(),
      series: '',
      chapter_label: '',
      summary: '由本地 .CBZ 漫画包导入演示。',
      project: proj,
      reading_mode: options?.body?.get?.('reading_mode') || defaultReadingModeForKind(kind),
      double_page: false,
      hide_pages_in_gallery: true,
      favorite: false,
      tags: ['CBZ导入'],
      cover_id: createdPages[0],
      page_ids: createdPages,
      created_at: now,
      updated_at: now,
    };
    state.mangaBooks.unshift(rec);
    return hydrateDemoBook({ ...rec, __galleryRef: state.gallery }, clone);
  });

  router.register('GET', '/api/manga/:id', ({ state, params, clone }) => {
    const found = (state.mangaBooks || []).find(b => b.id === params.id);
    if (!found) throw new Error('找不到该漫画章节或同人志');
    return withSiblings(
      hydrateDemoBook({ ...found, __galleryRef: state.gallery, __progressMap: state.mangaProgress }, clone),
      state.mangaBooks,
    );
  });

  const handleDemoSaveProgress = ({ state, params, body, clone }) => {
    const bookId = params.id;
    const found = (state.mangaBooks || []).find(b => b.id === bookId);
    if (!found) throw new Error('找不到该漫画章节或同人志');
    if (!state.mangaProgress) state.mangaProgress = {};
    const prev = state.mangaProgress[bookId] || {};
    const total = Math.max(1, Number(body?.total_pages ?? body?.totalPages ?? found.page_ids?.length) || 1);
    const pageIdx =
      body?.pageIndex !== undefined
        ? Math.max(0, Math.min(total - 1, Number(body.pageIndex) || 0))
        : Math.max(0, Math.min(total - 1, (Number(body?.current_page) || 1) - 1));
    const ratio = Number(body?.scroll_ratio ?? body?.offset ?? 0) || 0;
    const rawBookmarks = Array.isArray(body?.bookmarks) ? body.bookmarks.slice(0, 30) : prev.bookmarks || [];
    const saved = {
      ...prev,
      id: bookId,
      pageId: body?.pageId || found.page_ids?.[pageIdx] || prev.pageId || '',
      pageIndex: pageIdx,
      current_page: pageIdx + 1,
      totalPages: total,
      total_pages: total,
      offset: Math.max(0, Math.min(1, ratio)),
      scroll_ratio: Math.max(0, Math.min(1, ratio)),
      completed: Boolean(body?.completed),
      bookmarks: clone(rawBookmarks),
      updatedAt: Number(body?.updatedAt) || Date.now(),
    };
    state.mangaProgress[bookId] = saved;
    return clone(saved);
  };
  router.register(['POST', 'PUT'], '/api/manga/:id/progress', handleDemoSaveProgress);
  router.register(['POST', 'PUT'], '/api/manga/books/:id/progress', handleDemoSaveProgress);

  const handleDemoPatchManga = ({ state, params, body, clone }) => {
    const found = (state.mangaBooks || []).find(b => b.id === params.id);
    if (!found) throw new Error('找不到该漫画章节或同人志');
    const nextPatch = { ...body };
    let structuralChanged = false;
    if (Array.isArray(body.page_ids)) {
      const cleanIds = Array.from(new Set(body.page_ids.filter(Boolean))).filter(id =>
        state.gallery.some(g => g.id === id && g.media_type !== 'video'),
      );
      if (!cleanIds.length) throw new Error('请至少选择 1 页有效图片');
      if (JSON.stringify(cleanIds) !== JSON.stringify(found.page_ids || [])) {
        structuralChanged = true;
      }
      nextPatch.page_ids = cleanIds;
    }
    if ('project' in body && String(body.project || '').trim() !== String(found.project || '').trim()) {
      structuralChanged = true;
    }
    if ('serialization_status' in body) {
      const s = String(body.serialization_status || '').trim();
      nextPatch.serialization_status = ['ongoing', 'completed', ''].includes(s) ? s : '';
      if (!('publication' in body)) {
        nextPatch.publication = nextPatch.serialization_status === 'completed' ? 'complete' : 'serial';
      }
    }
    if ('auto_sync' in body || 'auto_managed' in body) {
      const explicitAuto = body.auto_sync !== undefined ? Boolean(body.auto_sync) : Boolean(body.auto_managed);
      nextPatch.auto_sync = explicitAuto;
      nextPatch.auto_managed = explicitAuto;
    } else if (structuralChanged) {
      nextPatch.auto_sync = false;
      nextPatch.auto_managed = false;
    }
    Object.assign(found, nextPatch, { updated_at: new Date().toISOString() });
    if (Array.isArray(found.page_ids)) {
      if (!found.cover_id || !found.page_ids.includes(found.cover_id)) {
        found.cover_id = found.page_ids[0] || '';
      }
    }
    return withSiblings(
      hydrateDemoBook({ ...found, __galleryRef: state.gallery, __progressMap: state.mangaProgress }, clone),
      state.mangaBooks,
    );
  };
  router.register('PATCH', '/api/manga/:id', handleDemoPatchManga);
  router.register('PATCH', '/api/manga/books/:id', handleDemoPatchManga);

  router.register('DELETE', '/api/manga/:id', ({ state, params, search }) => {
    const idx = (state.mangaBooks || []).findIndex(b => b.id === params.id);
    if (idx === -1) throw new Error('找不到该漫画章节或同人志');
    const [removed] = state.mangaBooks.splice(idx, 1);
    if (search.get('delete_pages') === 'true') {
      const dead = new Set(removed.page_ids || []);
      for (const book of state.mangaBooks) for (const id of book.page_ids || []) dead.delete(id);
      state.gallery = state.gallery.filter(g => !dead.has(g.id));
    }
    return { ok: true };
  });
}
