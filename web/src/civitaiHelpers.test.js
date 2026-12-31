import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  CIVITAI_MODEL_TYPES,
  CIVITAI_BASE_MODELS,
  CIVITAI_SORTS,
  buildCivitaiSearchUrl,
  formatCompactCount,
  maskTokenPreview,
  parseCivitaiInputHint,
  getCivitaiModelUrl,
  defaultDriveKindForCivitaiType,
  coverGradientForSeed,
  inferActiveFamily,
  isLoraFamilyMatch,
  sortLorasForContext,
  resolveLoraRecord,
  hasTriggerInPrompt,
  toggleTriggerInPrompt,
  buildCivitaiApiSnippets,
} from './civitaiHelpers.js';
import {
  handlesCivitaiDemoPath,
  civitaiDemoApi,
  resetCivitaiDemoState,
} from './civitaiDemo.js';
import { compileMossLayout } from './mossLayout.js';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');

test('buildCivitaiSearchUrl encodes query, filters, sort, nsfw, limit and page cleanly', () => {
  const url = buildCivitaiSearchUrl({
    q: 'ink style',
    types: 'LORA',
    base_model: 'Illustrious',
    sort: 'Highest Rated',
    nsfw: false,
    limit: 12,
    page: 2,
  });
  assert.ok(url.startsWith('/api/civitai/search?'));
  const parsed = new URL(url, 'https://example.local');
  assert.equal(parsed.searchParams.get('q'), 'ink style');
  assert.equal(parsed.searchParams.get('types'), 'LORA');
  assert.equal(parsed.searchParams.get('base_model'), 'Illustrious');
  assert.equal(parsed.searchParams.get('sort'), 'Highest Rated');
  assert.equal(parsed.searchParams.get('nsfw'), 'false');
  assert.equal(parsed.searchParams.get('limit'), '12');
  assert.equal(parsed.searchParams.get('page'), '2');

  assert.deepEqual(CIVITAI_MODEL_TYPES.map(([id]) => id), ['LORA', 'LoCon', 'Checkpoint']);
  assert.ok(CIVITAI_BASE_MODELS.some(([id]) => id === 'Illustrious'));
  assert.ok(CIVITAI_BASE_MODELS.some(([id]) => id === 'Flux.1 D'));
  assert.deepEqual(CIVITAI_SORTS.map(([id]) => id), ['Highest Rated', 'Most Downloaded', 'Newest']);
});

test('parseCivitaiInputHint detects model URLs, version URLs, download URLs, numeric IDs, and AIR URNs', () => {
  const modelUrl = parseCivitaiInputHint('https://civitai.com/models/2543841');
  assert.equal(modelUrl.kind, 'url');
  assert.equal(modelUrl.modelId, 2543841);
  assert.equal(modelUrl.versionId, null);
  assert.equal(modelUrl.valid, true);

  const verUrl = parseCivitaiInputHint('https://civitai.com/models/2543841/demo-name?modelVersionId=3430983');
  assert.equal(verUrl.kind, 'url');
  assert.equal(verUrl.modelId, 2543841);
  assert.equal(verUrl.versionId, 3430983);
  assert.equal(verUrl.valid, true);

  const dlUrl = parseCivitaiInputHint('https://civitai.com/api/download/models/3430983?type=Model');
  assert.equal(dlUrl.kind, 'download_url');
  assert.equal(dlUrl.versionId, 3430983);
  assert.equal(dlUrl.valid, true);

  const air = parseCivitaiInputHint('urn:air:sdxl:lora:civitai:2543841@3430983');
  assert.equal(air.kind, 'air');
  assert.equal(air.modelId, 2543841);
  assert.equal(air.versionId, 3430983);
  assert.equal(air.valid, true);

  const numeric = parseCivitaiInputHint('3430983');
  assert.equal(numeric.kind, 'id');
  assert.equal(numeric.modelId, 3430983);
  assert.equal(numeric.valid, true);

  assert.equal(parseCivitaiInputHint('').kind, 'empty');
  assert.equal(parseCivitaiInputHint('not-a-civitai-link').valid, false);
});

