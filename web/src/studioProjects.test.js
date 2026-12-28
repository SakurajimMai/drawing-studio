import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  storeProject,
  recentProject,
  loadProject,
  identifyShot,
  removeProject,
  projectIndex,
  normalizeGlobalCharacter,
  summarizeStudioVersion,
  extractAssetPageTag,
  formatCleanAssetCaption,
  doesAssetMatchShot,
  filterAndRankAssets,
  selectOrderedBookletPageIds,
  resolveShotProductionStatus,
  computeAutoBoundPanelSlots,
  computeAutoBoundDramaBindings,
  swapPanelSlotItems,
  resolvePanelLinkedShot,
  formatSrtTimestamp,
  estimateTimelineClipDuration,
  buildDramaSrtSubtitles,
} from './components/studio/projectDrafts.js';
import { currentProgress, saveMangaReadingProgress } from './mangaUtils.js';
import { demoApi, resetDemoState } from './demoApi.js';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');

function memory() {
  const map = new Map();
  return {
    getItem: k => map.get(k),
    setItem: (k, v) => map.set(k, v),
    removeItem: k => map.delete(k),
  };
}

test('parallel drafts retain scenes, panel edits and clip ids independently', () => {
  const storage = memory();
  const shots = [identifyShot({}), identifyShot({})];
  const bindings = { [shots[1].shotId]: { firstImageId: 'keyframe' } };
  const data = {
    draftId: 'a',
    pipelineId: 'comic',
    project: '雪',
    chapter: '1',
    panelSlots: [{ imageId: 'a', cropX: 30, rx: 0.23 }],
    shotBindings: bindings,
    shots,
  };
  storeProject(data, storage);
  storeProject({ ...data, draftId: 'b', chapter: '2', shots: [] }, storage);
  assert.equal(recentProject('comic', storage).chapter, '2');
  const first = loadProject('a', storage);
  first.shots.shift();
  assert.equal(first.shotBindings[identifyShot(first.shots[0]).shotId].firstImageId, 'keyframe');
  assert.equal(first.panelSlots[0].rx, 0.23);
  storeProject(first, storage);
  assert.equal(projectIndex(storage).length, 2);
  removeProject('a', storage);
  assert.equal(recentProject('comic', storage).draftId, 'b');
});

test('webtoon scroll and bookmarks follow page ids, newest device wins', () => {
  const saved = saveMangaReadingProgress('b', 0, 1, memory(), {
    pageId: 'p',
    completed: false,
    offset: 0.5,
    bookmarks: ['p'],
  });
  assert.equal(saved.completed, false);
  const book = {
    page_ids: ['p'],
    progress: { ...saved, updatedAt: saved.updatedAt + 40, offset: 0.8, completed: true },
  };
  assert.equal(currentProgress(book, saved).offset, 0.8);
  book.page_ids = ['cover', 'p', 'end'];
  const latest = currentProgress(book, saved);
  assert.equal(latest.pageIndex, 1);
  assert.equal(latest.completed, false);
  assert.deepEqual(latest.bookmarks, ['p']);
});

