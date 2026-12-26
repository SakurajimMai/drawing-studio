import React from 'react';
import { Upload } from 'lucide-react';
import { Field, Section } from '../../ui';
import KeyframeGrid from '../KeyframeGrid';
import {
  videoResolutions,
  videoDurations,
  videoOrientation,
  continueFrameOptions,
  moveReference,
  frameInterpOptions,
  parseFrameInterp,
  videoCrfOptions,
} from '../../h3Video';

export function H3VariantMatrixControls({ h3Route, h3Precision, h3Tier, h3Avail, onSwitchVariant }) {
  const isBf16Selected = h3Precision === 'bf16';
  return (
    <div className="stack" style={{ gap: '8px', marginTop: '12px' }}>
      <div className="chips">
        {[
          ['keyframes', '路线A · 多关键帧'],
          ['continue', '路线B · 尾段续写'],
          ['ref', '参考图 Ref2V'],
          ...(h3Avail.routes.has('text') ? [['text', '文生视频']] : []),
        ].map(([r, label]) => (
          <button key={r} type="button" className={h3Route === r ? 'selected' : ''} onClick={() => onSwitchVariant({ route: r })}>
            {label}
          </button>
        ))}
      </div>
      <div className="row between wrap" style={{ gap: '8px' }}>
        <div className="chips">
          <button
            type="button"
            className={!isBf16Selected ? 'selected' : ''}
            disabled={!h3Avail.precisions.has('int8')}
            title={!h3Avail.precisions.has('int8') ? '当前路线暂不支持 INT8 精度' : undefined}
            onClick={() => onSwitchVariant({ precision: 'int8' })}
          >
            INT8 极速（21GB）
          </button>
          <button
            type="button"
            className={isBf16Selected ? 'selected' : ''}
            disabled={!h3Avail.precisions.has('bf16')}
            title={!h3Avail.precisions.has('bf16') ? '当前路线暂不支持 BF16 精度' : undefined}
            onClick={() => onSwitchVariant({ precision: 'bf16' })}
          >
            BF16 原精（66GB）
          </button>
        </div>
      </div>
      <div className="chips">
        {[
          ['fast8', '8步极速'],
          ['hq20', '20步高质'],
          ['refine8', '8步+1.2×精修'],
        ].map(([tKey, label]) => {
          const supported = h3Avail.tiers.has(tKey);
          return (
            <button
              key={tKey}
              type="button"
              className={h3Tier === tKey ? 'selected' : ''}
              disabled={!supported}
              title={!supported ? '当前路线暂不支持该档位' : undefined}
              onClick={() => onSwitchVariant({ tier: tKey })}
            >
              {label}
            </button>
          );
        })}
      </div>
    </div>
  );
}

export function H3VideoInputsSection({
  videoMode,
  params: p,
  setParams,
  set,
  setTab,
  galleryVideos,
  uploading,
  refs,
  kfs,
  kfIndices,
  timing,
  onInvalidateEpoch,
  onUploadSourceVideo,
  onUploadReferences,
  onUploadKeyframes,
  onSetKeyframeFrame,
}) {
  if (!videoMode) return null;

  return (
    <>
      {videoMode === 'continue' && (
        <Section title="续写源视频（路线 B · 尾段惯性衔接）" data-h3-continue>
          <div className="stack" style={{ gap: '12px' }}>
            <Field label="从图库选择上一段视频">
              <select
                aria-label="从图库选择源视频"
                value={p.source_video_id || ''}
                onChange={e => {
                  onInvalidateEpoch?.();
                  const vid = e.target.value;
                  const found = galleryVideos.find(v => v.id === vid);
                  setParams(old => ({
                    ...old,
                    source_video_id: vid,
                    source_video: found ? found.filename || '' : '',
                    ...(found && found.width && found.height && found.width % 32 === 0 && found.height % 32 === 0
                      ? { width: found.width, height: found.height }
                      : {}),
                  }));
                }}
              >
                <option value="">请选择图库视频…</option>
                {galleryVideos.map(v => (
                  <option key={v.id} value={v.id}>
                    {v.width}×{v.height} · {(v.duration || 0).toFixed(1)}s · {(v.params?.prompt || v.filename || v.id).slice(0, 26)}
                  </option>
                ))}
              </select>
            </Field>
            <label className="upload-field">
              <Upload size={17} />
              <span>{uploading === 'source_video' ? '正在上传源视频…' : p.source_video ? '更换本地源视频' : '或上传本地上一段视频（mp4 / webm）'}</span>
              <input
                type="file"
                accept="video/mp4,video/webm,video/quicktime"
                disabled={!!uploading}
                onChange={e => { onUploadSourceVideo(e.target.files[0]); e.target.value = ''; }}
              />
            </label>
            {p.source_video && <p className="file-path">当前源视频：{p.source_video}</p>}
            <Field label="惯性重叠帧数">
              <select
                aria-label="惯性重叠帧数"
                value={Number(p.continue_frames) || 5}
                onChange={e => setParams(o => ({ ...o, continue_frames: Number(e.target.value), keyframe_frames: undefined }))}
              >
                {continueFrameOptions.map(([v, n]) => <option key={v} value={v}>{n}</option>)}
              </select>
            </Field>
            <p className="muted small">自动取源视频末尾 {Number(p.continue_frames) || 5} 帧衔接本段开头，多段生成后可在图库一键「无痕拼接」。</p>
          </div>
        </Section>
      )}

      {videoMode === 'ref' && (
        <KeyframeGrid
          mode="ref"
          items={refs}
          uploading={!!uploading}
          onUpload={onUploadReferences}
          onMove={(idx, delta) => set('ref_images', moveReference(refs, idx, delta))}
          onRemove={idx => set('ref_images', refs.filter((_, n) => n !== idx))}
          onClear={() => set('ref_images', [])}
          onInsertTag={idx => {
            setParams(old => ({ ...old, prompt: old.prompt + (old.prompt ? ' ' : '') + `<Picture ${idx + 1}>` }));
            setTab('prompt');
          }}
        />
      )}

      {(videoMode === 'keyframes' || videoMode === 'continue') && (
        <KeyframeGrid
          mode={videoMode}
          items={kfs}
          indices={kfIndices}
          totalLength={timing?.length || 124}
          continueFrames={Number(p.continue_frames) || 5}
          customFrames={p.keyframe_frames}
          uploading={!!uploading}
          onUpload={onUploadKeyframes}
          onMove={(idx, delta) => setParams(old => ({ ...old, keyframes: moveReference(kfs, idx, delta), keyframe_frames: undefined }))}
          onRemove={idx => setParams(old => ({ ...old, keyframes: kfs.filter((_, n) => n !== idx), keyframe_frames: undefined }))}
          onClear={() => setParams(old => ({ ...old, keyframes: [], keyframe_frames: undefined }))}
          onResetFrames={() => setParams(old => ({ ...old, keyframe_frames: undefined }))}
          onSetFrame={onSetKeyframeFrame}
        />
      )}
    </>
  );
}