test('formatCompactCount, maskTokenPreview, getCivitaiModelUrl, coverGradientForSeed, and drive kind mapping', () => {
  assert.equal(formatCompactCount(842), '842');
  assert.equal(formatCompactCount(48210), '48.2K');
  assert.equal(formatCompactCount(1_350_000), '1.35M');

  assert.equal(maskTokenPreview('civitai_secret_9a2f'), 'civi...9a2f');
  assert.equal(maskTokenPreview('abc123'), 'ab...23');
  assert.equal(maskTokenPreview(''), '');

  assert.equal(
    getCivitaiModelUrl({ civitai_model_id: 2543841, civitai_version_id: 3430983 }),
    'https://civitai.com/models/2543841?modelVersionId=3430983',
  );
  assert.equal(
    getCivitaiModelUrl({ civitai_url: 'https://civitai.com/models/999' }),
    'https://civitai.com/models/999',
  );
  assert.equal(getCivitaiModelUrl({ name: 'plain' }), '');

  assert.equal(defaultDriveKindForCivitaiType('LORA'), 'loras');
  assert.equal(defaultDriveKindForCivitaiType('LoCon'), 'loras');
  assert.equal(defaultDriveKindForCivitaiType('Checkpoint'), 'checkpoints');
  assert.match(coverGradientForSeed('2543841'), /^linear-gradient\(/);
});

test('family inference, family matching, sorting, and LoRA record resolution prioritize active workflow family', () => {
  const models = [
    { id: 'm-il', name: 'WAI Illustrious v17', filename: 'wai_illustrious_sdxl_v17.safetensors', family: 'Illustrious / SDXL', kind: 'checkpoint', status: 'ready' },
    { id: 'l-moss', name: 'MOSS CGI', filename: 'moss_cgi.safetensors', family: 'MOSS', kind: 'lora', status: 'ready' },
    { id: 'l-il-drive', name: 'IL Style Drive', filename: 'il_style.safetensors', family: 'Illustrious', kind: 'lora', status: 'drive', civitai_version_id: 3430983, trigger_words: ['wangzhe_25d'] },
    { id: 'l-il-ready', name: 'IL Style Ready', filename: 'il_ready.safetensors', family: 'Illustrious', kind: 'lora', status: 'ready' },
    { id: 'l-anima', name: 'Anima CG', filename: 'anima_cg.safetensors', family: 'Anima', kind: 'lora', status: 'ready' },
  ];

  assert.equal(inferActiveFamily({ id: 'moss-sft', name: 'MOSS SFT' }, {}, models), 'MOSS');
  assert.equal(inferActiveFamily(null, { model: 'm-il' }, models), 'Illustrious');
  assert.equal(inferActiveFamily({ id: 'anima-base', name: 'Anima Base' }, {}, models), 'Anima');

  assert.equal(isLoraFamilyMatch(models[2], 'Illustrious'), true);
  assert.equal(isLoraFamilyMatch(models[1], 'Illustrious'), false);
  assert.equal(isLoraFamilyMatch(models[1], 'MOSS'), true);

  const lorasOnly = models.filter(m => m.kind === 'lora');
  const sortedForIL = sortLorasForContext(lorasOnly, 'Illustrious');
  assert.deepEqual(sortedForIL.map(x => x.id), ['l-il-ready', 'l-il-drive', 'l-moss', 'l-anima']);

  assert.equal(resolveLoraRecord({ id: 'l-il-drive' }, models)?.name, 'IL Style Drive');
  assert.equal(resolveLoraRecord({ name: 'il_style.safetensors' }, models)?.id, 'l-il-drive');
  assert.equal(resolveLoraRecord({ civitai_version_id: 3430983 }, models)?.id, 'l-il-drive');
});

test('hasTriggerInPrompt and toggleTriggerInPrompt toggle cleanly in both plain prompt and MOSS layout JSON', () => {
  // Plain prompt append & remove
  const p1 = '1girl, warm lantern light';
  assert.equal(hasTriggerInPrompt(p1, 'wangzhe_25d'), false);
  const added = toggleTriggerInPrompt(p1, 'wangzhe_25d');
  assert.equal(added.added, true);
  assert.equal(added.prompt, '1girl, warm lantern light, wangzhe_25d');
  assert.equal(hasTriggerInPrompt(added.prompt, 'wangzhe_25d'), true);
  assert.equal(hasTriggerInPrompt(added.prompt, 'wangzhe'), false);

  const removed = toggleTriggerInPrompt(added.prompt, 'wangzhe_25d');
  assert.equal(removed.added, false);
  assert.equal(removed.prompt, '1girl, warm lantern light');
  assert.equal(hasTriggerInPrompt(removed.prompt, 'wangzhe_25d'), false);

  // MOSS layout JSON prompt append & remove
  const mossJson = compileMossLayout({
    width: 832,
    height: 1248,
    bbox_coord_space: 'abs',
    bbox_format: 'xyxy',
    summary: { canvas: 'single', caption: 'dramatic twilight shrine portrait' },
    items: [{ label: 'character', caption: 'heroine in crimson silk', bbox: [64, 64, 768, 1184] }],
  });

  const mossAdded = toggleTriggerInPrompt(mossJson, 'oblivion cgi style');
  assert.equal(mossAdded.added, true);
  assert.equal(hasTriggerInPrompt(mossAdded.prompt, 'oblivion cgi style'), true);
  const parsedAdded = JSON.parse(mossAdded.prompt);
  assert.match(parsedAdded.summary.caption, /^oblivion cgi style, dramatic twilight shrine portrait/);

  const mossRemoved = toggleTriggerInPrompt(mossAdded.prompt, 'oblivion cgi style');
  assert.equal(mossRemoved.added, false);
  assert.equal(hasTriggerInPrompt(mossRemoved.prompt, 'oblivion cgi style'), false);
  assert.equal(JSON.parse(mossRemoved.prompt).summary.caption, 'dramatic twilight shrine portrait');
});

test('buildCivitaiApiSnippets generates valid curl and Python examples for pull, v1 generations, and tasks', () => {
  const snippets = buildCivitaiApiSnippets({
    origin: 'http://127.0.0.1:8000',
    apiKey: 'ds-test-key',
    sampleVersionId: 3430983,
  });
  assert.match(snippets.pull.curl, /POST "http:\/\/127\.0\.0\.1:8000\/api\/civitai\/pull"/);
  assert.match(snippets.pull.curl, /Bearer ds-test-key/);
  assert.match(snippets.pull.python, /\/api\/civitai\/pull/);

  assert.match(snippets.generate_v1.curl, /\/v1\/images\/generations/);
  assert.match(snippets.generate_v1.curl, /"civitai_version_id": 3430983/);
  assert.match(snippets.generate_v1.curl, /"auto_trigger_words": true/);
  assert.match(snippets.generate_v1.python, /"auto_trigger_words": True/);

  assert.match(snippets.generate_tasks.curl, /\/api\/tasks/);
  assert.match(snippets.generate_tasks.python, /my_lora\.safetensors:0\.8/);

  assert.match(snippets.civitai_post.curl, /\/api\/civitai\/posts/);
  assert.match(snippets.civitai_post.python, /"gallery_ids"/);
  assert.match(snippets.hf_upload.curl, /\/api\/huggingface\/upload/);
  assert.match(snippets.hf_upload.python, /"repo_id"/);
});

test('civitaiDemo covers Civitai upload/post and HuggingFace search/resolve/pull/upload with token & path guards', async () => {
  resetCivitaiDemoState();
  const demoState = {
    models: [],
    modelDownloads: [],
    gallery: [{ id: 'demo-g1', width: 832, height: 1216, media_type: 'image', params: { prompt: '1girl', steps: 28 } }],
  };

  // Host path rejection
  await assert.rejects(
    civitaiDemoApi('/api/civitai/posts', { method: 'POST', body: JSON.stringify({ file_path: '/etc/passwd' }) }, demoState),
    /宿主机文件路径/,
  );
  await assert.rejects(
    civitaiDemoApi('/api/huggingface/upload', { method: 'POST', body: JSON.stringify({ local_path: '/etc/passwd' }) }, demoState),
    /宿主机文件路径/,
  );

  // HF upload blocked when HF token not configured yet
  await assert.rejects(
    civitaiDemoApi('/api/huggingface/upload', { method: 'POST', body: JSON.stringify({ repo_id: 'u/r', gallery_id: 'demo-g1' }) }, demoState),
    /HuggingFace Token/,
  );

  // Civitai draft -> publish -> get lifecycle in Demo
  const draft = await civitaiDemoApi(
    '/api/civitai/posts',
    { method: 'POST', body: JSON.stringify({ gallery_ids: ['demo-g1'], title: 'Demo Draft', nsfw: true, publish: false }) },
    demoState,
  );
  assert.equal(draft.status, 'draft');
  assert.ok(draft.tags.includes('nsfw'));
  const pub = await civitaiDemoApi(`/api/civitai/posts/${draft.post_id}/publish`, { method: 'POST' }, demoState);
  assert.equal(pub.status, 'published');
  const got = await civitaiDemoApi(`/api/civitai/posts/${draft.post_id}`, {}, demoState);
  assert.equal(got.published, true);

  // HF search, resolve, pull, and upload after configuring token
  await civitaiDemoApi(
    '/api/integrations/tokens',
    { method: 'POST', body: JSON.stringify({ hf_token: 'hf_demo_tok_9999', use_hf_mirror: true }) },
    demoState,
  );
  const hfSearch = await civitaiDemoApi('/api/huggingface/search?q=MOSS', {}, demoState);
  assert.equal(hfSearch.endpoint, 'https://hf-mirror.com');
  assert.equal(hfSearch.items.length, 1);

  const hfPulled = await civitaiDemoApi('/api/huggingface/pull', { method: 'POST', body: JSON.stringify({ source: 'Comfy-Org/MOSS-Image' }) }, demoState);
  assert.equal(hfPulled.resolved.kind, 'vae');

  const hfUp = await civitaiDemoApi(
    '/api/huggingface/upload',
    { method: 'POST', body: JSON.stringify({ repo_id: 'demo/art', gallery_id: 'demo-g1', path_in_repo: 'art/g1.png' }) },
    demoState,
  );
  assert.equal(hfUp.ok, true);
  assert.equal(hfUp.files[0].path, 'art/g1.png');
});

test('civitaiDemo handles token persistence, search, resolve, pull into demo state, and /api/loras cleanly', async () => {
  resetCivitaiDemoState();
  assert.equal(handlesCivitaiDemoPath('/api/integrations/tokens'), true);
  assert.equal(handlesCivitaiDemoPath('/api/civitai/search?q=ink'), true);
  assert.equal(handlesCivitaiDemoPath('/api/civitai/resolve'), true);
  assert.equal(handlesCivitaiDemoPath('/api/civitai/pull'), true);
  assert.equal(handlesCivitaiDemoPath('/api/loras?family=MOSS'), true);
  assert.equal(handlesCivitaiDemoPath('/api/tasks'), false);

  const demoState = { models: [], modelDownloads: [] };

  const initialTokens = await civitaiDemoApi('/api/integrations/tokens', {}, demoState);
  assert.equal(initialTokens.civitai_configured, true);
  assert.equal(initialTokens.civitai_token_preview, 'civi...9a2f');

  const updatedTokens = await civitaiDemoApi(
    '/api/integrations/tokens',
    { method: 'POST', body: JSON.stringify({ hf_token: 'hf_demo_1234567890', use_hf_mirror: true }) },
    demoState,
  );
  assert.equal(updatedTokens.hf_configured, true);
  assert.equal(updatedTokens.hf_token_preview, 'hf_d...7890');
  assert.equal(updatedTokens.use_hf_mirror, true);

  const clearedTokens = await civitaiDemoApi(
    '/api/integrations/tokens',
    { method: 'POST', body: JSON.stringify({ clear_civitai: true }) },
    demoState,
  );
  assert.equal(clearedTokens.civitai_configured, false);
  assert.equal(clearedTokens.civitai_token_preview, '');

  const searchRes = await civitaiDemoApi('/api/civitai/search?types=LORA&base_model=Illustrious&sort=Highest%20Rated&limit=12&page=1', {}, demoState);
  assert.ok(searchRes.items.length >= 2);
  assert.ok(searchRes.items[0].versions.length >= 1);
  assert.equal(searchRes.items[0].versions[0].already_in_drive, false);

  const resolved = await civitaiDemoApi(
    '/api/civitai/resolve',
    { method: 'POST', body: JSON.stringify({ input: 'https://civitai.com/models/2543841?modelVersionId=3430983' }) },
    demoState,
  );
  assert.equal(resolved.ok, true);
  assert.equal(resolved.model.model_id, 2543841);
  assert.equal(resolved.model.selected_version_id, 3430983);

  const pulled = await civitaiDemoApi(
    '/api/civitai/pull',
    {
      method: 'POST',
      body: JSON.stringify({
        input: 'https://civitai.com/models/2543841?modelVersionId=3430983',
        version_id: 3430983,
        kind: 'loras',
        also_cache_gpu: true,
      }),
    },
    demoState,
  );
  assert.equal(pulled.ok, true);
  assert.equal(pulled.job.civitai_version_id, 3430983);
  assert.ok(pulled.job.drive_file_id);
  assert.equal(demoState.modelDownloads.length, 1);
  assert.equal(demoState.models.length, 1);
  assert.equal(demoState.models[0].civitai_version_id, 3430983);

  const searchAfter = await civitaiDemoApi('/api/civitai/search?q=WangZhe&types=LORA', {}, demoState);
  assert.equal(searchAfter.items[0].versions[0].already_in_drive, true);

  const loras = await civitaiDemoApi('/api/loras?family=Illustrious', {}, demoState);
  assert.equal(loras.length, 1);
  assert.equal(loras[0].civitai_model_id, 2543841);
  assert.ok(loras[0].trigger_words.includes('wangzhe_25d'));
});

test('Merge conflict guard & stylesheet wiring: main.jsx imports civitai-mobile.css after styles.css', () => {
  const mainJsx = fs.readFileSync(path.join(ROOT, 'web/src/main.jsx'), 'utf8');
  const stylesIdx = mainJsx.indexOf('./styles.css');
  const mobileIdx = mainJsx.indexOf('./civitai-mobile.css');
  assert.ok(stylesIdx >= 0 && mobileIdx > stylesIdx, 'civitai-mobile.css must be imported after styles.css');

  const mobileCss = fs.readFileSync(path.join(ROOT, 'web/src/civitai-mobile.css'), 'utf8');
  assert.match(mobileCss, /@media\s*\(max-width:\s*768px\)/);
  assert.match(mobileCss, /env\(safe-area-inset-bottom\)/);
  assert.match(mobileCss, /max-height:\s*90dvh/);
  assert.match(mobileCss, /font-size:\s*16px/);
});

test('buildCivitaiApiSnippets preserves literal true/false/null words inside prompt strings and demoApi forwards Civitai paths', async () => {
  const { demoApi, resetDemoState } = await import('./demoApi.js');
  const snippets = buildCivitaiApiSnippets({
    origin: 'http://127.0.0.1:8000/',
    apiKey: 'ds-edge',
    samplePrompt: 'true love, false dawn, null void, "quoted" \\ backslash',
  });
  assert.match(snippets.generate_v1.python, /"prompt": "true love, false dawn, null void, \\"quoted\\" \\\\ backslash"/);
  assert.match(snippets.generate_v1.python, /"auto_trigger_words": True/);

  resetDemoState('/');
  const cfg = await demoApi('/api/civitai/config');
  assert.equal(cfg.civitai_configured, true);
  const searchViaDemoApi = await demoApi('/api/civitai/search?q=WangZhe&types=LORA');
  assert.ok(Array.isArray(searchViaDemoApi.items) && searchViaDemoApi.items.length >= 1);
});
