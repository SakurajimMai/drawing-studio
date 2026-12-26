import React from 'react';
import { Film, Layers, FileText, Sparkles } from 'lucide-react';
import { Button, Field } from '../../ui';
import { isVideoPipeline } from './useCreativeStudioState';

const STANDARD_ASPECT_OPTIONS = [
  ['9:16', '9:16 竖屏短剧 / 条漫单镜 (768×1344)'],
  ['2:3', '2:3 B5 日漫 / 同人志标准页 (896×1280)'],
  ['3:4', '3:4 漫画插画页 (896×1152)'],
  ['16:9', '16:9 横屏漫剧 / 动画分镜 (1344×768)'],
  ['3:2', '3:2 设定表 / 跨页构图 (1344×896)'],
  ['1:1', '1:1 社交方画幅 (1024×1024)'],
];

/**
 * Dynamic Pipeline & Blueprint Selector Header.
 * Automatically renders all builtin and custom extension blueprints returned by
 * `GET /api/studio/blueprints` without hardcoded ID whitelists.
 */
export function StudioPipelineHeader({
  pipelines,
  pipelineId,
  activePipeline,
  project,
  onChangeProject,
  onSwitchPipeline,
  allWorkflows,
  onSelectWorkflow,
  onClose,
}) {
  return (
    <>
      <div className="studio-pipeline-tabs" role="tablist" aria-label="专业创作流水线">
        {pipelines.map(pipe => {
          const videoPipe = isVideoPipeline(pipe);
          return (
            <button
              key={pipe.id}
              type="button"
              role="tab"
              aria-selected={pipelineId === pipe.id}
              className={`studio-pipeline-tab ${pipelineId === pipe.id ? 'active' : ''}`}
              onClick={() => onSwitchPipeline(pipe.id)}
            >
              <strong>
                {videoPipe ? <Film size={15} /> : <Layers size={15} />}
                <span>{pipe.name}</span>
              </strong>
              <small>{pipe.subtitle}</small>
            </button>
          );
        })}
      </div>

      <div className="studio-blueprint-bar">
        <div className="row between wrap" style={{ gap: '8px' }}>
          <div className="row wrap" style={{ gap: '6px' }}>
            <span className="pill tone-info">参考主流工作流架构</span>
            {(activePipeline?.reference_sources || []).map(src => (
              <span key={src} className="pill tone-muted">{src}</span>
            ))}
            {!(activePipeline?.reference_sources || []).length && (
              <span className="pill tone-muted">{activePipeline?.subtitle || '可扩展蓝图流水线'}</span>
            )}
          </div>
          <div className="row" style={{ gap: '6px', minWidth: '210px' }}>
            <span className="small muted" style={{ whiteSpace: 'nowrap' }}>归档项目：</span>
            <input
              aria-label="工坊归档项目名"
              value={project}
              onChange={e => onChangeProject(e.target.value)}
              placeholder="输入项目文件夹名…"
              style={{
                padding: '5px 8px',
                borderRadius: '7px',
                border: '1px solid var(--line)',
                background: 'var(--surface)',
                width: '150px',
              }}
            />
          </div>
        </div>
        {(activePipeline?.recommended_workflows || []).length > 0 && (
          <div className="row wrap" style={{ gap: '6px', alignItems: 'center' }}>
            <small className="muted">配套专精 ComfyUI 工作流（点击可切到绘图台直接使用）：</small>
            {activePipeline.recommended_workflows.map(wfId => {
              const wfObj = allWorkflows.find(w => w.id === wfId);
              return (
                <button
                  key={wfId}
                  type="button"
                  className="pill tone-ok"
                  style={{ cursor: 'pointer' }}
                  title="点击加载该专精工作流到主绘图面板"
                  onClick={() => {
                    onSelectWorkflow?.(wfId);
                    onClose?.();
                  }}
                >
                  {wfObj?.name ? wfObj.name.split(' · ')[0] : wfId}
                </button>
              );
            })}
          </div>
        )}
      </div>
    </>
  );
}

/**
 * Stage 2: Script-to-Storyboard Director Panel.
 * Supports 0-CU deterministic local breakdown or LLM Studio director expansion,
 * plus inline preview/navigation of existing structured shots.
 */
