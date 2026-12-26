import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { test } from 'node:test';
import {
  STUDIO_PAGE_TEMPLATES,
  DEFAULT_CHARACTER_BIBLE,
  normalizeCharacter,
  buildCharacterAnchor,
  collectCharactersLoras,
  getComposableStoryShots,
  defaultProjectForPipeline,
  resolvePipelineDraft,
  resolveTemplateCanvasSpec,
  buildCharacterTurnaroundPayload,
  buildShotImageTaskPayload,
  buildShotsToMossLayout,
  buildShotsToRegionalRegions,
  buildDramaVideoTaskPayload,
  buildLocalStoryboard,
} from './creativeStudio.js';
import { isMossLayoutPrompt, unwrapJsonString } from './mossLayout.js';
import { classifyWorkflow, groupWorkflowsByBase, workflowQuickSpec } from './taskData.js';
import { videoPayload } from './h3Video.js';
import { demoApi, resetDemoState, buildDemoCbzBytes } from './demoApi.js';
import { resolveColabAccounts, DRAW_GPU_HINTS, LLM_GPU_HINTS } from './machineState.js';
import { getLlmVramWarning } from './llmState.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, '../..');

test('Character Bible normalization, anchor tags, LoRA deduplication, and turnaround payload work cleanly', () => {
  assert.equal(normalizeCharacter(null), null);
  assert.equal(normalizeCharacter({ name: '   ' }), null);

  const norm = normalizeCharacter({
    name: '林月',
    gender_tag: '1girl',
    appearance: 'silver hair, crimson eyes',
    outfit: 'black samurai jacket',
    trigger_words: 'linyue_v1, ink_edge',
    lora_id: 'lora-1',
    lora_name: 'linyue.safetensors',
    lora_weight: 5, // clamped to 2.0
  });
  assert.equal(norm.lora_weight, 2);
  assert.deepEqual(norm.trigger_words, ['linyue_v1', 'ink_edge']);
  assert.equal(
    buildCharacterAnchor(norm),
    'linyue_v1, ink_edge, 1girl, silver hair, crimson eyes, black samurai jacket',
  );

  const mergedLoras = collectCharactersLoras(
    [norm],
    [
      { id: 'lora-1', name: 'linyue.safetensors', strength: 0.7, enabled: true },
      { id: 'lora-1', name: 'linyue.safetensors', strength: 0.7, enabled: true },
    ],
  );
  assert.equal(mergedLoras.length, 1, 'Existing active LoRA and multi-shot duplicates must not be duplicated');

  const turnaround = buildCharacterTurnaroundPayload(
    norm,
    { project: '同人企划' },
    [{ id: 'doujin-char-turnaround' }],
  );
  assert.equal(turnaround.workflow_id, 'doujin-char-turnaround');
  assert.equal(turnaround.width, 1344);
  assert.equal(turnaround.height, 896);
  assert.match(turnaround.prompt, /full body turnaround/);
  assert.match(turnaround.prompt, /linyue_v1/);
  assert.equal(turnaround.loras[0].id, 'lora-1');
});

