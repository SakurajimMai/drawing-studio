import React, { useState, useMemo } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  Clock,
  Eye,
  Layers,
  LayoutGrid,
  Loader2,
  Play,
  Plus,
  RotateCw,
  X,
} from 'lucide-react';
import { Button, IconButton, Field, Modal } from '../../ui';
import { BUBBLE_STYLES, STUDIO_SHOT_TYPES } from '../../creativeStudio';
import { resolveAssetThumbUrl } from './AssetThumbPicker';
import { getShotKey } from './projectDrafts';

const BUBBLE_OPTIONS = [
  ['speech', '普通对白'],
  ['shout', '爆发呐喊'],
  ['thought', '内心独白'],
  ['narration', '旁白方框'],
];

function ShotStatusBadge({ status, frameLabel = '', onRetry, disabled }) {
  if (!status || status.state === 'idle') {
    return (
      <span className="pill tone-muted">
        {frameLabel ? `${frameLabel} · ` : ''}待生成
      </span>
    );
  }
  if (status.state === 'queued') {
    return (
      <span className="pill tone-warn studio-live-pill">
        <Clock size={11} />
        {frameLabel ? `${frameLabel} · ` : ''}排队中
      </span>
    );
  }
  if (status.state === 'running') {
    return (
      <span className="pill tone-info studio-live-pill">
        <Loader2 size={11} className="studio-spin" />
        {frameLabel ? `${frameLabel} · ` : ''}
        {status.label}
      </span>
    );
  }
  if (status.state === 'failed') {
    return (
      <button
        type="button"
        disabled={disabled}
        className="pill tone-danger studio-retry-pill"
        title={status.error || '点击重新提交该分镜任务'}
        onClick={onRetry}
      >
        <AlertCircle size={11} />
        {frameLabel ? `${frameLabel} · ` : ''}失败 · 一键重试
      </button>
    );
  }
  return (
    <span className="pill tone-ok studio-live-pill">
      <CheckCircle2 size={11} />
      {frameLabel ? `${frameLabel} · ` : ''}
      {status.label || '已出图'}
    </span>
  );
}

/**
 * Stage 3: Batch & Regional Shot Production Panel with Live Per-Shot Task Progress,
 * Clickable Output Thumbnails, and Smart "仅补齐未出图分镜" Resume Batching.
 */
