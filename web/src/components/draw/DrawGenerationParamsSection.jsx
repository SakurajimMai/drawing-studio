import React from 'react';
import { Shuffle, RotateCcw } from 'lucide-react';
import { Button, IconButton, Field, NumberField, Section } from '../../ui';
import { ImageResolutionPresets } from '../Pickers';
import SeedVR2Panel from '../SeedVR2Panel';
import { buildSeedVR2SubmitFields } from '../../seedvr2Config';
import {
  SAMPLER_OPTIONS,
  SCHEDULER_OPTIONS,
  MOSS_VARIANT_PRESETS,
  detectImageTierAndRatio,
  inferTierAndRatio,
  highResVramLevel,
  applyMossPresetToParams,
} from '../../promptBatchParams';
import { H3VideoTimingControls } from './H3VideoMatrixSection';

export default function DrawGenerationParamsSection({
  params: p,
  setParams,
  set,
  models,
  runtime,
  isVideoRefine,
  isImageSeedvr2,
  isH3Video,
  timing,
  customSize,
  setCustomSize,
  hasAuraFlowShift,
  hasMappedDenoise,
  mossVariant,
  mossWarnings,
  onSetDuration,
  onSetVideoSize,
  setNotice,
}) {
  if (isVideoRefine) {
    return (
      <Section title="SeedVR2 视频精修参数">
        <div className="stack" style={{ gap: '12px' }}>
          <SeedVR2Panel
            mode="video"
            value={p.seedvr2 || p}
            onChange={nextCfg => setParams(o => ({ ...o, ...buildSeedVR2SubmitFields(nextCfg, 'video') }))}
            models={models}
            runtime={runtime}
            showCrf
          />
          <p className="muted small">提交前会自动释放 GPU 上残留模型显存，并保留原视频帧率与音轨。</p>
        </div>
      </Section>
    );
  }

  if (isImageSeedvr2) {
    return (
      <Section title="SeedVR2 单图 AI 精修参数">
        <div className="stack" style={{ gap: '12px' }}>
          <SeedVR2Panel
            mode="image"
            value={p.seedvr2 || p}
            onChange={nextCfg => setParams(o => ({ ...o, ...buildSeedVR2SubmitFields(nextCfg, 'image') }))}
            models={models}
            runtime={runtime}
          />
          <p className="muted small">选择上方一键预设即可开箱精修，或展开「详细调节选项」逐项微调参数（点击 ? 可查看详细说明）。</p>
        </div>
      </Section>
    );
  }

  const samplerChoices = p.sampler && !SAMPLER_OPTIONS.includes(p.sampler) ? [p.sampler, ...SAMPLER_OPTIONS] : SAMPLER_OPTIONS;
  const schedulerChoices = p.scheduler && !SCHEDULER_OPTIONS.includes(p.scheduler) ? [p.scheduler, ...SCHEDULER_OPTIONS] : SCHEDULER_OPTIONS;
  const sizeMatch = detectImageTierAndRatio(p.width, p.height);
  const inferredSize = inferTierAndRatio(p.width, p.height);
  const vramRisk = !isH3Video ? highResVramLevel(p.width, p.height) : '';

  return (
    <Section
      title={isH3Video ? '视频参数' : '画面与生成参数'}
      action={
        !isH3Video && mossVariant ? (
          <Button
            className="mini-btn"
            onClick={() => {
              setParams(old => applyMossPresetToParams(old, mossVariant));
              setNotice(`已恢复 ${MOSS_VARIANT_PRESETS[mossVariant].label} 推荐参数（${MOSS_VARIANT_PRESETS[mossVariant].summary}）`);
            }}
          >
            <RotateCcw size={13} />
            恢复 {MOSS_VARIANT_PRESETS[mossVariant].label} 推荐参数
          </Button>
        ) : undefined
      }
    >
      {isH3Video ? (
        <H3VideoTimingControls
          params={p}
          setParams={setParams}
          set={set}
          timing={timing}
          customSize={customSize}
          setCustomSize={setCustomSize}
          onSetDuration={onSetDuration}
          onSetVideoSize={onSetVideoSize}
        />
      ) : (
        <ImageResolutionPresets
          sizeMatch={sizeMatch}
          inferredSize={inferredSize}
          vramRisk={vramRisk}
          vramSuffix="直出显存占用与耗时极高，若显存不足或超时，建议先出 1K / 2K 底图再用超分或 AI 精修放大。"
          summaryText={`当前分辨率 ${p.width} × ${p.height}${sizeMatch.tier && sizeMatch.ratio ? ` · ${sizeMatch.tier} · ${sizeMatch.ratio}` : ' · 自定义尺寸'}`}
          showTierHints
          style={{ gap: '8px', marginBottom: '12px' }}
          onSelectSize={onSetVideoSize}
        />
      )}

      <div className="grid-two">
        <span data-video-width>
          <NumberField label="宽度" value={p.width} min={isH3Video ? 32 : undefined} max={isH3Video ? 16384 : undefined} step={isH3Video ? 32 : undefined} onChange={v => set('width', v)} />
        </span>
        <NumberField label="高度" value={p.height} min={isH3Video ? 32 : undefined} max={isH3Video ? 16384 : undefined} step={isH3Video ? 32 : undefined} onChange={v => set('height', v)} />
        <NumberField label="采样步数 Steps" value={p.steps} onChange={v => set('steps', v)} />
        {!isH3Video && <NumberField label="引导系数 CFG" value={p.cfg} onChange={v => set('cfg', v)} />}
        {!isH3Video && hasAuraFlowShift && (
          <NumberField
            label={mossVariant === 'base' ? '流调度 Shift（Base 建议 4.5~5.5）' : mossVariant === 'sft' ? '流调度 Shift（SFT 建议 3.2~3.8）' : '流调度 Shift'}
            min={0}
            max={100}
            step={0.1}
            value={p.shift ?? ''}
            onChange={v => set('shift', v)}
          />
        )}
        {!isH3Video && hasMappedDenoise && p.mode !== 'img2img' && p.mode !== 'inpaint' && (
          <NumberField label="二采重绘 Denoise" min={0} max={1} step={0.05} value={p.denoise} onChange={v => set('denoise', v)} />
        )}
        {!isH3Video && <NumberField label="生成张数" value={p.n} min={1} max={16} onChange={v => set('n', v)} />}
        <Field label="Seed（-1 随机）">
          <div className="input-action">
            <input type="number" step="1" value={p.seed} onChange={e => set('seed', e.target.value)} />
            <IconButton icon={Shuffle} label="随机种子" onClick={() => set('seed', -1)} />
          </div>
        </Field>
        <Field label="采样器 Sampler">
          <select aria-label="采样器 Sampler" value={p.sampler || 'euler'} onChange={e => set('sampler', e.target.value)}>
            {samplerChoices.map(v => <option key={v} value={v}>{v}</option>)}
          </select>
        </Field>
        <Field label="调度器 Scheduler">
          <select aria-label="调度器 Scheduler" value={p.scheduler || 'normal'} onChange={e => set('scheduler', e.target.value)}>
            {schedulerChoices.map(v => <option key={v} value={v}>{v}</option>)}
          </select>
        </Field>
      </div>
      {mossWarnings.length > 0 && MOSS_VARIANT_PRESETS[mossVariant] && (
        <div className="res-vram-warn" role="status" style={{ marginTop: '10px' }}>
          <div>{mossWarnings.join('；')}</div>
          <Button
            className="mini-btn"
            style={{ marginTop: '6px' }}
            onClick={() => {
              setParams(old => applyMossPresetToParams(old, mossVariant));
              setNotice(`已套用 ${MOSS_VARIANT_PRESETS[mossVariant].label} 推荐参数（${MOSS_VARIANT_PRESETS[mossVariant].summary}）`);
            }}
          >
            一键套用 {MOSS_VARIANT_PRESETS[mossVariant].label} 推荐参数
          </Button>
        </div>
      )}
    </Section>
  );
}