test('AssetThumbPicker helpers rank shot-matched items first, filter by project/keyword/P-tag, and order 150-page booklets without truncation', () => {
  const sampleAssets = [
    {
      id: 'img-other',
      filename: 'forest_bg.png',
      project: '旧项目',
      media_type: 'image',
      params: { prompt: 'misty forest background' },
    },
    {
      id: 'img-p02',
      filename: 'page_02.png',
      project: '星屑新刊',
      media_type: 'image',
      params: { prompt: 'P02 · 黑白本篇内页 · 顾沉拔刀', studio_shot_id: 'shot-2', studio_frame: 'first' },
    },
    {
      id: 'img-p01-match',
      filename: '001.png',
      project: '星屑新刊',
      media_type: 'image',
      params: { prompt: 'P01 · 林月登场特写', studio_shot_id: 'shot-1', studio_frame: 'first' },
    },
    {
      id: 'vid-clip-1',
      filename: 'shot1.mp4',
      project: '星屑新刊',
      media_type: 'video',
      duration: 5.2,
      params: { prompt: 'rainy rooftop motion', studio_shot_id: 'shot-1', studio_frame: 'video' },
    },
  ];

  assert.equal(extractAssetPageTag(sampleAssets[1]), 'P02');
  assert.equal(extractAssetPageTag(sampleAssets[2]), 'P01');
  assert.equal(doesAssetMatchShot(sampleAssets[2], 'shot-1', 'first'), true);
  assert.equal(doesAssetMatchShot(sampleAssets[3], 'shot-1', 'first'), false);
  assert.equal(doesAssetMatchShot(sampleAssets[3], 'shot-1', 'video'), true);

  // Target shot-1 ranks img-p01-match at index 0 even though img-other & img-p02 appeared earlier
  const ranked = filterAndRankAssets(sampleAssets, {
    mediaType: 'image',
    project: '星屑新刊',
    projectScope: 'project',
    targetShotId: 'shot-1',
    targetFrameKind: 'first',
  });
  assert.deepEqual(
    ranked.map(x => x.id),
    ['img-p01-match', 'img-p02'],
  );

  // Keyword search matches P02 tag and prompt
  const searched = filterAndRankAssets(sampleAssets, {
    mediaType: 'image',
    projectScope: 'all',
    query: 'P02 顾沉',
  });
  assert.deepEqual(searched.map(x => x.id), ['img-p02']);

  // 150-page comic booklet ordering (never truncated at 48!)
  const longBooklet = [];
  for (let p = 150; p >= 1; p--) {
    longBooklet.push({
      id: `comic-p-${p}`,
      filename: `chapter1_${String(p).padStart(3, '0')}.png`,
      project: '长篇连载',
      media_type: 'image',
      created_at: new Date(1700000000000 + p * 1000).toISOString(),
      params: { prompt: `P${String(p).padStart(2, '0')} · manga page ${p}` },
    });
  }
  longBooklet.push({
    id: 'comic-cover',
    filename: 'cover_main.png',
    project: '长篇连载',
    media_type: 'image',
    tags: ['封面'],
    params: { prompt: '同人志 B5 彩色封面' },
  });

  const orderedIds = selectOrderedBookletPageIds(longBooklet, {
    project: '长篇连载',
    onlyProject: true,
    maxPages: 300,
  });
  assert.equal(orderedIds.length, 151);
  assert.equal(orderedIds[0], 'comic-cover');
  assert.equal(orderedIds[1], 'comic-p-1');
  assert.equal(orderedIds[2], 'comic-p-2');
  assert.equal(orderedIds[150], 'comic-p-150');

  // Searching "P01" matches cover assets tagged '封面' / 'cover' even without literal P01 in prompt
  const p01CoverHit = filterAndRankAssets([longBooklet[longBooklet.length - 1], sampleAssets[1]], {
    mediaType: 'image',
    projectScope: 'all',
    query: 'P01',
  });
  assert.deepEqual(p01CoverHit.map(x => x.id), ['comic-cover']);

  // Raw MOSS <layout><box yxyx=...> XML markup is stripped from asset captions
  const mossAsset = {
    id: 'moss-1',
    filename: 'moss_page.png',
    params: {
      prompt: '<layout><canvas>multi_panel</canvas><box yxyx="[10,20,500,800]">Manga panel 1: silver haired swordswoman</box></layout>',
    },
  };
  const cleanCap = formatCleanAssetCaption(mossAsset);
  assert.doesNotMatch(cleanCap, /<layout|<box/);
  assert.match(cleanCap, /Manga panel 1: silver haired swordswoman/);
});

