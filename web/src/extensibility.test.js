import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  STANDARD_WORKFLOW_MAPPING_KEYS,
  registerWorkflowCategoryRule,
  unregisterWorkflowCategoryRule,
  resetWorkflowCategoryRules,
  listWorkflowCategoryRules,
  listWorkflowPickerCategories,
  normalizeWorkflowUiSchema,
  coerceUiSchemaValue,
  extractDefaultCustomParams,
  mergeCustomParamsForSubmission,
  classifyWorkflow,
  workflowParams,
} from './taskData.js';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');

test('registerWorkflowCategoryRule & listWorkflowCategoryRules support priority precedence and dynamic picker tabs', t => {
  t.after(() => resetWorkflowCategoryRules());

  const initialRules = listWorkflowCategoryRules();
  assert.ok(initialRules.length >= 7);
  assert.ok(initialRules.every(r => r.builtin));

  // Register custom rule (default priority 100 > built-in rules)
  registerWorkflowCategoryRule({
    id: 'ext:wan-video',
    match: w => String(w?.id || '').startsWith('wan-'),
    meta: {
      category: 'wan',
      categoryLabel: 'Wan 视频',
      route: 'wan_i2v',
      badges: ['Wan 2.1', '14B'],
    },
  });

  // Register higher-priority override rule (priority 150 > 100)
  registerWorkflowCategoryRule({
    id: 'ext:wan-pro',
    priority: 150,
    match: { idPrefix: 'wan-pro-', graphIncludes: 'wanvideomodelloader' },
    meta: w => ({
      category: 'wan',
      categoryLabel: 'Wan 视频',
      route: w.mode || 'wan_pro',
      badges: ['Wan Pro', 'FP8'],
    }),
  });

  const activeRules = listWorkflowCategoryRules();
  assert.equal(activeRules[0].id, 'ext:wan-pro');
  assert.equal(activeRules[0].priority, 150);
  assert.equal(activeRules[1].id, 'ext:wan-video');
  assert.equal(activeRules[1].priority, 100);

  const wanStd = classifyWorkflow({ id: 'wan-i2v-480p', workflow: {} });
  assert.equal(wanStd.category, 'wan');
  assert.equal(wanStd.categoryLabel, 'Wan 视频');
  assert.deepEqual(wanStd.badges, ['Wan 2.1', '14B']);

  const wanPro = classifyWorkflow({
    id: 'wan-pro-720p',
    mode: 'img2img',
    workflow: { '1': { class_type: 'WanVideoModelLoader', inputs: {} } },
  });
  assert.equal(wanPro.category, 'wan');
  assert.equal(wanPro.route, 'img2img');
  assert.deepEqual(wanPro.badges, ['Wan Pro', 'FP8']);

  // Picker categories automatically include registered custom categories
  const pickerCats = listWorkflowPickerCategories([]);
  assert.ok(pickerCats.some(([id, label]) => id === 'wan' && label === 'Wan 视频'));

  // Declarative workflow-level category metadata works without JS registration
  const fluxDecl = classifyWorkflow({
    id: 'ext-flux-dev',
    category: 'flux',
    category_label: 'Flux 方案',
    badges: ['Flux.1 Dev'],
    workflow: {},
  });
  assert.equal(fluxDecl.category, 'flux');
  assert.equal(fluxDecl.categoryLabel, 'Flux 方案');
  assert.deepEqual(fluxDecl.badges, ['Flux.1 Dev']);

  assert.equal(unregisterWorkflowCategoryRule('ext:wan-pro'), true);
  assert.equal(classifyWorkflow({ id: 'wan-pro-720p', workflow: {} }).badges[0], 'Wan 2.1');
});

test('normalizeWorkflowUiSchema combines explicit ui_schema and auto-inferred custom mapping keys', () => {
  assert.ok(STANDARD_WORKFLOW_MAPPING_KEYS.has('prompt'));
  assert.ok(STANDARD_WORKFLOW_MAPPING_KEYS.has('steps'));
  assert.ok(STANDARD_WORKFLOW_MAPPING_KEYS.has('shift'));

  const customWorkflow = {
    id: 'custom-flux-detailer',
    name: 'Flux Detailer Custom',
    mode: 'txt2img',
    ui_schema: [
      {
        key: 'guidance_scale',
        label: 'Flux Guidance',
        type: 'slider',
        min: 1,
        max: 10,
        step: 0.5,
        hint: '调节 Flux 蒸馏引导强度',
        group: '采样增强',
        target: '11.guidance',
      },
      {
        key: 'detail_preset',
        label: '细节档位',
        type: 'select',
        options: ['subtle', 'balanced', 'crisp'],
        default: 'balanced',
        group: '采样增强',
      },
      {
        key: 'tile_overlap',
        label: '分块重叠像素',
        type: 'int',
        min: 16,
        max: 256,
        default: 64,
        group: '分块精修',
      },
    ],
    mapping: {
      prompt: '6.text',
      negative_prompt: '7.text',
      steps: '3.steps',
      width: '5.width',
      height: '5.height',
      source_image: '20.image',
      guidance_scale: '11.guidance', // already in explicit ui_schema -> must not duplicate
      enable_seamless: '14.seamless', // boolean -> auto-inferred!
      cfg_rescale: '15.rescale', // float -> auto-inferred!
      style_suffix: '16.suffix', // string -> auto-inferred!
      latent_link: '17.samples', // node link array -> must be skipped!
    },
    workflow: {
      '6': { class_type: 'CLIPTextEncode', inputs: { text: 'a cat' } },
      '11': { class_type: 'FluxGuidance', inputs: { guidance: 3.5 } },
      '14': { class_type: 'SeamlessTile', inputs: { seamless: true } },
      '15': { class_type: 'RescaleCFG', inputs: { rescale: 0.7 } },
      '16': { class_type: 'PromptConcat', inputs: { suffix: 'masterpiece, ultra detailed' } },
      '17': { class_type: 'VAEDecode', inputs: { samples: ['3', 0] } },
      '20': { class_type: 'LoadImage', inputs: { image: 'placeholder.png' } },
    },
  };

  const schema = normalizeWorkflowUiSchema(customWorkflow);
  assert.deepEqual(
    schema.map(f => f.key),
    ['guidance_scale', 'detail_preset', 'tile_overlap', 'enable_seamless', 'cfg_rescale', 'style_suffix'],
  );

  // Explicit slider pulls default 3.5 from target node 11.guidance
  const guidanceField = schema.find(f => f.key === 'guidance_scale');
  assert.equal(guidanceField.type, 'slider');
  assert.equal(guidanceField.default, 3.5);
  assert.equal(guidanceField.min, 1);
  assert.equal(guidanceField.max, 10);
  assert.equal(guidanceField.step, 0.5);
  assert.equal(guidanceField.group, '采样增强');

  // Auto-inferred mapping descriptors
  const seamlessField = schema.find(f => f.key === 'enable_seamless');
  assert.equal(seamlessField.type, 'boolean');
  assert.equal(seamlessField.default, true);
  assert.equal(seamlessField.label, 'Enable Seamless');

  const rescaleField = schema.find(f => f.key === 'cfg_rescale');
  assert.equal(rescaleField.type, 'number');
  assert.equal(rescaleField.default, 0.7);

  const suffixField = schema.find(f => f.key === 'style_suffix');
  assert.equal(suffixField.type, 'text');
  assert.equal(suffixField.default, 'masterpiece, ultra detailed');
});

