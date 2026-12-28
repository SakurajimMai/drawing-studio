import React, { useState } from 'react';
import { BookOpen, PanelsTopLeft } from 'lucide-react';
import { recentProject, makeId } from './studio/projectDrafts';
import ProjectCenter from './studio/ProjectCenter';
import { Modal, ErrorBox } from '../ui';
import StudioOrderedAssetChecklist from './studio/OrderedAssetChecklist';
import useCreativeStudioState from './studio/useCreativeStudioState';
import CharacterBiblePanel from './studio/CharacterBiblePanel';
import StoryboardDirectorPanel, { StudioPipelineHeader } from './studio/StoryboardDirectorPanel';
import ShotProductionPanel from './studio/ShotProductionPanel';
import FinalizerPanel from './studio/FinalizerPanel';

const ComicWorkshop = React.lazy(() => import('./studio/ComicWorkshop'));

export function OrderedAssetChecklist(props) {
  return <StudioOrderedAssetChecklist className="studio-booklet-list" {...props} />;
}

/**
 * Creative Studio Modal Shell.
 * Orchestrates the multi-pipeline Creative Studio (Comic / Doujinshi / AI Short Drama
 * plus any custom blueprints registered via `/api/studio/blueprints`) across 4 modular stages:
 *   1. CharacterBiblePanel      (Character Bible, visual reference picker, LoRA binding & turnaround sheets)
 *   2. StoryboardDirectorPanel  (Blueprint header, script input & badged 0-CU / AI Director breakdown)
 *   3. ShotProductionPanel      (Live per-shot task progress, smart resume batch & regional/MOSS compile)
 *   4. FinalizerPanel           (Visual Comic layout editor, CBZ booklet & H3 Short Drama timeline + SRT)
 */
export default function CreativeStudioModal(props) {
  const [entry, setEntry] = useState(
    () => recentProject(props.initialPipeline || 'comic') || { pipelineId: props.initialPipeline },
  );
  const open = draft => setEntry({ ...draft, draftId: draft.draftId || makeId() });
  return (
    <Workspace
      key={entry.draftId || 'initial'}
      {...props}
      seed={entry}
      open={open}
      initialPipeline={entry.pipelineId}
    />
  );
}

