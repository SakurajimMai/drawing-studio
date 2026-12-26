import React, { useState } from 'react';
import { Play, Save, Maximize2, Cpu } from 'lucide-react';
import { post } from '../../api';
import { Button, Field, Fold, ErrorBox, TaskStatus, TaskProgress, stateNames } from '../../ui';
import { baseUpscale } from '../Pickers';
import { summarizeSeedVR2Config } from '../../seedvr2Config';
import { validTasks, taskTitle, taskTypeBadge } from '../../taskData';
import { defaultParams } from '../../defaultParams';

export function DrawRightFolds({
  params: p,
  setParams,
  set,
  models,
  presets,
  workflows,
  tasks,
  errors,
  uploading,
  frozenGraph,
  isAnySeedvr2,
  isH3Video,
  isAnyVideo,
  isImageSeedvr2,
  onOpenUpscale,
  refresh,
  navigate,
  setNotice,
  setError,
}) {
  const [presetName, setPresetName] = useState('');
  const recentTasks = validTasks(tasks);

  return (
    <>
      {!isAnySeedvr2 && (!isH3Video || errors?.workflows) && (
        <Fold title="高级参数与扩展">
          {!isH3Video && (
            <>
              <Field label="VAE">
                <select disabled={frozenGraph} value={p.vae} onChange={e => set('vae', e.target.value)}>
                  <option value="">模型默认 VAE</option>
                  {models.filter(m => m.kind === 'vae').map(m => <option key={m.id} value={m.id}>{m.name}</option>)}
                </select>
              </Field>
              <Field label="ControlNet（需工作流映射）">
                <select value={p.controlnet || ''} onChange={e => set('controlnet', e.target.value)}>
                  <option value="">关闭</option>
                  {models.filter(m => m.kind === 'controlnet').map(m => <option key={m.id} value={m.id}>{m.name}</option>)}
                </select>
              </Field>
              <label className="row">
                <input type="checkbox" checked={p.face_restore} onChange={e => set('face_restore', e.target.checked)} />
                基础修脸（需工作流支持）
              </label>
            </>
          )}
          <ErrorBox error={errors?.workflows} />
        </Fold>
      )}

      {!isAnyVideo && !isImageSeedvr2 && (
        <Fold title="超分 / 高清修复">
          <Button onClick={onOpenUpscale}>
            <Maximize2 size={16} />
            配置放大 / SeedVR2 精修选项
          </Button>
          <p className="muted small">
            {p.upscale?.enabled
              ? p.upscale.mode === 'ai' && (p.upscale.workflow || 'seedvr2') === 'seedvr2'
                ? `AI 精修 (SeedVR2) · ${summarizeSeedVR2Config(p.upscale.seedvr2 || p.upscale, 'image')}`
                : `${({ fast: '快速放大', hires: '高清重绘', ai: 'AI 精修' })[p.upscale.mode] || p.upscale.mode} · ${p.upscale.scale}×`
              : '关闭 · 保留原始尺寸'}
          </p>
        </Fold>
      )}

      <Fold title="参数与 LoRA 组合预设">
        <ErrorBox error={errors?.presets} />
        <Field label="载入预设">
          <select
            disabled={!!uploading}
            defaultValue=""
            onChange={e => {
              const pr = presets.find(v => v.id === e.target.value);
              if (pr) setParams({ ...defaultParams, ...pr.params, upscale: { ...baseUpscale, ...pr.params?.upscale } });
              e.target.value = '';
            }}
          >
            <option value="">选择已保存的预设</option>
            {presets.map(pr => <option key={pr.id} value={pr.id}>{pr.name}</option>)}
          </select>
        </Field>
        <Field label="预设名称">
          <input value={presetName} onChange={e => setPresetName(e.target.value)} placeholder="例如：8s 高画质 / 常用竖图" />
        </Field>
        <Button
          disabled={!presetName.trim()}
          onClick={async () => {
            try {
              await post('/api/presets', { name: presetName, params: p });
              await refresh(['presets']);
              setPresetName('');
              setNotice('预设已保存');
            } catch (e) {
              setError(e.message);
            }
          }}
        >
          <Save size={16} />
          保存当前参数
        </Button>
      </Fold>

      <Fold title="最近任务 · 最多 3 条" memory="draw-recent">
        <ErrorBox error={errors?.tasks} />
        <div className="task-list">
          {recentTasks.slice(0, 3).map(t => {
            const badge = taskTypeBadge(t);
            return (
              <button
                className="recent-task"
                key={t.id}
                onClick={() => {
                  navigate('tasks');
                  window.dispatchEvent(new CustomEvent('studio:task', { detail: t.id }));
                }}
              >
                <span className="row grow" style={{ gap: '8px', minWidth: 0 }}>
                  <span className={`pill tone-${badge.tone}`}>{badge.label}</span>
                  <span className="truncate">{taskTitle(t, workflows, models)}</span>
                </span>
                <TaskStatus task={t} />
              </button>
            );
          })}
          {!recentTasks.length && <p className="muted small">暂无任务记录。</p>}
        </div>
        <Button onClick={() => navigate('tasks')}>查看全部任务</Button>
      </Fold>
    </>
  );
}

export default function DrawStickyFooter({
  error,
  activeTasks,
  workflows,
  models,
  runtime,
  busy,
  uploading,
  generateLabel,
  onGenerate,
  navigate,
}) {
  return (
    <div className="generate-bar">
      <ErrorBox error={error} />
      {activeTasks.length > 0 && (
        <button
          type="button"
          className="draw-active-strip"
          onClick={() => {
            navigate('tasks');
            window.dispatchEvent(new CustomEvent('studio:task', { detail: activeTasks[0].id }));
          }}
        >
          <div className="row between" style={{ gap: '8px', width: '100%', minWidth: 0 }}>
            <span className="row grow" style={{ gap: '6px', minWidth: 0 }}>
              <strong className="truncate">{taskTitle(activeTasks[0], workflows, models)}</strong>
              {activeTasks.length > 1 && <span className="pill tone-info">+{activeTasks.length - 1}</span>}
            </span>
            <TaskStatus task={activeTasks[0]} />
          </div>
          <TaskProgress task={activeTasks[0]} />
        </button>
      )}
      {runtime?.state !== 'ready' && (
        <button type="button" className="gpu-warn-pill" onClick={() => navigate('machine')}>
          <Cpu size={14} />
          <span>GPU {stateNames[runtime?.state] || '未就绪'} · 点此开机</span>
        </button>
      )}
      <Button primary onClick={onGenerate} disabled={busy || !!uploading}>
        <Play size={18} />
        {generateLabel}
      </Button>
    </div>
  );
}
