// Local studio draft persistence + pure helpers for AssetThumbPicker, Shot Progress, Versions, Character Library & SRT export.
export const DRAFT_INDEX = 'studio-projects-v2';
const prefix = 'studio-draft:';

export const makeId = () => Date.now().toString(36) + '-' + Math.random().toString(36).slice(2);

export const identifyShot = shot => {
  if (!shot || typeof shot !== 'object') {
    const sid = makeId();
    return { id: sid, shotId: sid };
  }
  const sid = String(shot.shotId || shot.id || makeId());
  return shot.shotId === sid && shot.id === sid ? shot : { ...shot, id: sid, shotId: sid };
};

export const getShotKey = shot => String(shot?.shotId || shot?.id || '').trim();

export function projectIndex(storage = localStorage) {
  const rows = JSON.parse(storage.getItem(DRAFT_INDEX) || '[]');
  return Array.isArray(rows) ? rows : [];
}

export function loadProject(id, storage = localStorage) {
  return JSON.parse(storage.getItem(prefix + id) || 'null');
}

export function storeProject(data, storage = localStorage) {
  const { draftId, pipelineId, project, chapter, shots } = data;
  const item = { draftId, pipelineId, project, chapter, count: (shots || []).length, saved: Date.now() };
  const index = projectIndex(storage).filter(r => r.draftId !== draftId);
  storage.setItem(prefix + draftId, JSON.stringify(data));
  storage.setItem(DRAFT_INDEX, JSON.stringify([item, ...index]));
}

export function removeProject(id, storage = localStorage) {
  storage.setItem(DRAFT_INDEX, JSON.stringify(projectIndex(storage).filter(r => r.draftId !== id)));
  storage.removeItem(prefix + id);
}

export function recentProject(pipeline, storage = localStorage) {
  try {
    const recent = projectIndex(storage).find(r => r.pipelineId === pipeline);
    return recent && loadProject(recent.draftId, storage);
  } catch {
    return null;
  }
}

/* ==========================================================================
   Global Character Asset Library & Enriched Version Summary Helpers
   ========================================================================== */

export function getCharacterRefImageId(char) {
  if (!char || typeof char !== 'object') return '';
  return String(char.ref_image_id ?? char.refImageId ?? char.reference ?? '').trim().slice(0, 120);
}

export function normalizeGlobalCharacter(raw, idx = 0) {
  if (!raw || typeof raw !== 'object') return null;
  const name = String(raw.name || '').trim().slice(0, 60);
  if (!name) return null;
  const refId = getCharacterRefImageId(raw);
  const rawTags = Array.isArray(raw.tags)
    ? raw.tags
    : typeof raw.tags === 'string'
      ? raw.tags.split(/[,，\n]+/)
      : [];
  const tags = [];
  for (const t of rawTags) {
    const clean = String(t || '').trim().slice(0, 40);
    if (clean && !tags.includes(clean) && tags.length < 12) tags.push(clean);
  }
  const inferredGender =
    String(raw.gender_tag || '').trim() ||
    tags.find(t => ['1girl', '1boy', 'solo'].includes(t.toLowerCase())) ||
    '1girl';
  const rawTriggers = Array.isArray(raw.trigger_words)
    ? raw.trigger_words
    : typeof raw.trigger_words === 'string'
      ? raw.trigger_words.split(/[,，\n]+/)
      : [];
  const triggerWords = rawTriggers.map(t => String(t || '').trim()).filter(Boolean).slice(0, 12);
  const weightNum = Number(raw.lora_weight);
  const now = new Date().toISOString();

  return {
    id: String(raw.id || `char_${idx + 1}_${makeId()}`).trim(),
    name,
    appearance: String(raw.appearance || '').trim().slice(0, 500),
    outfit: String(raw.outfit || '').trim().slice(0, 500),
    ref_image_id: refId,
    refImageId: refId,
    reference: refId,
    tags,
    notes: String(raw.notes || '').trim().slice(0, 400),
    gender_tag: inferredGender,
    lora_id: String(raw.lora_id || '').trim(),
    lora_name: String(raw.lora_name || '').trim(),
    lora_weight: Number.isFinite(weightNum) ? Math.max(-2, Math.min(2, Number(weightNum.toFixed(2)))) : 0.8,
    trigger_words: triggerWords,
    created_at: String(raw.created_at || now),
    updated_at: String(raw.updated_at || raw.created_at || now),
  };
}

