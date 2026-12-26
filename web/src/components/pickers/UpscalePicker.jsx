import React, { useState } from 'react';
import { Modal, Button, Field, NumberField, Cover } from '../../ui';
import SeedVR2Panel from '../SeedVR2Panel';
import { defaultSeedVR2Config, buildSeedVR2SubmitFields } from '../../seedvr2Config';
import { baseUpscale } from '../../defaultParams.js';

export { baseUpscale };

export function UpscaleFields({ value, onChange, models, workflows, runtime = null }) {
  const set = (key, v) => onChange({ ...value, [key]: v });
  const isSeedvr2Ai = value.enabled && value.mode === 'ai' && (value.workflow || 'seedvr2') === 'seedvr2';
  return (
    <div className="stack">
      <div className="mode-options">
        {[
          ['off', '关闭', '保留原始尺寸'],
          ['fast', '快速放大', 'ESRGAN / UltraSharp 等超分模型'],
          ['hires', '高清重绘', '低降噪重绘，增强画面细节'],
          ['ai', 'AI 精修', 'SeedVR2 满血高清 / SUPIR 等精修工作流'],
        ].map(([v, n, d]) => (
          <label key={v} className={`choice ${value.mode === v ? 'selected' : ''}`}>
            <input
              type="radio"
              name="upscale-mode"
              checked={value.mode === v}
              onChange={() => {
                const nextWf = v === 'ai' ? value.workflow || 'seedvr2' : value.workflow;
                const nextSeedvr2 =
                  v === 'ai' && (nextWf || 'seedvr2') === 'seedvr2'
                    ? (value.seedvr2 || defaultSeedVR2Config('image', runtime))
                    : value.seedvr2;
                onChange({
                  ...value,
                  mode: v,
                  enabled: v !== 'off',
                  workflow: nextWf,
                  ...(nextSeedvr2 ? { seedvr2: nextSeedvr2, resolution: nextSeedvr2.resolution } : {}),
                });
              }}
            />
            <span>
              <strong>{n}</strong>
              <small>{d}</small>
            </span>
          </label>
        ))}
      </div>
      {value.enabled && (
        <>
          {value.mode === 'ai' && (
            <Field label="精修工作流">
              <select
                value={value.workflow || 'seedvr2'}
                onChange={e => {
                  const nextWf = e.target.value;
                  const nextSeedvr2 =
                    nextWf === 'seedvr2' ? (value.seedvr2 || defaultSeedVR2Config('image', runtime)) : value.seedvr2;
                  onChange({
                    ...value,
                    workflow: nextWf,
                    ...(nextSeedvr2 ? { seedvr2: nextSeedvr2, resolution: nextSeedvr2.resolution } : {}),
                  });
                }}
              >
                <option value="">选择工作流</option>
                {workflows.map(w => (
                  <option key={w.id} value={w.id}>{w.name}</option>
                ))}
              </select>
            </Field>
          )}
          {isSeedvr2Ai ? (
            <SeedVR2Panel
              mode="image"
              value={value.seedvr2 || value}
              onChange={nextCfg => onChange({ ...value, resolution: nextCfg.resolution, seedvr2: nextCfg })}
              models={models}
              runtime={runtime}
            />
          ) : (
            <>
              <div className="grid-two">
                <NumberField label="放大倍率" value={value.scale} onChange={v => set('scale', v)} />
                <NumberField label="Denoise" value={value.denoise} onChange={v => set('denoise', v)} />
              </div>
              <Field label="超分模型">
                <select value={value.model} onChange={e => set('model', e.target.value)}>
                  <option value="">工作流默认</option>
                  {models.filter(m => ['upscale', 'upscale_models'].includes(m.kind)).map(m => (
                    <option key={m.id} value={m.id}>{m.name}</option>
                  ))}
                </select>
              </Field>
              <div className="grid-two">
                <NumberField label="目标宽度（可留空）" value={value.width} onChange={v => set('width', v)} />
                <NumberField label="目标高度（可留空）" value={value.height} onChange={v => set('height', v)} />
                <NumberField label="分块大小 Tile" value={value.tile_size} onChange={v => set('tile_size', v)} />
              </div>
            </>
          )}
        </>
      )}
    </div>
  );
}