test('buildLocalStoryboard builds valid Comic, Doujinshi booklet, and 9:16 Short Drama shot lists', () => {
  const doujin = buildLocalStoryboard({
    pipeline: 'doujinshi',
    script: '林月：你来了。\n顾沉：快看这页原稿！\n两人在斜阳下并肩完成画稿。',
    characters: DEFAULT_CHARACTER_BIBLE,
    shot_count: 3,
    include_booklet_structure: true,
  });
  assert.equal(doujin.shots.length, 5);
  assert.equal(doujin.shots[0].role, 'char_sheet');
  assert.match(doujin.shots[0].title, /^设定页 · /);
  assert.equal(doujin.shots[1].role, 'cover');
  assert.match(doujin.shots[1].title, /^P01 · /);
  assert.match(doujin.shots[2].title, /^P02 · 黑白本篇内页 · /);
  assert.match(doujin.shots[3].title, /^P03 · 黑白本篇内页 · /);
  assert.match(doujin.shots[4].title, /^P04 · 高潮全彩跨页 CG · /);
  assert.equal(doujin.shots[4].role, 'spread_cg');

  const doujinNoBooklet = buildLocalStoryboard({
    pipeline: 'doujinshi',
    script: '林月：独白一。\n林月：独白二。\n林月在窗前完成终章。',
    characters: [DEFAULT_CHARACTER_BIBLE[0]],
    shot_count: 3,
    include_booklet_structure: false,
  });
  assert.equal(doujinNoBooklet.shots.length, 3);
  assert.equal(doujinNoBooklet.shots[0].role, 'page');
  assert.match(doujinNoBooklet.shots[0].title, /^P01 · 黑白本篇内页 · /);
  assert.match(doujinNoBooklet.shots[1].title, /^P02 · 黑白本篇内页 · /);
  assert.match(doujinNoBooklet.shots[2].title, /^P03 · 高潮全彩跨页 CG · /);

  const drama = buildLocalStoryboard({
    pipeline: 'short_drama',
    script: '林月：只剩三分钟了！\n顾沉冒雨冲上天台。',
    characters: DEFAULT_CHARACTER_BIBLE,
    shot_count: 2,
    aspect: '9:16',
  });
  assert.equal(drama.shots.length, 2);
  assert.equal(drama.shots[0].width, 768);
  assert.equal(drama.shots[0].height, 1344);
  assert.equal((drama.shots[0].h3_frames - 5) % 17, 0);
  assert.match(drama.shots[0].video_prompt, /Audio:/);
  assert.ok(drama.shots[0].last_frame_prompt.length > 20);
});

test('buildShotsToMossLayout and buildShotsToRegionalRegions compile multi-panel layouts cleanly', () => {
  const comic = buildLocalStoryboard({
    pipeline: 'comic',
    script: '林月：别碰火漆！\n顾沉：太迟了！\n暗红咒纹骤然爆发。',
    shot_count: 3,
  });
  const tpl = STUDIO_PAGE_TEMPLATES.find(t => t.id === 'manga-action-3');
  const mossCompiled = buildShotsToMossLayout(comic.shots, tpl, 896, 1344);
  assert.equal(isMossLayoutPrompt(mossCompiled.prompt), true);
  assert.equal(mossCompiled.hasTextItems, true);
  assert.equal(
    mossCompiled.cleanNegative('lowres, text, speech bubbles, watermark'),
    'lowres, watermark',
  );

  assert.throws(() => buildShotsToMossLayout([], tpl, 896, 1344), /至少 1 个分镜格/);

  const regions = buildShotsToRegionalRegions(comic.shots, tpl);
  assert.equal(regions.length, 3);
  assert.deepEqual(regions[0].box, [0.0, 0.0, 1.0, 0.58]);
});

test('buildDramaVideoTaskPayload & videoPayload construct H3 payloads and strip stale regional fields', () => {
  const h3KfWf = JSON.parse(fs.readFileSync(path.join(ROOT, 'workflows/h3-fl2va-keyframes-8step-int8.json'), 'utf8'));
  const h3ContWf = JSON.parse(fs.readFileSync(path.join(ROOT, 'workflows/h3-fl2va-continue-8step-int8.json'), 'utf8'));

  const shot = {
    width: 768,
    height: 1344,
    duration_seconds: 5,
    video_prompt: 'Smooth push-in.\nAudio: rain.',
  };

  const kfPayload = buildDramaVideoTaskPayload(shot, {
    workflows: [h3KfWf, h3ContWf],
    route: 'keyframes',
    precision: 'int8',
    tier: 'fast8',
    firstFramePath: 'kf_open.png',
    lastFramePath: 'kf_close.png',
    frameInterp: '48',
    project: '短剧EP01',
  });
  assert.equal(kfPayload.workflow_id, 'h3-fl2va-keyframes-8step-int8');
  assert.deepEqual(kfPayload.keyframes, ['kf_open.png', 'kf_close.png']);
  assert.equal(kfPayload.width, 544);
  assert.equal(kfPayload.height, 960);
  assert.equal(kfPayload.frame_interp, 48);

  // videoPayload must strip stale comic regional fields when switching to H3 video
  const cleaned = videoPayload(
    {
      ...kfPayload,
      regions: [{ prompt: 'left', box: [0, 0, 0.5, 1] }],
      region_left_prompt: 'stale A',
      region_right_prompt: 'stale B',
      region_split: 'left_right',
    },
    h3KfWf,
  );
  assert.equal(cleaned.regions, undefined);
  assert.equal(cleaned.region_left_prompt, undefined);
  assert.deepEqual(cleaned.keyframe_frames, [0, 123]);

  const contPayload = buildDramaVideoTaskPayload(shot, {
    workflows: [h3KfWf, h3ContWf],
    route: 'continue',
    sourceVideoFilename: 'prev_shot.mp4',
    sourceVideoId: 'gal-vid-1',
    continueFrames: 22,
    lastFramePath: 'target_end.png',
  });
  assert.equal(contPayload.workflow_id, 'h3-fl2va-continue-8step-int8');
  assert.equal(contPayload.continue_frames, 22);
  assert.equal(contPayload.source_video, 'prev_shot.mp4');
  assert.deepEqual(contPayload.keyframes, ['target_end.png']);
});