test('Live per-shot task status tracking and auto-binding populate empty panelSlots & drama shotBindings without clobbering manual picks', () => {
  const shot1 = identifyShot({ id: 's-1', title: '第 1 镜', dialogue: '别碰火漆！', bubble_style: 'shout' });
  const shot2 = identifyShot({ id: 's-2', title: '第 2 镜', dialogue: '小心脚下！', bubble_style: 'speech' });

  // Queued state
  const stQueued = resolveShotProductionStatus(shot1, {
    tasks: [{ id: 't1', status: 'queued', stage: 'queued', params: { studio_shot_id: 's-1', studio_frame: 'first' } }],
  });
  assert.equal(stQueued.state, 'queued');
  assert.equal(stQueued.label, '排队中');

  // Running state with sampling progress %
  const stRunning = resolveShotProductionStatus(shot1, {
    tasks: [
      {
        id: 't1',
        status: 'running',
        stage: 'running',
        sampling_step: 14,
        total_steps: 28,
        params: { studio_shot_id: 's-1', studio_frame: 'first' },
      },
    ],
  });
  assert.equal(stRunning.state, 'running');
  assert.equal(stRunning.percent, 50);
  assert.equal(stRunning.label, '生成中 50%');

  // Failed state -> retry label
  const stFailed = resolveShotProductionStatus(shot1, {
    tasks: [{ id: 't1', status: 'failed', error: 'VRAM OOM', params: { studio_shot_id: 's-1', studio_frame: 'first' } }],
  });
  assert.equal(stFailed.state, 'failed');
  assert.equal(stFailed.label, '失败 · 一键重试');

  // Completed state + auto-binding
  const galleryImages = [
    { id: 'out-s1-first', media_type: 'image', params: { studio_shot_id: 's-1', studio_frame: 'first' } },
    { id: 'out-s1-last', media_type: 'image', params: { studio_shot_id: 's-1', studio_frame: 'last' } },
    { id: 'out-s2-first', media_type: 'image', params: { studio_shot_id: 's-2', studio_frame: 'first' } },
  ];
  const galleryVideos = [
    { id: 'out-s1-vid', media_type: 'video', duration: 5.0, params: { studio_shot_id: 's-1', studio_frame: 'video' } },
  ];

  const stDone = resolveShotProductionStatus(shot1, { galleryImages });
  assert.equal(stDone.state, 'completed');
  assert.equal(stDone.outputs.length, 1);
  assert.equal(stDone.latestOutput.id, 'out-s1-first');

  // Auto-bind fills empty slot #2 while preserving user-picked manual-img in slot #1
  const initialSlots = [
    { imageId: 'manual-img', dialogue: '手改台词', bubbleStyle: 'speech' },
    { imageId: '', dialogue: '', bubbleStyle: 'speech' },
  ];
  const autoBound = computeAutoBoundPanelSlots(initialSlots, [shot1, shot2], galleryImages, 2, { overwrite: false });
  assert.equal(autoBound.changed, true);
  assert.equal(autoBound.nextSlots[0].imageId, 'manual-img');
  assert.equal(autoBound.nextSlots[1].imageId, 'out-s2-first');

  // 1-click overwrite replaces all matched slots
  const fullBound = computeAutoBoundPanelSlots(initialSlots, [shot1, shot2], galleryImages, 2, { overwrite: true });
  assert.equal(fullBound.nextSlots[0].imageId, 'out-s1-first');
  assert.equal(fullBound.nextSlots[1].imageId, 'out-s2-first');

  // Drama auto-binding populates firstImageId, lastImageId, videoId & Route B continue chain
  const dramaBound = computeAutoBoundDramaBindings({}, [shot1, shot2], galleryImages, galleryVideos, {
    overwrite: true,
    route: 'continue',
  });
  assert.equal(dramaBound.nextBindings['s-1'].firstImageId, 'out-s1-first');
  assert.equal(dramaBound.nextBindings['s-1'].lastImageId, 'out-s1-last');
  assert.equal(dramaBound.nextBindings['s-1'].videoId, 'out-s1-vid');
  assert.equal(dramaBound.nextBindings['s-2'].sourceVideoId, 'out-s1-vid');
  assert.deepEqual(dramaBound.matchedVideoIds, ['out-s1-vid']);
});