export default function ShotProductionPanel({
  pipelineId,
  activePipeline,
  isVideoMode,
  shots,
  shotTypes = STUDIO_SHOT_TYPES,
  shotStatuses = {},
  busyMsg,
  onAddShot,
  onUpdateShot,
  onRemoveShot,
  onSubmitSingleShot,
  onSubmitBatchShots,
  onLoadShotIntoDraw,
  onCompileRegionalWorkflow,
  onCompileMossPage,
  onPrevStage,
  onNextStage,
}) {
  const [previewAsset, setPreviewAsset] = useState(null);

  const stageHeading = isVideoMode
    ? '首尾关键帧定妆车间'
    : pipelineId === 'doujinshi'
      ? '同人志封面与黑白网点内页渲染车间'
      : `${activePipeline?.shortLabel || '多路线'}分格出图车间`;

  const batchSummary = useMemo(() => {
    let completedFirst = 0;
    let activeFirst = 0;
    let missingFirst = 0;
    let missingLast = 0;
    for (const shot of shots) {
      const st = shotStatuses[getShotKey(shot)];
      const fState = st?.first?.state || 'idle';
      if (fState === 'completed') completedFirst++;
      else if (fState === 'queued' || fState === 'running') activeFirst++;
      else missingFirst++;

      if (isVideoMode && shot.last_frame_prompt) {
        const lState = st?.last?.state || 'idle';
        if (!['completed', 'queued', 'running'].includes(lState)) missingLast++;
      }
    }
    return { completedFirst, activeFirst, missingFirst, missingLast };
  }, [shots, shotStatuses, isVideoMode]);

  return (
    <div className="stack">
      <div className="row between wrap" style={{ gap: '8px' }}>
        <div>
          <div className="row wrap" style={{ gap: '8px' }}>
            <h3>{stageHeading}</h3>
            {shots.length > 0 && (
              <span className="pill tone-info">
                已出图 {batchSummary.completedFirst}/{shots.length}
                {batchSummary.activeFirst > 0 ? ` · 进行中 ${batchSummary.activeFirst}` : ''}
              </span>
            )}
          </div>
          <p className="muted small">
            共 {shots.length} 项 · 实时追踪每镜排队与采样进度，出图后自动回填至拼版分格与短剧首尾帧。
          </p>
        </div>
        <div className="row wrap" style={{ gap: '6px' }}>
          <Button className="mini-btn" onClick={onAddShot}>
            <Plus size={13} />
            加一镜
          </Button>
          {!isVideoMode && (
            <>
              <Button
                className="mini-btn"
                disabled={!shots.length}
                onClick={onCompileRegionalWorkflow}
              >
                <Layers size={13} />
                原生分区防串色直出
              </Button>
              <Button className="mini-btn" disabled={!shots.length} onClick={onCompileMossPage}>
                <LayoutGrid size={13} />
                编译 MOSS 嵌字整页
              </Button>
            </>
          )}
          {isVideoMode && shots.some(s => s.last_frame_prompt) && (
            <>
              <Button
                className="mini-btn"
                disabled={!!busyMsg || batchSummary.missingLast === 0}
                onClick={() => onSubmitBatchShots('last', true)}
              >
                <RotateCw size={13} />
                仅补齐未出图尾帧 ({batchSummary.missingLast})
              </Button>
              <Button
                className="mini-btn"
                disabled={!!busyMsg}
                onClick={() => onSubmitBatchShots('last', false)}
              >
                <Play size={13} />
                批量生成全部尾帧
              </Button>
            </>
          )}
          <Button
            className="mini-btn"
            disabled={!!busyMsg || !shots.length || batchSummary.missingFirst === 0}
            onClick={() => onSubmitBatchShots('first', true)}
          >
            <RotateCw size={13} />
            仅补齐未出图分镜 ({batchSummary.missingFirst})
          </Button>
          <Button
            primary
            className="mini-btn"
            disabled={!!busyMsg || !shots.length}
            onClick={() => onSubmitBatchShots('first', false)}
          >
            <Play size={13} />
            一键批量提交全部 ({shots.length})
          </Button>
        </div>
      </div>

      {!shots.length ? (
        <div className="empty">
          <p className="muted">尚未生成分镜表，请先在「2. 剧本拆解分格」点击一键拆解。</p>
          <Button primary style={{ marginTop: '10px' }} onClick={onPrevStage}>
            前往拆解剧本
          </Button>
        </div>
      ) : (
        <div className="stack" style={{ gap: '10px' }}>
          {shots.map((shot, idx) => {
            const shotKey = getShotKey(shot);
            const st = shotStatuses[shotKey] || {};
            const firstSt = st.first || { state: 'idle', outputs: [] };
            const lastSt = st.last || { state: 'idle', outputs: [] };
            const activeRunning =
              firstSt.state === 'running'
                ? firstSt
                : lastSt.state === 'running'
                  ? lastSt
                  : firstSt.state === 'queued'
                    ? firstSt
                    : lastSt.state === 'queued'
                      ? lastSt
                      : null;

            const cardOutputs = [
              ...(firstSt.outputs || []).map(item => ({ item, tag: isVideoMode ? '首帧' : '出图' })),
              ...(isVideoMode
                ? (lastSt.outputs || []).map(item => ({ item, tag: '尾帧' }))
                : []),
            ];

            return (
              <div key={shotKey || idx} className="studio-shot-card">
                <div className="studio-shot-header">
                  <div className="row wrap" style={{ gap: '6px' }}>
                    <strong>{shot.title}</strong>
                    <ShotStatusBadge
                      status={firstSt}
                      frameLabel={isVideoMode ? '首帧' : ''}
                      disabled={!!busyMsg}
                      onRetry={() => onSubmitSingleShot(shot, 'first')}
                    />
                    {isVideoMode && (shot.last_frame_prompt || lastSt.state !== 'idle') && (
                      <ShotStatusBadge
                        status={lastSt}
                        frameLabel="尾帧"
                        disabled={!!busyMsg}
                        onRetry={() => onSubmitSingleShot(shot, 'last')}
                      />
                    )}
                    <span className="pill tone-info">{shot.recommended_workflow_id}</span>
                    <span className="pill tone-muted">
                      {shot.width}×{shot.height}
                    </span>
                    {[...new Set(shot.character_names || [])].map(cn => (
                      <span key={cn} className="pill tone-ok">
                        角色：{cn}
                      </span>
                    ))}
                  </div>
                  <div className="row wrap" style={{ gap: '6px' }}>
                    <select
                      aria-label={`${shot.title} 景别`}
                      value={shot.shot_type || 'ms'}
                      onChange={e => {
                        const found = shotTypes.find(x => x.id === e.target.value);
                        onUpdateShot(idx, {
                          shot_type: e.target.value,
                          shot_type_label: found?.label || e.target.value,
                        });
                      }}
                      style={{
                        padding: '4px 8px',
                        borderRadius: '6px',
                        border: '1px solid var(--line)',
                        background: 'var(--surface)',
                        fontSize: '12px',
                      }}
                    >
                      {shotTypes.map(item => (
                        <option key={item.id} value={item.id}>
                          {item.label}
                        </option>
                      ))}
                    </select>
                    <IconButton
                      icon={X}
                      label={`移除 ${shot.title}`}
                      onClick={() => onRemoveShot(idx)}
                    />
                  </div>
                </div>

                {activeRunning && (
                  <div className="studio-shot-progress-wrap" role="status">
                    <div className="row between small">
                      <span className="muted">
                        {activeRunning.state === 'queued'
                          ? '已进入生成队列，等待 GPU 调度…'
                          : `采样生成进度：${activeRunning.percent != null ? `${activeRunning.percent}%` : '执行中…'}`}
                      </span>
                      {activeRunning.percent != null && (
                        <strong>{activeRunning.percent}%</strong>
                      )}
                    </div>
                    <progress
                      aria-label={`${shot.title} 生成进度`}
                      className="studio-shot-progress"
                      value={activeRunning.percent ?? (activeRunning.state === 'queued' ? 6 : 35)}
                      max="100"
                    />
                  </div>
                )}

                {cardOutputs.length > 0 && (
                  <div className="studio-shot-outputs-strip" aria-label={`${shot.title} 已生成成果缩略图`}>
                    {cardOutputs.slice(0, 4).map(({ item, tag }) => {
                      const src = resolveAssetThumbUrl(item);
                      return (
                        <button
                          key={`${tag}-${item.id}`}
                          type="button"
                          className="studio-shot-output-thumb"
                          title="点击放大查看本镜出图"
                          onClick={() => setPreviewAsset({ item, shot, tag })}
                        >
                          {src && <img src={src} alt={`${shot.title} ${tag}`} loading="lazy" />}
                          <span className="studio-shot-output-tag">
                            <Eye size={10} /> {tag}
                          </span>
                        </button>
                      );
                    })}
                    <small className="muted">
                      已生成 {cardOutputs.length} 张成果（点击缩略图放大预览，已自动关联至拼版/关键帧）
                    </small>
                  </div>
                )}

                {shot.visual_summary && (
                  <small className="muted">画面摘要：{shot.visual_summary}</small>
                )}

                <Field
                  label={
                    isVideoMode
                      ? '首帧静态画面提示词 (First Frame Prompt)'
                      : '分格画面提示词 (Prompt)'
                  }
                >
                  <textarea
                    rows={2}
                    className="prompt"
                    value={shot.prompt || ''}
                    onChange={e => onUpdateShot(idx, { prompt: e.target.value })}
                  />
                </Field>

                <div className="grid-two">
                  <Field
                    label={
                      isVideoMode
                        ? '角色台词（自动注入 Audio 对白与 SRT 字幕）'
                        : '对白气泡文字（供拼版嵌字或 MOSS 直出）'
                    }
                  >
                    <input
                      value={shot.dialogue || ''}
                      onChange={e => onUpdateShot(idx, { dialogue: e.target.value })}
                      placeholder="留空则无对白气泡…"
                    />
                  </Field>
                  {isVideoMode ? (
                    <Field label="单镜视频时长（自动对齐 H3 17k+5 帧）">
                      <select
                        value={shot.duration_seconds || 5}
                        onChange={e =>
                          onUpdateShot(idx, { duration_seconds: Number(e.target.value) })
                        }
                      >
                        <option value={5}>5 秒（124 帧）</option>
                        <option value={8}>8 秒（192 帧）</option>
                        <option value={10}>10 秒（243 帧）</option>
                      </select>
                    </Field>
                  ) : (
                    <Field label="对白框类型">
                      <select
                        value={shot.bubble_style || 'speech'}
                        onChange={e => onUpdateShot(idx, { bubble_style: e.target.value })}
                      >
                        {(BUBBLE_OPTIONS || BUBBLE_STYLES).map(([val, lbl]) => (
                          <option key={val} value={val}>
                            {lbl}
                          </option>
                        ))}
                      </select>
                    </Field>
                  )}
                </div>

                {isVideoMode && (
                  <div className="grid-two">
                    <Field label="尾帧动作收束提示词（选填 · 用于首尾帧防漂移）">
                      <textarea
                        rows={2}
                        className="prompt"
                        value={shot.last_frame_prompt || ''}
                        onChange={e => onUpdateShot(idx, { last_frame_prompt: e.target.value })}
                      />
                    </Field>
                    <Field label="H3 运镜与 Audio 音效指令">
                      <textarea
                        rows={2}
                        className="prompt"
                        value={shot.video_prompt || ''}
                        onChange={e => onUpdateShot(idx, { video_prompt: e.target.value })}
                      />
                    </Field>
                  </div>
                )}

                <div className="row wrap end" style={{ gap: '6px' }}>
                  <Button className="mini-btn" onClick={() => onLoadShotIntoDraw(shot)}>
                    载入绘图台微调
                  </Button>
                  {isVideoMode && shot.last_frame_prompt && (
                    <Button
                      className="mini-btn"
                      disabled={!!busyMsg || lastSt.state === 'queued' || lastSt.state === 'running'}
                      onClick={() => onSubmitSingleShot(shot, 'last')}
                    >
                      {lastSt.state === 'queued'
                        ? '尾帧排队中'
                        : lastSt.state === 'running'
                          ? lastSt.label || '尾帧生成中'
                          : lastSt.state === 'failed'
                            ? '重试尾帧'
                            : '生成尾帧'}
                    </Button>
                  )}
                  <Button
                    primary
                    className="mini-btn"
                    disabled={!!busyMsg || firstSt.state === 'queued' || firstSt.state === 'running'}
                    onClick={() => onSubmitSingleShot(shot, 'first')}
                  >
                    <Play size={13} />
                    {firstSt.state === 'queued'
                      ? '排队中…'
                      : firstSt.state === 'running'
                        ? firstSt.label || '生成中…'
                        : firstSt.state === 'failed'
                          ? '重试出图'
                          : isVideoMode
                            ? '生成首帧'
                            : firstSt.state === 'completed'
                              ? '重新出图'
                              : '直接出图'}
                  </Button>
                </div>
              </div>
            );
          })}
        </div>
      )}

      <div className="row between wrap" style={{ gap: '8px' }}>
        <Button onClick={onPrevStage}>上一步：修改剧本</Button>
        <Button primary onClick={onNextStage}>
          {isVideoMode ? '下一步：视频驱动与成片拼接' : '下一步：漫画拼版、网点与 CBZ 成册'}
        </Button>
      </div>

      {previewAsset && (
        <Modal
          title={`${previewAsset.shot?.title || '分镜成果'} · ${previewAsset.tag}`}
          onClose={() => setPreviewAsset(null)}
        >
          <div className="stack">
            <div className="studio-output-lightbox">
              <img
                src={
                  previewAsset.item.preview_url ||
                  previewAsset.item.url ||
                  resolveAssetThumbUrl(previewAsset.item)
                }
                alt={previewAsset.shot?.title || '分镜预览'}
              />
            </div>
            <div className="row between wrap" style={{ gap: 8 }}>
              <span className="pill tone-muted">
                {previewAsset.item.width}×{previewAsset.item.height} ·{' '}
                {previewAsset.item.filename || previewAsset.item.id}
              </span>
              <div className="row wrap" style={{ gap: 6 }}>
                {previewAsset.shot && (
                  <Button
                    className="mini-btn"
                    onClick={() => {
                      const targetShot = previewAsset.shot;
                      setPreviewAsset(null);
                      onLoadShotIntoDraw(targetShot);
                    }}
                  >
                    载入工作台微调
                  </Button>
                )}
                {previewAsset.shot && (
                  <Button
                    primary
                    className="mini-btn"
                    disabled={!!busyMsg}
                    onClick={() => {
                      const targetShot = previewAsset.shot;
                      const fk = previewAsset.tag === '尾帧' ? 'last' : 'first';
                      setPreviewAsset(null);
                      onSubmitSingleShot(targetShot, fk);
                    }}
                  >
                    <RotateCw size={13} />
                    重新生成此帧
                  </Button>
                )}
              </div>
            </div>
          </div>
        </Modal>
      )}
    </div>
  );
}