export function toServerCharacterPayload(char) {
  const norm = normalizeGlobalCharacter(char);
  if (!norm) return null;
  const tags = [...norm.tags];
  if (norm.gender_tag && !tags.includes(norm.gender_tag) && tags.length < 12) {
    tags.unshift(norm.gender_tag);
  }
  return {
    ...(char?.id ? { id: norm.id } : {}),
    name: norm.name,
    appearance: norm.appearance,
    outfit: norm.outfit,
    ref_image_id: norm.ref_image_id,
    refImageId: norm.refImageId,
    tags,
    notes: norm.notes,
    gender_tag: norm.gender_tag,
    lora_id: norm.lora_id,
    lora_name: norm.lora_name,
    lora_weight: norm.lora_weight,
    trigger_words: norm.trigger_words,
  };
}

export function summarizeStudioVersion(draft = {}, topLevel = {}) {
  const d = draft && typeof draft === 'object' ? draft : {};
  const top = topLevel && typeof topLevel === 'object' ? topLevel : {};
  const note = String(top.note ?? d.note ?? '').trim().slice(0, 160);

  const computedChars = Array.isArray(d.characters)
    ? d.characters.filter(c => c && (String(c.name || '').trim() || String(c.appearance || '').trim())).length
    : 0;
  const computedShots = Array.isArray(d.shots) ? d.shots.length : 0;
  const computedFilledPanels = Array.isArray(d.panelSlots)
    ? d.panelSlots.filter(
        p =>
          p &&
          (String(p.imageId || p.image_id || '').trim() ||
            String(p.dialogue || p.text || '').trim()),
      ).length
    : 0;

  const character_count =
    top.character_count != null && Number.isFinite(Number(top.character_count))
      ? Number(top.character_count)
      : computedChars;
  const shot_count =
    top.shot_count != null && Number.isFinite(Number(top.shot_count))
      ? Number(top.shot_count)
      : computedShots;
  const filled_panel_count =
    top.filled_panel_count != null && Number.isFinite(Number(top.filled_panel_count))
      ? Number(top.filled_panel_count)
      : computedFilledPanels;

  return {
    note,
    character_count,
    shot_count,
    filled_panel_count,
  };
}

/* ==========================================================================
   Asset Thumb Picker Filtering, Page Tagging & Shot-Match Ranking
   ========================================================================== */

export function extractAssetPageInfo(asset) {
  if (!asset || typeof asset !== 'object') return { tag: '', pageNumber: null };
  const explicitPage = asset.params?.page ?? asset.page;
  if (explicitPage != null && explicitPage !== '' && Number.isFinite(Number(explicitPage))) {
    const num = Math.max(0, Math.round(Number(explicitPage)));
    return {
      tag: num === 0 ? '封面' : `P${String(num).padStart(2, '0')}`,
      pageNumber: num,
    };
  }
  const hay = [
    ...(Array.isArray(asset.tags) ? asset.tags : []),
    asset.filename || '',
    asset.params?.prompt || '',
    asset.title || '',
  ].join(' ');

  if (/(?:^|[\s·_[\]-])(封面|cover)(?:$|[\s·_.\]-])/i.test(hay)) {
    return { tag: 'P01·封面', pageNumber: 0 };
  }
  const pTag = /(?:^|[^A-Za-z0-9])P(\d{1,3})(?:$|[^0-9])/i.exec(hay);
  if (pTag) {
    const num = Number(pTag[1]);
    return { tag: `P${String(num).padStart(2, '0')}`, pageNumber: num };
  }
  const cnPage = /第\s*(\d{1,3})\s*页/.exec(hay);
  if (cnPage) {
    const num = Number(cnPage[1]);
    return { tag: `P${String(num).padStart(2, '0')}`, pageNumber: num };
  }
  const fileNum = /^(?:page[_-]?)?(\d{2,4})\.(?:png|jpe?g|webp|svg)$/i.exec(String(asset.filename || '').trim());
  if (fileNum) {
    const num = Number(fileNum[1]);
    return { tag: `P${String(num).padStart(2, '0')}`, pageNumber: num };
  }
  return { tag: '', pageNumber: null };
}

