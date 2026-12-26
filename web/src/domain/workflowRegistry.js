/**
 * Data-driven ComfyUI workflow classifier registry, declarative `ui_schema`
 * normalizer & type coercer, H3 variant matrix helpers, and parameter extraction.
 */

import { defaultParams } from '../defaultParams.js';
import { h3Mode, H3_VIDEO_NODES } from '../h3Video.js';
import {
  inspectWorkflowModels,
  isWorkflowReadyForFilter,
  groupWorkflowsByBase,
  collectMissingWorkflowModels,
} from './workflowInspection.js';

export {
  inspectWorkflowModels,
  isWorkflowReadyForFilter,
  groupWorkflowsByBase,
  collectMissingWorkflowModels,
};

/**
 * Standard core fields handled natively by the primary Drawing Workbench controls.
 * Non-standard mapping keys outside this set are automatically inferred into
 * declarative `ui_schema` controls when no explicit descriptor overrides them.
 */
export const STANDARD_WORKFLOW_MAPPING_KEYS = new Set([
  'prompt', 'negative_prompt', 'seed', 'steps', 'cfg', 'sampler', 'scheduler',
  'width', 'height', 'batch_size', 'denoise', 'shift', 'source_image',
  'mask_image', 'source_video', 'video_vae', 'length', 'fps',
]);

const DEDICATED_UI_MAPPING_ALIASES = new Set([
  'image', 'input_image', 'last_image', 'mask',
  'region_left_prompt', 'region_right_prompt', 'region_split',
  'model', 'vae', 'controlnet',
]);

const MEDIA_LOADER_CLASSES = new Set(['LoadImage', 'LoadImageMask', 'LoadVideo']);

const BASE_PICKER_CATEGORIES = [
  ['all', '全部'],
  ['creative', '漫剧/同人志'],
  ['video', '视频 H3'],
  ['moss', 'MOSS'],
  ['sdxl', 'SDXL 内置'],
  ['refine', 'AI 精修'],
  ['custom', '特色/自定义'],
];

export function h3VariantMeta(w) {
  if (!w) return null;
  const id = String(w.id || '').toLowerCase();
  const name = String(w.name || '');
  const nameLower = name.toLowerCase();
  const mode = h3Mode(w);
  if (!mode && !id.startsWith('h3-')) return null;

  let route = 'ref';
  if (mode === 'keyframes' || id.includes('keyframes')) route = 'keyframes';
  else if (mode === 'continue' || id.includes('continue')) route = 'continue';
  else if (id.endsWith('-text') || name.includes('文生视频')) route = 'text';
  else if (mode === 'ref') route = 'ref';

  const nodes = Object.values(w.workflow || {});
  const unetNames = nodes
    .filter(n => ['UNETLoader', 'CheckpointLoaderSimple'].includes(n?.class_type))
    .map(n => String(n?.inputs?.unet_name || n?.inputs?.ckpt_name || '').toLowerCase());
  let precision = 'bf16';
  if (unetNames.some(u => u.includes('int8'))) precision = 'int8';
  else if (unetNames.some(u => u.includes('bf16'))) precision = 'bf16';
  else if (id.includes('int8') || nameLower.includes('int8')) precision = 'int8';

  const hasLatentUpscaler = nodes.some(n => String(n?.class_type || '').toLowerCase().includes('latentupscale'));
  let tier = 'fast8';
  if (id.includes('refine8') || name.includes('潜空间精修') || hasLatentUpscaler) tier = 'refine8';
  else if (id.includes('hq20') || name.includes('20步')) tier = 'hq20';

  return { route, precision, tier, isStudio: id.startsWith('h3-studio-') };
}

