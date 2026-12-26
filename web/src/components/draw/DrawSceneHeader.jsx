import React, { useState } from 'react';
import {
  Plus, Image as ImageIcon, Film, Sparkles, Layers, ChevronRight, LayoutGrid,
} from 'lucide-react';
import { post } from '../../api';
import { Button, IconButton, taskStage } from '../../ui';
import { defaultSeedVR2Config, buildSeedVR2SubmitFields } from '../../seedvr2Config';
import { defaultParams } from '../../defaultParams';
import { H3VariantMatrixControls } from './H3VideoMatrixSection';

export function DrawTopHeader({
  scene,
  onSwitchScene,
  onOpenStudio,
  pendingAutoGen,
  models,
  navigate,
  cancelPendingAutoGen,
}) {
  return (
    <>
      <div className="scene-switch" role="tablist" aria-label="创作场景">
        <button type="button" role="tab" aria-selected={scene === 'image'} className={scene === 'image' ? 'active' : ''} onClick={() => onSwitchScene('image')}>
          <ImageIcon size={16} />
          <span>图片生成</span>
        </button>
        <button type="button" role="tab" aria-selected={scene === 'video'} className={scene === 'video' ? 'active' : ''} onClick={() => onSwitchScene('video')}>
          <Film size={16} />
          <span>视频生成</span>
        </button>
        <button type="button" role="tab" aria-selected={scene === 'refine'} className={scene === 'refine' ? 'active' : ''} onClick={() => onSwitchScene('refine')}>
          <Sparkles size={16} />
          <span>AI 精修</span>
        </button>
      </div>

      <div className="studio-entry-card" role="region" aria-label="专业创作工坊流水线">
        <div className="studio-entry-info">
          <div className="studio-entry-title">
            <Layers size={15} />
            <span>剧集与漫本创作工坊</span>
            <span className="studio-entry-badge">多车间闭环</span>
          </div>
          <small className="muted">
            角色三视图与锁脸 · 分区防串色 · 剧本智能拆镜 · 日漫半色调网点拼版嵌字 · 同人志 CBZ 成册 · 短剧首尾帧驱动与无痕拼片
          </small>
        </div>
        <div className="studio-entry-actions">
          <button type="button" className="studio-launch-pill" onClick={() => onOpenStudio('comic')}>
            <LayoutGrid size={14} />
            <span>漫画·条漫</span>
          </button>
          <button type="button" className="studio-launch-pill" onClick={() => onOpenStudio('doujinshi')}>
            <Layers size={14} />
            <span>同人志成册</span>
          </button>
          <button type="button" className="studio-launch-pill" onClick={() => onOpenStudio('short_drama')}>
            <Film size={14} />
            <span>AI 短剧</span>
          </button>
        </div>
      </div>

      {pendingAutoGen && (
        <div className="autogen-banner row between wrap" role="status" style={{ gap: '8px', marginBottom: '12px' }}>
          <span className="small">
            <strong>等待前置模型同步完成后自动生成：</strong>
            {pendingAutoGen.title}（已就绪{' '}
            {pendingAutoGen.modelIds.filter(id => taskStage(models.find(m => m.id === id)) === 'ready').length}/
            {pendingAutoGen.modelIds.length}）
          </span>
          <div className="row" style={{ gap: '6px' }}>
            <Button className="mini-btn" onClick={() => navigate('models')}>查看同步队列</Button>
            {cancelPendingAutoGen && (
              <Button className="mini-btn" onClick={cancelPendingAutoGen}>取消自动提交</Button>
            )}
          </div>
        </div>
      )}
    </>
  );
}

