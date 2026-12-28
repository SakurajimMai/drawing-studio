import { makeDemoArtworkSvg } from '../demoData.js';
import { registerComicDemoRoutes } from './comicRoutes.js';
import {
  STUDIO_PIPELINES,
  STUDIO_PAGE_TEMPLATES,
  STUDIO_SHOT_TYPES,
  STUDIO_STYLE_PRESETS,
  DEFAULT_CHARACTER_BIBLE,
  buildLocalStoryboard,
} from '../creativeStudio.js';
import {
  makeId,
  normalizeGlobalCharacter,
  summarizeStudioVersion,
} from '../components/studio/projectDrafts.js';
import wfComicRegional from '../../../workflows/comic-illustrious-regional.json' with { type: 'json' };
import wfComicScreentone from '../../../workflows/comic-manga-screentone.json' with { type: 'json' };
import wfComicMossHd from '../../../workflows/comic-moss-multipanel-hd.json' with { type: 'json' };
import wfDoujinTurnaround from '../../../workflows/doujin-char-turnaround.json' with { type: 'json' };
import wfDoujinCover from '../../../workflows/doujin-cover-cg.json' with { type: 'json' };
import wfDramaKeyframe from '../../../workflows/drama-vertical-keyframe.json' with { type: 'json' };

export const DEMO_CREATIVE_WORKFLOWS = [
  wfComicRegional,
  wfComicScreentone,
  wfComicMossHd,
  wfDoujinTurnaround,
  wfDoujinCover,
  wfDramaKeyframe,
];

