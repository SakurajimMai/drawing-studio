/**
 * ComfyUI workflow graph model dependency inspection, readiness filtering,
 * base-model parent/child grouping, and pre-flight missing model collection.
 */

import { cleanModelName } from './taskFormatters.js';
import { isCatalogModelReady, resolveModelStage, SYNCING_MODEL_STAGES } from './modelSyncState.js';

export function inspectWorkflowModels(w, models = []) {
  const refs = new Map();
  for (const n of Object.values(w?.workflow || {})) {
    const i = n?.inputs || {};
    const cls = String(n?.class_type || '');
    const fields = [
      ['ckpt_name', 'base'],
      ['unet_name', 'base'],
      ['lora_name', 'lora'],
      ['clip_name', 'aux'],
      ['clip_name1', 'aux'],
      ['clip_name2', 'aux'],
      ['clip_name3', 'aux'],
      ['vae_name', 'aux'],
      ['model_name', 'aux'],
    ];
    if (cls.startsWith('SeedVR2')) {
      fields.push(['model', cls.includes('VAE') ? 'aux' : 'base']);
    }
    for (const [k, role] of fields) {
      if (typeof i[k] === 'string' && i[k] && !refs.has(i[k])) {
        refs.set(i[k], role);
      }
    }
  }
  if (!refs.size) return null;

  let ready = 0;
  let baseTotal = 0;
  let baseReady = 0;
  let loraTotal = 0;
  let loraReady = 0;
  let auxTotal = 0;
  let auxReady = 0;
  for (const [ref, role] of refs.entries()) {
    const matched = (models || []).find(x => [x.id, x.name, x.filename, x.comfy_name].includes(ref));
    const ok = isCatalogModelReady(matched);
    if (ok) ready++;
    if (role === 'base') {
      baseTotal++;
      if (ok) baseReady++;
    } else if (role === 'lora') {
      loraTotal++;
      if (ok) loraReady++;
    } else {
      auxTotal++;
      if (ok) auxReady++;
    }
  }

  const total = refs.size;
  const baseMissing = baseTotal - baseReady;
  const loraMissing = loraTotal - loraReady;
  const auxMissing = auxTotal - auxReady;
  const missingTotal = total - ready;
  const allReady = missingTotal === 0;

  let summaryLabel;
  let tone;
  if (allReady) {
    summaryLabel = `全部就绪 (${ready}/${total})`;
    tone = 'ok';
  } else if (baseTotal > 0 && baseMissing === 0) {
    const missingParts = [];
    if (loraMissing > 0) missingParts.push(`缺 ${loraMissing} LoRA`);
    if (auxMissing > 0) missingParts.push(`缺 ${auxMissing} 组件`);
    summaryLabel = missingParts.length ? `底模就绪 · ${missingParts.join(' / ')}` : `底模就绪 (${ready}/${total})`;
    tone = 'info';
  } else if (baseMissing > 0) {
    const parts = [baseTotal > 1 ? `缺 ${baseMissing} 底模` : '缺底模'];
    if (loraMissing > 0) parts.push(`缺 ${loraMissing} LoRA`);
    if (auxMissing > 0) parts.push(`缺 ${auxMissing} 组件`);
    if (parts.length === 1 && ready > 0) parts.push(`其余就绪 (${ready}/${total})`);
    summaryLabel = parts.join(' · ');
    tone = 'warn';
  } else {
    summaryLabel = `GPU 模型 ${ready}/${total}`;
    tone = 'muted';
  }

  return {
    ready,
    total,
    allReady,
    baseTotal,
    baseReady,
    baseMissing,
    loraTotal,
    loraReady,
    loraMissing,
    auxTotal,
    auxReady,
    auxMissing,
    summaryLabel,
    tone,
  };
}