export function findH3Workflow(
  workflows = [],
  { route = 'keyframes', precision = 'int8', tier = 'fast8', currentId = '' } = {},
) {
  const preferFull = String(currentId || '').startsWith('h3-full-');
  const candidates = (workflows || [])
    .map(w => ({ w, h3: h3VariantMeta(w) }))
    .filter(x => x.h3 && x.h3.route === route);
  if (!candidates.length) return null;

  const score = x =>
    (x.h3.precision === precision ? 100 : 0) +
    (x.h3.tier === tier ? 50 : x.h3.tier === 'fast8' ? 10 : 0) -
    (preferFull ? (x.h3.isStudio ? 1 : 0) : (x.h3.isStudio ? 0 : 1));
  candidates.sort((a, b) => score(b) - score(a));
  return candidates[0].w;
}

export function getH3Availability(workflows = [], route = 'keyframes', precision = 'int8') {
  const routes = new Set();
  const precisions = new Set();
  const tiers = new Set();
  const allTiersForRoute = new Set();
  for (const w of workflows || []) {
    const h3 = h3VariantMeta(w);
    if (!h3) continue;
    routes.add(h3.route);
    if (h3.route === route) {
      precisions.add(h3.precision);
      allTiersForRoute.add(h3.tier);
      if (h3.precision === precision) tiers.add(h3.tier);
    }
  }
  return { routes, precisions, tiers: tiers.size ? tiers : allTiersForRoute };
}

/* -------------------------------------------------------------------------- */
/* Data-Driven Workflow Category Rule Registry                                */
/* -------------------------------------------------------------------------- */