function Workspace({
  seed,
  open,
  initialPipeline = 'comic',
  baseParams = {},
  models = [],
  workflows = [],
  tasks = [],
  galleryProjects = { projects: [] },
  refreshProjects,
  llmRuntime = null,
  onSelectWorkflow,
  onApplyToDraw,
  onSubmitTask,
  openModelDownloader,
  navigate,
  setNotice,
  onClose,
}) {
  const studio = useCreativeStudioState({
    seed,
    initialPipeline,
    baseParams,
    models,
    workflows,
    tasks,
    galleryProjects,
    refreshProjects,
    llmRuntime,
    onApplyToDraw,
    onSubmitTask,
    setNotice,
    onClose,
  });

  const { activePipeline, isVideoMode, stage, setStage, busyMsg, error } = studio;
  const canAutomate = ['comic', 'doujinshi'].includes(studio.pipelineId);
  const multi = canAutomate && stage === 'comic-auto';
  const [manualStage, setManualStage] = useState(multi ? 'cast' : stage);

  return (
    <Modal wide className="creative-studio-modal" title="创作工坊" onClose={onClose}>
      <div className="creative-studio-shell">
        <StudioPipelineHeader
          pipelines={studio.pipelines}
          pipelineId={studio.pipelineId}
          activePipeline={activePipeline}
          project={studio.project}
          onChangeProject={studio.setProject}
          onSwitchPipeline={id => {
            if (id !== studio.pipelineId && !busyMsg) open(recentProject(id) || { pipelineId: id });
          }}
          allWorkflows={studio.allWorkflows}
          onSelectWorkflow={onSelectWorkflow}
          onClose={onClose}
        />

        {canAutomate && (
          <div className="studio-comic-mode" role="group" aria-label="漫画创作模式">
            <button type="button" aria-pressed={!multi} onClick={() => multi && setStage(manualStage)}>
              <PanelsTopLeft size={16} />手动分格
            </button>
            <button type="button" aria-pressed={multi} disabled={!!busyMsg} onClick={() => {
              if (!multi) { setManualStage(stage); setStage('comic-auto'); }
            }}>
              <BookOpen size={16} />全自动多页
            </button>
          </div>
        )}
        {multi ? (
          <React.Suspense fallback={<p role="status">正在打开多页工坊…</p>}>
            <ComicWorkshop studio={studio} onClose={onClose} llmRuntime={llmRuntime} refreshProjects={refreshProjects} />
          </React.Suspense>
        ) : <>
        <ProjectCenter
          studio={studio}
          open={open}
          galleryProjects={galleryProjects}
          setGlobalNotice={setNotice}
        />

        <div className="studio-stepper" role="tablist" aria-label="流水线车间步骤">
          {(activePipeline?.stages || []).map(st => (
            <button
              key={st.id}
              type="button"
              role="tab"
              aria-selected={stage === st.id}
              className={`studio-step-btn ${stage === st.id ? 'active' : ''}`}
              onClick={() => setStage(st.id)}
            >
              <strong>{st.title}</strong>
              <small>{st.desc}</small>
            </button>
          ))}
        </div>

        <ErrorBox error={error} />
        </>}

        {busyMsg && (
          <div className="autogen-banner row between" role="status">
            <span className="small">
              <strong>{busyMsg}</strong>
            </span>
          </div>
        )}

        {stage === 'cast' && (
          <CharacterBiblePanel
            project={studio.project}
            characters={studio.characters}
            loraModels={studio.loraModels}
            galleryImages={studio.galleryImages}
            assetCacheRef={studio.assetCacheRef}
            busyMsg={busyMsg}
            onAddCharacter={studio.addCharacter}
            onUpdateCharacter={studio.updateCharacter}
            onRemoveCharacter={studio.removeCharacter}
            onBindCharacterLora={studio.handleBindCharacterLora}
            onLoadTurnaround={studio.handleLoadCharacterTurnaround}
            onSubmitTurnaround={studio.handleSubmitCharacterTurnaround}
            onOpenCivitai={
              openModelDownloader
                ? () => {
                    onClose?.();
                    openModelDownloader({ tab: 'civitai' });
                  }
                : null
            }
            onNextStage={() => setStage('storyboard')}
          />
        )}

        {stage === 'storyboard' && (
          <StoryboardDirectorPanel
            pipelineId={studio.pipelineId}
            activePipeline={activePipeline}
            isVideoMode={isVideoMode}
            script={studio.script}
            onChangeScript={studio.setScript}
            stylePreset={studio.stylePreset}
            onChangeStylePreset={studio.setStylePreset}
            stylePresets={studio.stylePresets}
            aspect={studio.aspect}
            onChangeAspect={studio.setAspect}
            shotCount={studio.shotCount}
            onChangeShotCount={studio.setShotCount}
            includeBookletStructure={studio.includeBookletStructure}
            onChangeIncludeBookletStructure={studio.setIncludeBookletStructure}
            useLlm={studio.useLlm}
            onChangeUseLlm={studio.setUseLlm}
            llmRuntime={llmRuntime}
            storyboardSource={studio.storyboardSource}
            storyboardFallbackNote={studio.storyboardFallbackNote}
            shots={studio.shots}
            onUpdateShot={studio.updateShot}
            busyMsg={busyMsg}
            onBreakdown={studio.handleBreakdown}
            onPrevStage={() => setStage('cast')}
            onJumpToGenerate={() => setStage('generate')}
          />
        )}

        {stage === 'generate' && (
          <ShotProductionPanel
            pipelineId={studio.pipelineId}
            activePipeline={activePipeline}
            isVideoMode={isVideoMode}
            shots={studio.shots}
            shotTypes={studio.shotTypes}
            shotStatuses={studio.shotStatuses}
            busyMsg={busyMsg}
            onAddShot={studio.addCustomShot}
            onUpdateShot={studio.updateShot}
            onRemoveShot={studio.removeShot}
            onSubmitSingleShot={studio.submitSingleShot}
            onSubmitBatchShots={studio.submitBatchShots}
            onLoadShotIntoDraw={studio.handleLoadShotIntoDraw}
            onCompileRegionalWorkflow={studio.handleCompileRegionalWorkflow}
            onCompileMossPage={studio.handleCompileMossPage}
            onPrevStage={() => setStage('storyboard')}
            onNextStage={() => setStage(isVideoMode ? 'video' : 'compose')}
          />
        )}

        {stage === 'compose' && !isVideoMode && (
          <FinalizerPanel
            mode="compose"
            project={studio.project}
            chapter={studio.chapter}
            busyMsg={busyMsg}
            onlyProjectAssets={studio.onlyProjectAssets}
            onChangeOnlyProjectAssets={studio.setOnlyProjectAssets}
            galleryImages={studio.galleryImages}
            galleryVideos={studio.galleryVideos}
            assetCacheRef={studio.assetCacheRef}
            mergeSelectedAssets={studio.mergeSelectedAssets}
            pageTemplates={studio.pageTemplates}
            activeTemplate={studio.activeTemplate}
            templateId={studio.templateId}
            onChangeTemplateId={studio.setTemplateId}
            readingOrder={studio.readingOrder}
            onChangeReadingOrder={studio.setReadingOrder}
            toneMode={studio.toneMode}
            onChangeToneMode={studio.setToneMode}
            gutter={studio.gutter}
            onChangeGutter={studio.setGutter}
            background={studio.background}
            onChangeBackground={studio.setBackground}
            pageFooter={studio.pageFooter}
            onChangePageFooter={studio.setPageFooter}
            panelSlots={studio.panelSlots}
            onChangePanelSlots={studio.setPanelSlots}
            composedItem={studio.composedItem}
            bookletIds={studio.bookletIds}
            onChangeBookletIds={studio.setBookletIds}
            bookletTitle={studio.bookletTitle}
            onChangeBookletTitle={studio.setBookletTitle}
            bookletAuthor={studio.bookletAuthor}
            onChangeBookletAuthor={studio.setBookletAuthor}
            onAutoFillPanels={studio.autoFillComposerPanels}
            shots={studio.shots}
            onRedraw={studio.submitSingleShot}
            onComposePage={studio.handleComposePage}
            onExportBooklet={studio.handleExportBooklet}
            onPublishMangaBook={studio.handlePublishMangaBook}
            onViewGallery={() => {
              onClose?.();
              window.dispatchEvent(new CustomEvent('studio:open-manga', { detail: {} }));
            }}
          />
        )}

        {stage === 'video' && isVideoMode && (
          <FinalizerPanel
            mode="video"
            project={studio.project}
            chapter={studio.chapter}
            busyMsg={busyMsg}
            onlyProjectAssets={studio.onlyProjectAssets}
            onChangeOnlyProjectAssets={studio.setOnlyProjectAssets}
            galleryImages={studio.galleryImages}
            galleryVideos={studio.galleryVideos}
            assetCacheRef={studio.assetCacheRef}
            mergeSelectedAssets={studio.mergeSelectedAssets}
            shots={studio.shots}
            shotStatuses={studio.shotStatuses}
            h3Route={studio.h3Route}
            onChangeH3Route={studio.setH3Route}
            h3Precision={studio.h3Precision}
            onChangeH3Precision={studio.setH3Precision}
            h3Tier={studio.h3Tier}
            onChangeH3Tier={studio.setH3Tier}
            frameInterp={studio.frameInterp}
            onChangeFrameInterp={studio.setFrameInterp}
            shotBindings={studio.shotBindings}
            onChangeShotBindings={studio.setShotBindings}
            concatVideoIds={studio.concatVideoIds}
            timeline={studio.timeline}
            setTimeline={studio.setTimeline}
            onChangeConcatVideoIds={studio.setConcatVideoIds}
            trimOverlapFrames={studio.trimOverlapFrames}
            onChangeTrimOverlapFrames={studio.setTrimOverlapFrames}
            onAutoMatchDramaBindings={studio.autoMatchDramaBindings}
            onDriveShotVideo={studio.handleDriveShotVideo}
            onConcatDramaVideos={studio.handleConcatDramaVideos}
            setNotice={setNotice}
          />
        )}
      </div>
    </Modal>
  );
}
