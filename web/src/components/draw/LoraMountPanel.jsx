import React from 'react';
import { Plus, X, ChevronRight, Compass, ArrowUpRight } from 'lucide-react';
import { Button, IconButton, Fold, ErrorBox, Cover, taskStage, stateNames, words } from '../../ui';
import { PromptTriggerChips } from '../Pickers';
import { cleanModelName } from '../../taskData';
import { setLoraStrength, removeLora } from '../../loraSelection';
import { isLoraFamilyMatch, resolveLoraRecord, getCivitaiModelUrl } from '../../civitaiHelpers';
import { MissingModelsInlineNotice } from './MissingModelsNotice';

export default function LoraMountPanel({
  params: p,
  set,
  models,
  errors,
  currentModel,
  frozenGraph,
  frozenLora,
  builtinModelRefs,
  unindexedBuiltinModels,
  currentDepCheck,
  runtimeReady,
  downloadingMissing,
  syncingBatch,
  activeFamily,
  mossVariant,
  onOpenModelPicker,
  onOpenLoraPicker,
  onOpenCivitai,
  onDownloadMissing,
  onPreSyncMissing,
  onNavigateModels,
  setNotice,
}) {
  const activeLoras = (p.loras || []).filter(l => l.enabled !== false);
  const mossLoraSum = activeLoras.reduce(
    (sum, l) => sum + (Number.isFinite(Number(l.strength)) ? Math.abs(Number(l.strength)) : 0),
    0,
  );

  return (
    <Fold
      title={
        <span className="model-summary">
          <span className="truncate" title={currentModel?.name || p.model}>
            {frozenGraph ? '工作流绑定模型' : cleanModelName(currentModel?.name || p.model) || '选择基础模型'}
          </span>
          <span className="lora-count">LoRA × {activeLoras.length}</span>
        </span>
      }
      memory="draw-model"
    >
      <ErrorBox error={errors?.models} />
      {frozenGraph ? (
        <div className="stack" style={{ gap: '10px' }}>
          <p className="muted small">当前工作流使用预设节点绑定的模型；点击「切换工作流」可更换方案。</p>
          {builtinModelRefs.length > 0 && (
            <div className="row wrap" style={{ gap: '6px' }}>
              {builtinModelRefs.map((ref, idx) => (
                <span key={idx} className={`pill ${ref.ready ? 'tone-ok' : ref.indexed ? 'tone-muted' : 'tone-warn'}`}>
                  {ref.role}：{ref.name}{ref.indexed ? '' : '（未入库）'}
                </span>
              ))}
            </div>
          )}
          <MissingModelsInlineNotice
            unindexedBuiltinModels={unindexedBuiltinModels}
            missingSynced={currentDepCheck.missingSynced}
            runtimeReady={runtimeReady}
            downloadingMissing={downloadingMissing}
            syncingBatch={syncingBatch}
            onDownloadMissing={onDownloadMissing}
            onPreSyncMissing={onPreSyncMissing}
            onNavigateModels={onNavigateModels}
          />
        </div>
      ) : (
        <button type="button" className="selector-card" onClick={onOpenModelPicker}>
          <Cover src={currentModel?.cover} name={currentModel?.name} />
          <div className="grow" style={{ textAlign: 'left', minWidth: 0 }}>
            <strong className="truncate" style={{ display: 'block' }}>
              {cleanModelName(currentModel?.name || p.model) || '点击选择基础模型'}
            </strong>
            <small className="muted">
              {currentModel
                ? `${currentModel.family || '自定义'} · ${taskStage(currentModel) === 'ready' ? 'GPU 已就绪' : stateNames[taskStage(currentModel)] || '在 Drive'}`
                : '浏览、搜索并选择 Checkpoint 基础模型'}
            </small>
          </div>
          <ChevronRight size={17} className="muted" />
        </button>
      )}

      <div className="row wrap lora-action-bar" style={{ gap: '8px' }}>
        <Button disabled={frozenLora} onClick={onOpenLoraPicker} style={{ flex: '1 1 160px' }}>
          <Plus size={15} />
          {frozenLora ? '当前工作流不含 LoRA 节点' : '选择 / 管理 LoRA'}
        </Button>
        <Button
          className="civitai-quick-btn"
          onClick={onOpenCivitai}
          title="打开模型页 Civitai LoRA 中心搜索或解析拉取"
        >
          <Compass size={15} />
          拉取 Civitai LoRA
        </Button>
      </div>

      {activeLoras.length > 0 ? (
        <div className="stack" style={{ gap: '8px' }}>
          <div className="selected-loras">
            {activeLoras.map(l => {
              const meta = resolveLoraRecord(l, models);
              const triggers = words(meta?.trigger_words || l.trigger_words);
              const recWeight = meta?.recommended_weight ?? l.recommended_weight;
              const civitaiUrl = getCivitaiModelUrl(meta || l);
              const familyHit = Boolean(activeFamily && meta && isLoraFamilyMatch(meta, activeFamily));

              return (
                <div className="selected-lora-card" key={l.node_id ?? l.id ?? l.name}>
                  <div className="selected-lora">
                    <div className="grow" style={{ minWidth: 0 }}>
                      <div className="row wrap" style={{ gap: '5px', alignItems: 'center' }}>
                        <span className="truncate" style={{ fontWeight: 560 }}>
                          {cleanModelName(meta?.name || l.name || l.id)}
                        </span>
                        {familyHit && <span className="pill tone-ok">匹配底模</span>}
                        {civitaiUrl && (
                          <a
                            href={civitaiUrl}
                            target="_blank"
                            rel="noreferrer"
                            className="civitai-source-badge"
                            title="在 Civitai 查看原模型"
                          >
                            Civitai
                            <ArrowUpRight size={10} />
                          </a>
                        )}
                      </div>
                    </div>
                    {recWeight != null && Number(l.strength) !== Number(recWeight) && !frozenLora && (
                      <button
                        type="button"
                        className="lora-rec-btn"
                        title={`恢复推荐权重 ${recWeight}`}
                        onClick={() =>
                          set(
                            'loras',
                            p.loras.map(item => (item === l ? setLoraStrength(item, Number(recWeight)) : item)),
                          )
                        }
                      >
                        推荐 {recWeight}
                      </button>
                    )}
                    <input
                      disabled={frozenLora}
                      type="number"
                      step="0.05"
                      aria-label={`${l.name} 权重`}
                      value={l.strength}
                      onChange={e =>
                        set(
                          'loras',
                          p.loras.map(item =>
                            item === l
                              ? setLoraStrength(item, e.target.value === '' ? '' : Number(e.target.value))
                              : item,
                          ),
                        )
                      }
                    />
                    <IconButton
                      disabled={frozenLora}
                      icon={X}
                      label={`移除 ${l.name}`}
                      onClick={() => set('loras', removeLora(p.loras, l))}
                    />
                  </div>
                  <PromptTriggerChips
                    triggers={triggers}
                    prompt={p.prompt}
                    onPromptChange={next => set('prompt', next)}
                    onNotice={setNotice}
                    showInjectAll
                    iconSize={11}
                    className="lora-mounted-triggers"
                  />
                </div>
              );
            })}
          </div>
          {mossVariant && activeLoras.length >= 2 && (
            <p className={mossLoraSum > 1.85 ? 'res-vram-warn' : 'muted small'} style={{ margin: 0 }}>
              已叠加 {activeLoras.length} 个 LoRA · 权重之和 {mossLoraSum.toFixed(2)}
              {mossLoraSum > 1.85
                ? '（建议画风 LoRA 0.65~0.75 + 概念 LoRA 0.70~0.90，总和尽量 ≤ 1.80）'
                : ' · 已自动串联接入工作流'}
            </p>
          )}
        </div>
      ) : (
        !frozenLora && (
          <p className="muted small">
            可自由叠加多个风格或概念 LoRA（优先推荐匹配当前底模{activeFamily ? ` · ${activeFamily}` : ''}），勾选后自动带入推荐权重并支持一键点击触发词。
          </p>
        )
      )}
    </Fold>
  );
}