const BUILTIN_CATEGORY_RULES = [
  {
    id: 'builtin:h3-video',
    priority: 90,
    builtin: true,
    match: w => h3VariantMeta(w),
    meta: (_w, _ctx, h3) => {
      const badges = [];
      if (h3.route === 'keyframes') badges.push('路线A·多关键帧');
      else if (h3.route === 'continue') badges.push('路线B·尾段续写');
      else if (h3.route === 'text') badges.push('文生视频');
      else badges.push('参考图 Ref2V');
      badges.push(h3.precision === 'bf16' ? 'BF16' : 'INT8');
      badges.push(h3.tier === 'hq20' ? '20步高质' : h3.tier === 'refine8' ? '8步+1.2×精修' : '8步Turbo');
      return {
        category: 'video',
        categoryLabel: '视频 H3',
        route: h3.route === 'text' ? 'ref' : h3.route,
        h3Meta: h3,
        badges,
      };
    },
  },
  {
    id: 'builtin:ai-refine',
    priority: 80,
    builtin: true,
    match: (w, { id }) =>
      w?.mode === 'video_seedvr2' || ['video-seedvr2', 'seedvr2', 'supir', 'esrgan'].includes(id),
    meta: (w, { id }) => ({
      category: 'refine',
      categoryLabel: 'AI 精修',
      route: w?.mode || id,
      badges: [w?.mode === 'video_seedvr2' ? '视频精修' : '图像精修'],
    }),
  },
  {
    id: 'builtin:creative-studio',
    priority: 70,
    builtin: true,
    match: (_w, { id }) => id.startsWith('comic-') || id.startsWith('doujin-') || id.startsWith('drama-'),
    meta: (w, { id, graphText }) => {
      const badges = [];
      if (id.startsWith('comic-')) badges.push('漫画分镜');
      else if (id.startsWith('doujin-')) badges.push('同人志');
      else if (id.startsWith('drama-')) badges.push('短剧关键帧');
      if (graphText.includes('conditioningsetarea')) badges.push('分区防串色');
      if (id.includes('screentone')) badges.push('黑白网点');
      if (id.includes('turnaround')) badges.push('三视图设定');
      if (id.includes('cover')) badges.push('B5封面');
      if (graphText.includes('moss_image')) badges.push('MOSS');
      if (graphText.includes('anima')) badges.push('Anima');
      if (graphText.includes('seedvr2')) badges.push('SeedVR2');
      return { category: 'creative', categoryLabel: '漫剧/同人志', route: w?.mode || 'custom', badges };
    },
  },
  {
    id: 'builtin:moss',
    priority: 60,
    builtin: true,
    match: (_w, { id, graphText }) => id.includes('moss') || graphText.includes('moss_image'),
    meta: (_w, { id, graphText }) => {
      const isSft = graphText.includes('moss_image_sft') || (id.includes('moss') && id.includes('sft'));
      const isBase =
        !isSft &&
        (graphText.includes('moss_image_base') ||
          id === 'moss-base' ||
          id.startsWith('moss-') ||
          id.includes('krea2-moss'));
      const badges = [];
      if (id.includes('krea2') || graphText.includes('krea2')) badges.push('Krea2双采');
      if (isSft) badges.push('MOSS SFT', 'INT8');
      else if (isBase) badges.push('MOSS Base', 'BF16');
      if (!badges.length) badges.push('MOSS Image');
      return {
        category: 'moss',
        categoryLabel: 'MOSS',
        route: 'moss',
        mossVariant: isSft ? 'sft' : isBase ? 'base' : null,
        badges,
      };
    },
  },
  {
    id: 'builtin:anima',
    priority: 50,
    builtin: true,
    match: (_w, { id, graphText }) => id.includes('anima') || graphText.includes('anima'),
    meta: (w, { id, graphText }) => {
      const badges = ['Anima'];
      if (id.includes('seedvr2') || graphText.includes('seedvr2')) badges.push('SeedVR2');
      return { category: 'custom', categoryLabel: '特色组合', route: w?.mode || 'custom', badges };
    },
  },
  {
    id: 'builtin:sdxl-or-pack',
    priority: 40,
    builtin: true,
    match: (w, { id }) => Boolean(w?.builtin || id.startsWith('sdxl-') || id.startsWith('pack-')),
    meta: w => ({
      category: w?.builtin ? 'sdxl' : 'custom',
      categoryLabel: w?.builtin ? 'SDXL 内置' : '特色组合',
      route: w?.mode || 'txt2img',
      badges: [w?.builtin ? '内置' : '自定义'],
    }),
  },
  {
    id: 'builtin:declarative-meta',
    priority: 10,
    builtin: true,
    match: w => Boolean(w?.category && typeof w.category === 'string'),
    meta: w => ({
      category: String(w.category).trim(),
      categoryLabel: String(w.category_label || w.categoryLabel || w.category).trim(),
      route: w?.mode || 'custom',
      badges: Array.isArray(w.badges) && w.badges.length ? [...w.badges] : ['扩展'],
    }),
  },
  {
    id: 'builtin:fallback-custom',
    priority: 0,
    builtin: true,
    match: () => true,
    meta: w => ({ category: 'custom', categoryLabel: '自定义', route: w?.mode || 'custom', badges: ['自定义'] }),
  },
];

const customCategoryRules = new Map();

function evaluateRuleMatch(matcher, workflow, ctx) {
  if (typeof matcher === 'function') return matcher(workflow, ctx);
  if (matcher && typeof matcher === 'object') {
    if (matcher.id && ctx.id !== String(matcher.id).toLowerCase()) return false;
    if (matcher.idPrefix && !ctx.id.startsWith(String(matcher.idPrefix).toLowerCase())) return false;
    if (matcher.idIncludes && !ctx.id.includes(String(matcher.idIncludes).toLowerCase())) return false;
    if (matcher.mode && workflow?.mode !== matcher.mode) return false;
    if (matcher.graphIncludes && !ctx.graphText.includes(String(matcher.graphIncludes).toLowerCase())) return false;
    return true;
  }
  return false;
}

function getSortedCategoryRules() {
  return [...customCategoryRules.values(), ...BUILTIN_CATEGORY_RULES].sort((a, b) => {
    if (b.priority !== a.priority) return b.priority - a.priority;
    if (a.builtin !== b.builtin) return a.builtin ? 1 : -1;
    return 0;
  });
}