test('coerceUiSchemaValue, extractDefaultCustomParams, and mergeCustomParamsForSubmission enforce types & bounds', () => {
  const workflow = {
    id: 'ext-custom-wf',
    ui_schema: [
      { key: 'strength', label: 'Strength', type: 'slider', min: 0, max: 2, step: 0.05, default: 0.85 },
      { key: 'blocks', label: 'Blocks', type: 'int', min: 1, max: 40, default: 16 },
      { key: 'enable_hr', label: 'Enable HR', type: 'boolean', default: false },
      {
        key: 'quality_tier',
        label: 'Quality Tier',
        type: 'select',
        options: [
          { value: 720, label: '720p Fast' },
          { value: 1080, label: '1080p HD' },
        ],
        default: 1080,
      },
      { key: 'extra.tag', label: 'Extra Tag', type: 'text', default: 'cinematic' },
    ],
    workflow: { '1': { class_type: 'KSampler', inputs: { steps: 20 } } },
  };

  const schema = normalizeWorkflowUiSchema(workflow);
  const [strengthF, blocksF, hrF, tierF] = schema;

  assert.equal(coerceUiSchemaValue(strengthF, '2.75'), 2);
  assert.equal(coerceUiSchemaValue(strengthF, -1), 0);
  assert.equal(coerceUiSchemaValue(strengthF, 'not-a-number'), 0.85);
  assert.equal(coerceUiSchemaValue(blocksF, '19.6'), 20);
  assert.equal(coerceUiSchemaValue(hrF, 'true'), true);
  assert.equal(coerceUiSchemaValue(hrF, '0'), false);
  // HTML <select> passes string "720", coerced back to numeric option value 720
  assert.equal(coerceUiSchemaValue(tierF, '720'), 720);
  assert.equal(coerceUiSchemaValue(tierF, 'invalid_choice'), 1080);

  const defaults = extractDefaultCustomParams(workflow);
  assert.deepEqual(defaults, {
    strength: 0.85,
    blocks: 16,
    enable_hr: false,
    quality_tier: 1080,
    'extra.tag': 'cinematic',
  });

  const wp = workflowParams(workflow, []);
  assert.deepEqual(wp.custom_params, defaults);

  const submitted = mergeCustomParamsForSubmission(workflow, {
    prompt: 'hello',
    custom_params: {
      strength: '1.35',
      blocks: '99',
      enable_hr: 'true',
      quality_tier: '720',
      'extra.tag': 'anime key visual',
    },
  });
  assert.deepEqual(submitted.custom_params, {
    strength: 1.35,
    blocks: 40,
    enable_hr: true,
    quality_tier: 720,
    'extra.tag': 'anime key visual',
  });
  assert.equal(submitted.strength, 1.35);
  assert.equal(submitted.blocks, 40);
  assert.equal(submitted.enable_hr, true);
  assert.equal(submitted.quality_tier, 720);
  assert.equal(submitted.extra?.tag, 'anime key visual');
});

test('modular architecture boundaries keep Draw.jsx, Pickers.jsx, and taskData.js concise and extensible', () => {
  const countLines = rel => fs.readFileSync(path.join(ROOT, rel), 'utf8').split('\n').length;

  assert.ok(countLines('web/src/taskData.js') <= 80, 'taskData.js should be a concise re-export barrel');
  assert.ok(countLines('web/src/components/Pickers.jsx') <= 40, 'Pickers.jsx should be a concise re-export barrel');
  assert.ok(countLines('web/src/pages/Draw.jsx') <= 580, 'Draw.jsx should stay concise and modular');

  const panelSrc = fs.readFileSync(path.join(ROOT, 'web/src/components/draw/WorkflowCustomParamsPanel.jsx'), 'utf8');
  assert.match(panelSrc, /工作流扩展参数/);
  assert.match(panelSrc, /恢复默认/);
  assert.match(panelSrc, /normalizeWorkflowUiSchema/);
});
