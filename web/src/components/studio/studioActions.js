import { api, post, enc } from '../../api';
import {
  STUDIO_PIPELINES,
  collectCharactersLoras,
  buildCleanWorkflowPayloadBase,
  resolveTemplateCanvasSpec,
  buildShotsToMossLayout,
  buildShotsToRegionalRegions,
} from '../../creativeStudio';

const IS_DEMO_BUILD = typeof __DEMO_MODE__ !== 'undefined' && __DEMO_MODE__;

export function isVideoPipeline(pipe) {
  if (!pipe) return false;
  if (pipe.id === 'short_drama' || pipe.media_kind === 'video' || pipe.final_stage === 'video') {
    return true;
  }
  return Array.isArray(pipe.stages) && pipe.stages.some(st => st?.id === 'video');
}

export function normalizeStudioPipeline(pipe) {
  if (!pipe || typeof pipe !== 'object') return STUDIO_PIPELINES[0];
  const videoMode = isVideoPipeline(pipe);
  const defaultStages = videoMode
    ? [
        { id: 'cast', title: '1. 角色资产车间', desc: '锁定角色五官服装锚点与专属 LoRA' },
        { id: 'storyboard', title: '2. 结构化分镜车间', desc: '拆解镜号、景别、首尾帧词与 Audio 音效' },
        { id: 'generate', title: '3. 首尾帧定妆车间', desc: '批量生成高清定妆关键帧' },
        { id: 'video', title: '4. 视频驱动与拼装车间', desc: '绑帧驱动 H3 视频并无痕拼接成片' },
      ]
    : [
        { id: 'cast', title: '1. 角色资产锁脸', desc: '登记外貌服装锚点与角色 LoRA' },
        { id: 'storyboard', title: '2. 剧本拆解分格', desc: '自动拆解景别、人物与气泡台词' },
        { id: 'generate', title: '3. 分格 / 整页出图', desc: '支持批量单格、防串色分区与 MOSS 直出' },
        { id: 'compose', title: '4. 拼版网点与成册', desc: '套版合成漫画页、网点纸与 CBZ 导出' },
      ];
  return {
    ...pipe,
    name: pipe.name || pipe.id,
    subtitle: pipe.subtitle || pipe.description || '自定义创作工坊流水线',
    default_aspect: pipe.default_aspect || (videoMode ? '9:16' : '2:3'),
    default_style: pipe.default_style || (videoMode ? 'drama_cinematic' : 'webtoon_color'),
    reference_sources: Array.isArray(pipe.reference_sources) ? pipe.reference_sources : [],
    recommended_workflows: Array.isArray(pipe.recommended_workflows) ? pipe.recommended_workflows : [],
    stages: Array.isArray(pipe.stages) && pipe.stages.length ? pipe.stages : defaultStages,
    sample_script: pipe.sample_script || STUDIO_PIPELINES[0].sample_script,
  };
}

export function buildNewCustomShot({ shotsCount, isVideoMode, activePipeline, characters }) {
  const recWf =
    activePipeline?.recommended_workflows?.[0] ||
    (isVideoMode ? 'drama-vertical-keyframe' : 'pack-illustrious-seedvr2');
  return {
    index: shotsCount + 1,
    title: `新增第 ${shotsCount + 1} ${isVideoMode ? '镜' : '格'}`,
    role: isVideoMode ? 'shot' : 'panel',
    shot_type: 'ms',
    character_names: characters[0] ? [characters[0].name] : [],
    dialogue: '',
    bubble_style: 'speech',
    visual_summary: '自定义新增镜头',
    prompt: 'anime illustration, medium shot, expressive acting, masterpiece, best quality',
    negative_prompt: 'lowres, bad anatomy, extra fingers, watermark',
    last_frame_prompt: '',
    video_prompt: 'One continuous single-take shot, smooth motion.\nAudio: soft ambient sound.',
    duration_seconds: 5,
    recommended_workflow_id: recWf,
    width: isVideoMode ? 768 : 896,
    height: isVideoMode ? 1344 : 1280,
    loras: [],
  };
}

export function compileMossPageDrawPayload({
  composableStoryShots,
  template,
  project,
  baseParams,
  allWorkflows,
  models,
}) {
  const mossSize = resolveTemplateCanvasSpec(template, { forMoss: true });
  const compiled = buildShotsToMossLayout(composableStoryShots, template, mossSize.width, mossSize.height);
  const wfId = allWorkflows.some(w => w.id === 'comic-moss-multipanel-hd')
    ? 'comic-moss-multipanel-hd'
    : 'moss-sft';
  const cleanBase = buildCleanWorkflowPayloadBase(wfId, { ...baseParams, project }, allWorkflows, models);
  const rawNeg = cleanBase.negative_prompt || 'lowres, blurry, bad anatomy, extra fingers, watermark';
  return {
    payload: {
      ...cleanBase,
      project,
      workflow: wfId,
      workflow_id: wfId,
      mode: 'api',
      prompt: compiled.prompt,
      negative_prompt: compiled.hasTextItems ? compiled.cleanNegative(rawNeg) : rawNeg,
      width: compiled.width,
      height: compiled.height,
      shift: 3.5,
      steps: 28,
      cfg: 3.5,
      sampler: 'er_sde',
      scheduler: 'simple',
    },
    notice: `已将 ${Math.min(composableStoryShots.length, template.panels.length)} 个分格编译为 MOSS 单页坐标排版 JSON`,
  };
}