export function H3VideoTimingControls({
  params: p,
  setParams,
  set,
  timing,
  customSize,
  setCustomSize,
  onSetDuration,
  onSetVideoSize,
}) {
  return (
    <>
      <Field label="视频分辨率">
        <select
          aria-label="视频分辨率"
          value={
            !customSize &&
            (videoResolutions.find(([, w, h]) => Math.min(p.width, p.height) === h && Math.max(p.width, p.height) === w)?.[0] ||
              'custom')
          }
          onChange={e => {
            setCustomSize(e.target.value === 'custom');
            if (e.target.value === 'custom') requestAnimationFrame(() => document.querySelector('[data-video-width] input')?.focus());
            const row = videoResolutions.find(([name]) => name === e.target.value);
            if (row) {
              const [, w, h] = row;
              onSetVideoSize(p.width < p.height ? h : w, p.width < p.height ? w : h);
            }
          }}
        >
          {videoResolutions.map(([name, w, h]) => <option key={name} value={name}>{name} · {w} × {h}</option>)}
          <option value="custom">自定义尺寸</option>
        </select>
      </Field>
      <p className="muted small" style={{ marginTop: '6px' }}>当前尺寸 {p.width} × {p.height} · 宽高须为 32 的倍数</p>

      <div className="chips compact" style={{ marginTop: '10px' }}>
        {[
          ['横屏', ...videoOrientation(p.width, p.height)],
          ['竖屏', ...videoOrientation(p.width, p.height, true)],
          ['1:1', Math.min(p.width, p.height), Math.min(p.width, p.height)],
        ].map(([n, w, h]) => (
          <button type="button" key={n} className={p.width === w && p.height === h ? 'selected' : ''} onClick={() => onSetVideoSize(w, h)}>
            {n}
          </button>
        ))}
      </div>

      <div data-video-controls className="stack" style={{ gap: '10px', marginBottom: '12px' }}>
        <div className="grid-two">
          <Field label="视频时长">
            <select aria-label="视频时长" value={p.duration_seconds ?? 'original'} onChange={e => onSetDuration(Number(e.target.value))}>
              {!videoDurations.includes(p.duration_seconds) && <option value={p.duration_seconds ?? 'original'}>原工作流 · {timing.length} 帧</option>}
              {videoDurations.map(s => <option key={s} value={s}>{s} 秒</option>)}
            </select>
          </Field>
          <Field label="RIFE 补帧">
            <select
              aria-label="补帧"
              value={parseFrameInterp(p.frame_interp) || 'off'}
              onChange={e => {
                const v = parseFrameInterp(e.target.value);
                setParams(o => {
                  const next = { ...o };
                  if (v) { next.frame_interp = v; next.output_fps = v; }
                  else { delete next.frame_interp; delete next.output_fps; }
                  return next;
                });
              }}
            >
              {frameInterpOptions.map(([v, n]) => <option key={v} value={v}>{n}</option>)}
            </select>
          </Field>
        </div>
        <Field label="导出画质">
          <select aria-label="导出画质" value={p.video_crf ?? 15} onChange={e => set('video_crf', Number(e.target.value))}>
            {videoCrfOptions.map(([v, n]) => <option key={v} value={v}>{n}</option>)}
          </select>
        </Field>
        <p className="muted small" data-video-timing>
          {timing.length} 帧 · 24 fps 生成{parseFrameInterp(p.frame_interp) ? ` · 补帧 ${parseFrameInterp(p.frame_interp)} fps` : ''} · 实际 {timing.actual_duration_seconds.toFixed(2)} 秒
        </p>
      </div>
    </>
  );
}
