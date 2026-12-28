import React, { useState, useEffect, useCallback, useRef } from 'react';
import {
  ShieldCheck, KeyRound, ExternalLink, Copy, RefreshCw, Unplug,
  Upload, CheckCircle2, ChevronDown, X, Globe,
} from 'lucide-react';
import { IS_DEMO, api, post, remove, enc } from '../api';
import { Button, Field, ErrorBox, Status, copyWithFeedback, readFromClipboard } from '../ui';
import {
  parseGoogleClientJson,
  validateCredentialJson,
  hasGlobalOAuthClient,
  canOneClickAuthorize,
  computeFlowPollDelayMs,
  extractClipboardAuthInput,
} from '../oauthHelpers';

const PURPOSE_META = {
  colab: {
    title: 'Google Colab（算力账号）',
    subtitle: '用于按需申请与接管 GPU 运行时、查询可用机型与 CU 额度',
  },
  drive: {
    title: 'Google Drive（存储账号）',
    subtitle: '用于扫描同步模型权重，并自动归档作品原图与参数旁车（可与 Colab 不同账号）',
  },
};

function GcpQuickGuide() {
  return (
    <ol className="small muted stack" style={{ gap: '5px', margin: '6px 0 0 18px', padding: 0 }}>
      <li>
        <a href="https://console.cloud.google.com/projectcreate" target="_blank" rel="noopener noreferrer">
          1. 新建或选择一个 Google Cloud 项目
        </a>
      </li>
      <li>
        <a href="https://console.cloud.google.com/apis/library/drive.googleapis.com" target="_blank" rel="noopener noreferrer">
          2. 启用 Google Drive API（必选）
        </a>
      </li>
      <li>
        <a href="https://console.cloud.google.com/auth/audience" target="_blank" rel="noopener noreferrer">
          3. 配置 OAuth 同意屏幕（外部 External / 测试模式）
        </a>
        {' '}· 在「测试用户 / Test users」中同时加入你的 Colab 与 Drive Gmail 邮箱（防 <code>403 access_denied</code>；若 Drive 选 <code>drive.file</code> 模式可发布正式版免 7 天过期）。
      </li>
      <li>
        <a href="https://console.cloud.google.com/auth/clients/create" target="_blank" rel="noopener noreferrer">
          4. 创建 OAuth 客户端（应用类型选「桌面应用 / Desktop app」）
        </a>
        {' '}并下载 <code>client_secret_*.json</code> 导入即可（Drive 与多个 Colab 账号自动共用）。
      </li>
    </ol>
  );
}

function OneClickAuthButtons({ busy, disabled, onStart }) {
  return (
    <div className="row wrap" style={{ gap: '8px' }}>
      <Button primary onClick={() => onStart({ openWindow: true })} disabled={disabled}>
        <ExternalLink size={15} />
        {busy === 'oneclick-open' ? '正在打开授权…' : '一键打开授权登录'}
      </Button>
      <Button onClick={() => onStart({ openWindow: false })} disabled={disabled}>
        <KeyRound size={15} />
        {busy === 'oneclick-link' ? '正在生成链接…' : '生成授权链接'}
      </Button>
    </div>
  );
}