export function UpscaleModal({ value, models, workflows, runtime = null, onClose, onApply, image, submit }) {
  const [draft, setDraft] = useState(() => {
    const merged = { ...baseUpscale, ...value };
    if (merged.mode === 'ai' && (merged.workflow || 'seedvr2') === 'seedvr2' && !merged.seedvr2) {
      merged.workflow = 'seedvr2';
      merged.seedvr2 = defaultSeedVR2Config('image', runtime);
      merged.resolution = merged.seedvr2.resolution;
    }
    return merged;
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const isSeedvr2Ai = draft.enabled && draft.mode === 'ai' && (draft.workflow || 'seedvr2') === 'seedvr2';

  return (
    <Modal title={image ? '图片超分 / AI 精修' : '超分 / 高清修复'} onClose={onClose} wide={isSeedvr2Ai}>
      {image && (
        <div className="source-image">
          <Cover src={image.thumbnail_url || image.url} />
          <span>
            <strong>原始图片</strong>
            <small>{image.width} × {image.height}</small>
          </span>
        </div>
      )}
      <UpscaleFields value={draft} onChange={setDraft} models={models} workflows={workflows} runtime={runtime} />
      {error && <p role="alert" className="error">{error}</p>}
      <div className="modal-footer">
        <Button onClick={onClose}>取消</Button>
        <Button
          primary
          disabled={busy || (!!image && !draft.enabled)}
          onClick={async () => {
            if (!image) {
              onApply(draft);
              onClose();
              return;
            }
            setBusy(true);
            setError('');
            try {
              const ai = draft.mode === 'ai';
              const targetWf = ai ? (draft.workflow || 'seedvr2') : '';
              const seedvr2Fields = isSeedvr2Ai ? buildSeedVR2SubmitFields(draft.seedvr2 || draft, 'image') : {};
              await submit({
                ...image.params,
                ...seedvr2Fields,
                mode: ai ? (targetWf === 'supir' ? 'supir' : 'seedvr2') : draft.mode === 'hires' ? 'hires' : 'upscale',
                workflow: targetWf,
                workflow_id: targetWf,
                input_image: image.url,
                image_id: image.id,
                parent_id: image.id,
                n: 1,
                batch_size: 1,
                upscale: draft,
              });
              onClose();
            } catch (e) {
              setError(e.message);
            } finally {
              setBusy(false);
            }
          }}
        >
          {busy ? '正在提交…' : image ? (isSeedvr2Ai ? '开始 SeedVR2 精修' : '开始超分') : '应用设置'}
        </Button>
      </div>
    </Modal>
  );
}

export function VideoSeedVR2Modal({ video, runtime, models = [], onClose, submit }) {
  const [config, setConfig] = useState(() => defaultSeedVR2Config('video', runtime));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const handleSubmit = async () => {
    setBusy(true);
    setError('');
    try {
      const sv2 = buildSeedVR2SubmitFields(config, 'video');
      await submit({
        mode: 'video_seedvr2',
        workflow: 'video-seedvr2',
        workflow_id: 'video-seedvr2',
        source_video: video.filename || '',
        source_video_id: video.id,
        parent_id: video.id,
        prompt: video.params?.prompt || '',
        ...sv2,
        free_gpu_before_run: true,
        seed: -1,
        n: 1,
        batch_size: 1,
      });
      onClose();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal title="SeedVR2 视频精修" onClose={onClose} wide>
      <div className="source-image">
        <Cover src={video.thumbnail_url || video.url} />
        <span>
          <strong>源视频素材</strong>
          <small>{video.width} × {video.height}{video.duration ? ` · ${Number(video.duration).toFixed(1)}s` : ''}</small>
        </span>
      </div>
      <div className="stack">
        <SeedVR2Panel
          mode="video"
          value={config}
          onChange={setConfig}
          models={models}
          runtime={runtime}
          showCrf
        />
        <p className="muted small">提交前会自动释放 GPU 上已加载的模型显存，并保留原视频帧率与音轨。</p>
      </div>
      {error && <p role="alert" className="error">{error}</p>}
      <div className="modal-footer">
        <Button onClick={onClose} disabled={busy}>取消</Button>
        <Button primary disabled={busy} onClick={handleSubmit}>
          {busy ? '正在提交…' : `开始视频精修（→ ${config.resolution}p · 1 段）`}
        </Button>
      </div>
    </Modal>
  );
}