export function registerWorkflowCategoryRule({ id, match, meta, priority = 100 } = {}) {
  const cleanId = String(id || '').trim();
  if (!cleanId) throw new Error('registerWorkflowCategoryRule requires a non-empty rule `id`');
  if (typeof match !== 'function' && (!match || typeof match !== 'object')) {
    throw new Error(`Workflow category rule "${cleanId}" requires a \`match\` function or matcher object`);
  }
  if (typeof meta !== 'function' && (!meta || typeof meta !== 'object')) {
    throw new Error(`Workflow category rule "${cleanId}" requires a \`meta\` object or factory function`);
  }
  const numPriority = Number.isFinite(Number(priority)) ? Number(priority) : 100;
  const staticMeta = typeof meta === 'object' && meta !== null ? meta : null;
  const entry = {
    id: cleanId,
    match,
    meta,
    priority: numPriority,
    builtin: false,
    category: staticMeta?.category || null,
    categoryLabel: staticMeta?.categoryLabel || null,
  };
  customCategoryRules.set(cleanId, entry);
  return {
    id: entry.id,
    priority: entry.priority,
    builtin: false,
    category: entry.category,
    categoryLabel: entry.categoryLabel,
  };
}

export function unregisterWorkflowCategoryRule(id) {
  return customCategoryRules.delete(String(id || '').trim());
}

export function resetWorkflowCategoryRules() {
  customCategoryRules.clear();
}

export function listWorkflowCategoryRules() {
  return getSortedCategoryRules().map(r => ({
    id: r.id,
    priority: r.priority,
    builtin: Boolean(r.builtin),
    category: r.category || null,
    categoryLabel: r.categoryLabel || null,
  }));
}

export function classifyWorkflow(w) {
  const ctx = {
    id: String(w?.id || '').toLowerCase(),
    name: String(w?.name || ''),
    graphText: JSON.stringify(w?.workflow || {}).toLowerCase(),
  };
  for (const rule of getSortedCategoryRules()) {
    const hit = evaluateRuleMatch(rule.match, w, ctx);
    if (hit !== false && hit != null) {
      const raw = typeof rule.meta === 'function' ? rule.meta(w, ctx, hit) : rule.meta;
      if (!raw || typeof raw !== 'object') continue;
      const category = String(raw.category || 'custom');
      return {
        ...raw,
        category,
        categoryLabel: String(raw.categoryLabel || category || '自定义'),
        route: raw.route || w?.mode || 'custom',
        badges: Array.isArray(raw.badges) ? [...raw.badges] : [],
      };
    }
  }
  return { category: 'custom', categoryLabel: '自定义', route: w?.mode || 'custom', badges: ['自定义'] };
}

export function listWorkflowPickerCategories(workflows = []) {
  const map = new Map(BASE_PICKER_CATEGORIES);
  for (const rule of customCategoryRules.values()) {
    if (rule.category && !map.has(rule.category)) {
      map.set(rule.category, rule.categoryLabel || rule.category);
    }
  }
  for (const w of Array.isArray(workflows) ? workflows : []) {
    const meta = classifyWorkflow(w);
    if (meta?.category && !map.has(meta.category)) {
      map.set(meta.category, meta.categoryLabel || meta.category);
    }
  }
  return Array.from(map.entries());
}

/* -------------------------------------------------------------------------- */
/* Declarative Workflow `ui_schema` Normalizer & Type Coercion                */
/* -------------------------------------------------------------------------- */

function parseTargetRef(target) {
  const first = Array.isArray(target) ? target[0] : target;
  if (!first) return null;
  if (typeof first === 'string') {
    const dot = first.indexOf('.');
    return dot > 0 ? { node: first.slice(0, dot), input: first.slice(dot + 1) } : null;
  }
  if (typeof first === 'object' && first.node != null && first.input) {
    return { node: String(first.node), input: String(first.input) };
  }
  return null;
}

function humanizeParamKey(key) {
  const tail = String(key || '').split('.').pop() || String(key || '');
  return tail
    .replace(/[_-]+/g, ' ')
    .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
    .trim()
    .replace(/\b[a-z]/g, ch => ch.toUpperCase());
}