export function extractAssetPageTag(asset) {
  return extractAssetPageInfo(asset).tag;
}

export function formatCleanAssetCaption(asset, fallback = '') {
  if (!asset || typeof asset !== 'object') return fallback;
  const raw = String(asset.params?.prompt || asset.filename || asset.id || fallback).trim();
  if (!raw) return fallback;
  if (raw.includes('<') && /<\/?(?:layout|box|canvas|caption|summary|meta|item)\b/i.test(raw)) {
    const stripped = raw
      .replace(/<canvas>[^<]*<\/canvas>/gi, ' ')
      .replace(/<meta>[^<]*<\/meta>/gi, ' ')
      .replace(/<[^>]+>/g, ' ')
      .replace(/\s+/g, ' ')
      .trim();
    return stripped || String(asset.filename || asset.id || fallback).trim();
  }
  return raw;
}

export function doesAssetMatchShot(asset, targetShotId, targetFrameKind = '') {
  const sid = String(targetShotId || '').trim();
  if (!sid || !asset || typeof asset !== 'object') return false;
  const assetShotId = String(asset.params?.studio_shot_id || '').trim();
  if (!assetShotId || assetShotId !== sid) return false;
  const assetFrame = String(asset.params?.studio_frame || '').trim();
  if (targetFrameKind === 'last') return assetFrame === 'last';
  if (targetFrameKind === 'video') return asset.media_type === 'video' || assetFrame === 'video';
  if (targetFrameKind === 'first') return asset.media_type !== 'video' && assetFrame !== 'last';
  return true;
}

export function filterAndRankAssets(
  assets = [],
  {
    mediaType = 'image',
    project = '',
    projectScope = 'all',
    query = '',
    targetShotId = '',
    targetFrameKind = '',
  } = {},
) {
  const cleanProj = String(project || '').trim();
  const tokens = String(query || '')
    .trim()
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean);

  const seen = new Set();
  const matched = [];
  const rest = [];

  for (const item of assets || []) {
    if (!item?.id || seen.has(item.id)) continue;
    if (mediaType === 'video' && item.media_type !== 'video') continue;
    if (mediaType === 'image' && item.media_type === 'video') continue;
    if (projectScope === 'project' && cleanProj && String(item.project || '').trim() !== cleanProj) {
      continue;
    }

    const pageTag = extractAssetPageTag(item);
    if (tokens.length) {
      const searchBlob = [
        item.id,
        item.filename,
        item.project,
        pageTag,
        item.params?.studio_shot_id,
        item.params?.studio_frame,
        item.params?.prompt,
        item.params?.workflow_id,
        ...(Array.isArray(item.tags) ? item.tags : []),
      ]
        .filter(Boolean)
        .join(' ')
        .toLowerCase();
      if (!tokens.every(tok => searchBlob.includes(tok))) continue;
    }

    seen.add(item.id);
    const isShotMatch = doesAssetMatchShot(item, targetShotId, targetFrameKind);
    if (isShotMatch) matched.push(item);
    else rest.push(item);
  }

  return [...matched, ...rest];
}

