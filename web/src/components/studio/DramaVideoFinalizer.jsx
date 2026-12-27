import React from 'react';
import { Check, Film } from 'lucide-react';
import { Button, Field } from '../../ui';
import OrderedAssetChecklist from './OrderedAssetChecklist';

/**
 * Stage 4B Sub-Panel: Short Drama MiniMax H3 Video Driver & FFmpeg Episode Concatenation.
 */
export default function DramaVideoFinalizer({
  busyMsg,
  onlyProjectAssets,
  onChangeOnlyProjectAssets,
  galleryImages,
  galleryVideos,
  mergeSelectedAssets,
  shots,
  h3Route,
  onChangeH3Route,
  h3Precision,
  onChangeH3Precision,
  h3Tier,
  onChangeH3Tier,
  frameInterp,
  onChangeFrameInterp,
  shotBindings,
  onChangeShotBindings,
  concatVideoIds,
  timeline, setTimeline,
  onChangeConcatVideoIds,
  trimOverlapFrames,
  onChangeTrimOverlapFrames,
  onDriveShotVideo,
  onConcatDramaVideos,
}) {
  return (
    <div className="stack">
      <div className="row between wrap" style={{ gap: '8px' }}>
        <div>
          <h3>短剧视频驱动与成片无痕拼装车间（MiniMax H3 + RIFE + FFmpeg）</h3>
          <p className="muted small">
            将步骤 3 生成的图库首帧（或首尾双帧）绑定到对应镜头送入 H3 视频引擎；多镜视频出齐后直接在此按序无痕合并为完整单集短剧。
          </p>
        </div>
        <label className="row small" style={{ gap: '5px', cursor: 'pointer' }}>
          <input
            type="checkbox"
            checked={onlyProjectAssets}
            onChange={e => onChangeOnlyProjectAssets(e.target.checked)}
          />
          <span>仅显示当前项目素材</span>
        </label>
      </div>

      <div className="grid-two drama-controls">
        <Field label="H3 视频控制路线">
          <select value={h3Route} onChange={e => onChangeH3Route(e.target.value)}>
            <option value="keyframes">路线A · 首帧 / 首尾关键帧闭环（防崩脸漂移推荐）</option>
            <option value="continue">路线B · 承接上一镜视频尾段惯性续写</option>
            <option value="ref">多角色定妆参考图驱动 (Ref2V)</option>
          </select>
        </Field>
        <div className="grid-two">
          <Field label="模型精度与步数">
            <select
              value={`${h3Precision}:${h3Tier}`}
              onChange={e => {
                const [prec, tr] = e.target.value.split(':');
                onChangeH3Precision(prec);
                onChangeH3Tier(tr);
              }}
            >
              <option value="int8:fast8">INT8 · 8步极速（L4/A100 推荐）</option>
              <option value="int8:hq20">INT8 · 20步高画质</option>
              <option value="bf16:fast8">BF16 · 8步原精（G4/H100）</option>
            </select>
          </Field>
          <Field label="RIFE 丝滑补帧">
            <select value={frameInterp} onChange={e => onChangeFrameInterp(e.target.value)}>
              <option value="off">原生 24 fps</option>
              <option value="48">RIFE 48 fps (2×)</option>
              <option value="60">RIFE 60 fps</option>
            </select>
          </Field>
        </div>
      </div>

      <div className="stack" style={{ gap: '8px' }}>
        {shots.map((shot, idx) => {
          const key = shot.shotId;
          const bind = shotBindings[key] || {};
          const setBind = patch =>
            onChangeShotBindings(old => ({ ...old, [key]: { ...(old[key] || {}), ...patch } }));
          return (
            <div key={key} className="studio-shot-card">
              <div className="row between wrap" style={{ gap: '8px' }}>
                <strong>{shot.title}（{shot.duration_seconds || 5}s）</strong>
                <Button
                  primary
                  className="mini-btn"
                  disabled={!!busyMsg}
                  onClick={() => onDriveShotVideo(shot, idx)}
                >
                  <Film size={13} />
                  驱动生成本镜视频
                </Button>
              </div>
              <div className="grid-two">
                {h3Route === 'continue' ? (
                  <>
                    <Field label="选择上一镜源视频（取尾帧惯性续写）">
                      <select
                        value={bind.sourceVideoId || ''}
                        onChange={e => setBind({ sourceVideoId: e.target.value })}
                      >
                        <option value="">请选择图库已生成的上一镜视频…</option>
                        {mergeSelectedAssets(galleryVideos, [bind.sourceVideoId]).map(v => (
                          <option key={v.id} value={v.id}>
                            {v.width}×{v.height} · {(v.duration || 0).toFixed(1)}s · {(v.params?.prompt || v.id).slice(0, 26)}
                          </option>
                        ))}
                      </select>
                    </Field>
                    <Field label="惯性重叠帧数（拼接时可同步裁剪）">
                      <select
                        value={bind.continueFrames || 5}
                        onChange={e => {
                          const cf = Number(e.target.value);
                          setBind({ continueFrames: cf });
                          onChangeTrimOverlapFrames(cf);
                        }}
                      >
                        <option value={5}>5 帧重叠（约 0.21s · 动作灵敏）</option>
                        <option value={22}>22 帧重叠（约 0.92s · 强惯性连贯）</option>
                      </select>
                    </Field>
                  </>
                ) : (
                  <>
                    <Field label={h3Route === 'ref' ? '主角色参考图 1' : '绑定首帧定妆图 (First Frame)'}>
                      <select
                        value={bind.firstImageId || ''}
                        onChange={e => setBind({ firstImageId: e.target.value })}
                      >
                        <option value="">从图库选择首帧图片…</option>
                        {mergeSelectedAssets(galleryImages, [bind.firstImageId]).map(img => (
                          <option key={img.id} value={img.id}>
                            {img.project ? `[${img.project}] ` : ''}{img.width}×{img.height} · {(img.params?.prompt || img.id).slice(0, 26)}
                          </option>
                        ))}
                      </select>
                    </Field>
                    <Field label={h3Route === 'ref' ? '副角色/场景参考图 2（选填）' : '绑定尾帧收束图（选填 · 首尾闭环）'}>
                      <select
                        value={bind.lastImageId || ''}
                        onChange={e => setBind({ lastImageId: e.target.value })}
                      >
                        <option value="">不绑尾帧（纯首帧单向驱动）</option>
                        {mergeSelectedAssets(galleryImages, [bind.lastImageId]).map(img => (
                          <option key={img.id} value={img.id}>
                            {img.project ? `[${img.project}] ` : ''}{img.width}×{img.height} · {(img.params?.prompt || img.id).slice(0, 26)}
                          </option>
                        ))}
                      </select>
                    </Field>
                  </>
                )}
              </div>
              <small className="muted">{shot.video_prompt}</small>
            </div>
          );
        })}
      </div>

      <div className="studio-char-card">
        <div className="row between wrap" style={{ gap: '8px' }}>
          <div>
            <h3>短剧多镜头无痕拼接成片（FFmpeg 音画合并）</h3>
            <small className="muted">
              按勾选顺序将各镜头视频合并为完整剧集；若使用路线B尾段续写，可开启重叠帧自动裁剪实现无跳帧顺滑衔接。
            </small>
          </div>
          <Field label="续写重叠帧裁剪">
            <select
              value={trimOverlapFrames}
              onChange={e => onChangeTrimOverlapFrames(Number(e.target.value))}
            >
              <option value={0}>不裁剪（0 帧 · 独立机位切换）</option>
              <option value={5}>裁剪每段开头 5 帧（对应路线B 5帧续写）</option>
              <option value={22}>裁剪每段开头 22 帧（对应路线B 22帧续写）</option>
            </select>
          </Field>
        </div>

        <OrderedAssetChecklist
          items={mergeSelectedAssets(galleryVideos, concatVideoIds)}
          selectedIds={concatVideoIds}
          onChangeIds={onChangeConcatVideoIds}
          unitWord="段"
          moveLabelPrefix="镜头"
          showDuration
          emptyText="当前筛选下暂无已生成的视频片段，先在上方驱动生成至少 2 段镜头视频即可拼接成片。"
        />

        {concatVideoIds.length > 0 && <div className="project-list">
          <strong>成片时间轴</strong>
          {concatVideoIds.map((id, i) => {
            const clip = timeline[id] || {};
            const video = mergeSelectedAssets(galleryVideos, [id]).find(v => v.id === id);
            const update = fields => setTimeline(old => ({ ...old, [id]: { ...old[id], ...fields } }));
            return <div key={id} className="stack">
              <div className="row wrap">
                <strong>第 {i + 1} 段 · {video?.duration?.toFixed(1) || '?'} 秒</strong>
                <input maxLength={80} aria-label={'第' + (i+1) + '段字幕'} placeholder="本段字幕" value={clip.subtitle || ''} onChange={e => update({ subtitle: e.target.value })} />
              </div>
              <div className="grid-two drama-controls">
                <div className="grid-two">
                  <Field label="开始秒数"><input type="number" step=".1" min="0" value={clip.start ?? 0} onChange={e => update({ start: e.target.value })} /></Field>
                  <Field label="结束秒数"><input type="number" step=".1" min="0" placeholder="片尾" value={clip.end ?? ''} onChange={e => update({ end: e.target.value })} /></Field>
                </div>
                <Field label={`原声音量 ${clip.volume ?? 100}%`}><input type="range" min="0" max="200" value={clip.volume ?? 100} onChange={e => update({ volume: Number(e.target.value) })} /></Field>
              </div>
            </div>;
          })}
        </div>}
        <div className="row end">
          <Button primary disabled={!!busyMsg || concatVideoIds.length < 2} onClick={onConcatDramaVideos}>
            <Check size={15} />
            一键无痕拼接短剧成片 ({concatVideoIds.length} 段)
          </Button>
        </div>
      </div>
    </div>
  );
}