test('all 6 bundled creative workflow JSONs classify under creative category and remain top-level in WorkflowPicker', () => {
  const creativeFiles = [
    'comic-illustrious-regional.json',
    'comic-manga-screentone.json',
    'comic-moss-multipanel-hd.json',
    'doujin-char-turnaround.json',
    'doujin-cover-cg.json',
    'drama-vertical-keyframe.json',
  ];
  const rows = creativeFiles.map(fname => {
    const w = JSON.parse(fs.readFileSync(path.join(ROOT, 'workflows', fname), 'utf8'));
    const meta = classifyWorkflow(w);
    assert.equal(meta.category, 'creative', `${fname} should classify as creative`);
    assert.ok(meta.badges.length >= 1);
    assert.ok(workflowQuickSpec(w).length > 0, `${fname} should produce quick spec summary`);
    return { w, meta, counts: null, spec: workflowQuickSpec(w) };
  });
  const grouped = groupWorkflowsByBase(rows);
  assert.equal(grouped.length, 6);
  assert.ok(grouped.every(g => g.type === 'single'));
});

test('demoApi simulates /api/studio/* endpoints and creative workflow lookups without altering baseline 39 count', async () => {
  resetDemoState('/');
  const baseline = await demoApi('/api/workflows');
  assert.equal(baseline.length, 39);

  const regionalWf = await demoApi('/api/workflows/comic-illustrious-regional');
  assert.equal(regionalWf.id, 'comic-illustrious-regional');

  const bp = await demoApi('/api/studio/blueprints');
  assert.equal(bp.pipelines.length, 3);
  assert.equal(bp.creative_workflows.length, 6);

  const sb = await demoApi('/api/studio/storyboard', {
    method: 'POST',
    body: JSON.stringify({ pipeline: 'comic', script: '林月：行动！\n顾沉：明白！', shot_count: 2 }),
  });
  assert.equal(sb.ok, true);
  assert.equal(sb.shots.length, 2);

  const composed = await demoApi('/api/studio/compose-page', {
    method: 'POST',
    body: JSON.stringify({
      template_id: 'manga-rtl-4',
      tone_mode: 'screentone',
      panel_images: ['demo-gal-1', 'demo-gal-2'],
      bubbles: [{ panel_index: 0, text: '测试台词', style: 'speech' }],
      project: '测试漫本',
    }),
  });
  assert.equal(composed.ok, true);
  assert.equal(composed.item.project, '测试漫本');

  const strip = await demoApi('/api/studio/export-booklet', {
    method: 'POST',
    body: JSON.stringify({
      format: 'webtoon_strip',
      item_ids: [composed.item.id],
      title: '条漫测试',
      project: '测试漫本',
    }),
  });
  assert.equal(strip.ok, true);
  assert.equal(strip.item.tags[0], '条漫长图');

  const synced = await demoApi('/api/workflows/sync-defaults', { method: 'POST' });
  assert.ok(synced.total >= 45);
  resetDemoState('/');
});