export function selectOrderedBookletPageIds(
  assets = [],
  { project = '', onlyProject = false, query = '', maxPages = 300 } = {},
) {
  const filtered = filterAndRankAssets(assets, {
    mediaType: 'image',
    project,
    projectScope: onlyProject && project ? 'project' : 'all',
    query,
  });

  const withMeta = filtered.map((item, idx) => {
    const info = extractAssetPageInfo(item);
    return {
      item,
      idx,
      pageNumber: info.pageNumber,
      createdAt: String(item.created_at || ''),
    };
  });

  const numbered = withMeta.filter(x => x.pageNumber != null);
  const unnumbered = withMeta.filter(x => x.pageNumber == null);

  numbered.sort((a, b) => {
    if (a.pageNumber !== b.pageNumber) return a.pageNumber - b.pageNumber;
    return a.createdAt.localeCompare(b.createdAt) || a.idx - b.idx;
  });

  unnumbered.sort((a, b) => {
    if (a.createdAt && b.createdAt && a.createdAt !== b.createdAt) {
      return a.createdAt.localeCompare(b.createdAt);
    }
    return a.idx - b.idx;
  });

  const ordered = numbered.length > 0 ? [...numbered, ...unnumbered] : unnumbered;
  return ordered.slice(0, Math.max(1, maxPages)).map(x => x.item.id);
}

/* ==========================================================================
   Live Per-Shot Task Progress & Auto-Binding Helpers
   ========================================================================== */

const QUEUED_STAGES = new Set(['queued', 'queued_sync', 'preparing', 'submitting', 'allocating', 'waiting_for_capacity']);
const RUNNING_STAGES = new Set(['running', 'generating', 'syncing', 'downloading', 'verifying', 'archiving', 'starting', 'starting_comfy']);
const FAILED_STAGES = new Set(['failed', 'error', 'interrupted', 'cancelled']);

export function computeTaskPercent(task) {
  if (!task || typeof task !== 'object') return null;
  const step = Number(task.sampling_step);
  const totalSteps = Number(task.total_steps ?? task.sampling_steps);
  if (Number.isFinite(step) && Number.isFinite(totalSteps) && totalSteps > 0 && step >= 0) {
    return Math.max(0, Math.min(100, Math.round((step / totalSteps) * 100)));
  }
  const pv = Number(task.progress?.value);
  const pm = Number(task.progress?.max);
  if (Number.isFinite(pv) && Number.isFinite(pm) && pm > 0 && pv >= 0) {
    return Math.max(0, Math.min(100, Math.round((pv / pm) * 100)));
  }
  const dl = Number(task.download_progress);
  if (Number.isFinite(dl) && dl >= 0 && dl <= 1) {
    return Math.max(0, Math.min(100, Math.round(dl * 100)));
  }
  if (task.stage === 'archiving') return 98;
  return null;
}

function taskMatchesShotFrame(task, shotKey, frameKind, submittedTaskId) {
  if (!task || !shotKey) return false;
  if (submittedTaskId && task.id === submittedTaskId) return true;
  if (String(task.params?.studio_shot_id || '') !== shotKey) return false;
  const tf = String(task.params?.studio_frame || '').trim();
  const isVid =
    tf === 'video' ||
    Boolean(task.params?.duration_seconds) ||
    String(task.params?.workflow_id || task.params?.workflow || '').startsWith('h3-');
  if (frameKind === 'video') return isVid;
  if (frameKind === 'last') return !isVid && tf === 'last';
  return !isVid && tf !== 'last';
}