test('Comic panel swap and Short Drama .SRT subtitle generator produce accurate layout & HH:MM:SS,mmm timestamps', () => {
  const slots = [
    { imageId: 'img-1', dialogue: '第一格台词', bubbleStyle: 'speech', box: [0.52, 0, 1, 0.31], cropX: 20 },
    { imageId: 'img-2', dialogue: '第二格呐喊！', bubbleStyle: 'shout', box: [0, 0, 0.48, 0.31], cropX: 80 },
  ];
  const compShots = [
    identifyShot({ id: 'shot-a', title: '第 1 格' }),
    identifyShot({ id: 'shot-b', title: '第 2 格' }),
  ];
  const swapped = swapPanelSlotItems(slots, 0, 1, 2, compShots);
  // Geometric panel boxes stay anchored to template cells while content & linked shot swap cleanly
  assert.deepEqual(swapped[0].box, [0.52, 0, 1, 0.31]);
  assert.deepEqual(swapped[1].box, [0, 0, 0.48, 0.31]);
  assert.equal(swapped[0].imageId, 'img-2');
  assert.equal(swapped[0].dialogue, '第二格呐喊！');
  assert.equal(swapped[0].bubbleStyle, 'shout');
  assert.equal(resolvePanelLinkedShot(swapped[0], 0, compShots)?.title, '第 2 格');
  assert.equal(resolvePanelLinkedShot(swapped[1], 1, compShots)?.title, '第 1 格');
  assert.equal(swapped[1].imageId, 'img-1');
  assert.equal(swapped[1].cropX, 20);

  assert.equal(formatSrtTimestamp(0), '00:00:00,000');
  assert.equal(formatSrtTimestamp(5.25), '00:00:05,250');
  assert.equal(formatSrtTimestamp(3661.089), '01:01:01,089');

  const estTrimmed = estimateTimelineClipDuration({ start: 0.5, end: 4.5 }, { duration: 6 }, null, 12, 1);
  // (4.5 - 0.5) - (12 / 24) = 3.5s
  assert.equal(estTrimmed.duration, 3.5);

  const built = buildDramaSrtSubtitles({
    concatVideoIds: ['v1', 'v2', 'v3'],
    videos: [
      { id: 'v1', duration: 5.0 },
      { id: 'v2', duration: 3.2 },
      { id: 'v3', duration: 4.5 },
    ],
    timeline: {
      v1: { subtitle: '你竟然找到了这里？' },
      v2: { subtitle: '' }, // silent action shot advances timeline cursor!
      v3: { subtitle: '全城都在搜捕你，跟我走！', start: 0, end: 4.0 },
    },
    shots: [],
    trimOverlapFrames: 0,
  });

  assert.equal(built.cueCount, 2);
  assert.equal(built.totalDuration, 12.2);
  assert.match(built.srt, /1\n00:00:00,000 --> 00:00:05,000\n你竟然找到了这里？/);
  assert.match(built.srt, /2\n00:00:08,200 --> 00:00:12,200\n全城都在搜捕你，跟我走！/);
});