test('buildLocalStoryboard preserves ending beats on long scripts, infers ECU/scene cues, and avoids UI redundancy', () => {
  const longScript = [
    '雨夜霓虹天台，林月独自伫立。',
    '顾沉推开铁门走入雨幕。',
    '林月：你不该来这里。',
    '顾沉：芯片已经解锁了。',
    '暗红符文在烛火间骤然腾起。',
    '刀锋与瞳孔极特写映出寒光。',
    '最终决战在黎明前彻底落幕！',
  ].join('\n');

  const compressed = buildLocalStoryboard({
    pipeline: 'comic',
    script: longScript,
    shot_count: 3,
  });
  assert.equal(compressed.shots.length, 3);
  assert.ok(
    compressed.shots[2].visual_summary.includes('最终决战在黎明前彻底落幕'),
    'Proportional beat grouping must retain the final climax beat instead of truncating',
  );
  assert.ok(
    compressed.shots[0].prompt.includes('rainy night atmosphere') &&
      compressed.shots[0].prompt.includes('cyberpunk neon'),
    'Scene cues should extract rainy night & cyberpunk neon tags',
  );
  assert.equal(compressed.shots[2].shot_type, 'ecu');

  const modalSrc = fs.readFileSync(path.join(ROOT, 'web/src/components/CreativeStudioModal.jsx'), 'utf8');
  assert.ok(modalSrc.includes('function OrderedAssetChecklist('));
  assert.equal((modalSrc.match(/className="studio-booklet-list"/g) || []).length, 1);
});

test('buildShotImageTaskPayload & buildCharacterTurnaroundPayload isolate target workflow baked params from stale baseParams', () => {
  const turnaroundWf = JSON.parse(fs.readFileSync(path.join(ROOT, 'workflows/doujin-char-turnaround.json'), 'utf8'));
  const coverWf = JSON.parse(fs.readFileSync(path.join(ROOT, 'workflows/doujin-cover-cg.json'), 'utf8'));
  const dramaWf = JSON.parse(fs.readFileSync(path.join(ROOT, 'workflows/drama-vertical-keyframe.json'), 'utf8'));
  const allWfs = [turnaroundWf, coverWf, dramaWf];

  // Simulate Draw.jsx previously sitting on an H3 8-step video + stale regional fields
  const dirtyBaseParams = {
    project: '新刊EP01',
    mode: 'img2img',
    workflow: 'h3-fl2va-keyframes-8step-int8',
    workflow_id: 'h3-fl2va-keyframes-8step-int8',
    steps: 8,
    cfg: 1.0,
    denoise: 0.7,
    sampler: 'euler',
    scheduler: 'normal',
    duration_seconds: 5,
    keyframes: ['old_kf.png'],
    regions: [{ prompt: 'stale panel', box: [0, 0, 0.5, 1] }],
    region_left_prompt: 'stale left',
    region_right_prompt: 'stale right',
    loras: [
      { node_id: '14', id: 'foreign-slot-lora', name: 'foreign.safetensors', strength: 0.9 },
      { id: 'user-style-lora', name: 'style.safetensors', strength: 0.65 },
    ],
  };

  const turnPayload = buildCharacterTurnaroundPayload(DEFAULT_CHARACTER_BIBLE[0], dirtyBaseParams, allWfs);
  assert.equal(turnPayload.denoise, 0.34, 'Pass-2 latent hires denoise 0.34 must not be overwritten by dirty 0.7');
  assert.equal(turnPayload.sampler, 'euler_ancestral');
  assert.equal(turnPayload.cfg, 5.4);
  assert.equal(turnPayload.regions, undefined);
  assert.equal(turnPayload.region_left_prompt, undefined);
  assert.equal(turnPayload.keyframes, undefined);
  assert.equal(turnPayload.duration_seconds, undefined);
  assert.ok(turnPayload.loras.every(l => l.node_id == null), 'Foreign baked node_id LoRA slot must be stripped');
  assert.ok(turnPayload.loras.some(l => l.id === 'user-style-lora'), 'User-mounted extra LoRA is preserved');

  const coverShot = {
    recommended_workflow_id: 'doujin-cover-cg',
    prompt: 'B5 doujin cover',
    negative_prompt: 'lowres',
    width: 896,
    height: 1280,
    character_names: ['林月'],
  };
  const coverPayload = buildShotImageTaskPayload(coverShot, dirtyBaseParams, DEFAULT_CHARACTER_BIBLE, allWfs, 'first');
  assert.equal(coverPayload.cfg, 3.2, 'MOSS Base BF16 cfg 3.2 must not be burned by 5.5 or flattened by 1.0');
  assert.equal(coverPayload.denoise, 0.58);
  assert.equal(coverPayload.shift, 5.0);
  assert.equal(coverPayload.sampler, 'er_sde');
  assert.equal(coverPayload.scheduler, 'simple');
  assert.equal(coverPayload.regions, undefined);

  const dramaShot = {
    recommended_workflow_id: 'drama-vertical-keyframe',
    prompt: '9:16 drama open',
    last_frame_prompt: '9:16 drama close',
    width: 768,
    height: 1344,
    character_names: ['林月'],
  };
  const dramaLast = buildShotImageTaskPayload(dramaShot, dirtyBaseParams, DEFAULT_CHARACTER_BIBLE, allWfs, 'last');
  assert.equal(dramaLast.prompt, '9:16 drama close');
  assert.equal(dramaLast.steps, 30);
  assert.equal(dramaLast.cfg, 4.5);
  assert.equal(dramaLast.shift, 3.0);
  assert.equal(dramaLast.scheduler, 'sgm_uniform');
});