export function DrawWorkflowSection({
  scene,
  params: p,
  setParams,
  set,
  runtime,
  selectedWorkflow,
  wfMeta,
  isMossBaseModel,
  isMossVariantPair,
  isVideoRefine,
  h3Route,
  h3Precision,
  h3Tier,
  h3Avail,
  galleryProjects,
  refreshProjects,
  onOpenWorkflowPicker,
  onSwitchMossVariant,
  onSwitchH3Variant,
  onInvalidateEpoch,
  setNotice,
  setError,
}) {
  const [newProjectOpen, setNewProjectOpen] = useState(false);
  const [newProjectName, setNewProjectName] = useState('');

  return (
    <section className="section">
      <div className="section-heading">
        <h2>工作流与方案</h2>
        <Button className="mini-btn" onClick={onOpenWorkflowPicker}>
          <Layers size={14} />
          切换工作流
        </Button>
      </div>

      <button type="button" className="selector-card" onClick={onOpenWorkflowPicker}>
        <div className="grow" style={{ textAlign: 'left', minWidth: 0 }}>
          <strong className="truncate" style={{ display: 'block' }}>
            {selectedWorkflow ? selectedWorkflow.name : '按生成模式自动匹配工作流'}
          </strong>
          <div className="row wrap" style={{ gap: '6px', marginTop: '6px' }}>
            {wfMeta ? (
              <>
                <span className="pill tone-info">{wfMeta.categoryLabel}</span>
                {wfMeta.badges.map(b => <span key={b} className="pill tone-muted">{b}</span>)}
              </>
            ) : isMossBaseModel ? (
              <span className="pill tone-info">
                MOSS 原生 · {{ txt2img: '文生图', img2img: '图生图', inpaint: '局部修复', hires: '高清重绘', upscale: '超分', seedvr2: 'AI 精修' }[p.mode] || p.mode}（AuraFlow + Flux2 VAE）
              </span>
            ) : (
              <span className="pill tone-muted">自动匹配 · 自由选底模与 LoRA</span>
            )}
          </div>
        </div>
        <ChevronRight size={17} className="muted" />
      </button>

      {isMossVariantPair && (
        <div className="chips" style={{ marginTop: '10px' }}>
          <button
            type="button"
            className={selectedWorkflow?.id === 'moss-base' ? 'selected' : ''}
            onClick={() => onSwitchMossVariant('moss-base')}
          >
            MOSS Base · 厚涂（Shift 5.0 / 36步）
          </button>
          <button
            type="button"
            className={selectedWorkflow?.id === 'moss-sft' ? 'selected' : ''}
            onClick={() => onSwitchMossVariant('moss-sft')}
          >
            MOSS SFT · 稳结构/分镜（Shift 3.5 / 28步）
          </button>
        </div>
      )}

      {scene === 'video' && (
        <H3VariantMatrixControls
          h3Route={h3Route}
          h3Precision={h3Precision}
          h3Tier={h3Tier}
          h3Avail={h3Avail}
          onSwitchVariant={onSwitchH3Variant}
        />
      )}

      {scene === 'refine' && (
        <div className="chips" style={{ marginTop: '12px' }}>
          <button
            type="button"
            className={isVideoRefine ? 'selected' : ''}
            onClick={() => {
              onInvalidateEpoch?.();
              const sv2 = buildSeedVR2SubmitFields(defaultSeedVR2Config('video', runtime), 'video');
              setParams(o => ({ ...defaultParams, ...o, ...sv2, mode: 'video_seedvr2', workflow: 'video-seedvr2', workflow_id: 'video-seedvr2' }));
            }}
          >
            SeedVR2 视频精修
          </button>
          <button
            type="button"
            className={!isVideoRefine ? 'selected' : ''}
            onClick={() => {
              onInvalidateEpoch?.();
              const sv2 = buildSeedVR2SubmitFields(defaultSeedVR2Config('image', runtime), 'image');
              setParams(o => ({ ...defaultParams, ...o, ...sv2, mode: 'seedvr2', workflow: 'seedvr2', workflow_id: 'seedvr2' }));
            }}
          >
            SeedVR2 单图精修
          </button>
        </div>
      )}

      {scene === 'image' && (
        <label className="mode-row" style={{ marginTop: '10px' }}>
          <span>生成模式</span>
          <select aria-label="生成模式" value={p.mode} onChange={e => { onInvalidateEpoch?.(); set('mode', e.target.value); }}>
            {[['txt2img', '基础出图'], ['img2img', '图生图'], ['inpaint', '局部修复'], ['hires', '高清重绘'], ['upscale', '单独超分'], ['custom', '自定义工作流']].map(([v, n]) => (
              <option key={v} value={v}>{n}</option>
            ))}
          </select>
        </label>
      )}

      <div className="project-select-row" style={{ marginTop: '10px' }}>
        <span>归属项目</span>
        <div className="row" style={{ gap: '6px', minWidth: 0, flex: 1 }}>
          <select aria-label="归属项目" value={p.project || ''} onChange={e => set('project', e.target.value)}>
            <option value="">未分类（默认）</option>
            {(galleryProjects?.projects || []).map(proj => (
              <option key={proj.name} value={proj.name}>
                {proj.name}（{proj.count}）
              </option>
            ))}
            {p.project && !(galleryProjects?.projects || []).some(proj => proj.name === p.project) && (
              <option value={p.project}>{p.project}</option>
            )}
          </select>
          <IconButton
            icon={Plus}
            label="新建项目"
            onClick={() => { setNewProjectOpen(v => !v); setNewProjectName(''); }}
          />
        </div>
      </div>

      {newProjectOpen && (
        <div className="input-action" style={{ marginTop: '8px' }}>
          <input
            placeholder="新项目名（自动建 Drive 文件夹）"
            aria-label="新项目名"
            value={newProjectName}
            onChange={e => setNewProjectName(e.target.value)}
          />
          <Button
            primary
            disabled={!newProjectName.trim()}
            onClick={async () => {
              try {
                const created = await post('/api/gallery/projects', { name: newProjectName.trim() });
                const name = created?.name || newProjectName.trim();
                set('project', name);
                setNewProjectOpen(false);
                setNewProjectName('');
                await refreshProjects?.();
                setNotice(`已创建项目「${name}」`);
              } catch (e) {
                setError(e.message);
              }
            }}
          >
            创建
          </Button>
        </div>
      )}
    </section>
  );
}