function escapeXmlText(val) {
  return String(val ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function crc32Bytes(u8) {
  let crc = 0xffffffff;
  for (let i = 0; i < u8.length; i++) {
    crc ^= u8[i];
    for (let bit = 0; bit < 8; bit++) {
      crc = (crc >>> 1) ^ (crc & 1 ? 0xedb88320 : 0);
    }
  }
  return (crc ^ 0xffffffff) >>> 0;
}

export function buildDemoCbzBytes(body = {}) {
  const enc = new TextEncoder();
  const itemIds = Array.isArray(body.item_ids) ? body.item_ids : [];
  const mangaTag = String(body.reading_direction || 'rtl').toLowerCase() === 'rtl' ? 'YesAndRightToLeft' : 'No';
  const title = body.title || 'Demo Booklet';
  const xml =
    `<?xml version="1.0" encoding="utf-8"?>\n` +
    `<ComicInfo xmlns:xsd="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">\n` +
    `  <Title>${escapeXmlText(title)}</Title>\n` +
    `  <Writer>${escapeXmlText(body.author || 'Drawing Studio Demo')}</Writer>\n` +
    `  <PageCount>${itemIds.length || 1}</PageCount>\n` +
    `  <Manga>${mangaTag}</Manga>\n` +
    `</ComicInfo>\n`;

  const files = [{ name: 'ComicInfo.xml', data: enc.encode(xml) }];
  const pageList = itemIds.length ? itemIds : ['demo-page-1'];
  pageList.forEach((id, idx) => {
    const image = body.page_images?.[idx]?.match(/^data:image\/(webp|png|jpeg);base64,(.+)$/);
    if (image) {
      files.push({ name: String(idx + 1).padStart(3, '0') + '.' + image[1],
        data: Uint8Array.from(atob(image[2]), ch => ch.charCodeAt(0)) });
      return;
    }
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="800" height="1130"><rect width="100%" height="100%" fill="#f8f5ee"/><text x="50%" y="50%" text-anchor="middle" font-size="28" fill="#18181b">${escapeXmlText(title)} · P${String(idx + 1).padStart(2, '0')} (${escapeXmlText(id)})</text></svg>`;
    files.push({ name: `${String(idx + 1).padStart(3, '0')}.svg`, data: enc.encode(svg) });
  });

  const localParts = [];
  const centralParts = [];
  let offset = 0;

  for (const f of files) {
    const nameBytes = enc.encode(f.name);
    const crc = crc32Bytes(f.data);
    const local = new Uint8Array(30 + nameBytes.length + f.data.length);
    const lv = new DataView(local.buffer);
    lv.setUint32(0, 0x04034b50, true);
    lv.setUint16(4, 20, true);
    lv.setUint16(6, 0x0800, true);
    lv.setUint16(8, 0, true);
    lv.setUint32(14, crc, true);
    lv.setUint32(18, f.data.length, true);
    lv.setUint32(22, f.data.length, true);
    lv.setUint16(26, nameBytes.length, true);
    local.set(nameBytes, 30);
    local.set(f.data, 30 + nameBytes.length);
    localParts.push(local);

    const central = new Uint8Array(46 + nameBytes.length);
    const cv = new DataView(central.buffer);
    cv.setUint32(0, 0x02014b50, true);
    cv.setUint16(4, 20, true);
    cv.setUint16(6, 20, true);
    cv.setUint16(8, 0x0800, true);
    cv.setUint16(10, 0, true);
    cv.setUint32(16, crc, true);
    cv.setUint32(20, f.data.length, true);
    cv.setUint32(24, f.data.length, true);
    cv.setUint16(28, nameBytes.length, true);
    cv.setUint32(42, offset, true);
    central.set(nameBytes, 46);
    centralParts.push(central);

    offset += local.length;
  }

  const centralSize = centralParts.reduce((s, p) => s + p.length, 0);
  const eocd = new Uint8Array(22);
  const ev = new DataView(eocd.buffer);
  ev.setUint32(0, 0x06054b50, true);
  ev.setUint16(8, files.length, true);
  ev.setUint16(10, files.length, true);
  ev.setUint32(12, centralSize, true);
  ev.setUint32(16, offset, true);

  const out = new Uint8Array(offset + centralSize + eocd.length);
  let pos = 0;
  for (const part of [...localParts, ...centralParts, eocd]) {
    out.set(part, pos);
    pos += part.length;
  }
  return out;
}

function ensureDemoExtensionsState(state) {
  if (!state.demoExtensions) {
    state.demoExtensions = {
      python_plugins_enabled: true,
      extension_dirs: ['extensions', 'data/extensions'],
      plugin_dirs: ['plugins', 'data/plugins'],
      manifests: [],
      plugins: [],
      workflow_mutators: [],
      loader_mappings: [],
      errors: [],
      reload_count: 0,
    };
  }
  return state.demoExtensions;
}

function buildExtensionsSummary(state, clone) {
  const ext = ensureDemoExtensionsState(state);
  return {
    ok: true,
    python_plugins_enabled: Boolean(ext.python_plugins_enabled),
    extension_dirs: clone(ext.extension_dirs),
    plugin_dirs: clone(ext.plugin_dirs),
    manifests: clone(ext.manifests),
    plugins: clone(ext.plugins),
    workflow_mutators: clone(ext.workflow_mutators),
    loader_mappings: clone(ext.loader_mappings),
    errors: clone(ext.errors),
    reload_count: ext.reload_count || 0,
  };
}

function ensureDemoStudioStore(state) {
  if (!Array.isArray(state.studioVersions)) {
    state.studioVersions = [];
  }
  if (!Array.isArray(state.studioCharacters)) {
    const firstImg = (state.gallery || []).find(g => g.media_type !== 'video')?.id || '';
    const secondImg =
      (state.gallery || []).filter(g => g.media_type !== 'video')[1]?.id || firstImg;
    const t0 = new Date(Date.now() - 120000).toISOString();
    const t1 = new Date(Date.now() - 60000).toISOString();
    state.studioCharacters = [
      normalizeGlobalCharacter({
        ...DEFAULT_CHARACTER_BIBLE[0],
        id: 'demo-char-linyue',
        ref_image_id: firstImg,
        tags: ['1girl', '女主', '剑客'],
        notes: '北境巡夜人银发女主设定锚点',
        created_at: t1,
        updated_at: t1,
      }),
      normalizeGlobalCharacter({
        ...DEFAULT_CHARACTER_BIBLE[1],
        id: 'demo-char-guchen',
        ref_image_id: secondImg,
        tags: ['1boy', '男主', '风衣'],
        notes: '赛博天台战术风衣男主设定锚点',
        created_at: t0,
        updated_at: t0,
      }),
    ].filter(Boolean);
  }
  return state;
}

function upsertDemoCharacter(state, rawInput) {
  if (!rawInput || typeof rawInput !== 'object') {
    throw new Error('角色数据无效');
  }
  const cleanName = String(rawInput.name || '').trim();
  if (!cleanName) {
    throw new Error('角色名称不能为空');
  }
  const targetId = String(rawInput.id || '').trim() || `demo-char-${++state.seq || makeId()}`;
  const existingIdx = state.studioCharacters.findIndex(c => c.id === targetId);
  const existing = existingIdx >= 0 ? state.studioCharacters[existingIdx] : null;
  const now = new Date().toISOString();
  const normalized = normalizeGlobalCharacter({
    ...(existing || {}),
    ...rawInput,
    id: targetId,
    name: cleanName.slice(0, 60),
    created_at: existing?.created_at || rawInput.created_at || now,
    updated_at: now,
  });
  if (existingIdx >= 0) {
    state.studioCharacters.splice(existingIdx, 1);
  }
  state.studioCharacters.unshift(normalized);
  return normalized;
}

export function registerStudioDemoRoutes(router) {
  registerComicDemoRoutes(router);
  router.register('GET', '/api/studio/blueprints', ({ state, clone }) => {
    const customPipes = Array.isArray(state.customStudioBlueprints) ? state.customStudioBlueprints : [];
    const customTpls = Array.isArray(state.customPageTemplates) ? state.customPageTemplates : [];
    return clone({
      pipelines: [...STUDIO_PIPELINES, ...customPipes],
      page_templates: [...STUDIO_PAGE_TEMPLATES, ...customTpls],
      shot_types: STUDIO_SHOT_TYPES.map(s => ({
        id: s.id,
        label: s.label,
        prompt_tag: s.promptTag,
        motion_tag: s.motionTag,
      })),
      style_presets: STUDIO_STYLE_PRESETS,
      creative_workflows: DEMO_CREATIVE_WORKFLOWS,
    });
  });

  router.register('GET', '/api/studio/versions', ({ state, clone }) => {
    ensureDemoStudioStore(state);
    const rows = [...state.studioVersions]
      .sort((a, b) => String(b.created_at || '').localeCompare(String(a.created_at || '')))
      .map(row => {
        const counts = summarizeStudioVersion(row.draft, row);
        return {
          id: row.id,
          project: row.project,
          chapter: row.chapter || '',
          pipeline: row.pipeline,
          note: counts.note,
          character_count: counts.character_count,
          shot_count: counts.shot_count,
          filled_panel_count: counts.filled_panel_count,
          created_at: row.created_at,
          updated_at: row.updated_at || row.created_at,
        };
      });
    return clone(rows);
  });

  router.register('GET', '/api/studio/versions/:id', ({ state, params, clone }) => {
    ensureDemoStudioStore(state);
    const found = state.studioVersions.find(v => v.id === params.id);
    if (!found) throw new Error('版本不存在');
    const counts = summarizeStudioVersion(found.draft, found);
    return clone({ ...found, ...counts });
  });

  router.register('POST', '/api/studio/versions', ({ state, body, clone }) => {
    ensureDemoStudioStore(state);
    const draft = body && typeof body === 'object' ? body : {};
    const project = String(draft.project || '').trim();
    const pipeline = String(draft.pipelineId || draft.pipeline || '').trim();
    if (!project || !pipeline) {
      throw new Error('请填写项目名并选择创作类型');
    }
    const counts = summarizeStudioVersion(draft, draft);
    const saved = {
      id: `demo-ver-${++state.seq || makeId()}`,
      project,
      chapter: String(draft.chapter || '').slice(0, 40),
      pipeline,
      note: counts.note,
      character_count: counts.character_count,
      shot_count: counts.shot_count,
      filled_panel_count: counts.filled_panel_count,
      created_at: new Date().toISOString(),
      draft: clone(draft),
    };
    state.studioVersions.unshift(saved);
    return clone(saved);
  });

  router.register('DELETE', '/api/studio/versions/:id', ({ state, params }) => {
    ensureDemoStudioStore(state);
    state.studioVersions = state.studioVersions.filter(v => v.id !== params.id);
    return { ok: true };
  });

  router.register('GET', '/api/studio/characters', ({ state, clone }) => {
    ensureDemoStudioStore(state);
    const sorted = [...state.studioCharacters].sort((a, b) =>
      String(b.updated_at || b.created_at || '').localeCompare(String(a.updated_at || a.created_at || '')),
    );
    return clone(sorted);
  });

  router.register('POST', '/api/studio/characters', ({ state, body, clone }) => {
    ensureDemoStudioStore(state);
    if (body && Array.isArray(body.items)) {
      const savedItems = [];
      for (const item of body.items) {
        if (item && String(item.name || '').trim()) {
          savedItems.push(upsertDemoCharacter(state, item));
        }
      }
      return clone({ ok: true, items: savedItems, count: savedItems.length });
    }
    const saved = upsertDemoCharacter(state, body);
    return clone(saved);
  });

  router.register('PATCH', '/api/studio/characters/:id', ({ state, params, body, clone }) => {
    ensureDemoStudioStore(state);
    const idx = state.studioCharacters.findIndex(c => c.id === params.id);
    if (idx < 0) throw new Error('角色不存在');
    const current = state.studioCharacters[idx];
    const patchObj = body && typeof body === 'object' ? body : {};
    if ('name' in patchObj && !String(patchObj.name || '').trim()) {
      throw new Error('角色名称不能为空');
    }
    const nextRef =
      'ref_image_id' in patchObj
        ? patchObj.ref_image_id
        : 'refImageId' in patchObj
          ? patchObj.refImageId
          : 'reference' in patchObj
            ? patchObj.reference
            : current.ref_image_id;
    const updated = normalizeGlobalCharacter({
      ...current,
      ...patchObj,
      id: current.id,
      ref_image_id: nextRef,
      refImageId: nextRef,
      reference: nextRef,
      created_at: current.created_at,
      updated_at: new Date().toISOString(),
    });
    state.studioCharacters[idx] = updated;
    return clone(updated);
  });

  router.register('DELETE', '/api/studio/characters/:id', ({ state, params }) => {
    ensureDemoStudioStore(state);
    state.studioCharacters = state.studioCharacters.filter(c => c.id !== params.id);
    return { ok: true };
  });

  router.register('POST', '/api/studio/storyboard', ({ body }) => {
    return buildLocalStoryboard(body || {});
  });

  router.register('POST', '/api/studio/stage-upload', ({ state, body }) => {
    const gid = String(body.gallery_id || body.id || '').trim();
    if (!gid) throw new Error('缺少 gallery_id');
    const item = state.gallery.find(i => i.id === gid);
    if (!item) throw new Error(`作品不存在：${gid}`);
    if (item.media_type === 'video') throw new Error(`素材 ${gid} 是视频，关键帧仅支持图片作品`);
    const ref = item.preview_url || item.url || item.filename || `studio-${gid}.png`;
    return { ok: true, id: ref, path: ref, url: ref };
  });

  router.register('POST', '/api/studio/compose-page', ({ state, body, clone }) => {
    const allTemplates = [
      ...STUDIO_PAGE_TEMPLATES,
      ...(Array.isArray(state.customPageTemplates) ? state.customPageTemplates : []),
    ];
    const tpl = allTemplates.find(t => t.id === body.template_id) || STUDIO_PAGE_TEMPLATES[1];
    const proj = String(body.project || '').trim();
    if (proj && !state.customProjects.includes(proj)) state.customProjects.push(proj);
    const tone = String(body.tone_mode || 'color');
    const cw = Number(body.canvas_width) || tpl.canvas_width || 1200;
    const ch = Number(body.canvas_height) || tpl.canvas_height || 1700;
    const thumb = makeDemoArtworkSvg({
      title: `${tpl.name}`,
      subtitle: `${tone === 'screentone' ? '黑白半色调网点纸' : tone === 'manga_ink' ? '日漫高反差墨线' : '全彩拼版'} · ${(body.bubbles || []).filter(b => b?.text).length} 个气泡`,
      badge: 'MANGA PAGE',
      width: cw,
      height: ch,
      palette: tone === 'color' ? 'twilight' : 'editorial',
      style: 'comic',
    });
    const item = {
      id: `demo-compose-${++state.seq}`,
      filename: `manga_page_${tpl.id}.png`,
      project: proj,
      album: proj,
      media_type: 'image',
      width: cw,
      height: ch,
      favorite: false,
      tags: ['漫画拼版', tone],
      archive_status: 'saved',
      local_cached: true,
      created_at: new Date().toISOString(),
      url: thumb,
      preview_url: thumb,
      thumbnail_url: thumb,
      params: {
        mode: 'studio_compose',
        workflow_id: `compose-${tpl.id}`,
        prompt: `漫画拼版合成（${tpl.name} · ${tone}）`,
        project: proj,
      },
    };
    state.gallery.unshift(item);
    return { ok: true, item: clone(item) };
  });

  router.register('POST', '/api/studio/export-booklet', ({ state, body, clone }) => {
    if (String(body.format || 'cbz') === 'webtoon_strip') {
      const proj = String(body.project || '').trim();
      if (proj && !state.customProjects.includes(proj)) state.customProjects.push(proj);
      const count = Array.isArray(body.item_ids) ? body.item_ids.length : 1;
      const thumb = makeDemoArtworkSvg({
        title: `${body.title || '条漫长图'}`,
        subtitle: `竖屏滚屏拼接 · 共 ${count} 页`,
        badge: 'WEBTOON',
        width: 960,
        height: 2400,
        palette: 'courtyard',
        style: 'comic',
      });
      const item = {
        id: `demo-strip-${++state.seq}`,
        filename: 'webtoon_long_strip.png',
        project: proj,
        album: proj,
        media_type: 'image',
        width: 960,
        height: 2400,
        favorite: false,
        tags: ['条漫长图'],
        archive_status: 'saved',
        local_cached: true,
        created_at: new Date().toISOString(),
        url: thumb,
        preview_url: thumb,
        thumbnail_url: thumb,
        params: {
          mode: 'webtoon_strip',
          workflow_id: 'studio-webtoon-strip',
          prompt: `${body.title || '条漫长图'}（共 ${count} 页）`,
          project: proj,
        },
      };
      state.gallery.unshift(item);
      return { ok: true, format: 'webtoon_strip', item: clone(item) };
    }
    return { ok: true, format: 'cbz' };
  });

  router.register('GET', '/api/extensions', ({ state, clone }) => {
    return buildExtensionsSummary(state, clone);
  });

  router.register('POST', '/api/extensions/reload', ({ state, clone }) => {
    const ext = ensureDemoExtensionsState(state);
    ext.reload_count = (ext.reload_count || 0) + 1;
    return {
      ...buildExtensionsSummary(state, clone),
      reloaded: true,
    };
  });
}
