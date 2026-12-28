import React from 'react';
import { AlertTriangle, Bot, Cpu, Film, Layers, FileText, RefreshCw, Sparkles } from 'lucide-react';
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
                <span className="pipeline-long">{pipe.name}</span>
                <span className="pipeline-short">
                  {{ comic: '漫画', doujinshi: '同人志', short_drama: '短剧' }[pipe.id] || pipe.name}
                </span>
              </strong>
              <small>{pipe.subtitle}</small>
            </button>
          );
        })}
      </div>

      <div className="studio-blueprint-bar">
        <div className="row between wrap" style={{ gap: '8px' }}>
          <div className="row" style={{ gap: '6px', minWidth: '210px' }}>
            <span className="small muted" style={{ whiteSpace: 'nowrap' }}>
              归档项目：
            </span>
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
          <details>
            <summary className="muted small">
              配套工作流 · {activePipeline.recommended_workflows.length}
            </summary>
            <div className="row wrap" style={{ gap: '6px', alignItems: 'center' }}>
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
          </details>
        )}
      </div>
    </>
  );
}

/**
 * Stage 2: Script-to-Storyboard Director Panel.
 * Clearly badges "本地规则拆镜" vs "AI 导演拆镜" and provides a fallback notice +
 * 1-click "用大模型重新精拆" action when LLM fell back to local rules.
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
  storyboardSource = '',
  storyboardFallbackNote = '',
  shots,
  onUpdateShot,
  busyMsg,
  onBreakdown,
  onPrevStage,
  onJumpToGenerate,
}) {
  const hasCustomAspect = aspect && !STANDARD_ASPECT_OPTIONS.some(([val]) => val === aspect);
  const llmReady = llmRuntime?.state === 'ready';
  const isAiStoryboard = storyboardSource === 'llm';
  const isFallback = storyboardSource === 'local_fallback' || Boolean(storyboardFallbackNote);

  return (
    <div className="stack">
      <div className="row between wrap" style={{ gap: '8px' }}>
        <div>
          <div className="row wrap" style={{ gap: '8px' }}>
            <h3>剧本与小说段落拆镜车间</h3>
            {shots.length > 0 && (
              <span
                className={`pill ${isAiStoryboard ? 'tone-ok' : isFallback ? 'tone-warn' : 'tone-info'}`}
                data-testid="storyboard-source-badge"
              >
                {isAiStoryboard ? (
                  <>
                    <Bot size={12} /> AI 导演拆镜
                  </>
                ) : (
                  <>
                    <Cpu size={12} /> 本地规则拆镜
                  </>
                )}
              </span>
            )}
          </div>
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

      {isFallback && (
        <div className="studio-fallback-banner" role="status">
          <div className="row wrap" style={{ gap: '8px', flex: 1, minWidth: 0 }}>
            <AlertTriangle size={16} />
            <div style={{ flex: 1, minWidth: 180 }}>
              <strong>当前分镜来自「本地规则拆镜」（大模型降级回退）</strong>
              <small className="muted" style={{ display: 'block' }}>
                {storyboardFallbackNote || 'LLM Studio 未开机或响应超时，已使用 0 CU 本地结构化规则完成拆镜。'}
              </small>
            </div>
          </div>
          <Button
            primary={llmReady}
            className="mini-btn"
            disabled={!!busyMsg}
            onClick={() => onBreakdown({ forceLlm: true })}
          >
            <RefreshCw size={13} />
            用大模型重新精拆
          </Button>
        </div>
      )}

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
              <option key={sp.id} value={sp.id}>
                {sp.label}
              </option>
            ))}
          </select>
        </Field>
        <Field label="画幅比例（短剧自动 32 倍数对齐 H3）">
          <select value={aspect} onChange={e => onChangeAspect(e.target.value)}>
            {STANDARD_ASPECT_OPTIONS.map(([val, label]) => (
              <option key={val} value={val}>
                {label}
              </option>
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
          <label className="row" style={{ gap: '8px', cursor: 'pointer' }}>
            <input
              type="checkbox"
              checked={Boolean(useLlm)}
              onChange={e => onChangeUseLlm(e.target.checked)}
            />
            <span className="small">
              启用 AI 导演拆镜（LLM Studio）
              {llmReady ? ' · GPU 已就绪' : ' · 未开机时自动降级本地规则拆镜'}
            </span>
          </label>
        </div>
      </div>

      {shots.length > 0 && (
        <div className="studio-char-card">
          <div className="row between wrap" style={{ gap: '8px' }}>
            <div className="row wrap" style={{ gap: '6px' }}>
              <small className="muted">
                当前草稿已含 <strong>{shots.length}</strong> 个{isVideoMode ? '镜头' : '分格'}：
              </small>
              <span className={`pill ${isAiStoryboard ? 'tone-ok' : 'tone-info'}`}>
                {isAiStoryboard ? 'AI 导演拆镜' : '本地规则拆镜'}
              </span>
            </div>
            <div className="row wrap" style={{ gap: '6px' }}>
              {!isAiStoryboard && (
                <Button
                  className="mini-btn"
                  disabled={!!busyMsg}
                  onClick={() => onBreakdown({ forceLlm: true })}
                >
                  <Bot size={13} />
                  用大模型重新精拆
                </Button>
              )}
              <Button className="mini-btn" onClick={onJumpToGenerate}>
                直接进入步骤 3 ({shots.length})
              </Button>
            </div>
          </div>
          <div className="stack" style={{ gap: '6px' }}>
            {shots.slice(0, 6).map((shot, idx) => (
              <div key={shot.shotId || idx} className="row wrap" style={{ gap: '8px', alignItems: 'center' }}>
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
        <Button primary disabled={!!busyMsg} onClick={() => onBreakdown()}>
          <Sparkles size={15} />
          拆解为结构化分镜表
        </Button>
      </div>
    </div>
  );
}