export default function OAuthPanel({ refresh, setNotice }) {
  const [statuses, setStatuses] = useState(null);
  const [loadError, setLoadError] = useState('');
  const [selectedColabAccount, setSelectedColabAccount] = useState('');
  const [switchingAccount, setSwitchingAccount] = useState(false);
  const [showAddColab, setShowAddColab] = useState(false);
  const [newColabLabel, setNewColabLabel] = useState('');
  const [newColabId, setNewColabId] = useState('');
  const [creatingAccount, setCreatingAccount] = useState(false);
  const [deletingAccountId, setDeletingAccountId] = useState('');

  // Global one-time shared OAuth client state
  const [showGlobalClientEditor, setShowGlobalClientEditor] = useState(false);
  const [showManualGlobalClient, setShowManualGlobalClient] = useState(false);
  const [globalClientId, setGlobalClientId] = useState('');
  const [globalClientSecret, setGlobalClientSecret] = useState('');
  const [globalClientBusy, setGlobalClientBusy] = useState('');
  const [globalClientError, setGlobalClientError] = useState('');
  const [manualRemoteGuide, setManualRemoteGuide] = useState(false);
  const [driveDeviceTrigger, setDriveDeviceTrigger] = useState(0);
  const globalClientFileRef = useRef(null);

  const loadStatus = useCallback(async () => {
    try {
      const data = await api('/api/oauth/status');
      setStatuses(data);
      setSelectedColabAccount(prev => {
        const list = data?.colab_accounts || [];
        if (prev && list.some(x => x.id === prev)) return prev;
        return data?.active_colab_account || list[0]?.id || 'default';
      });
      setLoadError('');
    } catch (e) {
      setLoadError(e.message);
    }
  }, []);

  useEffect(() => {
    loadStatus();
  }, [loadStatus]);

  const hasGlobalClient = hasGlobalOAuthClient(statuses);
  const globalClientPreview =
    statuses?.shared_client?.client_id_preview ||
    statuses?.drive?.client_id_preview ||
    statuses?.colab?.client_id_preview ||
    '';

  const handleGlobalClientFile = async e => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    setGlobalClientBusy('upload');
    setGlobalClientError('');
    try {
      const rawText = await file.text();
      const parsed = parseGoogleClientJson(rawText);
      await post('/api/oauth/client', { client_json: rawText });
      setShowGlobalClientEditor(false);
      setShowManualGlobalClient(false);
      setGlobalClientId('');
      setGlobalClientSecret('');
      const kindLabel = parsed.kind === 'installed' ? '桌面应用' : parsed.kind === 'web' ? 'Web 应用' : '客户端';
      setNotice?.(`已导入全局 ${kindLabel} 配置，Drive 与 Colab 现可一键授权登录`);
      await loadStatus();
    } catch (err) {
      setGlobalClientError(err.message);
    } finally {
      setGlobalClientBusy('');
    }
  };

  const saveManualGlobalClient = async e => {
    e?.preventDefault?.();
    if (!globalClientId.trim()) {
      setGlobalClientError('请填写 Google OAuth Client ID');
      return;
    }
    setGlobalClientBusy('save');
    setGlobalClientError('');
    try {
      await post('/api/oauth/client', {
        client_id: globalClientId.trim(),
        ...(globalClientSecret.trim() ? { client_secret: globalClientSecret.trim() } : {}),
      });
      setShowGlobalClientEditor(false);
      setShowManualGlobalClient(false);
      setGlobalClientId('');
      setGlobalClientSecret('');
      setNotice?.('全局 OAuth 客户端已保存，Drive 与 Colab 现可一键授权登录');
      await loadStatus();
    } catch (err) {
      setGlobalClientError(err.message);
    } finally {
      setGlobalClientBusy('');
    }
  };

  const colabAccounts =
    statuses?.colab_accounts ||
    (statuses?.colab ? [{ id: 'default', label: '主账号 (default)', active: true, ...statuses.colab }] : []);
  const activeColabAccountId = statuses?.active_colab_account || 'default';
  const currentColabInfo = colabAccounts.find(x => x.id === selectedColabAccount) || statuses?.colab || null;

  const activateColabAccount = async accountId => {
    setSwitchingAccount(true);
    setLoadError('');
    try {
      await post('/api/oauth/colab/active', { account_id: accountId });
      setNotice?.(`已切换当前 Colab 算力账号为 ${accountId}`);
      await loadStatus();
      await refresh(['settings', 'runtime']);
      window.dispatchEvent(new Event('studio:refresh'));
    } catch (e) {
      setLoadError(e.message);
    } finally {
      setSwitchingAccount(false);
    }
  };

  const createColabAccount = async e => {
    e.preventDefault();
    setCreatingAccount(true);
    setLoadError('');
    try {
      const payload = {};
      if (newColabLabel.trim()) payload.label = newColabLabel.trim();
      if (newColabId.trim()) payload.account_id = newColabId.trim();
      const res = await post('/api/oauth/colab/accounts', payload);
      const createdId = res?.account?.id || '';
      if (createdId) setSelectedColabAccount(createdId);
      setShowAddColab(false);
      setNewColabLabel('');
      setNewColabId('');
      setNotice?.(`已创建 Colab 算力槽位 ${createdId || '新账号'}`);
      await loadStatus();
      await refresh(['settings', 'runtime']);
      window.dispatchEvent(new Event('studio:refresh'));
    } catch (err) {
      setLoadError(err.message);
    } finally {
      setCreatingAccount(false);
    }
  };

  const deleteColabAccount = async accountId => {
    if (!accountId || accountId === 'default') return;
    const label = colabAccounts.find(x => x.id === accountId)?.label || accountId;
    if (!confirm(`确定删除 Colab 账号槽位「${label}」并清除对应本地凭据吗？`)) return;
    setDeletingAccountId(accountId);
    setLoadError('');
    try {
      const res = await remove('/api/oauth/colab/accounts/' + enc(accountId));
      setSelectedColabAccount(res?.active_colab_account || 'default');
      setNotice?.(`已删除 Colab 账号槽位 ${accountId}`);
      await loadStatus();
      await refresh(['settings', 'runtime']);
      window.dispatchEvent(new Event('studio:refresh'));
    } catch (err) {
      setLoadError(err.message);
    } finally {
      setDeletingAccountId('');
    }
  };

  const showSetupBanner = (statuses !== null && !hasGlobalClient) || showGlobalClientEditor;
  const browserHost = typeof window !== 'undefined' ? window.location.hostname : 'localhost';
  const browserIsRemote =
    typeof window !== 'undefined' &&
    (!['localhost', '127.0.0.1', '[::1]', '::1', ''].includes(String(browserHost).toLowerCase()) ||
      new URLSearchParams(window.location.search).get('remote_oauth') === '1');
  const deploymentHint = statuses?.deployment_hint || null;
  const isRemoteHost = browserIsRemote || Boolean(deploymentHint?.is_remote_host);
  const showRemoteSmartGuide = isRemoteHost || manualRemoteGuide;
  const remoteHostLabel =
    deploymentHint?.host ||
    (typeof window !== 'undefined' ? window.location.host : '') ||
    '远程访问节点';

  return (
    <section className="stack">
      <div className="row between wrap" style={{ gap: '8px' }}>
        <div>
          <div className="row wrap" style={{ gap: '8px' }}>
            <h3>账号授权（Google Colab / Google Drive）</h3>
            {hasGlobalClient && (
              <button
                type="button"
                className={`oauth-client-pill ${showGlobalClientEditor ? 'active' : ''}`}
                onClick={() => setShowGlobalClientEditor(v => !v)}
                title={globalClientPreview ? `当前共用客户端：${globalClientPreview}` : '点击更换全局 OAuth 客户端'}
              >
                <CheckCircle2 size={13} />
                <span>全局客户端已就绪 · {showGlobalClientEditor ? '收起' : '更换客户端'}</span>
              </button>
            )}
          </div>
          <p className="muted small">
            直接点击授权链接，在浏览器点「允许」即可自动完成登录。Colab 支持主账号与多账号槽位按需切换，Drive 可使用独立存储账号。
          </p>
        </div>
        <div className="row wrap" style={{ gap: '8px' }}>
          {!isRemoteHost && (
            <Button className="mini-btn" onClick={() => setManualRemoteGuide(v => !v)}>
              <Globe size={13} />
              {manualRemoteGuide ? '收起远程引导' : '远程访问引导'}
            </Button>
          )}
          <Button className="mini-btn" onClick={() => setShowAddColab(v => !v)}>
            {showAddColab ? '收起新增' : '+ 新增 Colab 账号'}
          </Button>
          {selectedColabAccount && selectedColabAccount !== 'default' && (
            <Button
              className="mini-btn"
              disabled={deletingAccountId === selectedColabAccount}
              onClick={() => deleteColabAccount(selectedColabAccount)}
            >
              {deletingAccountId === selectedColabAccount ? '删除中…' : `删除槽位 (${selectedColabAccount})`}
            </Button>
          )}
          <Button className="mini-btn" onClick={loadStatus}>
            <RefreshCw size={13} />
            刷新状态
          </Button>
        </div>
      </div>

      {showRemoteSmartGuide && (
        <div className="oauth-remote-smart-guide" role="region" aria-label="当前为远程访问环境 · 智能授权引导">
          <div className="oauth-remote-guide-head">
            <div className="oauth-remote-guide-title">
              <Globe size={16} />
              <span>当前为远程访问环境 · 智能授权引导</span>
            </div>
            <span className="pill tone-info">{remoteHostLabel}</span>
          </div>
          <p className="muted small">
            检测到你正通过远程 IP / 云主机访问工作台（非服务端本机浏览器）。无需额外配置反向代理域名，按以下两种零门槛路径即可丝滑完成绑定：
          </p>
          <div className="oauth-remote-paths">
            <div className="oauth-remote-path-card">
              <div className="oauth-remote-path-head">
                <strong className="small">Google Drive（drive.file 隔离模式）</strong>
                <span className="pill tone-ok">推荐 · 免回调</span>
              </div>
              <p className="muted small">
                采用 Google 官方设备验证码机制，完全不依赖 <code>127.0.0.1</code> 回调跳转，支持电脑或手机跨屏输入验证码直接完成授权，且 GCP 可切正式版长期免过期。
              </p>
              <div className="row wrap" style={{ gap: '8px', marginTop: 'auto' }}>
                <Button
                  primary
                  className="mini-btn"
                  disabled={!hasGlobalClient}
                  onClick={() => {
                    if (!hasGlobalClient) {
                      setShowGlobalClientEditor(true);
                      return;
                    }
                    setDriveDeviceTrigger(n => n + 1);
                  }}
                >
                  <KeyRound size={13} />
                  开始设备码授权
                </Button>
              </div>
            </div>

            <div className="oauth-remote-path-card">
              <div className="oauth-remote-path-head">
                <strong className="small">Colab 算力 / 完整云盘（installed 桌面客户端）</strong>
                <span className="pill tone-info">2 步粘贴即成</span>
              </div>
              <ol className="oauth-remote-steps">
                <li>
                  <span className="oauth-step-num">1</span>
                  <span>
                    点击下方「一键打开授权登录」完成 Google 授权 → 浏览器跳到 <code>127.0.0.1</code> 显示<strong>无法访问属正常现象</strong>（授权码已在地址栏内）。
                  </span>
                </li>
                <li>
                  <span className="oauth-step-num">2</span>
                  <span>
                    复制浏览器地址栏整段 <code>http://127.0.0.1...</code> 链接，粘贴到下方自动展开的回调框（或点「从剪贴板一键读取并完成绑定」）即可完成绑定。
                  </span>
                </li>
              </ol>
            </div>
          </div>
        </div>
      )}

      <input
        ref={globalClientFileRef}
        type="file"
        accept=".json,application/json"
        hidden
        onChange={handleGlobalClientFile}
      />

      {showSetupBanner && (
        <div className="oauth-global-banner">
          <div className="row between wrap" style={{ gap: '8px', alignItems: 'flex-start' }}>
            <div className="stack" style={{ gap: '4px', flex: '1 1 260px' }}>
              <strong>
                首次准备：导入一次 <code>client_secret.json</code>（Drive 与 Colab 自动共用，仅需一次）
              </strong>
              <p className="muted small">
                导入后，下方 Google Drive 与所有 Colab 算力槽位都会直接生成一键授权链接，无需再手动配置 Client ID 或复制回调地址。
              </p>
            </div>
            {hasGlobalClient && (
              <Button className="mini-btn" onClick={() => setShowGlobalClientEditor(false)}>
                <X size={13} />
                收起
              </Button>
            )}
          </div>

          <ErrorBox error={globalClientError} />

          <div className="row wrap" style={{ gap: '8px' }}>
            <Button
              primary
              disabled={!!globalClientBusy}
              onClick={() => globalClientFileRef.current?.click()}
            >
              <Upload size={15} />
              {globalClientBusy === 'upload' ? '正在导入…' : '上传 client_secret.json'}
            </Button>
            <Button
              onClick={() => setShowManualGlobalClient(v => !v)}
              disabled={!!globalClientBusy}
            >
              <span>手动填写 Client ID 或查看 1 分钟获取指引</span>
              <ChevronDown
                size={14}
                style={{
                  transform: showManualGlobalClient ? 'rotate(180deg)' : 'none',
                  transition: 'transform .15s ease',
                }}
              />
            </Button>
          </div>

          {showManualGlobalClient && (
            <form className="oauth-step-box stack" style={{ gap: '10px' }} onSubmit={saveManualGlobalClient}>
              <div>
                <strong className="small">1 分钟获取 Google Cloud 桌面应用客户端（免费，仅需一次）：</strong>
                <GcpQuickGuide />
              </div>
              <div className="grid-two">
                <Field label="Google OAuth Client ID">
                  <input
                    value={globalClientId}
                    onChange={e => setGlobalClientId(e.target.value)}
                    placeholder={globalClientPreview ? `已配置（${globalClientPreview}）` : '123456-abc.apps.googleusercontent.com'}
                  />
                </Field>
                <Field label="Client Secret（可选）">
                  <input
                    type="password"
                    autoComplete="off"
                    value={globalClientSecret}
                    onChange={e => setGlobalClientSecret(e.target.value)}
                    placeholder="GOCSPX-...（无密钥 PKCE 可留空）"
                  />
                </Field>
              </div>
              <div className="row wrap" style={{ gap: '8px' }}>
                <Button primary type="submit" disabled={!!globalClientBusy || !globalClientId.trim()}>
                  <ShieldCheck size={15} />
                  {globalClientBusy === 'save' ? '正在保存…' : '保存全局客户端'}
                </Button>
              </div>
            </form>
          )}
        </div>
      )}

      {showAddColab && (
        <form className="oauth-add-form" onSubmit={createColabAccount}>
          <div className="row wrap" style={{ gap: '8px', alignItems: 'flex-end' }}>
            <label className="stack" style={{ flex: '1 1 180px', gap: '4px' }}>
              <small className="muted">账号备注名（可选）</small>
              <input
                type="text"
                placeholder="例如：备用 Colab Pro / 副号"
                value={newColabLabel}
                onChange={e => setNewColabLabel(e.target.value)}
                disabled={creatingAccount}
              />
            </label>
            <label className="stack" style={{ flex: '1 1 160px', gap: '4px' }}>
              <small className="muted">槽位 ID（可选，自动生成 account2…）</small>
              <input
                type="text"
                placeholder="如 work2（字母/数字/-/_）"
                value={newColabId}
                onChange={e => setNewColabId(e.target.value)}
                disabled={creatingAccount}
              />
            </label>
            <Button primary type="submit" disabled={creatingAccount}>
              {creatingAccount ? '创建中…' : '确认添加槽位'}
            </Button>
          </div>
        </form>
      )}

      <ErrorBox error={loadError} retry={loadStatus} />

      <div className="oauth-grid">
        <OAuthAccountCard
          key={`colab-${selectedColabAccount || 'default'}`}
          purpose="colab"
          meta={PURPOSE_META.colab}
          info={currentColabInfo}
          deploymentHint={deploymentHint}
          remoteHostOverride={showRemoteSmartGuide}
          hasGlobalClient={hasGlobalClient}
          onRequestGlobalClient={() => {
            setShowGlobalClientEditor(true);
            globalClientFileRef.current?.click();
          }}
          accountId={selectedColabAccount || activeColabAccountId}
          colabAccounts={colabAccounts}
          activeColabAccountId={activeColabAccountId}
          onSelectColabAccount={setSelectedColabAccount}
          onActivateColabAccount={activateColabAccount}
          switchingAccount={switchingAccount}
          onReload={async () => {
            await loadStatus();
            await refresh(['settings', 'runtime']);
          }}
          setNotice={setNotice}
        />
        <OAuthAccountCard
          key="drive"
          purpose="drive"
          meta={PURPOSE_META.drive}
          info={statuses?.drive || null}
          deploymentHint={deploymentHint}
          remoteHostOverride={showRemoteSmartGuide}
          externalDeviceTrigger={driveDeviceTrigger}
          hasGlobalClient={hasGlobalClient}
          onRequestGlobalClient={() => {
            setShowGlobalClientEditor(true);
            globalClientFileRef.current?.click();
          }}
          onReload={async () => {
            await loadStatus();
            await refresh(['settings', 'runtime']);
          }}
          setNotice={setNotice}
        />
      </div>
    </section>
  );
}