export function resolveShotProductionStatus(
  shot,
  {
    tasks = [],
    galleryImages = [],
    galleryVideos = [],
    submitted = {},
    frameKind = 'first',
  } = {},
) {
  const shotKey = getShotKey(shot);
  if (!shotKey) {
    return { state: 'idle', label: '待生成', percent: null, task: null, outputs: [], latestOutput: null, error: '' };
  }
  const submittedTaskId = submitted?.[`${shotKey}:${frameKind}`] || '';
  const matchingTasks = (tasks || []).filter(t => taskMatchesShotFrame(t, shotKey, frameKind, submittedTaskId));
  matchingTasks.sort((a, b) => String(b.created_at || '').localeCompare(String(a.created_at || '')));
  const latestTask = matchingTasks[0] || null;

  const pool = frameKind === 'video' ? galleryVideos : galleryImages;
  const outputsMap = new Map();
  for (const item of pool || []) {
    if (doesAssetMatchShot(item, shotKey, frameKind)) {
      outputsMap.set(item.id, item);
    }
  }
  for (const t of matchingTasks) {
    if (Array.isArray(t.results)) {
      for (const r of t.results) {
        if (r?.id && !outputsMap.has(r.id)) {
          if (frameKind === 'video' ? r.media_type === 'video' : r.media_type !== 'video') {
            outputsMap.set(r.id, r);
          }
        }
      }
    }
  }
  const outputs = Array.from(outputsMap.values());
  const latestOutput = outputs[0] || null;

  if (latestTask) {
    const rawStage = ['completed', 'failed', 'cancelled', 'interrupted', 'error'].includes(latestTask.status)
      ? latestTask.status
      : latestTask.stage || latestTask.status || '';

    if (RUNNING_STAGES.has(rawStage)) {
      const percent = computeTaskPercent(latestTask);
      return {
        state: 'running',
        label: percent != null ? `生成中 ${percent}%` : '生成中…',
        percent,
        task: latestTask,
        outputs,
        latestOutput,
        error: '',
      };
    }
    if (QUEUED_STAGES.has(rawStage)) {
      return {
        state: 'queued',
        label: '排队中',
        percent: 0,
        task: latestTask,
        outputs,
        latestOutput,
        error: '',
      };
    }
    if (FAILED_STAGES.has(rawStage)) {
      return {
        state: 'failed',
        label: '失败 · 一键重试',
        percent: null,
        task: latestTask,
        outputs,
        latestOutput,
        error: String(latestTask.error || latestTask.message || ''),
      };
    }
    if (rawStage === 'completed' || outputs.length > 0) {
      return {
        state: 'completed',
        label: frameKind === 'video' ? '已出片' : frameKind === 'last' ? '尾帧已出图' : '已出图',
        percent: 100,
        task: latestTask,
        outputs,
        latestOutput,
        error: '',
      };
    }
  }

  if (outputs.length > 0) {
    return {
      state: 'completed',
      label: frameKind === 'video' ? '已出片' : frameKind === 'last' ? '尾帧已出图' : '已出图',
      percent: 100,
      task: null,
      outputs,
      latestOutput,
      error: '',
    };
  }

  return {
    state: 'idle',
    label: '待生成',
    percent: null,
    task: null,
    outputs: [],
    latestOutput: null,
    error: '',
  };
}

export function computeAutoBoundPanelSlots(
  panelSlots = [],
  composableShots = [],
  galleryImages = [],
  panelCount = 4,
  { overwrite = false } = {},
) {
  let changed = false;
  let matchedCount = 0;
  const nextSlots = Array.from({ length: panelCount }, (_, idx) => {
    const cur = panelSlots[idx] || {
      imageId: '',
      dialogue: composableShots[idx]?.dialogue || '',
      bubbleStyle: composableShots[idx]?.bubble_style || 'speech',
    };
    const shot = composableShots[idx];
    const shotKey = getShotKey(shot);
    if (!shotKey) return cur;
    const match = (galleryImages || []).find(img => doesAssetMatchShot(img, shotKey, 'first'));
    if (!match?.id) return cur;
    matchedCount++;
    if (!overwrite && cur.imageId) return cur;
    if (cur.imageId === match.id) return cur;
    changed = true;
    return {
      ...cur,
      imageId: match.id,
      dialogue: cur.dialogue || shot?.dialogue || '',
      bubbleStyle: cur.bubbleStyle || shot?.bubble_style || 'speech',
    };
  });
  return { nextSlots, changed, matchedCount };
}