export default function StoryboardDirectorPanel({
  pipelineId,
  activePipeline,
  isVideoMode,
  script,
  onChangeScript,
  stylePreset,
  onChangeStylePreset,
  stylePresets,
  aspect,
  onChangeAspect,
  shotCount,
  onChangeShotCount,
  includeBookletStructure,
  onChangeIncludeBookletStructure,
  useLlm,
  onChangeUseLlm,
  llmRuntime,
  shots,
  onUpdateShot,
  busyMsg,
  onBreakdown,
  onPrevStage,
  onJumpToGenerate,
}) {
  const hasCustomAspect = aspect && !STANDARD_ASPECT_OPTIONS.some(([val]) => val === aspect);
  const llmReady = llmRuntime?.state === 'ready';

  return (
    <div className="stack">
      <div className="row between wrap" style={{ gap: '8px' }}>
        <div>
          <h3>剧本与小说段落拆镜车间</h3>
          <p className="muted small">
            支持「角色名：台词」剧本格式或小说自然段描写，自动匹配步骤 1 中的角色卡并补齐景别递进与负向防污染词。
          </p>
        </div>
        <Button
          className="mini-btn"
          onClick={() => onChangeScript(activePipeline?.sample_script || '')}
        >
          <FileText size={13} />
          填入行业标准示例剧本
        </Button>
      </div>

      <Field label="剧情梗概 / 分场剧本">
        <textarea
          rows={6}
          className="prompt"
          value={script}
          onChange={e => onChangeScript(e.target.value)}
          placeholder={activePipeline?.sample_script}
        />
      </Field>

      <div className="grid-two">
        <Field label="视觉渲染风格与配套底模">
          <select value={stylePreset} onChange={e => onChangeStylePreset(e.target.value)}>
            {stylePresets.map(sp => (
              <option key={sp.id} value={sp.id}>{sp.label}</option>
            ))}
          </select>
        </Field>
        <Field label="画幅比例（短剧自动 32 倍数对齐 H3）">
          <select value={aspect} onChange={e => onChangeAspect(e.target.value)}>
            {STANDARD_ASPECT_OPTIONS.map(([val, label]) => (
              <option key={val} value={val}>{label}</option>
            ))}
            {hasCustomAspect && <option value={aspect}>{aspect}（蓝图自定义画幅）</option>}
          </select>
        </Field>
        <Field label="正文分镜 / 分格数量">
          <select value={shotCount} onChange={e => onChangeShotCount(Number(e.target.value))}>
            {[2, 3, 4, 5, 6, 8, 10, 12].map(n => (
              <option key={n} value={n}>
                {n} {isVideoMode ? '个镜头' : '个分格'}
              </option>
            ))}
          </select>
        </Field>
        <div className="stack" style={{ justifyContent: 'center', gap: '8px' }}>
          {(pipelineId === 'doujinshi' || activePipeline?.supports_booklet_structure) && (
            <label className="row" style={{ gap: '8px', cursor: 'pointer' }}>
              <input
                type="checkbox"
                checked={includeBookletStructure}
                onChange={e => onChangeIncludeBookletStructure(e.target.checked)}
              />
              <span className="small">自动编排「三视图设定页 + B5 彩封 + 高潮跨页 CG」</span>
            </label>
          )}
          <label className="row" style={{ gap: '8px', cursor: llmReady ? 'pointer' : 'default' }}>
            <input
              type="checkbox"
              disabled={!llmReady}
              checked={useLlm && llmReady}
              onChange={e => onChangeUseLlm(e.target.checked)}
            />
            <span className="small">
              使用 LLM Studio 智能导演扩写分镜
              {llmReady ? '（GPU 已就绪）' : '（当前未开机 · 默认用 0 CU 本地结构化引擎）'}
            </span>
          </label>
        </div>
      </div>

      {shots.length > 0 && (
        <div className="studio-char-card">
          <div className="row between wrap" style={{ gap: '8px' }}>
            <small className="muted">
              当前草稿已含 <strong>{shots.length}</strong> 个{isVideoMode ? '镜头' : '分格'}（可直接在下方快速修订对白，或进入步骤 3 批量出图）：
            </small>
            <Button className="mini-btn" onClick={onJumpToGenerate}>
              直接进入步骤 3 ({shots.length})
            </Button>
          </div>
          <div className="stack" style={{ gap: '6px' }}>
            {shots.slice(0, 6).map((shot, idx) => (
              <div key={idx} className="row wrap" style={{ gap: '8px', alignItems: 'center' }}>
                <span className="pill tone-muted">{shot.title}</span>
                <input
                  aria-label={`快速编辑 ${shot.title} 台词`}
                  value={shot.dialogue || ''}
                  onChange={e => onUpdateShot?.(idx, { dialogue: e.target.value })}
                  placeholder={shot.visual_summary || '点击补充或修改本镜对白…'}
                  style={{
                    flex: '1 1 220px',
                    padding: '5px 8px',
                    borderRadius: '6px',
                    border: '1px solid var(--line)',
                    background: 'var(--surface)',
                    fontSize: '12.5px',
                  }}
                />
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="row between wrap" style={{ gap: '8px' }}>
        <Button onClick={onPrevStage}>上一步：角色设定</Button>
        <Button primary disabled={!!busyMsg} onClick={onBreakdown}>
          <Sparkles size={15} />
          拆解为结构化分镜表
        </Button>
      </div>
    </div>
  );
}