function OAuthAccountCard({
  purpose,
  meta,
  info,
  deploymentHint = null,
  remoteHostOverride = false,
  externalDeviceTrigger = 0,
  hasGlobalClient = false,
  onRequestGlobalClient,
  accountId,
  colabAccounts = [],
  activeColabAccountId = 'default',
  onSelectColabAccount,
  onActivateColabAccount,
  switchingAccount = false,
  onReload,
  setNotice,
}) {
  const [scopeMode, setScopeMode] = useState('full');
  const [showReauth, setShowReauth] = useState(false);
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [clientId, setClientId] = useState('');
  const [clientSecret, setClientSecret] = useState('');
  const [redirectUri, setRedirectUri] = useState('');
  const [flow, setFlow] = useState(null);
  const [remoteFallbackOpen, setRemoteFallbackOpen] = useState(false);
  const [codeOrUrl, setCodeOrUrl] = useState('');
  const [credJson, setCredJson] = useState('');
  const [verifyImport, setVerifyImport] = useState(true);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [probeMsg, setProbeMsg] = useState('');

  const clientFileRef = useRef(null);
  const credFileRef = useRef(null);
  const pasteInputRef = useRef(null);
  const popupRef = useRef(null);
  const redirectInitRef = useRef('');
  const flowIdRef = useRef('');
  const pollingInFlightRef = useRef(false);
  const completedFlowIdRef = useRef('');
  const onReloadRef = useRef(onReload);
  onReloadRef.current = onReload;
  const setNoticeRef = useRef(setNotice);
  setNoticeRef.current = setNotice;

  flowIdRef.current = flow?.flow_id || '';

  useEffect(() => {
    const scopeKey = `${purpose}:${accountId || ''}`;
    if (redirectInitRef.current !== scopeKey && info?.default_manual_redirect_uri) {
      redirectInitRef.current = scopeKey;
      setRedirectUri(prev => prev || info.default_manual_redirect_uri);
    }
  }, [purpose, accountId, info?.default_manual_redirect_uri]);

  const closePopupIfOpen = useCallback(() => {
    if (popupRef.current && !popupRef.current.closed) {
      try {
        popupRef.current.close();
      } catch {}
    }
    popupRef.current = null;
  }, []);

  const finishFlowSuccess = useCallback(async (fid, accountEmail) => {
    if (fid) completedFlowIdRef.current = fid;
    closePopupIfOpen();
    setFlow(null);
    setShowReauth(false);
    setCodeOrUrl('');
    setError('');
    const suffix = accountEmail ? `（${accountEmail}）` : '';
    setProbeMsg(`授权成功${suffix}`);
    setNoticeRef.current?.(`${purpose.toUpperCase()} 授权成功${suffix}`);
    await onReloadRef.current?.();
  }, [closePopupIfOpen, purpose]);

  useEffect(() => {
    const onMsg = async event => {
      if (typeof window !== 'undefined' && event.origin !== window.location.origin) return;
      if (!popupRef.current || event.source !== popupRef.current) return;
      const msg = event.data;
      if (!msg || msg.type !== 'studio:oauth-complete' || msg.purpose !== purpose) return;
      if (purpose === 'colab' && msg.account_id && accountId && msg.account_id !== accountId) return;
      const currentFid = flowIdRef.current;
      if (currentFid && completedFlowIdRef.current === currentFid) return;
      popupRef.current = null;
      if (msg.ok) {
        await finishFlowSuccess(currentFid || 'popup', msg.account_email);
      } else {
        setFlow(null);
        setError(msg.error || 'Google 回调授权未完成');
      }
    };
    window.addEventListener('message', onMsg);
    return () => window.removeEventListener('message', onMsg);
  }, [purpose, accountId, finishFlowSuccess]);

  // Automatic login polling + immediate poll on window focus & visibilitychange
  useEffect(() => {
    const activeFlowId = flow?.flow_id;
    if (!activeFlowId) return undefined;
    let cancelled = false;

    const pollOnce = async () => {
      if (cancelled || pollingInFlightRef.current || completedFlowIdRef.current === activeFlowId) return;
      pollingInFlightRef.current = true;
      try {
        const res = await api(`/api/oauth/flows/${enc(activeFlowId)}`);
        if (cancelled || flowIdRef.current !== activeFlowId || completedFlowIdRef.current === activeFlowId) return;
        if (res?.status === 'completed') {
          await finishFlowSuccess(activeFlowId, res.account_email);
        } else if (res?.status === 'error') {
          completedFlowIdRef.current = activeFlowId;
          closePopupIfOpen();
          setFlow(null);
          setError(res.error || 'Google 授权未完成，请重试');
        } else if (res?.status === 'expired') {
          completedFlowIdRef.current = activeFlowId;
          closePopupIfOpen();
          setFlow(null);
          setError('授权链接已过期，请重新点击生成授权链接');
        }
      } catch {
        // Ignore transient poll errors while user switches tabs/networks
      } finally {
        pollingInFlightRef.current = false;
      }
    };

    const delayMs = computeFlowPollDelayMs(flow);
    const intervalId = delayMs > 0 ? setInterval(pollOnce, delayMs) : null;
    const onFocus = () => {
      pollOnce();
    };
    const onVisibility = () => {
      if (typeof document !== 'undefined' && document.visibilityState === 'visible') {
        pollOnce();
      }
    };

    window.addEventListener('focus', onFocus);
    document.addEventListener('visibilitychange', onVisibility);
    return () => {
      cancelled = true;
      if (intervalId) clearInterval(intervalId);
      window.removeEventListener('focus', onFocus);
      document.removeEventListener('visibilitychange', onVisibility);
    };
  }, [flow?.flow_id, flow?.flow_mode, flow?.interval, finishFlowSuccess, closePopupIfOpen]);

  const copyOAuthValue = (text, successMsg) =>
    copyWithFeedback(text, {
      setNotice,
      setError,
      successMsg,
      fallbackMsg: '剪贴板写入失败，请直接点击链接框全选复制',
    });

  const selectElementText = el => {
    try {
      if (typeof window === 'undefined' || !window.getSelection || !document.createRange) return;
      const range = document.createRange();
      range.selectNodeContents(el);
      const sel = window.getSelection();
      sel.removeAllRanges();
      sel.addRange(range);
    } catch {}
  };

  const handleClientFile = async e => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    try {
      const rawText = await file.text();
      const parsed = parseGoogleClientJson(rawText);
      setClientId(parsed.client_id);
      if (parsed.client_secret) setClientSecret(parsed.client_secret);
      if (parsed.redirect_uri) setRedirectUri(parsed.redirect_uri);
      setError('');
      await post('/api/oauth/client', { client_json: rawText });
      setNotice?.(`已读取并保存客户端配置（${parsed.kind === 'installed' ? '桌面应用' : parsed.kind === 'web' ? 'Web 应用' : 'JSON'}）`);
      await onReload();
    } catch (err) {
      setError(err.message);
    }
  };

  const handleCredFile = async e => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    try {
      setCredJson(await file.text());
      setError('');
    } catch (err) {
      setError(err.message);
    }
  };

  const isColab = purpose === 'colab';
  const isDrive = purpose === 'drive';
  const accountParam = isColab && accountId ? { account_id: accountId } : {};
  const accountQuery = isColab && accountId ? `?account_id=${enc(accountId)}` : '';
  const clientOverrides = {
    ...(clientId.trim() ? { client_id: clientId.trim() } : {}),
    ...(clientSecret.trim() ? { client_secret: clientSecret.trim() } : {}),
  };

  const cancelFlow = () => {
    if (flow?.flow_id) completedFlowIdRef.current = flow.flow_id;
    closePopupIfOpen();
    setFlow(null);
    setCodeOrUrl('');
  };

  const remoteBrowser =
    Boolean(remoteHostOverride) ||
    Boolean(deploymentHint?.is_remote_host) ||
    (typeof window !== 'undefined' &&
      (!['localhost', '127.0.0.1', '[::1]', '::1', ''].includes(
        String(window.location.hostname || '').toLowerCase(),
      ) ||
        new URLSearchParams(window.location.search).get('remote_oauth') === '1'));

  const canAutoReadClipboard =
    typeof window !== 'undefined' &&
    Boolean(window.isSecureContext) &&
    typeof navigator !== 'undefined' &&
    typeof navigator.clipboard?.readText === 'function';

  useEffect(() => {
    if (
      flow?.flow_id &&
      flow.flow_mode !== 'device' &&
      remoteBrowser &&
      (flow.flow_mode === 'loopback' || flow.flow_mode === 'manual')
    ) {
      const frame = requestAnimationFrame(() => {
        pasteInputRef.current?.focus?.({ preventScroll: true });
      });
      return () => cancelAnimationFrame(frame);
    }
    return undefined;
  }, [flow?.flow_id, flow?.flow_mode, remoteBrowser]);
  const launchFlow = async ({
    flowMode,
    busyKey,
    openWindow = false,
    popupFeatures = '',
    driveScope = scopeMode,
    extraPayload = {},
  }) => {
    setBusy(busyKey);
    setError('');
    setProbeMsg('');
    let popup = null;
    if (openWindow && !IS_DEMO && typeof window !== 'undefined') {
      try {
        popup = popupFeatures
          ? window.open('about:blank', `studio-oauth-${purpose}`, popupFeatures)
          : window.open('about:blank', `studio-oauth-${purpose}`);
      } catch {}
    }
    popupRef.current = popup;
    try {
      const res = await post(`/api/oauth/${enc(purpose)}/start`, {
        flow_mode: flowMode,
        ...(isDrive ? { scope_mode: driveScope } : {}),
        ...accountParam,
        ...clientOverrides,
        ...extraPayload,
      });
      completedFlowIdRef.current = '';
      setRemoteFallbackOpen(res?.flow_mode === 'manual' || (remoteBrowser && res?.flow_mode === 'loopback'));
      setFlow(res);
      setCodeOrUrl('');
      if (popup && !popup.closed) {
        popup.location.href = res.auth_url;
      } else if (openWindow && flowMode === 'auto' && IS_DEMO) {
        setNotice?.('Demo 模式：已生成授权会话，正在模拟自动完成登录…');
      }
    } catch (e) {
      popupRef.current = null;
      if (popup && !popup.closed) {
        try {
          popup.close();
        } catch {}
      }
      setError(e.message);
    } finally {
      setBusy('');
    }
  };

  const startOneClick = ({ openWindow = true } = {}) =>
    launchFlow({ flowMode: 'auto', busyKey: openWindow ? 'oneclick-open' : 'oneclick-link', openWindow });

  const startDeviceFlow = () => {
    setScopeMode('drive_file');
    return launchFlow({ flowMode: 'device', busyKey: 'device', driveScope: 'drive_file' });
  };

  const lastDeviceTriggerRef = useRef(externalDeviceTrigger);
  useEffect(() => {
    if (isDrive && externalDeviceTrigger > lastDeviceTriggerRef.current) {
      lastDeviceTriggerRef.current = externalDeviceTrigger;
      setShowReauth(true);
      startDeviceFlow();
    }
  }, [isDrive, externalDeviceTrigger]);

  const startManual = () =>
    launchFlow({
      flowMode: 'manual',
      busyKey: 'start',
      extraPayload: redirectUri.trim() ? { redirect_uri: redirectUri.trim() } : {},
    });

  const startWebPopup = () =>
    launchFlow({ flowMode: 'web_callback', busyKey: 'popup', openWindow: true, popupFeatures: 'width=540,height=720' });

  const exchangeManual = async rawInput => {
    const targetVal = String(typeof rawInput === 'string' ? rawInput : codeOrUrl).trim();
    if (!targetVal) {
      setError('请粘贴跳转后的完整 URL 或授权码 code');
      return;
    }
    setBusy('exchange');
    setError('');
    try {
      const activeFid = flow?.flow_id;
      const res = await post(`/api/oauth/${enc(purpose)}/exchange`, {
        flow_id: activeFid,
        code_or_url: targetVal,
      });
      await finishFlowSuccess(activeFid || 'manual', res.account_email);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy('');
    }
  };

  const readClipboardAndExchange = async () => {
    setError('');
    let clipText = '';
    try {
      if (typeof navigator !== 'undefined' && navigator.clipboard?.readText) {
        clipText = await navigator.clipboard.readText();
      } else {
        clipText = await readFromClipboard();
      }
    } catch (err) {
      const msg =
        err?.code === 'clipboard_unavailable'
          ? '当前浏览器环境不支持自动读取剪贴板，请在下方输入框直接粘贴回调链接'
          : '剪贴板读取权限被拒绝，请在下方输入框按 Ctrl+V（或手机长按）粘贴回调地址';
      setError(msg);
      setNotice?.(msg);
      pasteInputRef.current?.focus();
      return;
    }
    const parsed = extractClipboardAuthInput(clipText);
    if (!parsed.ok) {
      setError(parsed.reason);
      setNotice?.(parsed.reason);
      pasteInputRef.current?.focus();
      return;
    }
    setCodeOrUrl(parsed.value);
    await exchangeManual(parsed.value);
  };

  const importCred = async () => {
    setBusy('import');
    setError('');
    try {
      const parsed = validateCredentialJson(credJson);
      const res = await post(`/api/oauth/${enc(purpose)}/import`, {
        credential_json: parsed,
        verify: verifyImport,
        ...accountParam,
      });
      setCredJson('');
      setProbeMsg(`凭据已导入${res.account_email ? `（${res.account_email}）` : ''}`);
      setNotice?.(`${purpose.toUpperCase()}${isColab && accountId ? ` (${accountId})` : ''} 凭据已导入并保存`);
      await onReload();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy('');
    }
  };

  const testConn = async () => {
    setBusy('test');
    setError('');
    setProbeMsg('');
    try {
      const res = await post(`/api/oauth/${enc(purpose)}/test${accountQuery}`);
      setProbeMsg(res.message || '连通性测试通过');
      await onReload();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy('');
    }
  };

  const disconnect = async () => {
    if (!confirm(`确定解绑 ${meta.title}${isColab && accountId ? `（${accountId}）` : ''}？这将删除服务端保存的 ${info?.path_hint || purpose + '.json'} 凭据文件。`)) return;
    setBusy('disconnect');
    setError('');
    setProbeMsg('');
    try {
      await remove(`/api/oauth/${enc(purpose)}${accountQuery}`);
      setFlow(null);
      setShowReauth(false);
      setNotice?.(`已解绑 ${purpose.toUpperCase()}${isColab && accountId ? ` (${accountId})` : ''}`);
      await onReload();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy('');
    }
  };

  const configured = !!info?.configured;
  const canOneClick = canOneClickAuthorize(info, hasGlobalClient) || Boolean(clientId.trim());
  const webCallbackUrl = info?.callback_url?.startsWith('http')
    ? info.callback_url
    : `${typeof window !== 'undefined' ? window.location.origin : ''}/api/oauth/${purpose}/callback`;
  const verifyUrl = flow?.verification_url || flow?.auth_url || '';

  return (
    <article className="oauth-card">
      <div className="row between wrap" style={{ gap: '8px' }}>
        <div className="grow" style={{ minWidth: 0 }}>
          <strong>{meta.title}</strong>
          <p className="muted small">{meta.subtitle}</p>
        </div>
        <Status state={configured ? 'ready' : 'off'} label={configured ? '已授权' : '未授权'} />
      </div>

      {isColab && colabAccounts.length > 0 && (
        <div className="stack" style={{ gap: '6px' }}>
          <div className="oauth-tabs" role="tablist" aria-label="Colab 算力账号槽位">
            {colabAccounts.map(acc => {
              const isSelected = acc.id === accountId;
              const isActive = acc.id === activeColabAccountId;
              return (
                <button
                  key={acc.id}
                  type="button"
                  role="tab"
                  aria-selected={isSelected}
                  className={isSelected ? 'selected' : ''}
                  onClick={() => {
                    onSelectColabAccount?.(acc.id);
                    setError('');
                    setProbeMsg('');
                    setFlow(null);
                  }}
                >
                  {acc.label || acc.id}
                  {isActive ? ' · 当前使用' : ''}
                  {acc.configured ? ' ✓' : ' (未绑定)'}
                </button>
              );
            })}
          </div>
          {accountId && accountId !== activeColabAccountId && (
            <div className="row between wrap" style={{ gap: '8px' }}>
              <small className="muted">
                当前正在查看槽位 <code>{accountId}</code>（未设为默认开机账号）
              </small>
              <Button
                className="mini-btn"
                disabled={switchingAccount || !configured}
                onClick={() => onActivateColabAccount?.(accountId)}
              >
                {switchingAccount ? '切换中…' : `设为当前算力账号 (${accountId})`}
              </Button>
            </div>
          )}
        </div>
      )}

      <div className="oauth-meta">
        {isColab && accountId && <span>槽位：{info?.label || accountId}</span>}
        {info?.account_email && (
          <span>
            账号：<strong>{info.account_email}</strong>
          </span>
        )}
        {isDrive && scopeMode === 'drive_file' && (
          <span className="pill tone-info">仅应用文件 (drive.file)</span>
        )}
        <span>凭据：{info?.path_hint || `${purpose}.json`}</span>
      </div>

      {probeMsg && (
        <div className="oauth-ok-banner" role="status">
          <CheckCircle2 size={15} />
          <span>{probeMsg}</span>
        </div>
      )}
      <ErrorBox error={error} />

      {isDrive && remoteBrowser && !flow && (!configured || showReauth) && (
        <div className="row between wrap" style={{ gap: '8px' }}>
          <span className="muted small">
            远程环境推荐：可直接启动免回调设备码授权（<code>drive.file</code> 模式），无需粘贴 127.0.0.1 地址。
          </span>
          <div className="row wrap" style={{ gap: '6px' }}>
            <Button primary className="mini-btn" onClick={startDeviceFlow} disabled={!!busy || !canOneClick}>
              <KeyRound size={13} />
              {busy === 'device' ? '获取设备码中…' : '开始设备码授权'}
            </Button>
            <Button className="mini-btn" onClick={() => setShowAdvanced(true)} disabled={!!busy}>
              高级设置
            </Button>
          </div>
        </div>
      )}
      {!configured ? (
        canOneClick ? (
          !flow && <OneClickAuthButtons busy={busy} disabled={!!busy} onStart={startOneClick} />
        ) : (
          <div className="row wrap" style={{ gap: '8px' }}>
            <Button primary onClick={onRequestGlobalClient} disabled={!!busy}>
              <Upload size={15} />
              先导入一次 client_secret.json
            </Button>
          </div>
        )
      ) : (
        <div className="stack" style={{ gap: '8px' }}>
          <div className="row wrap" style={{ gap: '8px' }}>
            <Button
              onClick={() => {
                if (flow) {
                  cancelFlow();
                  setShowReauth(false);
                } else {
                  setShowReauth(v => !v);
                }
              }}
              disabled={!!busy}
            >
              <KeyRound size={15} />
              {flow || showReauth ? '收起换号' : '重新授权 / 换号'}
            </Button>
            <Button onClick={testConn} disabled={!!busy}>
              <ShieldCheck size={15} />
              {busy === 'test' ? '测试中…' : '测试连通性'}
            </Button>
            <Button onClick={disconnect} disabled={!!busy}>
              <Unplug size={15} />
              解绑
            </Button>
          </div>

          {showReauth && !flow && (
            <div className="oauth-reauth-bar">
              <small className="muted">点击直接打开新授权窗口，或生成链接复制到任意浏览器登录新账号：</small>
              <OneClickAuthButtons busy={busy} disabled={!!busy || !canOneClick} onStart={startOneClick} />
            </div>
          )}
        </div>
      )}

      {flow && (() => {
        const isDevice = flow.flow_mode === 'device';
        const targetUrl = isDevice ? verifyUrl : flow.auth_url;
        return (
          <div className="oauth-active-flow" role="region" aria-label={`${meta.title} 授权链接`}>
            <div className="row between wrap" style={{ gap: '8px' }}>
              <div className="row wrap" style={{ gap: '6px' }}>
                <strong className="small">
                  {isDevice ? '免回调设备码授权链接' : '直接点击或复制下方授权链接完成登录'}
                </strong>
                {!isDevice && flow.loopback_listening && (
                  <span className="pill tone-ok">自动回调就绪</span>
                )}
              </div>
              <Button className="mini-btn" onClick={cancelFlow} disabled={!!busy}>
                取消
              </Button>
            </div>

            {isDevice && flow.user_code && (
              <div className="oauth-device-code-box">
                <div className="stack" style={{ gap: '2px' }}>
                  <small className="muted">Google 设备授权验证码</small>
                  <code className="oauth-device-code">{flow.user_code}</code>
                </div>
                <Button
                  className="mini-btn"
                  onClick={() => copyOAuthValue(flow.user_code, '设备验证码已复制')}
                >
                  <Copy size={13} />
                  复制验证码
                </Button>
              </div>
            )}

            <div className="row wrap" style={{ gap: '8px' }}>
              <a
                className="primary oauth-open-link"
                href={targetUrl}
                target="_blank"
                rel="noreferrer"
              >
                <ExternalLink size={15} />
                打开 Google 授权页
              </a>
              <Button onClick={() => copyOAuthValue(targetUrl, isDevice ? '授权验证页链接已复制' : '授权链接已复制')}>
                <Copy size={14} />
                {isDevice ? '复制链接' : '复制授权链接'}
              </Button>
            </div>

            <code
              className="oauth-url-box"
              onClick={e => selectElementText(e.currentTarget)}
              title={isDevice ? '点击全选验证页链接' : '点击全选授权链接'}
            >
              {targetUrl}
            </code>

            <div className="oauth-wait-bar" role="status">
              <i className="oauth-wait-dot" aria-hidden="true" />
              <span>
                {isDevice
                  ? '输入上方验证码并点击允许后将自动完成登录（免回调，支持远程纯 IP 服务器与手机跨屏授权）'
                  : remoteBrowser && flow.flow_mode === 'loopback'
                    ? '检测到远程访问。请在下方粘贴授权后的回调地址。'
                    : '正在等待 Google 授权'}
              </span>
            </div>

            {!isDevice && (remoteBrowser && (flow.flow_mode === 'loopback' || flow.flow_mode === 'manual') ? (
              <div className="oauth-remote-paste-prominent" role="region" aria-label="远程回调地址粘贴绑定">
                <div className="row between wrap" style={{ gap: '6px' }}>
                  <strong className="small">
                    第 ② 步：粘贴浏览器跳转后的 <code>http://127.0.0.1...</code> 完整回调地址
                  </strong>
                  <span className="pill tone-info">127.0.0.1 无法访问属正常现象</span>
                </div>
                <small className="muted">
                  在 Google 页面点击「允许」后，直接复制浏览器地址栏整段 <code>http://127.0.0.1:.../callback?code=...</code>，粘贴到下方输入框完成绑定：
                </small>
                {canAutoReadClipboard ? (
                  <div className="row wrap" style={{ gap: '8px' }}>
                    <Button
                      primary
                      onClick={readClipboardAndExchange}
                      disabled={!!busy}
                    >
                      <Copy size={14} />
                      {busy === 'exchange' ? '正在完成绑定…' : '从剪贴板一键读取并完成绑定'}
                    </Button>
                  </div>
                ) : (
                  <div className="oauth-paste-http-hint">
                    <span>请直接在下方已聚焦输入框按 <strong>Ctrl+V</strong>（手机长按）粘贴回调链接，点「确认绑定」即可完成</span>
                  </div>
                )}
                <div className="input-action">
                  <input
                    ref={pasteInputRef}
                    value={codeOrUrl}
                    onChange={e => setCodeOrUrl(e.target.value)}
                    onKeyDown={e => {
                      if (e.key === 'Enter' && codeOrUrl.trim() && !busy) {
                        e.preventDefault();
                        exchangeManual();
                      }
                    }}
                    placeholder="粘贴 127.0.0.1 回调链接或 code"
                    aria-label="粘贴 Google OAuth 回调地址"
                  />
                  <Button
                    primary={Boolean(codeOrUrl.trim())}
                    onClick={() => exchangeManual()}
                    disabled={!!busy || !codeOrUrl.trim()}
                  >
                    {busy === 'exchange' ? '绑定中…' : '确认绑定'}
                  </Button>
                </div>
              </div>
            ) : (
              <details
                className="oauth-remote-fallback"
                open={remoteFallbackOpen}
                onToggle={e => setRemoteFallbackOpen(e.currentTarget.open)}
              >
                <summary>
                  在远程无域名服务器上使用（浏览器跳到 127.0.0.1 无法自动回调）？点此一键完成
                </summary>
                <div className="stack" style={{ gap: '8px', marginTop: '8px' }}>
                  <small className="muted">
                    若 Drawing Studio 部署在远程 VPS，浏览器点允许后会停在 <code>127.0.0.1</code> 页面，复制地址栏完整链接后点下方按钮即可自动绑定：
                  </small>
                  {canAutoReadClipboard && (
                    <div className="row wrap" style={{ gap: '8px' }}>
                      <Button
                        primary
                        className="mini-btn"
                        onClick={readClipboardAndExchange}
                        disabled={!!busy}
                      >
                        <Copy size={13} />
                        {busy === 'exchange' ? '正在完成绑定…' : '从剪贴板一键读取并完成绑定'}
                      </Button>
                    </div>
                  )}
                  <div className="input-action">
                    <input
                      ref={pasteInputRef}
                      value={codeOrUrl}
                      onChange={e => setCodeOrUrl(e.target.value)}
                      placeholder="粘贴 127.0.0.1 回调链接或 code"
                    />
                    <Button
                      onClick={() => exchangeManual()}
                      disabled={!!busy || !codeOrUrl.trim()}
                    >
                      {busy === 'exchange' ? '绑定中…' : '确认绑定'}
                    </Button>
                  </div>
                </div>
              </details>
            ))}
          </div>
        );
      })()}

      <div className="oauth-adv-wrap">
        <button
          type="button"
          className={`oauth-adv-toggle ${showAdvanced ? 'open' : ''}`}
          aria-expanded={showAdvanced}
          onClick={() => setShowAdvanced(v => !v)}
        >
          <span>更多方式 / 高级设置</span>
          <ChevronDown size={14} />
        </button>

        {showAdvanced && (
          <div className="oauth-wizard stack">
            {isDrive && (
              <div className="oauth-step-box stack" style={{ gap: '10px' }}>
                <strong className="small">Google Drive 权限范围与免回调设备码</strong>
                <div className="stack" style={{ gap: '6px' }}>
                  {[
                    [
                      'full',
                      '完整网盘协同（默认，支持扫描网页端手动上传的模型）',
                      '可读写你在 Google Drive 网页端手动上传到 DrawingStudio 目录的所有模型与工作流。',
                    ],
                    [
                      'drive_file',
                      '仅应用文件 drive.file（GCP 正式版免审核 · 免加测试白名单 · 免 7 天过期）',
                      '非敏感权限，GCP 可直接切为「正式版 (In production)」长期有效；适合配合内置模型下载器与自动作品归档使用。',
                    ],
                  ].map(([val, title, desc]) => (
                    <label
                      key={val}
                      className={`oauth-scope-option ${scopeMode === val ? 'selected' : ''}`}
                    >
                      <input
                        type="radio"
                        name="drive-scope-mode"
                        checked={scopeMode === val}
                        onChange={() => {
                          setScopeMode(val);
                          if (flow) cancelFlow();
                        }}
                      />
                      <span className="stack" style={{ gap: '2px' }}>
                        <strong>{title}</strong>
                        <small className="muted">{desc}</small>
                      </span>
                    </label>
                  ))}
                </div>

                <div className="stack" style={{ gap: '6px', paddingTop: '6px', borderTop: '1px dashed var(--line)' }}>
                  <div className="row between wrap" style={{ gap: '8px' }}>
                    <small className="muted" style={{ flex: '1 1 200px' }}>
                      远程纯 IP 服务器或跨手机授权？也可启动免回调设备码登录（需 GCP 客户端类型为「电视和输入受限设备 / TVs and Limited Input devices」，自动使用 <code>drive.file</code>）：
                    </small>
                    <Button
                      className="mini-btn"
                      onClick={startDeviceFlow}
                      disabled={!!busy || !canOneClick}
                    >
                      <KeyRound size={13} />
                      {busy === 'device' ? '正在获取设备码…' : '免回调设备码链接登录'}
                    </Button>
                  </div>
                </div>
              </div>
            )}

            <details className="oauth-step-box">
              <summary className="small" style={{ cursor: 'pointer', fontWeight: 560 }}>
                导入已有凭据 JSON（{purpose}.json / CLI refresh_token）
              </summary>
              <div className="stack" style={{ gap: '10px', marginTop: '10px' }}>
                <div className="row between wrap" style={{ gap: '8px' }}>
                  <small className="muted">适合从其它机器或备份直接导入（需含 client_id 与 refresh_token）</small>
                  <input ref={credFileRef} type="file" accept=".json,application/json" hidden onChange={handleCredFile} />
                  <Button className="mini-btn" onClick={() => credFileRef.current?.click()}>
                    <Upload size={13} />
                    选择 {purpose}.json 文件
                  </Button>
                </div>
                <Field label="凭据 JSON 内容">
                  <textarea
                    className="code"
                    value={credJson}
                    onChange={e => setCredJson(e.target.value)}
                    placeholder='{"client_id": "...", "client_secret": "...", "refresh_token": "1//0..."}'
                  />
                </Field>
                <label className="row between" style={{ gap: '10px', cursor: 'pointer' }}>
                  <span className="small">保存前向 Google 实时校验 refresh_token 有效性（推荐）</span>
                  <input
                    type="checkbox"
                    checked={verifyImport}
                    onChange={e => setVerifyImport(e.target.checked)}
                    style={{ width: '18px', height: '18px' }}
                  />
                </label>
                <Button primary onClick={importCred} disabled={!!busy || !credJson.trim()}>
                  <ShieldCheck size={15} />
                  {busy === 'import' ? '正在校验保存…' : '验证并导入凭据'}
                </Button>
              </div>
            </details>

            <details className="oauth-step-box">
              <summary className="small" style={{ cursor: 'pointer', fontWeight: 560 }}>
                单独指定此卡片的 Client ID / 手动 PKCE / 同源 Web 弹窗回调
              </summary>
              <div className="stack" style={{ gap: '10px', marginTop: '10px' }}>
                <div className="row between wrap" style={{ gap: '8px' }}>
                  <small className="muted">留空即自动复用全局客户端；也可在此单独覆盖或读取新的客户端 JSON。</small>
                  <input ref={clientFileRef} type="file" accept=".json,application/json" hidden onChange={handleClientFile} />
                  <Button className="mini-btn" onClick={() => clientFileRef.current?.click()}>
                    <Upload size={13} />
                    读取 client_secret.json
                  </Button>
                </div>

                <div className="grid-two">
                  <Field label="覆盖 Client ID（可选）">
                    <input
                      value={clientId}
                      onChange={e => setClientId(e.target.value)}
                      placeholder={info?.client_id_preview ? `当前复用（${info.client_id_preview}）` : '123456-abc.apps.googleusercontent.com'}
                    />
                  </Field>
                  <Field label="覆盖 Client Secret（可选）">
                    <input
                      type="password"
                      autoComplete="off"
                      value={clientSecret}
                      onChange={e => setClientSecret(e.target.value)}
                      placeholder={info?.has_client_secret ? '已保存（留空保留）' : 'GOCSPX-...（可留空）'}
                    />
                  </Field>
                </div>

                <Field label="手动 PKCE 重定向 Redirect URI">
                  <input
                    value={redirectUri}
                    onChange={e => setRedirectUri(e.target.value)}
                    placeholder="http://127.0.0.1:8765/callback"
                  />
                </Field>
                <div className="chips">
                  <button
                    type="button"
                    className={redirectUri === (info?.default_manual_redirect_uri || 'http://127.0.0.1:8765/callback') ? 'selected' : ''}
                    onClick={() => setRedirectUri(info?.default_manual_redirect_uri || 'http://127.0.0.1:8765/callback')}
                  >
                    本地回环 127.0.0.1:8765
                  </button>
                  <button
                    type="button"
                    className={redirectUri === info?.adc_redirect_uri ? 'selected' : ''}
                    onClick={() => setRedirectUri(info?.adc_redirect_uri || 'https://sdk.cloud.google.com/applicationdefaultauthcode.html')}
                  >
                    Google Cloud SDK 回调页
                  </button>
                </div>

                <div className="stack" style={{ gap: '6px' }}>
                  <div className="row between wrap" style={{ gap: '8px' }}>
                    <small className="muted">同源 HTTPS Web 客户端回调地址：</small>
                    <Button className="mini-btn" onClick={() => copyOAuthValue(webCallbackUrl, '回调地址已复制')}>
                      <Copy size={13} />
                      复制回调地址
                    </Button>
                  </div>
                  <code className="oauth-url-box">{webCallbackUrl}</code>
                </div>

                <div className="row wrap" style={{ gap: '8px' }}>
                  <Button onClick={startManual} disabled={!!busy}>
                    <KeyRound size={14} />
                    {busy === 'start' ? '正在生成…' : '手动 PKCE 授权链接'}
                  </Button>
                  <Button onClick={startWebPopup} disabled={!!busy}>
                    <ExternalLink size={14} />
                    {busy === 'popup' ? '正在发起…' : '同源 Web 弹窗授权'}
                  </Button>
                </div>
              </div>
            </details>
          </div>
        )}
      </div>
    </article>
  );
}