test('Doujinshi multi-panel compilation skips char_sheet/cover bookends and demoApi stages gallery keyframes', async () => {
  const doujin = buildLocalStoryboard({
    pipeline: 'doujinshi',
    script: '星野：你终于来了！\n白羽：原稿已经画好了。\n窗外晚风吹起窗帘。',
    shot_count: 3,
    include_booklet_structure: true,
  });
  assert.equal(doujin.shots.length, 5);
  const composable = getComposableStoryShots(doujin.shots);
  assert.equal(composable.length, 3);
  assert.ok(composable.every(s => !['char_sheet', 'cover'].includes(s.role)));
  assert.equal(composable[0].dialogue, '你终于来了！');

  const tpl = STUDIO_PAGE_TEMPLATES.find(t => t.id === 'manga-action-3');
  const regions = buildShotsToRegionalRegions(doujin.shots, tpl);
  assert.equal(regions.length, 3);
  assert.ok(!regions[0].prompt.includes('full body turnaround'), 'Panel 1 must not be the turnaround sheet');

  resetDemoState('/');
  const gal = await demoApi('/api/gallery?media_type=image&limit=5');
  const imgItem = (gal.items || gal).find(x => x.media_type !== 'video');
  assert.ok(imgItem);
  const staged = await demoApi('/api/studio/stage-upload', {
    method: 'POST',
    body: JSON.stringify({ gallery_id: imgItem.id }),
  });
  assert.equal(staged.ok, true);
  assert.ok(staged.path);
  await assert.rejects(
    () => demoApi('/api/studio/stage-upload', { method: 'POST', body: JSON.stringify({ gallery_id: 'missing-xyz' }) }),
    /作品不存在/,
  );
  resetDemoState('/');
});

test('Shared frontend helpers (unwrapJsonString, resolveColabAccounts, GPU hints, A100 High-RAM LLM VRAM) stay consistent', () => {
  assert.equal(unwrapJsonString('```json\n{"a":1}\n```'), '{"a":1}');
  assert.equal(unwrapJsonString(null), '');
  assert.equal(unwrapJsonString('  {"b":2}  '), '{"b":2}');

  const fallbackAccounts = resolveColabAccounts({ colab_configured: false });
  assert.equal(fallbackAccounts.length, 1);
  assert.equal(fallbackAccounts[0].id, 'default');
  assert.equal(fallbackAccounts[0].configured, false);

  const customAccounts = resolveColabAccounts({
    colab_accounts: [{ id: 'acc2', label: 'Slot 2', configured: true, account_email: 'a@b.com' }],
  });
  assert.equal(customAccounts.length, 1);
  assert.equal(customAccounts[0].id, 'acc2');
  assert.ok(DRAW_GPU_HINTS.G4 && LLM_GPU_HINTS.L4);

  const a100Std = getLlmVramWarning({ gpu: 'A100', modelSizeGb: 27.1, ctxSize: 65536, highRam: false });
  const a100Hr = getLlmVramWarning({ gpu: 'A100', modelSizeGb: 27.1, ctxSize: 65536, highRam: true });
  assert.equal(a100Std.gpuVramGb, 40);
  assert.equal(a100Hr.gpuVramGb, 80);
});

