import React from 'react';
import { Layers, LayoutGrid, Play, Plus, X } from 'lucide-react';
import { Button, IconButton, Field } from '../../ui';
import { BUBBLE_STYLES, STUDIO_SHOT_TYPES } from '../../creativeStudio';

/**
 * Stage 3: Batch & Regional Shot Production Panel.
 * Renders shot cards editor, 1-click batch/single task queue submission,
 * native ConditioningSetArea regional multi-panel compilation, and MOSS page compilation.
 */
export default function ShotProductionPanel({
  pipelineId,
  activePipeline,
  isVideoMode,
  shots,
  shotTypes = STUDIO_SHOT_TYPES,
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
  const stageHeading = isVideoMode
    ? '首尾关键帧定妆车间'
    : pipelineId === 'doujinshi'
      ? '同人志封面与黑白网点内页渲染车间'
      : `${activePipeline?.shortLabel || '多路线'}分格出图车间`;

  return (
    <div className="stack">
      <div className="row between wrap" style={{ gap: '8px' }}>
        <div>
          <h3>{stageHeading}</h3>
          <p className="muted small">
            共 {shots.length} 项 · 支持逐镜微调景别、正向词与气泡台词，可批量送入任务队列或编译为单页多格直出。
          </p>
        </div>
        <div className="row wrap" style={{ gap: '6px' }}>
          <Button className="mini-btn" onClick={onAddShot}>
            <Plus size={13} />
            加一镜
          </Button>
          {!isVideoMode && (
            <>
              <Button className="mini-btn" disabled={!shots.length} onClick={onCompileRegionalWorkflow}>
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
            <Button className="mini-btn" disabled={!!busyMsg} onClick={() => onSubmitBatchShots('last')}>
              <Play size={13} />
              批量生成全部尾帧
            </Button>
          )}
          <Button
            primary
            className="mini-btn"
            disabled={!!busyMsg || !shots.length}
            onClick={() => onSubmitBatchShots('first')}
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
          {shots.map((shot, idx) => (
            <div key={shot.shotId} className="studio-shot-card">
              <div className="studio-shot-header">
                <div className="row wrap" style={{ gap: '6px' }}>
                  <strong>{shot.title}</strong>
                  <span className="pill tone-info">{shot.recommended_workflow_id}</span>
                  <span className="pill tone-muted">{shot.width}×{shot.height}</span>
                  {[...new Set(shot.character_names || [])].map(cn => (
                    <span key={cn} className="pill tone-ok">角色：{cn}</span>
                  ))}
                </div>
                <div className="row wrap" style={{ gap: '6px' }}>
                  <select
                    aria-label={`${shot.title} 景别`}
                    value={shot.shot_type || 'ms'}
                    onChange={e => {
                      const st = shotTypes.find(x => x.id === e.target.value);
                      onUpdateShot(idx, {
                        shot_type: e.target.value,
                        shot_type_label: st?.label || e.target.value,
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
                    {shotTypes.map(st => (
                      <option key={st.id} value={st.id}>{st.label}</option>
                    ))}
                  </select>
                  <IconButton
                    icon={X}
                    label={`移除 ${shot.title}`}
                    onClick={() => onRemoveShot(idx)}
                  />
                </div>
              </div>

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
                      ? '角色台词（自动注入 Audio 对白）'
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
                      {BUBBLE_STYLES.map(([val, lbl]) => (
                        <option key={val} value={val}>{lbl}</option>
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
                    disabled={!!busyMsg}
                    onClick={() => onSubmitSingleShot(shot, 'last')}
                  >
                    生成尾帧
                  </Button>
                )}
                <Button
                  primary
                  className="mini-btn"
                  disabled={!!busyMsg}
                  onClick={() => onSubmitSingleShot(shot, 'first')}
                >
                  <Play size={13} />
                  {isVideoMode ? '生成首帧' : '直接出图'}
                </Button>
              </div>
            </div>
          ))}
        </div>
      )}

      <div className="row between wrap" style={{ gap: '8px' }}>
        <Button onClick={onPrevStage}>上一步：修改剧本</Button>
        <Button primary onClick={onNextStage}>
          {isVideoMode ? '下一步：视频驱动与成片拼接' : '下一步：漫画拼版、网点与 CBZ 成册'}
        </Button>
      </div>
    </div>
  );
}