function normalizeControlType(rawType, options, sampleValue) {
  const t = String(rawType || '').trim().toLowerCase();
  if (t === 'slider' || t === 'range') return 'slider';
  if (['number', 'int', 'integer', 'float'].includes(t)) return 'number';
  if (['select', 'enum', 'combo', 'dropdown'].includes(t)) return 'select';
  if (['boolean', 'bool', 'checkbox', 'toggle', 'switch'].includes(t)) return 'boolean';
  if (['textarea', 'multiline'].includes(t)) return 'textarea';
  if (['text', 'string'].includes(t)) return 'text';
  if (Array.isArray(options) && options.length > 0) return 'select';
  if (typeof sampleValue === 'boolean') return 'boolean';
  if (typeof sampleValue === 'number') return 'number';
  if (typeof sampleValue === 'string' && (sampleValue.length > 80 || sampleValue.includes('\n'))) return 'textarea';
  return 'text';
}

export function coerceUiSchemaValue(field, rawValue) {
  const type = normalizeControlType(field?.type, field?.options, field?.default);
  const isInt = Boolean(
    field?.integer || ['int', 'integer'].includes(String(field?.type || '').trim().toLowerCase()),
  );

  if (type === 'boolean') {
    if (rawValue === undefined || rawValue === null) {
      return typeof field?.default === 'boolean' ? field.default : Boolean(field?.default);
    }
    if (typeof rawValue === 'boolean') return rawValue;
    if (typeof rawValue === 'string') {
      const s = rawValue.trim().toLowerCase();
      if (['true', '1', 'yes', 'on'].includes(s)) return true;
      if (['false', '0', 'no', 'off', ''].includes(s)) return false;
    }
    return Boolean(rawValue);
  }

  if (type === 'number' || type === 'slider') {
    const fallback = Number.isFinite(Number(field?.default))
      ? Number(field.default)
      : Number.isFinite(Number(field?.min))
        ? Number(field.min)
        : 0;
    let num = rawValue === undefined || rawValue === null || rawValue === '' ? fallback : Number(rawValue);
    if (!Number.isFinite(num)) num = fallback;
    if (Number.isFinite(Number(field?.min))) num = Math.max(Number(field.min), num);
    if (Number.isFinite(Number(field?.max))) num = Math.min(Number(field.max), num);
    if (isInt) num = Math.round(num);
    return num;
  }

  if (type === 'select') {
    const opts = Array.isArray(field?.options) ? field.options : [];
    if (opts.length > 0) {
      const allowed = opts.map(o => (o && typeof o === 'object' && 'value' in o ? o.value : o));
      const candidate = rawValue === undefined || rawValue === null ? field?.default : rawValue;
      if (allowed.includes(candidate)) return candidate;
      const byString = allowed.find(v => String(v) === String(candidate));
      if (byString !== undefined) return byString;
      if (field?.default !== undefined) {
        const defMatch = allowed.find(v => String(v) === String(field.default));
        if (defMatch !== undefined) return defMatch;
      }
      return allowed[0];
    }
    return rawValue === undefined || rawValue === null ? String(field?.default ?? '') : String(rawValue);
  }

  if (rawValue === undefined || rawValue === null) {
    return field?.default !== undefined && field?.default !== null ? String(field.default) : '';
  }
  return String(rawValue);
}

