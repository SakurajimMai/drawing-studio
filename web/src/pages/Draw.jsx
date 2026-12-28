import React, { useState, useRef, useEffect, useCallback } from 'react';
import { api, list, post } from '../api';
import { isTaskActive, loadStoredJson } from '../ui';
import { shortSeedVR2ModelName } from '../seedvr2Config';
import { DrawTopHeader, DrawWorkflowSection } from '../components/draw/DrawSceneHeader';
import DrawMediaAndPromptSection from '../components/draw/DrawMediaAndPromptSection';
import DrawGenerationParamsSection from '../components/draw/DrawGenerationParamsSection';
import LoraMountPanel from '../components/draw/LoraMountPanel';
import WorkflowCustomParamsPanel from '../components/draw/WorkflowCustomParamsPanel';
import DrawStickyFooter, { DrawRightFolds } from '../components/draw/DrawStickyFooter';
import DrawRecentStrip from '../components/draw/DrawRecentStrip';
import DrawModalsHost from '../components/draw/DrawModalsHost';
import { useDrawWorkflowActions, TRANSIENT_WORKFLOW_KEYS } from '../components/draw/useDrawWorkflowActions';
import {
  validTasks,
  cleanModelName,
  classifyWorkflow,
  h3VariantMeta,
  getH3Availability,
  workflowSupportsLora,
  collectMissingWorkflowModels,
  mergeCustomParamsForSubmission,
} from '../taskData';
import { defaultParams } from '../defaultParams';
import { isMossLayoutPrompt, parseMossLayoutPrompt } from '../mossLayout';
import { workflowHasShift, detectMossVariant, getMossParamWarnings } from '../promptBatchParams';
import { h3Mode, videoPayload, videoTiming, h3References, h3Keyframes, computeKeyframeIndices } from '../h3Video';
import { inferActiveFamily } from '../civitaiHelpers';

export { defaultParams };

