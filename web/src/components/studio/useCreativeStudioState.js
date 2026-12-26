import { useState, useEffect, useMemo, useCallback, useRef } from 'react';
import { api, list, post, postBlobDownload, enc } from '../../api';
import { words, loadStoredJson } from '../../ui';
import {
  STUDIO_PIPELINES,
  STUDIO_PAGE_TEMPLATES,
  STUDIO_SHOT_TYPES,
  STUDIO_STYLE_PRESETS,
  DEFAULT_CHARACTER_BIBLE,
  getComposableStoryShots,
  resolvePipelineDraft,
  buildCharacterTurnaroundPayload,
  buildShotImageTaskPayload,
  buildDramaVideoTaskPayload,
  buildLocalStoryboard,
} from '../../creativeStudio';
import {
  isVideoPipeline,
  normalizeStudioPipeline,
  buildNewCustomShot,
  compileMossPageDrawPayload,
  compileRegionalDrawPayload,
  stageGalleryFrameForUpload,
} from './studioActions';

export { isVideoPipeline, normalizeStudioPipeline };

const STORAGE_CHARS_KEY = 'studio-character-bible';
const STORAGE_STORY_KEY = 'studio-creative-draft';

export default function useCreativeStudioState({
  initialPipeline = 'comic',
  baseParams = {},
  models = [],
  workflows = [],
  galleryProjects = { projects: [] },
  refreshProjects,
  llmRuntime = null,
  onApplyToDraw,
  onSubmitTask,
  setNotice,
  onClose,
}) {
  const savedDraft = useMemo(() => loadStoredJson(STORAGE_STORY_KEY, {}), []);
  const startPipeline = initialPipeline || savedDraft.pipelineId || 'comic';
  const initialPipeDraft = useMemo(
    () => resolvePipelineDraft(savedDraft, startPipeline, baseParams.project),
    [savedDraft, startPipeline, baseParams.project],
  );
  const draftsByPipelineRef = useRef({
    ...(savedDraft && typeof savedDraft.byPipeline === 'object' ? savedDraft.byPipeline : {}),
    ...(savedDraft?.pipelineId
      ? {
          [savedDraft.pipelineId]: {
            project: savedDraft.project,
            script: savedDraft.script,
            shots: savedDraft.shots,
            ...(savedDraft.byPipeline?.[savedDraft.pipelineId] || {}),
          },
        }
      : {}),
  });

  const [pipelineId, setPipelineId] = useState(startPipeline);
  const [blueprints, setBlueprints] = useState(null);
  const [project, setProject] = useState(initialPipeDraft.project);
  const [characters, setCharacters] = useState(() => {
    const stored = loadStoredJson(STORAGE_CHARS_KEY, null);
    return Array.isArray(stored) && stored.length ? stored : DEFAULT_CHARACTER_BIBLE;
  });
  const [stage, setStage] = useState('cast');
  const [script, setScript] = useState(initialPipeDraft.script);
  const [stylePreset, setStylePreset] = useState('');
  const [aspect, setAspect] = useState('');
  const [shotCount, setShotCount] = useState(4);
  const [includeBookletStructure, setIncludeBookletStructure] = useState(true);
  const [useLlm, setUseLlm] = useState(false);
  const [shots, setShots] = useState(() => initialPipeDraft.shots);

  const [templateId, setTemplateId] = useState('manga-rtl-4');
  const [readingOrder, setReadingOrder] = useState('rtl');
  const [toneMode, setToneMode] = useState('screentone');
  const [gutter, setGutter] = useState(20);
  const [background, setBackground] = useState('#ffffff');
  const [pageFooter, setPageFooter] = useState('— 01 —');
  const [panelSlots, setPanelSlots] = useState([]);
  const [composedItem, setComposedItem] = useState(null);
  const [bookletIds, setBookletIds] = useState([]);
  const [bookletTitle, setBookletTitle] = useState('');
  const [bookletAuthor, setBookletAuthor] = useState('');

  const [h3Route, setH3Route] = useState('keyframes');
  const [h3Precision, setH3Precision] = useState('int8');
  const [h3Tier, setH3Tier] = useState('fast8');
  const [frameInterp, setFrameInterp] = useState('off');
  const [shotBindings, setShotBindings] = useState({});
  const [concatVideoIds, setConcatVideoIds] = useState([]);
  const [trimOverlapFrames, setTrimOverlapFrames] = useState(0);

  const [galleryImages, setGalleryImages] = useState([]);
  const [galleryVideos, setGalleryVideos] = useState([]);
  const [onlyProjectAssets, setOnlyProjectAssets] = useState(false);
  const assetCacheRef = useRef(new Map());
  const [busyMsg, setBusyMsg] = useState('');
  const [error, setError] = useState('');

  const pipelines = useMemo(() => {
    const raw = blueprints?.pipelines?.length ? blueprints.pipelines : STUDIO_PIPELINES;
    return raw.map(normalizeStudioPipeline);
  }, [blueprints]);
  const pageTemplates = blueprints?.page_templates?.length ? blueprints.page_templates : STUDIO_PAGE_TEMPLATES;
  const stylePresets = blueprints?.style_presets?.length ? blueprints.style_presets : STUDIO_STYLE_PRESETS;
  const shotTypes = blueprints?.shot_types?.length ? blueprints.shot_types : STUDIO_SHOT_TYPES;
  const creativeWfs = blueprints?.creative_workflows || [];
  const activePipeline = pipelines.find(p => p.id === pipelineId) || pipelines[0];
  const isVideoMode = isVideoPipeline(activePipeline);

  const allWorkflows = useMemo(() => {
    const byId = new Map((workflows || []).map(w => [w.id, w]));
    for (const cw of creativeWfs) if (cw?.id && !byId.has(cw.id)) byId.set(cw.id, cw);
    return Array.from(byId.values());
  }, [workflows, creativeWfs]);

  const loraModels = useMemo(
    () => (models || []).filter(m => ['lora', 'loras'].includes(String(m.kind || '').toLowerCase())),
    [models],
  );

  useEffect(() => {
    const pipe = pipelines.find(p => p.id === pipelineId) || pipelines[0];
    if (!pipe) return;
    setStylePreset(pipe.default_style || 'webtoon_color');
    setAspect(pipe.default_aspect || '2:3');
    const preferredTpl =
      pipe.default_template_id || pipe.default_template ||
      (pipe.id === 'doujinshi' ? 'manga-rtl-4' : pipe.id === 'comic' ? '4koma-vertical' : '');
    if (preferredTpl && pageTemplates.some(t => t.id === preferredTpl)) {
      const tpl = pageTemplates.find(t => t.id === preferredTpl);
      setTemplateId(tpl.id);
      setReadingOrder(pipe.default_reading_order || tpl.reading_order || (pipe.id === 'doujinshi' ? 'rtl' : 'ltr'));
      setToneMode(pipe.default_tone_mode || (pipe.id === 'doujinshi' ? 'screentone' : 'color'));
    }
    const videoPipe = isVideoPipeline(pipe);
    if (stage === 'compose' && videoPipe) setStage('video');
    if (stage === 'video' && !videoPipe) setStage('compose');
  }, [pipelineId, pipelines, pageTemplates]);

  useEffect(() => {
    let alive = true;
    api('/api/studio/blueprints').then(data => { if (alive && data) setBlueprints(data); }).catch(() => {});
    return () => { alive = false; };
  }, []);

  useEffect(() => {
    try { localStorage.setItem(STORAGE_CHARS_KEY, JSON.stringify(characters)); } catch {}
  }, [characters]);

  useEffect(() => {
    const currentEntry = { project, script, shots };
    draftsByPipelineRef.current = { ...draftsByPipelineRef.current, [pipelineId]: currentEntry };
    try {
      localStorage.setItem(STORAGE_STORY_KEY, JSON.stringify({ pipelineId, ...currentEntry, byPipeline: draftsByPipelineRef.current }));
    } catch {}
  }, [pipelineId, project, script, shots]);

  const switchPipeline = nextId => {
    if (!nextId || nextId === pipelineId) return;
    draftsByPipelineRef.current = { ...draftsByPipelineRef.current, [pipelineId]: { project, script, shots } };
    const nextPipe = pipelines.find(p => p.id === nextId);
    const restored = resolvePipelineDraft({ byPipeline: draftsByPipelineRef.current }, nextId, '');
    const nextStory = getComposableStoryShots(restored.shots);
    const nextTplId =
      nextPipe?.default_template_id || nextPipe?.default_template ||
      (nextId === 'doujinshi' ? 'manga-rtl-4' : nextId === 'comic' ? '4koma-vertical' : templateId);
    const nextTpl = pageTemplates.find(t => t.id === nextTplId) || pageTemplates[0];
    setError('');
    setPipelineId(nextId);
    setProject(restored.project);
    setScript(restored.script);
    setShots(restored.shots);
    setPanelSlots(
      Array.from({ length: nextTpl?.panels?.length || 4 }, (_, i) => ({
        imageId: '',
        dialogue: nextStory[i]?.dialogue || '',
        bubbleStyle: nextStory[i]?.bubble_style || 'speech',
      })),
    );
  };

  const loadGalleryAssets = useCallback(async () => {
    try {
      const projQuery = onlyProjectAssets && project ? `&project=${enc(project)}` : '';
      const [imgRes, vidRes] = await Promise.all([
        api(`/api/gallery?media_type=image&order=desc&page=1&limit=48${projQuery}`),
        api(`/api/gallery?media_type=video&order=desc&page=1&limit=30${projQuery}`),
      ]);
      const imgs = list(imgRes).filter(x => x.media_type !== 'video');
      const vids = list(vidRes).filter(x => x.media_type === 'video');
      for (const item of [...imgs, ...vids]) if (item?.id) assetCacheRef.current.set(item.id, item);
      setGalleryImages(imgs);
      setGalleryVideos(vids);
    } catch {}
  }, [onlyProjectAssets, project]);

  useEffect(() => {
    loadGalleryAssets();
    const onDirty = () => loadGalleryAssets();
    window.addEventListener('studio:gallery-dirty', onDirty);
    return () => window.removeEventListener('studio:gallery-dirty', onDirty);
  }, [loadGalleryAssets]);

  const activeTemplate = useMemo(
    () => pageTemplates.find(t => t.id === templateId) || pageTemplates[0],
    [pageTemplates, templateId],
  );
  const composableStoryShots = useMemo(() => getComposableStoryShots(shots), [shots]);

  const mergeSelectedAssets = useCallback((visibleItems, selectedIds) => {
    const present = new Set(visibleItems.map(x => x.id));
    const extras = [];
    for (const id of selectedIds || []) {
      if (!present.has(id) && assetCacheRef.current.has(id)) {
        present.add(id);
        extras.push(assetCacheRef.current.get(id));
      }
    }
    return extras.length ? [...extras, ...visibleItems] : visibleItems;
  }, []);

  useEffect(() => {
    const count = activeTemplate?.panels?.length || 4;
    setPanelSlots(prev =>
      Array.from({ length: count }, (_, i) =>
        prev[i] || {
          imageId: '',
          dialogue: composableStoryShots[i]?.dialogue || '',
          bubbleStyle: composableStoryShots[i]?.bubble_style || 'speech',
        },
      ),
    );
  }, [activeTemplate, composableStoryShots]);

  const ensureProjectExists = async projName => {
    const clean = String(projName || '').trim();
    if (!clean) return '';
    if (!(galleryProjects?.projects || []).some(p => p.name === clean)) {
      try { await post('/api/gallery/projects', { name: clean }); await refreshProjects?.(); } catch {}
    }
    return clean;
  };

  const updateCharacter = (idx, patch) => setCharacters(old => old.map((c, i) => (i === idx ? { ...c, ...patch } : c)));
  const addCharacter = () =>
    setCharacters(old => [
      ...old,
      { id: `char_${Date.now()}`, name: `角色${old.length + 1}`, gender_tag: '1girl', appearance: 'long dark hair, expressive eyes', outfit: 'school uniform, ribbon', trigger_words: [], lora_id: '', lora_name: '', lora_weight: 0.8 },
    ]);
  const removeCharacter = idx => setCharacters(old => old.filter((_, i) => i !== idx));

  const handleBindCharacterLora = (idx, loraId) => {
    const found = loraModels.find(m => m.id === loraId);
    if (!found) return updateCharacter(idx, { lora_id: '', lora_name: '' });
    const triggers = words(found.trigger_words);
    updateCharacter(idx, {
      lora_id: found.id,
      lora_name: found.filename || found.name,
      lora_weight: found.recommended_weight ?? 0.8,
      ...(triggers.length ? { trigger_words: triggers } : {}),
    });
  };

  const handleLoadCharacterTurnaround = char => {
    onApplyToDraw?.(buildCharacterTurnaroundPayload(char, { ...baseParams, project }, allWorkflows, models), `已载入「${char.name}」角色三视图设定工作流`);
    onClose?.();
  };

  const handleSubmitCharacterTurnaround = async char => {
    setError('');
    setBusyMsg(`正在提交「${char.name}」角色三视图设定表任务…`);
    try {
      const proj = await ensureProjectExists(project);
      await onSubmitTask(buildCharacterTurnaroundPayload(char, { ...baseParams, project: proj }, allWorkflows, models));
    } catch (e) { setError(e.message); } finally { setBusyMsg(''); }
  };

  const handleBreakdown = async () => {
    setError('');
    setBusyMsg(useLlm && llmRuntime?.state === 'ready' ? '正在请求 LLM Studio 导演拆镜…' : '正在拆解结构化分镜表…');
    const reqPayload = {
      pipeline: pipelineId,
      script: script.trim() || activePipeline.sample_script,
      characters,
      style_preset: stylePreset,
      aspect,
      shot_count: shotCount,
      include_booklet_structure: pipelineId === 'doujinshi' && includeBookletStructure,
      use_llm: useLlm && llmRuntime?.state === 'ready',
    };
    try {
      let res;
      try { res = await post('/api/studio/storyboard', reqPayload); } catch { res = buildLocalStoryboard(reqPayload); }
      if (Array.isArray(res?.shots) && res.shots.length) {
        setShots(res.shots);
        const storyPanels = getComposableStoryShots(res.shots);
        setPanelSlots(prev =>
          Array.from({ length: activeTemplate?.panels?.length || 4 }, (_, i) => ({
            imageId: prev[i]?.imageId || '',
            dialogue: storyPanels[i]?.dialogue || '',
            bubbleStyle: storyPanels[i]?.bubble_style || 'speech',
          })),
        );
        setStage('generate');
        setNotice?.(`已生成 ${res.shots.length} 个结构化${isVideoMode ? '短剧镜头' : '漫画分格'}${res.llm_used ? '（LLM 导演生成）' : ''}`);
      }
    } catch (e) { setError(e.message); } finally { setBusyMsg(''); }
  };

  const addCustomShot = () =>
    setShots(old => [...old, buildNewCustomShot({ shotsCount: old.length, isVideoMode, activePipeline, characters })]);

  const updateShot = (idx, patch) =>
    setShots(old => {
      const updated = old.map((s, i) => (i === idx ? { ...s, ...patch } : s));
      if ('dialogue' in patch || 'bubble_style' in patch) {
        const storyIdx = getComposableStoryShots(updated).indexOf(updated[idx]);
        if (storyIdx !== -1) {
          setPanelSlots(prev =>
            prev.map((slot, sIdx) =>
              sIdx === storyIdx
                ? { ...slot, ...('dialogue' in patch ? { dialogue: patch.dialogue || '' } : {}), ...('bubble_style' in patch ? { bubbleStyle: patch.bubble_style || 'speech' } : {}) }
                : slot,
            ),
          );
        }
      }
      return updated;
    });

  const removeShot = idx =>
    setShots(old => {
      const removedStoryIdx = getComposableStoryShots(old).indexOf(old[idx]);
      const next = old.filter((_, i) => i !== idx);
      if (removedStoryIdx !== -1) {
        const nextStory = getComposableStoryShots(next);
        setPanelSlots(prev => {
          const remaining = prev.filter((_, sIdx) => sIdx !== removedStoryIdx);
          return Array.from({ length: activeTemplate?.panels?.length || 4 }, (_, i) =>
            remaining[i]
              ? { ...remaining[i], dialogue: nextStory[i]?.dialogue ?? remaining[i].dialogue ?? '', bubbleStyle: nextStory[i]?.bubble_style ?? remaining[i].bubbleStyle ?? 'speech' }
              : { imageId: '', dialogue: nextStory[i]?.dialogue || '', bubbleStyle: nextStory[i]?.bubble_style || 'speech' },
          );
        });
      }
      return next;
    });

  const submitSingleShot = async (shot, frameKind = 'first') => {
    setError('');
    setBusyMsg(`正在提交 ${shot.title}${frameKind === 'last' ? '（尾帧）' : ''}…`);
    try {
      const proj = await ensureProjectExists(project);
      await onSubmitTask(buildShotImageTaskPayload(shot, { ...baseParams, project: proj }, characters, allWorkflows, frameKind, models));
    } catch (e) { setError(e.message); } finally { setBusyMsg(''); }
  };

  const submitBatchShots = async (frameKind = 'first') => {
    if (!shots.length) return;
    setError('');
    try {
      const proj = await ensureProjectExists(project);
      const targetShots = frameKind === 'last' ? shots.filter(s => s.last_frame_prompt) : shots;
      for (let i = 0; i < targetShots.length; i++) {
        setBusyMsg(`正在批量提交 (${i + 1}/${targetShots.length})：${targetShots[i].title}…`);
        await onSubmitTask(buildShotImageTaskPayload(targetShots[i], { ...baseParams, project: proj }, characters, allWorkflows, frameKind, models));
      }
      setNotice?.(`已批量提交 ${targetShots.length} 个${frameKind === 'last' ? '尾帧' : '分镜'}任务至项目「${proj || '默认'}」`);
    } catch (e) { setError(e.message); } finally { setBusyMsg(''); }
  };

  const handleLoadShotIntoDraw = shot => {
    onApplyToDraw?.(buildShotImageTaskPayload(shot, { ...baseParams, project }, characters, allWorkflows, 'first', models), `已载入「${shot.title}」至绘图工作台`);
    onClose?.();
  };

  const handleCompileMossPage = () => {
    setError('');
    try {
      const tpl = pageTemplates.find(t => t.id === templateId) || pageTemplates[1] || pageTemplates[0];
      const { payload, notice } = compileMossPageDrawPayload({ composableStoryShots, template: tpl, project, baseParams, allWorkflows, models });
      onApplyToDraw?.(payload, notice);
      onClose?.();
    } catch (e) { setError(e.message); }
  };

  const handleCompileRegionalWorkflow = () => {
    setError('');
    try {
      const tpl = pageTemplates.find(t => t.id === templateId) || pageTemplates[0];
      const { payload, notice } = compileRegionalDrawPayload({ composableStoryShots, template: tpl, characters, project, baseParams, allWorkflows, models });
      onApplyToDraw?.(payload, notice);
      onClose?.();
    } catch (e) { setError(e.message); }
  };

  const autoFillComposerPanels = () => {
    const count = activeTemplate?.panels?.length || 4;
    const pool = galleryImages.slice(0, count);
    setPanelSlots(Array.from({ length: count }, (_, idx) => ({ imageId: pool[idx]?.id || '', dialogue: composableStoryShots[idx]?.dialogue || '', bubbleStyle: composableStoryShots[idx]?.bubble_style || 'speech' })));
    setNotice?.(`已按序填入最近 ${Math.min(pool.length, count)} 张图库图片与分镜对白`);
  };

  const handleComposePage = async () => {
    setError('');
    if (!panelSlots.some(s => s.imageId)) return setError('请至少为 1 个分格选择图库图片（可点击「一键填入最新图库图片」）');
    setBusyMsg('正在渲染漫画拼版、网点滤镜与气泡嵌字…');
    try {
      const proj = await ensureProjectExists(project);
      const bubbles = panelSlots.map((slot, idx) => (slot.dialogue?.trim() ? { panel_index: idx, text: slot.dialogue.trim(), style: slot.bubbleStyle || 'speech' } : null)).filter(Boolean);
      const res = await post('/api/studio/compose-page', { template_id: activeTemplate.id, reading_order: readingOrder, tone_mode: toneMode, gutter: Number(gutter) || 20, background, page_footer: pageFooter, panel_images: panelSlots.map(s => s.imageId || null), bubbles, project: proj });
      if (res?.item) {
        assetCacheRef.current.set(res.item.id, res.item);
        setComposedItem(res.item);
        setBookletIds(old => (old.includes(res.item.id) ? old : [...old, res.item.id]));
        window.dispatchEvent(new Event('studio:gallery-dirty'));
        await refreshProjects?.();
        setNotice?.('漫画整页拼版合成完成，已归档至图库');
      }
    } catch (e) { setError(e.message); } finally { setBusyMsg(''); }
  };

  const handleExportBooklet = async fmt => {
    setError('');
    if (!bookletIds.length) return setError('请先从下方图库列表勾选要编入刊物的页面');
    const title = (bookletTitle || project || '同人志新刊').trim();
    setBusyMsg(fmt === 'cbz' ? '正在封装标准 ComicInfo.xml + CBZ 漫画包…' : '正在拼接竖屏条漫长图…');
    try {
      if (fmt === 'cbz') {
        await postBlobDownload('/api/studio/export-booklet', { format: 'cbz', item_ids: bookletIds, title, author: bookletAuthor.trim(), reading_direction: readingOrder, project }, `${title}.cbz`);
        setNotice?.(`已导出标准 CBZ 漫画包：${title}.cbz（共 ${bookletIds.length} 页）`);
      } else {
        const proj = await ensureProjectExists(project);
        const res = await post('/api/studio/export-booklet', { format: 'webtoon_strip', item_ids: bookletIds, title, tone_mode: toneMode, gap: 16, project: proj });
        if (res?.item) {
          setComposedItem(res.item);
          window.dispatchEvent(new Event('studio:gallery-dirty'));
          setNotice?.(`条漫长图拼接完成，已存入图库（共 ${bookletIds.length} 页）`);
        }
      }
    } catch (e) { setError(e.message); } finally { setBusyMsg(''); }
  };

  const handlePublishMangaBook = async (openReader = true) => {
    setError('');
    if (!bookletIds.length) return setError('请先从下方图库列表勾选要编入刊物的页面');
    const title = (bookletTitle || project || (pipelineId === 'doujinshi' ? '同人志新刊' : '漫画新章节')).trim();
    const kind = pipelineId === 'doujinshi' ? 'doujinshi' : 'comic';
    setBusyMsg('正在发布至图库「漫画 · 同人志」书架…');
    try {
      const proj = await ensureProjectExists(project);
      const created = await post('/api/manga', {
        title,
        author: bookletAuthor.trim(),
        kind,
        reading_mode: readingOrder,
        project: proj,
        page_ids: bookletIds,
        cover_id: bookletIds[0],
        hide_pages_in_gallery: true,
      });
      window.dispatchEvent(new Event('studio:gallery-dirty'));
      setNotice?.(`《${created.title}》已上架至漫画书架（共 ${created.page_count} 页）`);
      if (openReader && created?.id) {
        onClose?.();
        window.dispatchEvent(new CustomEvent('studio:open-manga', { detail: { bookId: created.id } }));
      }
      return created;
    } catch (e) { setError(e.message); } finally { setBusyMsg(''); }
  };

  const handleDriveShotVideo = async (shot, idx) => {
    setError('');
    const bind = shotBindings[idx] || {};
    if (h3Route === 'continue' && !bind.sourceVideoId) return setError(`请先为「${shot.title}」选择要续写的上一段图库视频`);
    setBusyMsg(`正在准备关键帧素材并提交 ${shot.title} 视频任务…`);
    try {
      const proj = await ensureProjectExists(project);
      const firstPath = bind.firstImageId ? await stageGalleryFrameForUpload(bind.firstImageId, galleryImages, assetCacheRef.current) : '';
      const lastPath = bind.lastImageId ? await stageGalleryFrameForUpload(bind.lastImageId, galleryImages, assetCacheRef.current) : '';
      const srcVideo = galleryVideos.find(v => v.id === bind.sourceVideoId) || assetCacheRef.current.get(bind.sourceVideoId);
      await onSubmitTask(buildDramaVideoTaskPayload(shot, { workflows: allWorkflows, route: h3Route, precision: h3Precision, tier: h3Tier, firstFramePath: firstPath, lastFramePath: lastPath, sourceVideoFilename: srcVideo?.filename || '', sourceVideoId: srcVideo?.id || '', continueFrames: Number(bind.continueFrames) || 5, frameInterp, project: proj }));
    } catch (e) { setError(e.message); } finally { setBusyMsg(''); }
  };

  const handleConcatDramaVideos = async () => {
    setError('');
    if (concatVideoIds.length < 2) return setError('请按镜号顺序至少勾选 2 段图库视频进行成片拼接');
    setBusyMsg(`正在无痕合并 ${concatVideoIds.length} 段短剧镜头视频…`);
    try {
      const proj = await ensureProjectExists(project);
      await post('/api/gallery/concat', { ids: concatVideoIds, trim_overlap_frames: Number(trimOverlapFrames) || 0, video_crf: 15, project: proj });
      window.dispatchEvent(new Event('studio:gallery-dirty'));
      await loadGalleryAssets();
      setNotice?.(`短剧成片拼接成功（共 ${concatVideoIds.length} 镜），已归档至项目「${proj || '视频镜头'}」`);
    } catch (e) { setError(e.message); } finally { setBusyMsg(''); }
  };

  return {
    pipelineId, pipelines, activePipeline, isVideoMode, switchPipeline, pageTemplates, activeTemplate,
    stylePresets, shotTypes, allWorkflows, loraModels, project, setProject, stage, setStage, busyMsg, error, setError,
    characters, updateCharacter, addCharacter, removeCharacter, handleBindCharacterLora,
    handleLoadCharacterTurnaround, handleSubmitCharacterTurnaround,
    script, setScript, stylePreset, setStylePreset, aspect, setAspect, shotCount, setShotCount,
    includeBookletStructure, setIncludeBookletStructure, useLlm, setUseLlm, handleBreakdown,
    shots, addCustomShot, updateShot, removeShot, submitSingleShot, submitBatchShots,
    handleLoadShotIntoDraw, handleCompileMossPage, handleCompileRegionalWorkflow,
    templateId, setTemplateId, readingOrder, setReadingOrder, toneMode, setToneMode,
    gutter, setGutter, background, setBackground, pageFooter, setPageFooter, panelSlots, setPanelSlots,
    composedItem, bookletIds, setBookletIds, bookletTitle, setBookletTitle, bookletAuthor, setBookletAuthor,
    autoFillComposerPanels, handleComposePage, handleExportBooklet, handlePublishMangaBook,
    h3Route, setH3Route, h3Precision, setH3Precision, h3Tier, setH3Tier, frameInterp, setFrameInterp,
    shotBindings, setShotBindings, concatVideoIds, setConcatVideoIds, trimOverlapFrames, setTrimOverlapFrames,
    handleDriveShotVideo, handleConcatDramaVideos,
    galleryImages, galleryVideos, onlyProjectAssets, setOnlyProjectAssets, assetCacheRef, mergeSelectedAssets,
  };
}