export function normalizeWorkflowUiSchema(workflow) {
  if (!workflow || typeof workflow !== 'object') return [];
  const graph = workflow.workflow && typeof workflow.workflow === 'object' ? workflow.workflow : {};
  const mapping = workflow.mapping && typeof workflow.mapping === 'object' ? workflow.mapping : {};
  const modelFieldKeys = new Set(Object.keys(workflow.model_fields || {}));
  const explicitList = Array.isArray(workflow.ui_schema) ? workflow.ui_schema : [];

  const seenKeys = new Set();
  const normalized = [];

  for (const raw of explicitList) {
    if (!raw || typeof raw !== 'object') continue;
    const key = String(raw.key || raw.name || '').trim();
    if (!key || seenKeys.has(key)) continue;
    seenKeys.add(key);

    const target = raw.target || mapping[key] || undefined;
    const parsedRef = parseTargetRef(target);
    const rawGraphVal = parsedRef ? graph[parsedRef.node]?.inputs?.[parsedRef.input] : undefined;
    const graphScalar = rawGraphVal !== undefined && !Array.isArray(rawGraphVal) ? rawGraphVal : undefined;

    const options = Array.isArray(raw.options) ? [...raw.options] : undefined;
    const sample = raw.default !== undefined ? raw.default : graphScalar;
    const type = normalizeControlType(raw.type, options, sample);
    const integer = Boolean(raw.integer || ['int', 'integer'].includes(String(raw.type || '').trim().toLowerCase()));

    const min =
      raw.min !== undefined && raw.min !== null && Number.isFinite(Number(raw.min))
        ? Number(raw.min)
        : type === 'slider' ? 0 : undefined;
    const max =
      raw.max !== undefined && raw.max !== null && Number.isFinite(Number(raw.max))
        ? Number(raw.max)
        : type === 'slider'
          ? Number.isFinite(Number(sample)) && Number(sample) > 1 ? Math.ceil(Number(sample) * 2) : 1
          : undefined;

    let step;
    if (raw.step !== undefined && raw.step !== null && Number.isFinite(Number(raw.step)) && Number(raw.step) > 0) {
      step = Number(raw.step);
    } else if (type === 'number' || type === 'slider') {
      if (integer) step = 1;
      else if (type === 'slider' && (max ?? 1) - (min ?? 0) <= 4) step = 0.05;
      else step = Number.isInteger(sample) && type === 'number' ? 1 : 0.1;
    }

    const descriptor = {
      key,
      label: String(raw.label || humanizeParamKey(key)),
      type,
      default: undefined,
      min,
      max,
      step,
      options,
      hint: String(raw.hint || raw.description || ''),
      group: String(raw.group || '扩展参数'),
      ...(integer ? { integer: true } : {}),
      ...(target !== undefined ? { target } : {}),
    };
    descriptor.default = coerceUiSchemaValue(descriptor, sample);
    normalized.push(descriptor);
  }

  for (const [key, target] of Object.entries(mapping)) {
    if (!key || seenKeys.has(key)) continue;
    if (STANDARD_WORKFLOW_MAPPING_KEYS.has(key) || DEDICATED_UI_MAPPING_ALIASES.has(key) || modelFieldKeys.has(key)) {
      continue;
    }
    const parsedRef = parseTargetRef(target);
    const graphNode = parsedRef ? graph[parsedRef.node] : null;
    if (graphNode && MEDIA_LOADER_CLASSES.has(String(graphNode.class_type || ''))) continue;
    const rawGraphVal = parsedRef ? graphNode?.inputs?.[parsedRef.input] : undefined;
    if (Array.isArray(rawGraphVal)) continue;

    seenKeys.add(key);
    const type = normalizeControlType('', undefined, rawGraphVal);
    const step = type === 'number' ? (typeof rawGraphVal === 'number' && Number.isInteger(rawGraphVal) ? 1 : 0.05) : undefined;
    const descriptor = {
      key,
      label: humanizeParamKey(key),
      type,
      default: undefined,
      min: undefined,
      max: undefined,
      step,
      options: undefined,
      hint: typeof target === 'string' ? `映射节点 ${target}` : '',
      group: '扩展参数',
      target,
      inferred: true,
    };
    descriptor.default = coerceUiSchemaValue(descriptor, rawGraphVal);
    normalized.push(descriptor);
  }

  return normalized;
}

export function extractDefaultCustomParams(workflow) {
  const defaults = {};
  for (const field of normalizeWorkflowUiSchema(workflow)) {
    defaults[field.key] = coerceUiSchemaValue(field, field.default);
  }
  return defaults;
}