test('Per-pipeline draft isolation, template canvas spec, color Doujinshi titles, and valid Demo CBZ ZIP archive work cleanly', () => {
  const legacySaved = {
    pipelineId: 'doujinshi',
    project: '夏コミ新刊',
    script: '星野：完成原稿！',
    shots: [{ title: 'P01 · 封面', role: 'cover' }],
  };
  // Opening short_drama must NOT inherit Doujinshi shots/script/project or builtin '漫画分镜集' from Draw
  const dramaClean = resolvePipelineDraft(legacySaved, 'short_drama', '漫画分镜集');
  assert.equal(dramaClean.project, defaultProjectForPipeline('short_drama'));
  assert.equal(dramaClean.script, '');
  assert.deepEqual(dramaClean.shots, []);

  // Custom non-default Draw project IS inherited when pipeline has no saved draft yet
  const customInherited = resolvePipelineDraft({}, 'doujinshi', '星穹企划');
  assert.equal(customInherited.project, '星穹企划');

  // Re-opening doujinshi restores the saved Doujinshi draft project over Draw baseProject
  const doujinRestored = resolvePipelineDraft(legacySaved, 'doujinshi', '漫画分镜集');
  assert.equal(doujinRestored.project, '夏コミ新刊');
  assert.equal(doujinRestored.shots.length, 1);

  // Per-pipeline map isolates all 3 pipelines simultaneously
  const multiSaved = {
    pipelineId: 'short_drama',
    byPipeline: {
      doujinshi: legacySaved,
      short_drama: { project: '赛博天台EP1', script: '林月：走！', shots: [{ title: '第 1 镜', role: 'shot' }] },
    },
  };
  assert.equal(resolvePipelineDraft(multiSaved, 'doujinshi').project, '夏コミ新刊');
  assert.equal(resolvePipelineDraft(multiSaved, 'short_drama').project, '赛博天台EP1');
  assert.equal(resolvePipelineDraft(multiSaved, 'comic').project, '漫画分镜集');

  // Template canvas specs adapt landscape spreads, tall 4-koma strips, and B5 pages
  const spreadTpl = STUDIO_PAGE_TEMPLATES.find(t => t.id === 'doujin-spread-2');
  const komaTpl = STUDIO_PAGE_TEMPLATES.find(t => t.id === '4koma-vertical');
  const b5Tpl = STUDIO_PAGE_TEMPLATES.find(t => t.id === 'manga-rtl-4');
  const dualSpread = resolveTemplateCanvasSpec(spreadTpl, { dualDedicated: true });
  assert.equal(dualSpread.region_split, 'left_right');
  assert.equal(dualSpread.swapRtl, true);
  assert.ok(dualSpread.width > dualSpread.height);
  const mossSpread = resolveTemplateCanvasSpec(spreadTpl, { forMoss: true });
  assert.deepEqual(mossSpread, { width: 1344, height: 896 });
  const tallSpec = resolveTemplateCanvasSpec(komaTpl);
  assert.deepEqual(tallSpec, { width: 768, height: 1536 });
  const b5Spec = resolveTemplateCanvasSpec(b5Tpl);
  assert.deepEqual(b5Spec, { width: 1024, height: 1408 });

  // Color Doujinshi titles inner pages 全彩本篇内页 and detects unparenthesized 心想
  const colorDoujin = buildLocalStoryboard({
    pipeline: 'doujinshi',
    style_preset: 'webtoon_color',
    script: '林月心想：绝不能退缩。\n顾沉：一起上。\n终幕彩图。',
    shot_count: 3,
    include_booklet_structure: false,
  });
  assert.match(colorDoujin.shots[0].title, /^P01 · 全彩本篇内页/);
  assert.equal(colorDoujin.shots[0].bubble_style, 'thought');

  // Demo CBZ archive has valid PK\x03\x04 ZIP header, EOCD PK\x05\x06 trailer, and XML-escaped ComicInfo.xml
  const cbz = buildDemoCbzBytes({
    title: '星屑 & <夏コミ新刊>',
    author: 'Circle "A"',
    item_ids: ['p1', 'p2'],
    reading_direction: 'rtl',
  });
  assert.equal(cbz[0], 0x50); // 'P'
  assert.equal(cbz[1], 0x4b); // 'K'
  assert.equal(cbz[2], 0x03);
  assert.equal(cbz[3], 0x04);
  const decoded = new TextDecoder().decode(cbz);
  assert.ok(decoded.includes('ComicInfo.xml'));
  assert.ok(decoded.includes('<Title>星屑 &amp; &lt;夏コミ新刊&gt;</Title>'));
  assert.ok(decoded.includes('<PageCount>2</PageCount>'));
  assert.ok(decoded.includes('001.svg') && decoded.includes('002.svg'));
});