export function compileRegionalDrawPayload({
  composableStoryShots,
  template,
  characters,
  project,
  baseParams,
  allWorkflows,
  models,
}) {
  if (composableStoryShots.length < 2) {
    throw new Error('请先拆解或添加至少 2 个分镜格');
  }
  const regions = buildShotsToRegionalRegions(composableStoryShots, template);
  if (regions.length < 2) {
    throw new Error('请先拆解或添加至少 2 个分镜格');
  }
  const hasDedicated = allWorkflows.some(w => w.id === 'comic-illustrious-regional');
  if (composableStoryShots.length === 2 && hasDedicated) {
    const targetShots = composableStoryShots.slice(0, 2);
    const activeNames = new Set(targetShots.flatMap(s => s.character_names || []));
    const activeChars = characters.filter(c => activeNames.has(c.name));
    const cleanBase = buildCleanWorkflowPayloadBase('comic-illustrious-regional', { ...baseParams, project }, allWorkflows, models);
    const loras = collectCharactersLoras(activeChars, [
      ...(cleanBase.loras || []),
      ...(baseParams.loras || []),
      ...targetShots.flatMap(s => s.loras || []),
    ]);
    const dualSpec = resolveTemplateCanvasSpec(template, { dualDedicated: true });
    return {
      payload: {
        ...cleanBase,
        project,
        workflow: 'comic-illustrious-regional',
        workflow_id: 'comic-illustrious-regional',
        mode: 'custom',
        prompt: 'comic page layout, two distinct manga panels separated by clean white gutter and crisp black ink borders, expressive anime illustration, masterpiece, best quality',
        region_left_prompt: dualSpec.swapRtl ? targetShots[1].prompt : targetShots[0].prompt,
        region_right_prompt: dualSpec.swapRtl ? targetShots[0].prompt : targetShots[1].prompt,
        region_split: dualSpec.region_split,
        width: dualSpec.width,
        height: dualSpec.height,
        loras,
      },
      notice: '已编译为 Illustrious 原生双区防串色漫画工作流',
    };
  }

  const targetShots = composableStoryShots.slice(0, template.panels?.length || regions.length);
  const activeNames = new Set(targetShots.flatMap(s => s.character_names || []));
  const activeChars = characters.filter(c => activeNames.has(c.name));
  const wfId = allWorkflows.some(w => w.id === 'pack-illustrious-seedvr2') ? 'pack-illustrious-seedvr2' : 'sdxl-txt2img';
  const cleanBase = buildCleanWorkflowPayloadBase(wfId, { ...baseParams, project }, allWorkflows, models);
  const loras = collectCharactersLoras(activeChars, [
    ...(cleanBase.loras || []),
    ...(baseParams.loras || []),
    ...targetShots.flatMap(s => s.loras || []),
  ]);
  const regSize = resolveTemplateCanvasSpec(template);
  return {
    payload: {
      ...cleanBase,
      project,
      workflow: wfId,
      workflow_id: wfId,
      mode: wfId === 'sdxl-txt2img' ? 'txt2img' : 'custom',
      prompt: 'multi-panel comic page layout, clean white panel gutters and crisp black ink borders, consistent anime art style, masterpiece, best quality',
      regions,
      width: regSize.width,
      height: regSize.height,
      loras,
    },
    notice: `已注入 ${regions.length} 个原生 ConditioningSetArea 空间防串色分区到工作流`,
  };
}

export async function stageGalleryFrameForUpload(galleryId, galleryImages, assetCacheMap) {
  if (!galleryId) return '';
  const item = galleryImages.find(g => g.id === galleryId) || assetCacheMap.get(galleryId);
  if (IS_DEMO_BUILD) {
    if (item) return item.preview_url || item.url || item.filename;
    const staged = await post('/api/studio/stage-upload', { gallery_id: galleryId });
    return staged?.path || staged?.id || '';
  }
  try {
    const staged = await post('/api/studio/stage-upload', { gallery_id: galleryId });
    if (staged?.path || staged?.id) return staged.path || staged.id;
  } catch (stageErr) {
    if (!item) throw stageErr;
  }
  if (!item) throw new Error(`找不到关键帧素材 ${galleryId}`);
  const resp = await fetch(item.url || `/api/gallery/${enc(item.id)}/download`, { credentials: 'include' });
  if (!resp.ok) throw new Error(`读取关键帧 ${item.id} 失败`);
  const blob = await resp.blob();
  const file = new File([blob], item.filename || `${item.id}.png`, { type: blob.type || 'image/png' });
  const form = new FormData();
  form.append('file', file);
  const uploaded = await api('/api/uploads', { method: 'POST', body: form });
  return uploaded.path || uploaded.id;
}