test('demoApi supports /api/studio/characters CRUD (single + batch migration) and enriched /api/studio/versions', async () => {
  resetDemoState('/');

  const initialChars = await demoApi('/api/studio/characters');
  assert.ok(Array.isArray(initialChars) && initialChars.length >= 2);
  assert.ok(initialChars[0].ref_image_id !== undefined);

  // Single character creation with camelCase refImageId
  const created = await demoApi('/api/studio/characters', {
    method: 'POST',
    body: JSON.stringify({
      name: '星野白羽',
      appearance: 'short white hair, amber eyes',
      outfit: 'vintage cardigan',
      refImageId: 'demo-gal-1',
      tags: ['1girl', '画师'],
    }),
  });
  assert.equal(created.name, '星野白羽');
  assert.equal(created.ref_image_id, 'demo-gal-1');
  assert.equal(created.refImageId, 'demo-gal-1');

  // Batch localStorage migration upsert
  const migrated = await demoApi('/api/studio/characters', {
    method: 'POST',
    body: JSON.stringify({
      items: [
        { id: 'legacy-local-1', name: '北境巡夜人', appearance: 'scarred knight', outfit: 'iron cloak', reference: 'demo-gal-2' },
        { id: created.id, name: '星野白羽', appearance: 'updated white hair', outfit: 'vintage cardigan', ref_image_id: 'demo-gal-1' },
      ],
    }),
  });
  assert.equal(migrated.ok, true);
  assert.equal(migrated.count, 2);

  // PATCH character
  const patched = await demoApi(`/api/studio/characters/${encodeURIComponent('legacy-local-1')}`, {
    method: 'PATCH',
    body: JSON.stringify({ outfit: 'crimson heavy cloak', refImageId: 'demo-gal-3' }),
  });
  assert.equal(patched.outfit, 'crimson heavy cloak');
  assert.equal(patched.ref_image_id, 'demo-gal-3');

  // DELETE character
  const delRes = await demoApi(`/api/studio/characters/${encodeURIComponent('legacy-local-1')}`, {
    method: 'DELETE',
  });
  assert.equal(delRes.ok, true);
  const afterDel = await demoApi('/api/studio/characters');
  assert.ok(!afterDel.some(c => c.id === 'legacy-local-1'));

  // Enriched Studio Versions CRUD
  const verSaved = await demoApi('/api/studio/versions', {
    method: 'POST',
    body: JSON.stringify({
      project: '星屑残响',
      chapter: '第1话',
      pipelineId: 'doujinshi',
      note: '精修对白与首版分格',
      script: '星野：原稿完成了！',
      characters: [{ name: '星野' }, { name: '白羽' }],
      shots: [{ title: 'P01' }, { title: 'P02' }, { title: 'P03' }],
      panelSlots: [
        { imageId: 'demo-gal-1', dialogue: '原稿完成了！' },
        { imageId: '', dialogue: '太棒了！' },
        { imageId: '', dialogue: '' },
      ],
    }),
  });
  assert.equal(verSaved.note, '精修对白与首版分格');
  assert.equal(verSaved.character_count, 2);
  assert.equal(verSaved.shot_count, 3);
  assert.equal(verSaved.filled_panel_count, 2);

  const verList = await demoApi('/api/studio/versions');
  assert.equal(verList.length, 1);
  assert.equal(verList[0].note, '精修对白与首版分格');
  assert.equal(verList[0].filled_panel_count, 2);

  const verFull = await demoApi(`/api/studio/versions/${encodeURIComponent(verSaved.id)}`);
  assert.equal(verFull.draft.script, '星野：原稿完成了！');

  await demoApi(`/api/studio/versions/${encodeURIComponent(verSaved.id)}`, { method: 'DELETE' });
  assert.equal((await demoApi('/api/studio/versions')).length, 0);

  // Verify normalizeGlobalCharacter & summarizeStudioVersion pure helpers directly
  const normChar = normalizeGlobalCharacter({ name: '测试角色', refImageId: 'g-99', tags: '1boy, 剑士' });
  assert.equal(normChar.ref_image_id, 'g-99');
  assert.equal(normChar.gender_tag, '1boy');
  const legacyVer = summarizeStudioVersion({
    characters: [{ name: 'A' }],
    shots: [{}, {}],
    panelSlots: [{ image_id: 'x' }],
    note: '旧版备注',
  });
  assert.equal(legacyVer.character_count, 1);
  assert.equal(legacyVer.shot_count, 2);
  assert.equal(legacyVer.filled_panel_count, 1);
  assert.equal(legacyVer.note, '旧版备注');

  resetDemoState('/');
});

test('Creative Studio UI guards: AssetThumbPicker replaces blind asset selects, no window.confirm, and multi-line wrapped speech bubbles', () => {
  const studioComponents = [
    'ProjectCenter.jsx',
    'CharacterBiblePanel.jsx',
    'FinalizerPanel.jsx',
    'PageLayoutEditor.jsx',
    'DramaVideoFinalizer.jsx',
  ];
  for (const file of studioComponents) {
    const src = fs.readFileSync(path.join(ROOT, 'web/src/components/studio', file), 'utf8');
    assert.match(src, /AssetThumbPicker/, `${file} must use visual AssetThumbPicker`);
    assert.doesNotMatch(src, /mergeSelectedAssets\([^)]*\)\.map\([^)]*<option/, `${file} must not render blind asset <select> options`);
    assert.doesNotMatch(src, /\b(?:window\.)?confirm\s*\(/, `${file} must not use blocking native window.confirm()`);
  }

  const css = fs.readFileSync(path.join(ROOT, 'web/src/creative-studio.css'), 'utf8');
  const bubbleRule = css.match(/\.editable-page\s+\[data-tool="bubble"\][\s\S]*?\{[\s\S]*?\}/);
  assert.ok(bubbleRule, 'Canvas bubble CSS rule must exist');
  assert.match(bubbleRule[0], /white-space:\s*pre-wrap/);
  assert.doesNotMatch(bubbleRule[0], /white-space:\s*nowrap/);
  assert.match(css, /\.studio-cast-row-title\s+small\s*\{[\s\S]*?display:\s*block/);
  assert.match(css, /\.studio-strip-media\s+img\s*\{[\s\S]*?object-fit:\s*contain/);
});