export function isWorkflowReadyForFilter(w, counts, models = []) {
  if (counts) return counts.allReady;
  const id = String(w?.id || '').toLowerCase();
  if (id === 'supir' || w?.requires_import) return false;
  if (['seedvr2', 'video-seedvr2'].includes(id)) {
    return (models || []).some(m => String(m.kind || '').toLowerCase() === 'seedvr2' && isCatalogModelReady(m));
  }
  if (id === 'esrgan') {
    return (models || []).some(m => ['upscale', 'upscale_models'].includes(m.kind) && isCatalogModelReady(m));
  }
  return (models || []).some(m => ['checkpoint', 'checkpoints'].includes(m.kind) && isCatalogModelReady(m));
}

function extractWorkflowShape(w) {
  const nodes = Object.values(w?.workflow || {});
  const baseModels = [];
  const loras = [];
  let hasSeedvr2 = false;
  let steps = null;
  for (const n of nodes) {
    const cls = String(n?.class_type || '');
    const i = n?.inputs || {};
    if (cls.startsWith('SeedVR2')) hasSeedvr2 = true;
    if (['UNETLoader', 'CheckpointLoaderSimple'].includes(cls)) {
      const ref = i.unet_name || i.ckpt_name;
      if (ref && !baseModels.includes(ref)) baseModels.push(ref);
    }
    if (['LoraLoader', 'LoraLoaderModelOnly'].includes(cls) && typeof i.lora_name === 'string' && i.lora_name) {
      loras.push({
        name: i.lora_name,
        strength: i.strength_model ?? i.strength ?? 0.8,
      });
    }
    if (['KSampler', 'KSamplerAdvanced', 'BasicScheduler'].includes(cls) && typeof i.steps === 'number') {
      steps = i.steps;
    }
  }
  return { baseModels, loras, hasSeedvr2, steps };
}

function buildChildDiffBadges(childShape, parentShape = null) {
  const badges = [];
  for (const l of childShape.loras) {
    badges.push(`+ LoRA: ${cleanModelName(l.name)} (${l.strength})`);
  }
  if (childShape.steps != null) {
    if (!parentShape) {
      badges.push(`${childShape.steps}步`);
    } else if (parentShape.steps != null && childShape.steps !== parentShape.steps) {
      badges.push(`${childShape.steps}步（底模 ${parentShape.steps}步）`);
    }
  }
  return badges;
}

export function groupWorkflowsByBase(rows = []) {
  const annotated = rows.map(row => ({
    ...row,
    shape: extractWorkflowShape(row.w),
  }));

  const buckets = new Map();
  for (const item of annotated) {
    const { w, meta, shape } = item;
    if (meta.category === 'video' || meta.category === 'creative' || w.builtin || shape.hasSeedvr2 || shape.baseModels.length !== 1) {
      continue;
    }
    const key = `${meta.category}::${shape.baseModels[0].toLowerCase()}`;
    if (!buckets.has(key)) buckets.set(key, []);
    buckets.get(key).push(item);
  }

  const emittedBuckets = new Set();
  const entries = [];

  for (const item of annotated) {
    const { w, meta, shape } = item;
    if (meta.category === 'video' || meta.category === 'creative' || w.builtin || shape.hasSeedvr2 || shape.baseModels.length !== 1) {
      entries.push({ type: 'single', row: item });
      continue;
    }
    const key = `${meta.category}::${shape.baseModels[0].toLowerCase()}`;
    const members = buckets.get(key) || [];
    if (members.length < 2) {
      entries.push({ type: 'single', row: item });
      continue;
    }
    if (emittedBuckets.has(key)) continue;
    emittedBuckets.add(key);

    const parent = members.find(m => m.shape.loras.length === 0) || null;
    if (parent) {
      const children = members
        .filter(m => m.w.id !== parent.w.id)
        .map(child => ({
          ...child,
          diffBadges: buildChildDiffBadges(child.shape, parent.shape),
        }));
      entries.push({
        type: 'group',
        key,
        baseModel: shape.baseModels[0],
        parent,
        children,
      });
    } else {
      entries.push({
        type: 'virtual-group',
        key,
        baseModel: shape.baseModels[0],
        baseLabel: cleanModelName(shape.baseModels[0]),
        categoryLabel: meta.categoryLabel,
        children: members.map(child => ({
          ...child,
          diffBadges: buildChildDiffBadges(child.shape, null),
        })),
      });
    }
  }

  return entries;
}