export function computeAutoBoundDramaBindings(
  shotBindings = {},
  shots = [],
  galleryImages = [],
  galleryVideos = [],
  { overwrite = false, route = 'keyframes' } = {},
) {
  let changed = false;
  let matchedCount = 0;
  const nextBindings = { ...(shotBindings || {}) };
  const matchedVideoIds = [];

  (shots || []).forEach((shot, idx) => {
    const key = getShotKey(shot);
    if (!key) return;
    const cur = nextBindings[key] || {};
    const firstMatch = (galleryImages || []).find(img => doesAssetMatchShot(img, key, 'first'));
    const lastMatch = (galleryImages || []).find(img => doesAssetMatchShot(img, key, 'last'));
    const videoMatch = (galleryVideos || []).find(vid => doesAssetMatchShot(vid, key, 'video'));

    const next = { ...cur };
    if (firstMatch?.id) {
      matchedCount++;
      if ((overwrite || !next.firstImageId) && next.firstImageId !== firstMatch.id) {
        next.firstImageId = firstMatch.id;
        changed = true;
      }
    }
    if (lastMatch?.id) {
      matchedCount++;
      if ((overwrite || !next.lastImageId) && next.lastImageId !== lastMatch.id) {
        next.lastImageId = lastMatch.id;
        changed = true;
      }
    }
    if (videoMatch?.id) {
      matchedCount++;
      if ((overwrite || !next.videoId) && next.videoId !== videoMatch.id) {
        next.videoId = videoMatch.id;
        changed = true;
      }
    }
    const effectiveVid = next.videoId || videoMatch?.id || '';
    if (effectiveVid && !matchedVideoIds.includes(effectiveVid)) {
      matchedVideoIds.push(effectiveVid);
    }

    if (route === 'continue' && idx > 0) {
      const prevKey = getShotKey(shots[idx - 1]);
      const prevVid = nextBindings[prevKey]?.videoId || '';
      if (prevVid && (overwrite || !next.sourceVideoId) && next.sourceVideoId !== prevVid) {
        next.sourceVideoId = prevVid;
        changed = true;
      }
    }

    nextBindings[key] = next;
  });

  return { nextBindings, matchedVideoIds, changed, matchedCount };
}

/* ==========================================================================
   Comic Panel Swap & Short Drama SRT Subtitle Generator
   ========================================================================== */

export function swapPanelSlotItems(
  panelSlots = [],
  indexA,
  indexB,
  panelCount = panelSlots.length,
  composableShots = [],
) {
  const count = Math.max(panelCount, panelSlots.length);
  if (indexA < 0 || indexB < 0 || indexA >= count || indexB >= count || indexA === indexB) {
    return panelSlots;
  }
  const normalized = Array.from({ length: count }, (_, i) => {
    const base = panelSlots[i] || { imageId: '', dialogue: '', bubbleStyle: 'speech' };
    const defaultShotId = getShotKey(composableShots[i]);
    return base.shotId || !defaultShotId ? base : { ...base, shotId: defaultShotId };
  });
  const a = normalized[indexA];
  const b = normalized[indexB];
  const swapKeys = ['imageId', 'dialogue', 'bubbleStyle', 'cropX', 'cropY', 'fontSize', 'shotId'];
  const nextA = { ...a };
  const nextB = { ...b };
  for (const k of swapKeys) {
    nextA[k] = b[k];
    nextB[k] = a[k];
  }
  return normalized.map((slot, idx) => (idx === indexA ? nextA : idx === indexB ? nextB : slot));
}

export function resolvePanelLinkedShot(slot, idx, composableShots = [], galleryImages = []) {
  if (!Array.isArray(composableShots) || !composableShots.length) return null;
  if (slot?.shotId) {
    const byId = composableShots.find(s => getShotKey(s) === slot.shotId);
    if (byId) return byId;
  }
  if (slot?.imageId && Array.isArray(galleryImages)) {
    const img = galleryImages.find(g => g?.id === slot.imageId);
    const imgShotId = String(img?.params?.studio_shot_id || '').trim();
    if (imgShotId) {
      const byImg = composableShots.find(s => getShotKey(s) === imgShotId);
      if (byImg) return byImg;
    }
  }
  return composableShots[idx] || null;
}