function assignDottedPath(targetObj, path, value) {
  const keys = String(path || '').split('.').filter(Boolean);
  if (!keys.length) return;
  let cursor = targetObj;
  for (const k of keys.slice(0, -1)) {
    cursor[k] = cursor[k] && typeof cursor[k] === 'object' && !Array.isArray(cursor[k]) ? { ...cursor[k] } : {};
    cursor = cursor[k];
  }
  cursor[keys.at(-1)] = value;
}

function readDottedPath(sourceObj, path) {
  let cursor = sourceObj;
  for (const k of String(path || '').split('.').filter(Boolean)) {
    if (!cursor || typeof cursor !== 'object' || !(k in cursor)) return undefined;
    cursor = cursor[k];
  }
  return cursor;
}

export function mergeCustomParamsForSubmission(workflow, payload = {}) {
  const schema = normalizeWorkflowUiSchema(workflow);
  if (!schema.length) return payload;
  const next = { ...payload };
  const rawCustom = payload?.custom_params && typeof payload.custom_params === 'object' ? payload.custom_params : {};
  const mergedCustom = { ...rawCustom };
  for (const field of schema) {
    const dotted = readDottedPath(payload, field.key);
    const rawVal = rawCustom[field.key] !== undefined ? rawCustom[field.key] : dotted !== undefined ? dotted : field.default;
    const coerced = coerceUiSchemaValue(field, rawVal);
    mergedCustom[field.key] = coerced;
    if (!STANDARD_WORKFLOW_MAPPING_KEYS.has(field.key) && !DEDICATED_UI_MAPPING_ALIASES.has(field.key)) {
      assignDottedPath(next, field.key, coerced);
    }
  }
  next.custom_params = mergedCustom;
  return next;
}