export function collectMissingWorkflowModels(selectedWorkflow, params = {}, models = []) {
  const specs = [];
  const seenRefs = new Set();
  const pushSpec = (ref, role) => {
    if (typeof ref !== 'string') return;
    const clean = ref.trim();
    if (!clean || seenRefs.has(clean)) return;
    seenRefs.add(clean);
    specs.push({ ref: clean, role });
  };

  if (selectedWorkflow?.workflow) {
    const paramLoras = Array.isArray(params?.loras) ? params.loras : [];
    for (const n of Object.values(selectedWorkflow.workflow)) {
      const i = n?.inputs || {};
      const cls = String(n?.class_type || '');
      const fields = [
        ['unet_name', '底模'],
        ['ckpt_name', '底模'],
        ['clip_name', 'CLIP'],
        ['clip_name1', 'CLIP'],
        ['clip_name2', 'CLIP2'],
        ['clip_name3', 'CLIP3'],
        ['vae_name', 'VAE'],
        ['lora_name', 'LoRA'],
        ['model_name', cls.includes('Latent') ? 'Latent放大' : '超分'],
      ];
      if (cls.startsWith('SeedVR2')) {
        fields.push(['model', cls.includes('VAE') ? 'SeedVR2 VAE' : 'SeedVR2 DiT']);
      }
      for (const [k, role] of fields) {
        pushSpec(i[k], role);
      }
    }
    for (const l of paramLoras) {
      if (l && l.enabled !== false) {
        pushSpec(l.id || l.name, 'LoRA');
      }
    }
  } else {
    const wfId = params?.workflow || params?.workflow_id || '';
    const isSeedvr2 =
      params?.mode === 'seedvr2' ||
      params?.mode === 'video_seedvr2' ||
      ['seedvr2', 'video-seedvr2'].includes(wfId);
    if (isSeedvr2) {
      pushSpec(params?.dit_model, 'SeedVR2 DiT');
      pushSpec(params?.vae_model, 'SeedVR2 VAE');
    } else {
      pushSpec(params?.model, '底模');
      pushSpec(params?.vae, 'VAE');
      pushSpec(params?.controlnet, 'ControlNet');
      for (const l of Array.isArray(params?.loras) ? params.loras : []) {
        if (l && l.enabled !== false) {
          pushSpec(l.id || l.name, 'LoRA');
        }
      }
    }
  }

  const up = params?.upscale;
  if (up?.enabled) {
    if (up.mode === 'fast') {
      pushSpec(up.model, '超分');
    } else if (up.mode === 'ai') {
      pushSpec(up.seedvr2?.dit_model || up.dit_model, 'SeedVR2 DiT');
      pushSpec(up.seedvr2?.vae_model || up.vae_model, 'SeedVR2 VAE');
    }
  }

  const missingSynced = [];
  const unindexed = [];
  const seenIds = new Set();
  const seenUnindexed = new Set();
  let readyCount = 0;

  for (const { ref, role } of specs) {
    const matched = (models || []).find(m => [m.id, m.name, m.filename, m.comfy_name].includes(ref));
    if (!matched) {
      if (!seenUnindexed.has(ref)) {
        seenUnindexed.add(ref);
        unindexed.push({ filename: ref, name: cleanModelName(ref), role });
      }
      continue;
    }
    const stage = resolveModelStage(matched);
    if (stage === 'ready') {
      readyCount++;
      continue;
    }
    if (matched.id && !seenIds.has(matched.id)) {
      seenIds.add(matched.id);
      missingSynced.push({
        id: matched.id,
        name: cleanModelName(matched.name || matched.filename || ref),
        filename: matched.filename || ref,
        role,
        size: matched.size,
        stage,
        downloaded_bytes: matched.downloaded_bytes,
        total_bytes: matched.total_bytes,
        download_progress: matched.download_progress,
        isSyncing: SYNCING_MODEL_STAGES.has(stage),
      });
    }
  }

  return {
    missingSynced,
    unindexed,
    readyCount,
    totalCount: specs.length,
  };
}