export function formatSrtTimestamp(seconds) {
  const safeMs = Math.max(0, Math.round((Number(seconds) || 0) * 1000));
  const hours = Math.floor(safeMs / 3600000);
  const mins = Math.floor((safeMs % 3600000) / 60000);
  const secs = Math.floor((safeMs % 60000) / 1000);
  const ms = safeMs % 1000;
  return (
    `${String(hours).padStart(2, '0')}:` +
    `${String(mins).padStart(2, '0')}:` +
    `${String(secs).padStart(2, '0')},` +
    `${String(ms).padStart(3, '0')}`
  );
}

export function estimateTimelineClipDuration(clip = {}, video = null, shot = null, trimOverlapFrames = 0, clipIndex = 0) {
  const rawBase =
    Number(video?.duration) ||
    Number(shot?.actual_duration_seconds) ||
    Number(shot?.duration_seconds) ||
    5;
  const rawDuration = Number.isFinite(rawBase) && rawBase > 0 ? rawBase : 5;
  const start = Math.max(0, Number(clip?.start) || 0);
  const hasExplicitEnd = clip?.end !== '' && clip?.end != null && Number.isFinite(Number(clip.end)) && Number(clip.end) > start;
  const end = hasExplicitEnd ? Math.min(rawDuration, Number(clip.end)) : rawDuration;
  const overlapSec = clipIndex > 0 ? Math.max(0, (Number(trimOverlapFrames) || 0) / 24) : 0;
  const duration = Math.max(0.2, Number((Math.max(0.2, end - start) - overlapSec).toFixed(3)));
  return { duration, start, end, rawDuration };
}

export function buildDramaSrtSubtitles({
  concatVideoIds = [],
  timeline = {},
  videos = [],
  shots = [],
  shotBindings = {},
  trimOverlapFrames = 0,
} = {}) {
  const videoById = new Map((videos || []).filter(v => v?.id).map(v => [v.id, v]));
  const shotByVideoId = new Map();
  for (const shot of shots || []) {
    const key = getShotKey(shot);
    const boundVid = shotBindings?.[key]?.videoId;
    if (boundVid && !shotByVideoId.has(boundVid)) {
      shotByVideoId.set(boundVid, shot);
    }
  }

  const entries =
    concatVideoIds && concatVideoIds.length > 0
      ? concatVideoIds.map((vidId, idx) => {
          const video = videoById.get(vidId) || null;
          const matchedShot =
            shotByVideoId.get(vidId) ||
            (shots || []).find(s => getShotKey(s) && getShotKey(s) === String(video?.params?.studio_shot_id || '')) ||
            shots?.[idx] ||
            null;
          const clip = timeline?.[vidId] || {};
          const est = estimateTimelineClipDuration(clip, video, matchedShot, trimOverlapFrames, idx);
          const text = String(clip.subtitle ?? matchedShot?.dialogue ?? '').trim();
          return { duration: est.duration, text };
        })
      : (shots || []).map((shot, idx) => {
          const key = getShotKey(shot);
          const boundVid = shotBindings?.[key]?.videoId;
          const video = boundVid ? videoById.get(boundVid) : null;
          const clip = boundVid ? timeline?.[boundVid] || {} : {};
          const est = estimateTimelineClipDuration(clip, video, shot, trimOverlapFrames, idx);
          const text = String(clip.subtitle ?? shot?.dialogue ?? '').trim();
          return { duration: est.duration, text };
        });

  let cursor = 0;
  const blocks = [];
  for (const entry of entries) {
    const segStart = cursor;
    const segEnd = Number((cursor + entry.duration).toFixed(3));
    cursor = segEnd;
    if (entry.text) {
      blocks.push(
        `${blocks.length + 1}\n` +
          `${formatSrtTimestamp(segStart)} --> ${formatSrtTimestamp(segEnd)}\n` +
          `${entry.text}`,
      );
    }
  }

  return {
    srt: blocks.length ? `${blocks.join('\n\n')}\n` : '',
    cueCount: blocks.length,
    totalDuration: Number(cursor.toFixed(2)),
  };
}