export default function Draw({
  params: p,
  setParams,
  models,
  presets,
  workflows,
  tasks,
  runtime,
  llmRuntime,
  galleryProjects,
  refreshProjects,
  submit,
  refresh,
  errors,
  setNotice,
  navigate,
  openModelDownloader,
  pendingAutoGen,
  setPendingAutoGen,
  cancelPendingAutoGen,
}) {
  const [loraOpen, setLoraOpen] = useState(false);
  const [workflowPickerOpen, setWorkflowPickerOpen] = useState(false);
  const [modelPickerOpen, setModelPickerOpen] = useState(false);
  const [upscaleOpen, setUpscaleOpen] = useState(false);
  const [parserOpen, setParserOpen] = useState(false);
  const [maskEditorOpen, setMaskEditorOpen] = useState(false);
  const [layoutModalOpen, setLayoutModalOpen] = useState(false);
  const [studioOpen, setStudioOpen] = useState(null);
  const [customSize, setCustomSize] = useState(false);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [uploading, setUploading] = useState('');
  const [tab, setTab] = useState('prompt');
  const [history, setHistory] = useState(() => loadStoredJson('studio-prompts', []));
  const [showHistory, setShowHistory] = useState(false);
  const [galleryVideos, setGalleryVideos] = useState([]);
  const [preSyncModal, setPreSyncModal] = useState(null);
  const [autoSubmitAfterSync, setAutoSubmitAfterSync] = useState(true);
  const [syncingBatch, setSyncingBatch] = useState(false);
  const [downloadingMissing, setDownloadingMissing] = useState(false);

  const uploadLock = useRef(false);
  const workflowEpoch = useRef(0);
  const invalidateEpoch = useCallback(() => { workflowEpoch.current++; }, []);

  useEffect(() => {
    window.addEventListener('studio:params-replaced', invalidateEpoch);
    return () => {
      invalidateEpoch();
      window.removeEventListener('studio:params-replaced', invalidateEpoch);
    };
  }, [invalidateEpoch]);

  const set = (k, v) =>
    setParams(old => ({
      ...old,
      [k]: v,
      ...(k === 'mode'
        ? {
            workflow: '', workflow_id: '', ref_images: undefined, keyframes: undefined,
            keyframe_frames: undefined, source_video: '', source_video_id: '',
            regions: undefined, region_left_prompt: undefined, region_right_prompt: undefined,
            region_split: undefined, custom_params: undefined,
          }
        : {}),
      ...(k === 'workflow' ? { workflow_id: v } : {}),
      ...(k === 'input_image' ? { image: v } : {}),
    }));

  const selectedWorkflow = workflows.find(w => w.id === (p.workflow || p.workflow_id));
  const hasCustomWorkflow = !!selectedWorkflow?.workflow;
  const videoMode = h3Mode(selectedWorkflow);
  const isH3Video = !!videoMode;
  const isVideoRefine = p.mode === 'video_seedvr2' || (p.workflow || p.workflow_id) === 'video-seedvr2';
  const isImageSeedvr2 = !isVideoRefine && (p.mode === 'seedvr2' || (p.workflow || p.workflow_id) === 'seedvr2');
  const isAnySeedvr2 = isVideoRefine || isImageSeedvr2;
  const isAnyVideo = isH3Video || isVideoRefine;
  const scene = isH3Video
    ? 'video'
    : ['video_seedvr2', 'seedvr2', 'supir'].includes(p.mode) || ['video-seedvr2', 'seedvr2', 'supir'].includes(p.workflow || p.workflow_id)
      ? 'refine'
      : 'image';

  const baseModels = models.filter(
    m =>
      ['checkpoint', 'checkpoints'].includes(m.kind) ||
      (['diffusion_models', 'unet'].includes(m.kind) && /moss_image/i.test(String(m.filename || m.name || ''))),
  );

  const timing = isH3Video ? videoPayload(p, selectedWorkflow) : null;
  const refs = videoMode === 'ref' ? h3References(p) : [];
  const kfs = (videoMode === 'keyframes' || videoMode === 'continue') ? h3Keyframes(p, videoMode === 'continue') : [];
  const kfIndices =
    (videoMode === 'keyframes' || videoMode === 'continue') && timing
      ? computeKeyframeIndices(kfs.length, timing.length, {
          continueMode: videoMode === 'continue',
          continueFrames: Number(p.continue_frames) || 5,
          customFrames: Array.isArray(p.keyframe_frames) && p.keyframe_frames.length === kfs.length ? p.keyframe_frames : null,
        })
      : [];

  useEffect(() => {
    if (videoMode !== 'continue' && !isVideoRefine) return;
    let alive = true;
    api('/api/gallery?media_type=video&order=desc&page=1&limit=40')
      .then(payload => {
        const rows = list(payload);
        if (alive && Array.isArray(rows)) setGalleryVideos(rows.filter(r => r.media_type === 'video').slice(0, 40));
      })
      .catch(() => {});
    return () => { alive = false; };
  }, [videoMode, isVideoRefine]);

  const h3Meta = h3VariantMeta(selectedWorkflow);
  const h3Route = h3Meta?.route || videoMode || 'keyframes';
  const h3Precision = h3Meta?.precision || 'int8';
  const h3Tier = h3Meta?.tier || 'fast8';
  const h3Avail = getH3Availability(workflows, h3Route, h3Precision);

  const {
    loadWorkflowById,
    switchMossVariant,
    switchScene,
    switchH3Variant,
    fileChange,
    uploadReferences,
    uploadKeyframes,
    uploadSourceVideo,
    setKeyframeFrame,
    builtinModelRefs,
  } = useDrawWorkflowActions({
    params: p, setParams, set, models, baseModels, workflows, runtime, scene,
    selectedWorkflow, videoMode, refs, kfs, timing, h3Route, h3Precision, h3Tier,
    workflowEpoch, uploadLock, setCustomSize, setUploading, setError, setNotice,
  });

  const downloadMissingForWorkflow = async (closePreSync = false) => {
    const wfId = selectedWorkflow?.id;
    if (!wfId) { openModelDownloader?.({ tab: 'catalog' }); return; }
    setDownloadingMissing(true);
    setError('');
    try {
      const res = await post('/api/models/downloads', { workflow_id: wfId, mode: 'auto', also_cache_gpu: true });
      const count = res?.jobs?.length || 0;
      const manualCount = res?.manual?.length || 0;
      await refresh(['model_downloads', 'models']);
      if (closePreSync) setPreSyncModal(null);
      if (count > 0) setNotice(`已加入 Drive 下载队列 ${count} 个缺失模型${manualCount ? `（另有 ${manualCount} 个需自定义链接）` : ''}，可前往「模型」页查看实时速度`);
      else openModelDownloader?.({ tab: 'workflow', workflowId: wfId });
    } catch (e) { setError(e.message); } finally { setDownloadingMissing(false); }
  };

  const executeSubmit = async submissionPayload => {
    if (uploadLock.current || uploading || busy) return;
    setBusy(true);
    setError('');
    try {
      await submit(submissionPayload);
      if (submissionPayload.prompt) {
        const next = [submissionPayload.prompt, ...history.filter(h => h !== submissionPayload.prompt)].slice(0, 30);
        setHistory(next);
        localStorage.setItem('studio-prompts', JSON.stringify(next));
      }
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  };

  const buildSubmissionPayload = (overrides = {}) =>
    mergeCustomParamsForSubmission(selectedWorkflow, {
      ...p, ...overrides, loras: (p.loras || []).map(l => ({ ...l })), upscale: { ...p.upscale },
    });

  const currentModel = models.find(m => [m.id, m.filename, m.name, m.comfy_name].includes(p.model));

  const generate = async () => {
    if (uploadLock.current || uploading || busy) return;
    const submissionPayload = buildSubmissionPayload();
    const depCheck = collectMissingWorkflowModels(selectedWorkflow, submissionPayload, models);
    if (runtime?.state === 'ready' && (depCheck.missingSynced.length > 0 || depCheck.unindexed.length > 0)) {
      setPreSyncModal({
        ...depCheck,
        payload: submissionPayload,
        title: selectedWorkflow?.name || cleanModelName(currentModel?.name || p.model) || '当前生成任务',
      });
      return;
    }
    await executeSubmit(submissionPayload);
  };

  const triggerPreSync = async ({ missingSynced, unindexed = [], payload, title, goModels = false, allowAutoGen = false }) => {
    if (syncingBatch || !missingSynced.length) return;
    setSyncingBatch(true);
    setError('');
    try {
      const toStart = missingSynced.filter(m => !m.isSyncing).map(m => m.id);
      if (toStart.length > 0) await post('/api/models/sync-batch', { ids: toStart });
      await refresh(['models']);
      if (allowAutoGen && autoSubmitAfterSync && unindexed.length === 0) {
        setPendingAutoGen?.({
          id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
          modelIds: missingSynced.map(m => m.id), payload, title,
        });
        setNotice(`已加入同步队列 ${missingSynced.length} 个模型，就绪后将自动提交生图`);
      } else {
        setNotice(`已将 ${missingSynced.length} 个缺失模型加入同步队列`);
      }
      setPreSyncModal(null);
      if (goModels) { navigate('models'); requestAnimationFrame(() => window.scrollTo({ top: 0 })); }
    } catch (e) { setError(e.message); } finally { setSyncingBatch(false); }
  };

  const handleParsedApply = ({ prompt, negative_prompt, params, count }) => {
    const hasParamUpdates = !!(params && Object.keys(params).length > 0);
    setParams(old => {
      const next = { ...old, prompt, negative_prompt };
      if (typeof count === 'number' && Number.isFinite(count) && count >= 1) next.n = Math.round(count);
      if (hasParamUpdates) {
        for (const k of ['width', 'height', 'steps']) if (typeof params[k] === 'number' && Number.isFinite(params[k]) && params[k] > 0) next[k] = params[k];
        for (const k of ['cfg', 'shift', 'denoise']) if (typeof params[k] === 'number' && Number.isFinite(params[k]) && params[k] >= 0) next[k] = params[k];
        if (typeof params.seed === 'number' && Number.isFinite(params.seed)) next.seed = params.seed;
        if (params.sampler) next.sampler = params.sampler;
        if (params.scheduler) next.scheduler = params.scheduler;
      }
      return next;
    });
    setNotice(hasParamUpdates ? '已识别并应用提示词与参数' : '已识别并应用提示词');
  };

  const handleBatchGenerate = async (items, onProgress) => {
    if (uploadLock.current || uploading) throw Error('素材仍在上传，请稍候');
    let successCount = 0;
    for (let i = 0; i < items.length; i++) {
      const item = items[i];
      onProgress?.(i + 1, items.length);
      const count = item.n || p.n || 1;
      await submit(buildSubmissionPayload({ ...(item.params || {}), prompt: item.prompt, negative_prompt: item.negative_prompt, n: count, batch_size: count }));
      successCount++;
    }
    setNotice(`已批量提交 ${successCount} 个生成任务`);
  };

  const frozenLora = hasCustomWorkflow && !workflowSupportsLora(selectedWorkflow);
  const frozenGraph = hasCustomWorkflow;
  const activeTasks = validTasks(tasks).filter(isTaskActive).sort((a, b) => (a.status === 'running' ? 0 : 1) - (b.status === 'running' ? 0 : 1));
  const currentDepCheck = collectMissingWorkflowModels(selectedWorkflow, p, models);
  const wfMeta = selectedWorkflow ? classifyWorkflow(selectedWorkflow) : null;
  const mossVariant = detectMossVariant(selectedWorkflow, p, models);
  const activeFamily = inferActiveFamily(selectedWorkflow, p, models);
  const isMossBaseModel = !selectedWorkflow && mossVariant !== null;
  const hasAuraFlowShift = workflowHasShift(selectedWorkflow) || isMossBaseModel || (p.shift !== undefined && p.shift !== '');
  const mossWarnings = !isH3Video && !isVideoRefine ? getMossParamWarnings(mossVariant, p) : [];
  const isLayoutPrompt = !isH3Video && !isVideoRefine && isMossLayoutPrompt(p.prompt);
  const parsedLayout = isLayoutPrompt ? parseMossLayoutPrompt(p.prompt, p.width, p.height) : null;
  const isMossVariantPair =
    scene === 'image' && ['moss-base', 'moss-sft'].includes(selectedWorkflow?.id) &&
    workflows.some(w => w.id === 'moss-base') && workflows.some(w => w.id === 'moss-sft');

  const generateLabel = busy
    ? '正在提交…'
    : isVideoRefine
      ? `开始视频精修（→ ${p.resolution || 1080}p · ${shortSeedVR2ModelName(p.dit_model)} · CRF ${p.video_crf ?? 15}）`
      : isImageSeedvr2
        ? `开始单图精修（→ ${p.resolution || 2560}px · ${shortSeedVR2ModelName(p.dit_model)}）`
        : isH3Video
          ? `生成 1 段视频（${(timing?.actual_duration_seconds ?? 5).toFixed(1)}s · ${p.width}×${p.height}）`
          : `生成（${p.n || 1} 张）`;

  return (
    <>
      <DrawTopHeader
        scene={scene}
        onSwitchScene={switchScene}
        onOpenStudio={setStudioOpen}
        pendingAutoGen={pendingAutoGen}
        models={models}
        navigate={navigate}
        cancelPendingAutoGen={cancelPendingAutoGen}
      />

      <DrawRecentStrip
        tasks={tasks}
        activeTasks={activeTasks}
        setParams={setParams}
        onInvalidateEpoch={invalidateEpoch}
        onOpenUpscale={() => setUpscaleOpen(true)}
        onOpenStudio={setStudioOpen}
        navigate={navigate}
        setNotice={setNotice}
      />

      <div className="draw-layout">
        <div className="stack">
          <DrawWorkflowSection
            scene={scene}
            params={p}
            setParams={setParams}
            set={set}
            runtime={runtime}
            selectedWorkflow={selectedWorkflow}
            wfMeta={wfMeta}
            isMossBaseModel={isMossBaseModel}
            isMossVariantPair={isMossVariantPair}
            isVideoRefine={isVideoRefine}
            h3Route={h3Route}
            h3Precision={h3Precision}
            h3Tier={h3Tier}
            h3Avail={h3Avail}
            galleryProjects={galleryProjects}
            refreshProjects={refreshProjects}
            onOpenWorkflowPicker={() => setWorkflowPickerOpen(true)}
            onSwitchMossVariant={switchMossVariant}
            onSwitchH3Variant={switchH3Variant}
            onInvalidateEpoch={invalidateEpoch}
            setNotice={setNotice}
            setError={setError}
          />

          {!isAnySeedvr2 && (
            <LoraMountPanel
              params={p}
              set={set}
              models={models}
              errors={errors}
              currentModel={currentModel}
              frozenGraph={frozenGraph}
              frozenLora={frozenLora}
              builtinModelRefs={builtinModelRefs}
              unindexedBuiltinModels={builtinModelRefs.filter(r => !r.indexed)}
              currentDepCheck={currentDepCheck}
              runtimeReady={runtime?.state === 'ready'}
              downloadingMissing={downloadingMissing}
              syncingBatch={syncingBatch}
              activeFamily={activeFamily}
              mossVariant={mossVariant}
              onOpenModelPicker={() => setModelPickerOpen(true)}
              onOpenLoraPicker={() => setLoraOpen(true)}
              onOpenCivitai={() => openModelDownloader?.({ tab: 'civitai' })}
              onDownloadMissing={downloadMissingForWorkflow}
              onPreSyncMissing={() =>
                triggerPreSync({ ...currentDepCheck, payload: buildSubmissionPayload(), title: selectedWorkflow?.name || '当前工作流', goModels: true, allowAutoGen: false })
              }
              onNavigateModels={() => navigate('models')}
              setNotice={setNotice}
            />
          )}

          <DrawMediaAndPromptSection
            params={p}
            setParams={setParams}
            set={set}
            tab={tab}
            setTab={setTab}
            showHistory={showHistory}
            setShowHistory={setShowHistory}
            history={history}
            isVideoRefine={isVideoRefine}
            isImageSeedvr2={isImageSeedvr2}
            isAnySeedvr2={isAnySeedvr2}
            isAnyVideo={isAnyVideo}
            isH3Video={isH3Video}
            videoMode={videoMode}
            galleryVideos={galleryVideos}
            uploading={uploading}
            refs={refs}
            kfs={kfs}
            kfIndices={kfIndices}
            timing={timing}
            selectedWorkflow={selectedWorkflow}
            isLayoutPrompt={isLayoutPrompt}
            parsedLayout={parsedLayout}
            onInvalidateEpoch={invalidateEpoch}
            onFileChange={fileChange}
            onUploadSourceVideo={uploadSourceVideo}
            onUploadReferences={uploadReferences}
            onUploadKeyframes={uploadKeyframes}
            onSetKeyframeFrame={setKeyframeFrame}
            onOpenMaskEditor={() => setMaskEditorOpen(true)}
            onOpenLayoutModal={() => setLayoutModalOpen(true)}
            onOpenParser={() => setParserOpen(true)}
            onOpenStudio={setStudioOpen}
            setNotice={setNotice}
          />
        </div>

        <div className="stack">
          <DrawGenerationParamsSection
            params={p}
            setParams={setParams}
            set={set}
            models={models}
            runtime={runtime}
            isVideoRefine={isVideoRefine}
            isImageSeedvr2={isImageSeedvr2}
            isH3Video={isH3Video}
            timing={timing}
            customSize={customSize}
            setCustomSize={setCustomSize}
            hasAuraFlowShift={hasAuraFlowShift}
            hasMappedDenoise={!!selectedWorkflow?.mapping?.denoise}
            mossVariant={mossVariant}
            mossWarnings={mossWarnings}
            onSetDuration={seconds => setParams(o => ({ ...o, duration_seconds: seconds, ...videoTiming(seconds) }))}
            onSetVideoSize={(w, h) => setParams(o => ({ ...o, width: w, height: h }))}
            setNotice={setNotice}
          />

          {!isAnySeedvr2 && (
            <WorkflowCustomParamsPanel
              workflow={selectedWorkflow}
              params={p}
              setParams={setParams}
              onNotice={setNotice}
            />
          )}

          <DrawRightFolds
            params={p}
            setParams={setParams}
            set={set}
            models={models}
            presets={presets}
            workflows={workflows}
            tasks={tasks}
            errors={errors}
            uploading={uploading}
            frozenGraph={frozenGraph}
            isAnySeedvr2={isAnySeedvr2}
            isH3Video={isH3Video}
            isAnyVideo={isAnyVideo}
            isImageSeedvr2={isImageSeedvr2}
            onOpenUpscale={() => setUpscaleOpen(true)}
            refresh={refresh}
            navigate={navigate}
            setNotice={setNotice}
            setError={setError}
          />
        </div>
      </div>

      <DrawStickyFooter
        error={error}
        activeTasks={activeTasks}
        workflows={workflows}
        models={models}
        runtime={runtime}
        busy={busy}
        uploading={uploading}
        generateLabel={generateLabel}
        onGenerate={generate}
        navigate={navigate}
      />

      <DrawModalsHost
        tasks={tasks}
        params={p}
        setParams={setParams}
        set={set}
        setTab={setTab}
        setCustomSize={setCustomSize}
        models={models}
        baseModels={baseModels}
        currentModel={currentModel}
        workflows={workflows}
        runtime={runtime}
        llmRuntime={llmRuntime}
        galleryProjects={galleryProjects}
        refreshProjects={refreshProjects}
        refresh={refresh}
        submit={submit}
        scene={scene}
        isAnyVideo={isAnyVideo}
        isH3Video={isH3Video}
        hasAuraFlowShift={hasAuraFlowShift}
        mossVariant={mossVariant}
        activeFamily={activeFamily}
        transientWorkflowKeys={TRANSIENT_WORKFLOW_KEYS}
        loraOpen={loraOpen}
        closeLora={() => setLoraOpen(false)}
        workflowPickerOpen={workflowPickerOpen}
        closeWorkflowPicker={() => setWorkflowPickerOpen(false)}
        modelPickerOpen={modelPickerOpen}
        closeModelPicker={() => setModelPickerOpen(false)}
        upscaleOpen={upscaleOpen}
        closeUpscale={() => setUpscaleOpen(false)}
        parserOpen={parserOpen}
        closeParser={() => setParserOpen(false)}
        maskEditorOpen={maskEditorOpen}
        closeMaskEditor={() => setMaskEditorOpen(false)}
        layoutModalOpen={layoutModalOpen}
        closeLayoutModal={() => setLayoutModalOpen(false)}
        studioOpen={studioOpen}
        setStudioOpen={setStudioOpen}
        preSyncModal={preSyncModal}
        setPreSyncModal={setPreSyncModal}
        syncingBatch={syncingBatch}
        downloadingMissing={downloadingMissing}
        autoSubmitAfterSync={autoSubmitAfterSync}
        setAutoSubmitAfterSync={setAutoSubmitAfterSync}
        error={error}
        setError={setError}
        setNotice={setNotice}
        navigate={navigate}
        openModelDownloader={openModelDownloader}
        onLoadWorkflowById={loadWorkflowById}
        onParsedApply={handleParsedApply}
        onBatchGenerate={handleBatchGenerate}
        onInvalidateEpoch={invalidateEpoch}
        onExecuteSubmit={executeSubmit}
        onDownloadMissing={downloadMissingForWorkflow}
        onTriggerPreSync={triggerPreSync}
      />
    </>
  );
}
