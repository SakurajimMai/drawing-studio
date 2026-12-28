import React, { useState } from 'react';
import { Sun, Moon, Monitor } from 'lucide-react';
import { post, patch } from '../api';
import { Modal, Button, Field, NumberField, Fold, ErrorBox, copyToClipboard } from '../ui';
import OAuthPanel from '../components/OAuthPanel';
import { formatBytes } from '../galleryPagination';
import AgentAccess from '../components/AgentAccess';

export default function SettingsPanel({ settings, theme, setTheme, onClose, refresh, setNotice, initialError }) {
  const [draft, setDraft] = useState({ ...settings });
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const set = (k, v) => setDraft(d => ({ ...d, [k]: v }));

  const act = async fn => {
    setBusy(true);
    setError('');
    try {
      await fn();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };

  const origin = typeof window !== 'undefined' ? window.location.origin : 'http://127.0.0.1:8000';
  const androidBridge = typeof window !== 'undefined' ? window.DrawingStudioAndroid : null;
  const androidMode = androidBridge?.getMode?.() === 'embedded' ? '内置全栈模式（手机独立运行）' : '远程服务器模式';

  return (
    <Modal title="设置" onClose={onClose} wide>
      <div className="stack">
        {androidBridge?.openServerSettings && (
          <section className="stack">
            <h3>Android 客户端</h3>
            <p className="muted small">
              当前模式：<strong>{androidMode}</strong> · 后端地址：<code>{origin}</code>
            </p>
            <div className="row wrap">
              <Button onClick={() => androidBridge.openServerSettings()}>切换运行模式 / 服务器</Button>
              {androidBridge?.getLocalAdminPassword && androidBridge.getMode?.() === 'embedded' && (
                <Button
                  onClick={async () => {
                    const pw = androidBridge.getLocalAdminPassword();
                    if (!pw) {
                      setNotice?.('暂无本机初始密码文件');
                      return;
                    }
                    try {
                      await copyToClipboard(pw);
                      setNotice?.('已复制本机初始密码');
                    } catch {
                      setNotice?.(`本机初始密码：${pw}`);
                    }
                  }}
                >
                  查看本机初始密码
                </Button>
              )}
            </div>
          </section>
        )}

        <section>
          <h3>外观</h3>
          <div className="theme-options">
            {[
              ['light', '浅色', Sun],
              ['dark', '深色', Moon],
              ['system', '跟随系统', Monitor],
            ].map(([v, n, Icon]) => (
              <button
                key={v}
                type="button"
                className={theme === v ? 'selected' : ''}
                onClick={() => {
                  setTheme(v);
                  set('theme', v);
                }}
              >
                <Icon size={20} />
                {n}
              </button>
            ))}
          </div>
        </section>

        <OAuthPanel refresh={refresh} setNotice={setNotice} />

        <section className="stack">
          <h3>Google Drive 目录</h3>
          <Field label="上传文件夹 URL">
            <input
              type="url"
              placeholder="https://drive.google.com/drive/folders/…"
              value={draft.drive_folder_url || ''}
              onChange={e => set('drive_folder_url', e.target.value)}
            />
          </Field>
          <Field label="Drive 根目录 ID">
            <input value={draft.drive_root_id || ''} onChange={e => set('drive_root_id', e.target.value)} />
          </Field>
          <label className="row between" style={{ gap: '10px', cursor: 'pointer' }}>
            <span>Drive 归档成功后自动清理本地原图（仅保留 WebP 缩略图）</span>
            <input
              type="checkbox"
              checked={draft.prune_local_after_archive ?? true}
              onChange={e => set('prune_local_after_archive', e.target.checked)}
              style={{ width: '18px', height: '18px' }}
            />
          </label>
          <div className="row wrap" style={{ gap: '8px' }}>
            <Button
              disabled={busy}
              onClick={() =>
                act(async () => {
                  const res = await post('/api/gallery/prune-local');
                  window.dispatchEvent(new Event('studio:gallery-dirty'));
                  setNotice(`已清理 ${res.pruned || 0} 个本地原图，释放 ${formatBytes(res.freed_bytes || 0)}`);
                })
              }
            >
              立即清理已归档本地原图
            </Button>
          </div>
          <p className="muted small">
            Drive 授权：{settings.drive_configured ? `已配置${settings.drive_account_email ? '（' + settings.drive_account_email + '）' : ''}` : '未配置'} · Colab 授权：{settings.colab_configured ? `已配置${settings.colab_account_email ? '（' + settings.colab_account_email + '）' : ''}` : '未配置'}
          </p>
        </section>

        <Fold title="运行与目录配置">
          <Field label="默认运行模式">
            <select value={draft.mode || 'temporary'} onChange={e => set('mode', e.target.value)}>
              <option value="temporary">临时模式</option>
              <option value="persistent">持久模式</option>
            </select>
          </Field>
          <Field label="ComfyUI 并发数" hint="推荐保持 1；G4 开 2 并发会竞争显存/带宽导致单张变慢">
            <select value={String(draft.comfy_workers ?? 1)} onChange={e => set('comfy_workers', Number(e.target.value))}>
              <option value="1">1（推荐 · 单进程全速，不抢显存）</option>
              <option value="2">2（仅 48GB+ 大显存轻量模型，重启 ComfyUI 生效）</option>
            </select>
          </Field>
          <NumberField label="临时模式空闲关机（分钟）" value={draft.idle_minutes ?? 60} onChange={v => set('idle_minutes', v)} />
          <Field label="ComfyUI 入口 URL">
            <input value={draft.comfy_url || ''} onChange={e => set('comfy_url', e.target.value)} placeholder="留空使用受保护的 /comfy/" />
          </Field>
          <Field label="Drive 子目录映射 JSON">
            <textarea
              className="code"
              value={typeof draft.drive_folders === 'string' ? draft.drive_folders : JSON.stringify(draft.drive_folders || {}, null, 2)}
              onChange={e => set('drive_folders', e.target.value)}
            />
          </Field>
        </Fold>

        <ErrorBox error={initialError} />
        <ErrorBox error={error} />

        <Button
          primary
          disabled={busy}
          onClick={() =>
            act(async () => {
              const folders = typeof draft.drive_folders === 'string' ? JSON.parse(draft.drive_folders) : draft.drive_folders;
              await patch('/api/settings', {
                theme,
                drive_folder_url: draft.drive_folder_url || '',
                drive_root_id: draft.drive_root_id || '',
                prune_local_after_archive: draft.prune_local_after_archive ?? true,
                mode: draft.mode || 'temporary',
                comfy_workers: Number(draft.comfy_workers ?? 1),
                idle_minutes: draft.idle_minutes ?? 60,
                comfy_url: draft.comfy_url || '',
                ...(folders ? { drive_folders: folders } : {}),
              });
              await refresh(['settings']);
              setNotice('设置已保存');
            })
          }
        >
          {busy ? '正在保存…' : '保存设置'}
        </Button>

        <Fold title="API 密钥与 MCP" memory="API 密钥">
          <AgentAccess title="本地 Coding Agent / API / MCP 快速接入" available={settings.mcp_available} setNotice={setNotice} />
        </Fold>

        <Fold title="管理员密码">
          <Field label="新密码">
            <input type="password" autoComplete="new-password" value={draft.password || ''} onChange={e => set('password', e.target.value)} />
          </Field>
          <Button
            disabled={busy || !draft.password}
            onClick={() =>
              act(async () => {
                await patch('/api/settings', { password: draft.password });
                set('password', '');
                setNotice('管理员密码已更新');
              })
            }
          >
            更新密码
          </Button>
        </Fold>
      </div>
    </Modal>
  );
}