export function workflowParams(w, models) {
  const graph = w.workflow || {};
  const out = {
    ...defaultParams,
    loras: [],
    upscale: { enabled: false, mode: 'off' },
    workflow: w.id,
    workflow_id: w.id,
    mode: w.mode || 'custom',
  };
  const resolve = v => models.find(m => [m.id, m.name, m.filename, m.comfy_name].includes(v))?.id || v;

  for (const [path, target] of Object.entries(w.mapping || {})) {
    const t = Array.isArray(target) ? target[0] : target;
    const [node, input] = typeof t === 'string' ? t.split('.') : [t.node, t.input];
    const value = graph[node]?.inputs?.[input];
    if (value === undefined || Array.isArray(value)) continue;
    const keys = path.split('.');
    let obj = out;
    for (const k of keys.slice(0, -1)) obj = obj[k] ??= {};
    obj[keys.at(-1)] = value;
  }

  const customDefaults = extractDefaultCustomParams(w);
  if (Object.keys(customDefaults).length > 0) out.custom_params = customDefaults;

  for (const [nodeId, node] of Object.entries(graph)) {
    const i = node.inputs || {};
    if (['CheckpointLoaderSimple', 'UNETLoader'].includes(node.class_type)) out.model = resolve(i.ckpt_name || i.unet_name);
    if (node.class_type === 'VAELoader') out.vae = resolve(i.vae_name);
    if (node.class_type === 'ModelSamplingAuraFlow' && out.shift === undefined && typeof i.shift === 'number') out.shift = i.shift;
    if (['LoraLoader', 'LoraLoaderModelOnly'].includes(node.class_type)) {
      out.loras.push({
        node_id: nodeId,
        id: resolve(i.lora_name),
        name: i.lora_name,
        strength: i.strength_model ?? i.strength ?? 0.8,
        strength_model: i.strength_model ?? 0.8,
        strength_clip: i.strength_clip ?? 0.8,
      });
    }
  }

  const mode = h3Mode(w);
  if (mode) {
    const i = Object.values(graph).find(n => H3_VIDEO_NODES.includes(n.class_type)).inputs;
    if (mode === 'ref') {
      out.ref_images = Object.entries(i)
        .filter(([key]) => /^ref_images\.ref_image_\d+$/.test(key))
        .sort(([a], [b]) => Number(a.split('_').pop()) - Number(b.split('_').pop()))
        .map(([, link]) => graph[link?.[0]]?.inputs?.image)
        .filter(v => v && !/^__.*__$/.test(v));
    } else if (mode === 'keyframes') {
      out.keyframes = [];
      out.keyframe_frames = undefined;
      const firstImg = graph[i.first_frame?.[0]]?.inputs?.image;
      const lastImg = graph[i.last_frame?.[0]]?.inputs?.image;
      for (const v of [firstImg, lastImg]) {
        if (v && !/^__.*__$/.test(v) && !['first_frame.png', 'last_frame.png'].includes(v)) out.keyframes.push(v);
      }
    } else if (mode === 'continue') {
      out.keyframes = [];
      out.keyframe_frames = undefined;
      const lv = Object.values(graph).find(n => n.class_type === 'LoadVideo');
      const src = lv?.inputs?.file;
      out.source_video = src && src !== 'source_clip.mp4' ? src : '';
      out.source_video_id = '';
      const batch = Object.values(graph).find(
        n => n.class_type === 'ImageFromBatch' && graph[n.inputs?.image?.[0]]?.class_type === 'GetVideoComponents',
      );
      out.continue_frames = batch?.inputs?.length ?? 5;
    }
    out.width = i.width;
    out.height = i.height;
    out.length = 5 + 17 * Math.max(0, Math.ceil(((i.length ?? 124) - 5) / 17 - 1e-9));
    out.fps = 24;
    out.actual_duration_seconds = out.length / 24;
    const presets = [5, 8, 10, 12, 15];
    out.duration_seconds =
      presets.find(s => 5 + 17 * Math.max(0, Math.ceil((s * 24 - 5) / 17)) === out.length) ?? out.actual_duration_seconds;
    const sampler = Object.values(graph).find(
      n => ['KSampler', 'KSamplerAdvanced', 'BasicScheduler'].includes(n.class_type) && n.inputs?.steps != null,
    );
    out.steps = sampler?.inputs.steps ?? 8;
  }
  out.n = out.batch_size ?? 1;
  return out;
}

export function workflowQuickSpec(w) {
  if (!w?.workflow) return '';
  const meta = classifyWorkflow(w);
  if (['video', 'refine', 'sdxl'].includes(meta.category)) return '';
  const nodes = Object.values(w.workflow);
  const aura = nodes.find(n => n?.class_type === 'ModelSamplingAuraFlow')?.inputs;
  const sampler = nodes.filter(n => n?.class_type === 'KSampler').at(-1)?.inputs;
  if (!sampler) return '';
  const latent = nodes.find(n =>
    ['EmptyFlux2LatentImage', 'EmptySD3LatentImage', 'EmptyLatentImage'].includes(n?.class_type),
  )?.inputs;
  const parts = [];
  if (aura?.shift != null) parts.push(`Shift ${aura.shift}`);
  if (sampler.steps != null) parts.push(`${sampler.steps}步`);
  if (sampler.cfg != null) parts.push(`CFG ${sampler.cfg}`);
  if (sampler.sampler_name && sampler.scheduler) parts.push(`${sampler.sampler_name}/${sampler.scheduler}`);
  if (latent?.width && latent?.height) parts.push(`${latent.width}×${latent.height}`);
  return parts.join(' · ');
}

export function workflowSupportsLora(w) {
  if (!w?.workflow) return true;
  return Object.values(w.workflow).some(n =>
    [
      'LoraLoader', 'LoraLoaderModelOnly', 'ModelSamplingAuraFlow',
      'ModelSamplingSD3', 'UNETLoader', 'CheckpointLoaderSimple',
    ].includes(n?.class_type),
  );
}
