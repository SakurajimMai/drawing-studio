import React from 'react';
import { api, post, enc } from '../../api';
import {
  LoraPicker,
  WorkflowPicker,
  ModelPicker,
  UpscaleModal,
  baseUpscale,
  PromptParserModal,
} from '../Pickers';
import MossLayoutModal from '../MossLayoutModal';
import CreativeStudioModal from '../CreativeStudioModal';
import { MaskEditorModal } from '../MaskEditor';
import { PreSyncModelsModal } from './MissingModelsNotice';
import { workflowParams } from '../../taskData';
import { defaultParams } from '../../defaultParams';
import { stripNegativeTextConflicts } from '../../mossLayout';
import { MOSS_VARIANT_PRESETS } from '../../promptBatchParams';

export default function DrawModalsHost({
  params: p,
  setParams,
  set,
  setTab,
  setCustomSize,
  models,
  baseModels,
  currentModel,
  workflows,
  tasks = [],
  runtime,
  llmRuntime,
  galleryProjects,
  refreshProjects,
  refresh,
  submit,
  scene,
  isAnyVideo,
  isH3Video,
  hasAuraFlowShift,
  mossVariant,
  activeFamily,
  transientWorkflowKeys,
  loraOpen,
  closeLora,
  workflowPickerOpen,
  closeWorkflowPicker,
  modelPickerOpen,
  closeModelPicker,
  upscaleOpen,
  closeUpscale,
  parserOpen,
  closeParser,
  maskEditorOpen,
  closeMaskEditor,
  layoutModalOpen,
  closeLayoutModal,
  studioOpen,
  setStudioOpen,
  preSyncModal,
  setPreSyncModal,
  syncingBatch,
  downloadingMissing,
  autoSubmitAfterSync,
  setAutoSubmitAfterSync,
  error,
  setError,
  setNotice,
  navigate,
  openModelDownloader,
  onLoadWorkflowById,
  onParsedApply,
  onBatchGenerate,
  onInvalidateEpoch,
  onExecuteSubmit,
  onDownloadMissing,
  onTriggerPreSync,
}) {
  return (
    <>
      {loraOpen && (
        <LoraPicker
          models={models}
          value={p.loras}
          mossVariant={mossVariant}
          activeFamily={activeFamily}
          onChange={v => set('loras', v)}
          onClose={closeLora}
          prompt={p.prompt}
          onPrompt={v => set('prompt', v)}
          onOpenCivitai={() => { closeLora(); openModelDownloader?.({ tab: 'civitai' }); }}
        />
      )}
      {workflowPickerOpen && (
        <WorkflowPicker
          workflows={workflows}
          models={models}
          selectedId={p.workflow || p.workflow_id || ''}
          initialCategory={scene === 'video' ? 'video' : scene === 'refine' ? 'refine' : 'all'}
          onSelect={onLoadWorkflowById}
          onSyncDefaults={async () => {
            try {
              const res = await post('/api/workflows/sync-defaults');
              await refresh?.(['workflows']);
              setNotice?.(res?.added?.length ? `已同步 ${res.added.length} 个内置工作流预设` : '全部内置工作流均已同步');
            } catch (e) {
              setError(e.message);
            }
          }}
          onClose={closeWorkflowPicker}
        />
      )}
      {modelPickerOpen && (
        <ModelPicker
          models={baseModels}
          selectedId={p.model}
          onSelect={id => {
            const picked = models.find(m => m.id === id);
            const label = String(picked?.filename || picked?.name || id || '');
            const isMoss = /moss_image/i.test(label);
            const isSft = /sft/i.test(label);
            const oldLabel = String(currentModel?.filename || currentModel?.name || p.model || '');
            setParams(old => {
              const next = { ...old, model: id };
              if (isMoss) {
                const preset = MOSS_VARIANT_PRESETS[isSft ? 'sft' : 'base'];
                if (!/moss_image/i.test(oldLabel) || /sft/i.test(oldLabel) !== isSft || old.shift === undefined || old.shift === '') {
                  Object.assign(next, { shift: preset.shift, steps: preset.steps, cfg: preset.cfg, sampler: preset.sampler, scheduler: preset.scheduler });
                }
                const fluxVae = models.find(v => v.kind === 'vae' && /flux2/i.test(String(v.filename || v.name || '')));
                const curVae = models.find(v => [v.id, v.filename, v.name].includes(old.vae));
                if (fluxVae) next.vae = fluxVae.id;
                else if (old.vae && !/flux2/i.test(String(curVae?.filename || old.vae))) next.vae = '';
              } else {
                delete next.shift;
                const curVae = models.find(v => [v.id, v.filename, v.name].includes(old.vae));
                if (old.vae && /flux2/i.test(String(curVae?.filename || curVae?.name || old.vae))) next.vae = '';
              }
              return next;
            });
          }}
          onClose={closeModelPicker}
        />
      )}
      {upscaleOpen && (
        <UpscaleModal value={p.upscale} models={models} workflows={workflows} runtime={runtime} onClose={closeUpscale} onApply={v => set('upscale', v)} />
      )}
      {parserOpen && (
        <PromptParserModal
          currentPrompt={p.prompt}
          currentNegativePrompt={p.negative_prompt}
          baseParams={p}
          defaultCount={p.n || 1}
          unitLabel={isAnyVideo ? '段' : '张'}
          isVideo={isH3Video}
          hasShift={hasAuraFlowShift}
          mossVariant={mossVariant}
          onClose={closeParser}
          onApply={onParsedApply}
          onBatchGenerate={onBatchGenerate}
        />
      )}
      {maskEditorOpen && p.input_image && (
        <MaskEditorModal
          imageUrl={p.input_image.startsWith('http') || p.input_image.startsWith('/') ? p.input_image : `/api/uploads/${p.input_image}`}
          onClose={closeMaskEditor}
          onSave={path => { set('mask', path); setNotice('蒙版已保存并应用'); }}
        />
      )}
      {layoutModalOpen && (
        <MossLayoutModal
          width={p.width}
          height={p.height}
          currentPrompt={p.prompt}
          defaultTrigger=""
          onClose={closeLayoutModal}
          onApply={({ prompt: compiledPrompt, width: nextW, height: nextH, hasTextItems }) => {
            setParams(old => {
              const next = { ...old, prompt: compiledPrompt, width: nextW, height: nextH };
              if (hasTextItems && old.negative_prompt) {
                const cleanedNeg = stripNegativeTextConflicts(old.negative_prompt);
                if (cleanedNeg !== old.negative_prompt) next.negative_prompt = cleanedNeg;
              }
              return next;
            });
            setTab('prompt');
            setNotice(`已应用 MOSS 坐标排版 JSON（${nextW}×${nextH}）`);
          }}
        />
      )}
      {studioOpen && (
        <CreativeStudioModal
          initialPipeline={studioOpen}
          baseParams={p}
          models={models}
          workflows={workflows}
          tasks={tasks}
          galleryProjects={galleryProjects}
          refreshProjects={refreshProjects}
          refresh={refresh}
          llmRuntime={llmRuntime}
          onSelectWorkflow={async id => {
            await onLoadWorkflowById(id);
            if (!workflows.some(w => w.id === id)) await refresh?.(['workflows']);
          }}
          onApplyToDraw={async (nextParams, msg) => {
            const targetWf = nextParams.workflow || nextParams.workflow_id;
            let resolvedWf = workflows.find(w => w.id === targetWf);
            if (targetWf && !resolvedWf?.workflow) {
              try {
                resolvedWf = await api(`/api/workflows/${enc(targetWf)}`);
                if (!workflows.some(w => w.id === targetWf)) await refresh?.(['workflows']);
              } catch {}
            }
            const wfBase = resolvedWf?.workflow
              ? workflowParams(resolvedWf, models)
              : { ...defaultParams, loras: [], upscale: { ...baseUpscale, enabled: false, mode: 'off' } };
            onInvalidateEpoch();
            setCustomSize(false);
            setParams(old => {
              const merged = { ...wfBase, project: old.project || '', ...nextParams };
              for (const k of transientWorkflowKeys) {
                if (!(k in nextParams) && !(k === 'custom_params' && wfBase.custom_params)) delete merged[k];
              }
              return merged;
            });
            setTab('prompt');
            if (msg) setNotice(msg);
          }}
          onSubmitTask={payload => submit(payload)}
          openModelDownloader={openModelDownloader}
          navigate={navigate}
          setNotice={setNotice}
          onClose={() => setStudioOpen(null)}
        />
      )}
      <PreSyncModelsModal
        preSyncModal={preSyncModal}
        syncingBatch={syncingBatch}
        downloadingMissing={downloadingMissing}
        autoSubmitAfterSync={autoSubmitAfterSync}
        setAutoSubmitAfterSync={setAutoSubmitAfterSync}
        error={error}
        onClose={() => setPreSyncModal(null)}
        onSkipAndSubmit={payload => { setPreSyncModal(null); onExecuteSubmit(payload); }}
        onDownloadMissing={onDownloadMissing}
        onNavigateModels={() => { setPreSyncModal(null); navigate('models'); }}
        onTriggerPreSync={onTriggerPreSync}
      />
    </>
  );
}
