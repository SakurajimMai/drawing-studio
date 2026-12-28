import React, { useState, useEffect, useCallback, useRef } from 'react';
import {
  Search, Download, KeyRound, Copy, Check, Link2, Sparkles, ArrowUpRight,
  ThumbsUp, Star, Trash2, RefreshCw, ChevronLeft, ChevronRight, ShieldAlert, ClipboardPaste,
} from 'lucide-react';
import { api, post } from '../api';
import { Button, Field, NumberField, Empty, ErrorBox, formatSize, words, copyWithFeedback, useCopyFeedback } from '../ui';
import { pasteInto } from '../clipboard';
import {
  CIVITAI_MODEL_TYPES,
  CIVITAI_BASE_MODELS,
  CIVITAI_SORTS,
  PULL_DRIVE_KINDS,
  buildCivitaiSearchUrl,
  formatCompactCount,
  parseCivitaiInputHint,
  getCivitaiModelUrl,
  defaultDriveKindForCivitaiType,
  coverGradientForSeed,
} from '../civitaiHelpers';

const formatCivitaiCopiedMsg = label => val => `${label}：${val.length > 40 ? val.slice(0, 40) + '…' : val}`;
const formatCivitaiFallbackMsg = val => `请手动复制：${val}`;

export function TriggerCopyChips({
  triggers = [],
  label = '触发词：',
  limit = 0,
  showCopyAll = true,
  setNotice,
  style,
}) {
  const [copiedWord, flashCopied] = useCopyFeedback(1500);
  const list = words(triggers);
  if (!list.length) return null;
  const shown = limit > 0 ? list.slice(0, limit) : list;

  return (
    <div className="civitai-trigger-wrap" style={style}>
      <span className="civitai-trigger-label">{label}</span>
      {shown.map(w => {
        const isCopied = copiedWord === w;
        return (
          <button
            key={w}
            type="button"
            className={`trigger-copy-chip ${isCopied ? 'copied' : ''}`}
            title={`点击复制触发词：${w}`}
            onClick={() =>
              copyWithFeedback(w, {
                trim: true,
                flashCopied,
                setNotice,
                successMsg: formatCivitaiCopiedMsg('已复制触发词'),
                fallbackMsg: formatCivitaiFallbackMsg,
              })
            }
          >
            <span>{w}</span>
            {isCopied ? <Check size={11} /> : <Copy size={11} />}
          </button>
        );
      })}
      {showCopyAll && list.length > 1 && (
        <button
          type="button"
          className="trigger-copy-chip is-all"
          onClick={() =>
            copyWithFeedback(list.join(', '), {
              trim: true,
              flashCopied,
              setNotice,
              successMsg: formatCivitaiCopiedMsg('已复制全部触发词'),
              fallbackMsg: formatCivitaiFallbackMsg,
            })
          }
        >
          复制全部
        </button>
      )}
    </div>
  );
}

export function CivitaiCover({ src, name, type, seed, className = '' }) {
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    setFailed(false);
  }, [src]);

  if (!src || failed) {
    const initial = String(name || 'C').trim().slice(0, 2).toUpperCase();
    return (
      <div
        className={`civitai-cover-fallback ${className}`.trim()}
        style={{ background: coverGradientForSeed(seed || name) }}
        aria-hidden="true"
      >
        <span className="civitai-fallback-monogram">{initial}</span>
        <span className="civitai-fallback-type">{type || 'LORA'}</span>
      </div>
    );
  }

  return (
    <img
      src={src}
      alt={name || 'Civitai preview'}
      loading="lazy"
      className={`civitai-cover-img ${className}`.trim()}
      onError={() => setFailed(true)}
    />
  );
}

export function IntegrationsTokenBar({ setNotice, onConfigChange, compact = false }) {
  const [tokens, setTokens] = useState(null);
  const [loading, setLoading] = useState(true);
  const [expanded, setExpanded] = useState(false);
  const [civitaiInput, setCivitaiInput] = useState('');
  const [hfInput, setHfInput] = useState('');
  const [useHfMirror, setUseHfMirror] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const onConfigChangeRef = useRef(onConfigChange);
  onConfigChangeRef.current = onConfigChange;

  const loadTokens = useCallback(async () => {
    setLoading(true);
    try {
      const data = await api('/api/integrations/tokens');
      setTokens(data || {});
      setUseHfMirror(Boolean(data?.use_hf_mirror));
      onConfigChangeRef.current?.(data || {});
      setError('');
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadTokens();
  }, [loadTokens]);

  const saveTokens = async (payload, successMsg) => {
    setBusy(true);
    setError('');
    try {
      const updated = await post('/api/integrations/tokens', payload);
      setTokens(updated || {});
      if (typeof updated?.use_hf_mirror === 'boolean') setUseHfMirror(updated.use_hf_mirror);
      onConfigChangeRef.current?.(updated || {});
      if ('civitai_token' in payload) setCivitaiInput('');
      if ('hf_token' in payload) setHfInput('');
      setNotice?.(successMsg);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className={`civitai-token-bar ${compact ? 'is-compact' : ''}`} aria-label="Civitai 与 HuggingFace 令牌配置">
      <div className="civitai-token-summary">
        <div className="row wrap" style={{ gap: '6px', alignItems: 'center', minWidth: 0, flex: 1 }}>
          <span className="civitai-token-title">
            <KeyRound size={14} aria-hidden="true" />
            <strong>持久化 API Key</strong>
          </span>
          {loading ? (
            <span className="pill tone-muted">读取配置中…</span>
          ) : (
            <>
              <span className={`pill ${tokens?.civitai_configured ? 'tone-ok' : 'tone-muted'}`}>
                Civitai：{tokens?.civitai_configured ? (tokens.civitai_token_preview || '已配置') : '未配置'}
              </span>
              <span className={`pill ${tokens?.hf_configured ? 'tone-ok' : 'tone-muted'}`}>
                HF：{tokens?.hf_configured ? (tokens.hf_token_preview || '已配置') : '未配置'}
              </span>
              {tokens?.use_hf_mirror && <span className="pill tone-info">HF-Mirror 已开启</span>}
            </>
          )}
        </div>
        <Button
          className="mini-btn"
          aria-expanded={expanded}
          onClick={() => setExpanded(v => !v)}
        >
          {expanded ? '收起配置' : '配置 / 更新 Key'}
        </Button>
      </div>

      {expanded && (
        <div className="civitai-token-editor stack" style={{ gap: '10px' }}>
          <p className="muted small" style={{ margin: 0 }}>
            保存后由后端持久保管并自动携带于所有 Civitai / HuggingFace 下载与拉取请求，无需每次重填。
          </p>
          <div className="grid-two">
            {[
              {
                key: 'civitai',
                label: 'Civitai API Key',
                configured: tokens?.civitai_configured,
                preview: tokens?.civitai_token_preview,
                defaultHint: '用于需登录或会员权限的 Civitai 模型下载',
                placeholder: '粘贴新的 Civitai API Key…',
                value: civitaiInput,
                onChange: setCivitaiInput,
                savePayloadKey: 'civitai_token',
                clearPayloadKey: 'clear_civitai',
                saveMsg: 'Civitai API Key 已保存',
                clearMsg: '已清除 Civitai API Key',
                clearTitle: '清除已保存的 Civitai Key',
              },
              {
                key: 'hf',
                label: 'HuggingFace Token',
                configured: tokens?.hf_configured,
                preview: tokens?.hf_token_preview,
                defaultHint: '用于下载私有或受限 HuggingFace 仓库权重',
                placeholder: 'hf_...',
                value: hfInput,
                onChange: setHfInput,
                savePayloadKey: 'hf_token',
                clearPayloadKey: 'clear_hf',
                saveMsg: 'HuggingFace Token 已保存',
                clearMsg: '已清除 HuggingFace Token',
                clearTitle: '清除已保存的 HF Token',
              },
            ].map(item => (
              <Field
                key={item.key}
                label={item.label}
                hint={item.configured ? `当前已保存：${item.preview || '****'}` : item.defaultHint}
              >
                <div className="input-action">
                  <input
                    type="password"
                    autoComplete="off"
                    value={item.value}
                    onChange={e => item.onChange(e.target.value)}
                    placeholder={item.placeholder}
                  />
                  <Button
                    primary
                    className="mini-btn"
                    disabled={busy || !item.value.trim()}
                    onClick={() => saveTokens({ [item.savePayloadKey]: item.value.trim() }, item.saveMsg)}
                  >
                    保存
                  </Button>
                  {item.configured && (
                    <Button
                      className="mini-btn"
                      disabled={busy}
                      title={item.clearTitle}
                      onClick={() => saveTokens({ [item.clearPayloadKey]: true }, item.clearMsg)}
                    >
                      <Trash2 size={13} />
                    </Button>
                  )}
                </div>
              </Field>
            ))}
          </div>

          <div className="row between wrap" style={{ gap: '8px' }}>
            <label className="row" style={{ gap: '8px', cursor: 'pointer' }}>
              <input
                type="checkbox"
                checked={useHfMirror}
                disabled={busy}
                onChange={e => {
                  const next = e.target.checked;
                  setUseHfMirror(next);
                  saveTokens({ use_hf_mirror: next }, next ? '已默认启用 HF-Mirror 镜像' : '已关闭默认 HF-Mirror 镜像');
                }}
              />
              <span className="small">默认启用 HF-Mirror 国内镜像（hf-mirror.com）</span>
            </label>
            <Button className="mini-btn" disabled={busy || loading} onClick={loadTokens}>
              <RefreshCw size={12} />
              刷新状态
            </Button>
          </div>

          <ErrorBox error={error} />
        </div>
      )}
    </section>
  );
}

export default function CivitaiPanel({ jobs = [], models = [],
  mode = 'auto',
  alsoCacheGpu = true,
  civitaiTokenOverride = '',
  initialSubTab = 'search',
  initialQuery = '',
  initialInput = '',
  setNotice,
  onPulled,
  onConfigChange,
}) {
  const [subTab, setSubTab] = useState(initialSubTab || 'search');

  // Search state
  const [q, setQ] = useState(initialQuery || '');
  const [types, setTypes] = useState('LORA');
  const [baseModel, setBaseModel] = useState('');
  const [sort, setSort] = useState('Highest Rated');
  const [nsfw, setNsfw] = useState(false);
  const [page, setPage] = useState(1);
  const [searchResults, setSearchResults] = useState([]);
  const [searchMeta, setSearchMeta] = useState(null);
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState('');
  const [selectedVersions, setSelectedVersions] = useState({});
  const [pendingJobs, setPendingJobs] = useState({});
  const pullStatus = ver => {
    const id = String(ver?.version_id || '');
    const pending = pendingJobs[id];
    const job = jobs.filter(j => String(j.civitai_version_id) === id || j.id === pending?.id)
      .sort((a, b) => b.updated_at - a.updated_at)[0] || pending;
    const installed = models.some(m => String(m.civitai_version_id) === id && m.drive_file_id);
    const failed = ['error', 'cancelled'].includes(job?.status);
    const running = job && !failed && job.status !== 'completed';
    return { installed: Boolean(installed || ver?.already_in_drive || (job?.status === 'completed' && job.drive_file_id)),
      running, label: running ? '正在拉取' : failed ? '重新拉取' : '' };
  };

  // Resolve state
  const [resolveInput, setResolveInput] = useState(initialInput || '');
  const resolveField = useRef(null);
  const [pasteHint, setPasteHint] = useState('');
  const [resolving, setResolving] = useState(false);
  const [resolveError, setResolveError] = useState('');
  const [resolvedModel, setResolvedModel] = useState(null);
  const [resolvedVerId, setResolvedVerId] = useState('');
  const [editFilename, setEditFilename] = useState('');
  const [editKind, setEditKind] = useState('loras');
  const [editFamily, setEditFamily] = useState('');
  const [editWeight, setEditWeight] = useState(0.8);
  const [editTriggers, setEditTriggers] = useState('');

  // Shared pull/copy feedback
  const [pullingKey, setPullingKey] = useState('');
  const [pullError, setPullError] = useState('');
  const [copiedWord, flashCopied] = useCopyFeedback(1500);

  const runSearch = useCallback(async (opts = {}) => {
    const nextQ = opts.q !== undefined ? opts.q : q;
    const nextTypes = opts.types !== undefined ? opts.types : types;
    const nextBase = opts.baseModel !== undefined ? opts.baseModel : baseModel;
    const nextSort = opts.sort !== undefined ? opts.sort : sort;
    const nextNsfw = opts.nsfw !== undefined ? opts.nsfw : nsfw;
    const nextPage = opts.page !== undefined ? opts.page : page;

    setSearching(true);
    setSearchError('');
    try {
      const url = buildCivitaiSearchUrl({
        q: nextQ,
        types: nextTypes,
        base_model: nextBase,
        sort: nextSort,
        nsfw: nextNsfw,
        limit: 12,
        page: nextPage,
      });
      const res = await api(url);
      const items = Array.isArray(res?.items) ? res.items : [];
      setSearchResults(items);
      setSearchMeta(res?.metadata || null);
    } catch (e) {
      setSearchError(e.message);
    } finally {
      setSearching(false);
    }
  }, [q, types, baseModel, sort, nsfw, page]);

  useEffect(() => {
    if (subTab === 'search') {
      runSearch();
    }
  }, [subTab, types, baseModel, sort, nsfw, page]);

  const syncResolveFieldsFromVersion = useCallback((model, version) => {
    if (!version) return;
    setResolvedVerId(String(version.version_id));
    setEditFilename(version.filename || '');
    setEditKind(defaultDriveKindForCivitaiType(model?.type || model?.kind, 'loras'));
    setEditFamily(version.family || version.base_model || '');
    setEditWeight(version.recommended_weight ?? 0.8);
    setEditTriggers(words(version.trained_words).join(', '));
  }, []);

  const handleResolve = async e => {
    if (e?.preventDefault) e.preventDefault();
    const trimmed = resolveInput.trim();
    if (!trimmed) return;
    setResolving(true);
    setResolveError('');
    setPullError('');
    try {
      const res = await post('/api/civitai/resolve', { input: trimmed });
      const model = res?.model || res;
      if (!model || !Array.isArray(model.versions) || !model.versions.length) {
        throw new Error('未解析到可用模型版本，请检查链接或 ID');
      }
      setResolvedModel(model);
      const picked =
        model.versions.find(v => String(v.version_id) === String(model.selected_version_id)) ||
        model.versions[0];
      syncResolveFieldsFromVersion(model, picked);
    } catch (err) {
      setResolveError(err.message);
      setResolvedModel(null);
    } finally {
      setResolving(false);
    }
  };

  const handlePull = async ({ key, payload, label, versionId }) => {
    setPullingKey(key);
    setPullError('');
    try {
      const fullPayload = {
        mode,
        also_cache_gpu: alsoCacheGpu,
        ...(civitaiTokenOverride.trim() ? { civitai_token: civitaiTokenOverride.trim() } : {}),
        ...payload,
      };
      const res = await post('/api/civitai/pull', fullPayload);
      if (res.job && versionId != null) setPendingJobs(prev => ({ ...prev, [versionId]: res.job }));
      const msg = `已加入 Civitai 拉取队列：${label}`;
      await onPulled?.(msg, res);
    } catch (err) {
      setPullError(err.message);
    } finally {
      setPullingKey('');
    }
  };

  const inputHint = parseCivitaiInputHint(resolveInput);
  const currentResolvedVersion = resolvedModel?.versions?.find(
    v => String(v.version_id) === String(resolvedVerId),
  ) || resolvedModel?.versions?.[0] || null;
  const totalPages = Math.max(1, Number(searchMeta?.totalPages) || 1);

  return (
    <div className="civitai-panel stack">
      <IntegrationsTokenBar setNotice={setNotice} onConfigChange={onConfigChange} />

      <div className="civitai-subtabs" role="tablist" aria-label="Civitai 拉取方式">
        <button
          type="button"
          role="tab"
          aria-selected={subTab === 'search'}
          className={subTab === 'search' ? 'active' : ''}
          onClick={() => setSubTab('search')}
        >
          <Sparkles size={14} aria-hidden="true" />
          <span>在线搜索与一键拉取</span>
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={subTab === 'resolve'}
          className={subTab === 'resolve' ? 'active' : ''}
          onClick={() => setSubTab('resolve')}
        >
          <Link2 size={14} aria-hidden="true" />
          <span>链接 / ID / AIR 解析</span>
        </button>
      </div>

      <ErrorBox error={pullError} />

      {subTab === 'search' && (
        <div className="stack" style={{ gap: '12px' }}>
          <form
            className="civitai-search-bar"
            onSubmit={e => {
              e.preventDefault();
              setPage(1);
              runSearch({ q, page: 1 });
            }}
          >
            <div className="search">
              <Search size={16} aria-hidden="true" />
              <input
                value={q}
                onChange={e => setQ(e.target.value)}
                placeholder="搜索 Civitai LoRA 名称、画风、角色或作者…"
                aria-label="搜索 Civitai 模型"
              />
            </div>
            <Button primary type="submit" disabled={searching}>
              {searching ? '搜索中…' : '搜索'}
            </Button>
          </form>

          <div className="civitai-filter-bar">
            <div className="chips scroll" role="group" aria-label="模型类型">
              {CIVITAI_MODEL_TYPES.map(([val, lbl]) => (
                <button
                  key={val}
                  type="button"
                  className={types === val ? 'selected' : ''}
                  onClick={() => { setTypes(val); setPage(1); }}
                >
                  {lbl}
                </button>
              ))}
            </div>

            <div className="civitai-filter-selects">
              <select
                aria-label="底模筛选"
                value={baseModel}
                onChange={e => { setBaseModel(e.target.value); setPage(1); }}
              >
                {CIVITAI_BASE_MODELS.map(([val, lbl]) => (
                  <option key={val || 'all'} value={val}>{lbl}</option>
                ))}
              </select>
              <select
                aria-label="排序方式"
                value={sort}
                onChange={e => { setSort(e.target.value); setPage(1); }}
              >
                {CIVITAI_SORTS.map(([val, lbl]) => (
                  <option key={val} value={val}>{lbl}</option>
                ))}
              </select>
              <button
                type="button"
                className={`civitai-nsfw-toggle ${nsfw ? 'active' : ''}`}
                aria-pressed={nsfw}
                onClick={() => { setNsfw(v => !v); setPage(1); }}
                title="是否包含 NSFW 标记模型"
              >
                <ShieldAlert size={13} aria-hidden="true" />
                <span>NSFW</span>
              </button>
            </div>
          </div>

          <ErrorBox error={searchError} retry={() => runSearch()} />

          {searching && !searchResults.length ? (
            <div className="civitai-grid" aria-busy="true">
              {[0, 1, 2, 3].map(idx => (
                <div key={idx} className="civitai-card civitai-skeleton">
                  <div className="civitai-cover-wrap civitai-shimmer" />
                  <div className="civitai-card-body">
                    <div className="civitai-shimmer-line w-80" />
                    <div className="civitai-shimmer-line w-50" />
                    <div className="civitai-shimmer-line w-100" />
                  </div>
                </div>
              ))}
            </div>
          ) : searchResults.length > 0 ? (
            <>
              <div className="civitai-grid">
                {searchResults.map(item => {
                  const versions = Array.isArray(item.versions) ? item.versions : [];
                  const chosenVerId = selectedVersions[item.model_id] ?? versions[0]?.version_id;
                  const ver = versions.find(v => String(v.version_id) === String(chosenVerId)) || versions[0] || {};
                  const pull = pullStatus(ver);
                  const inDrive = pull.installed;
                  const hasUpdate = versions[0]?.version_id === ver.version_id && !inDrive &&
                    versions.slice(1).some(v => pullStatus(v).installed);
                  const triggers = words(ver.trained_words);
                  const modelUrl = getCivitaiModelUrl({ model_id: item.model_id, version_id: ver.version_id });
                  const pullKey = `search:${item.model_id}:${ver.version_id}`;
                  const isPulling = pullingKey === pullKey;

                  return (
                    <article key={item.model_id} className="civitai-card">
                      <div className="civitai-cover-wrap">
                        <CivitaiCover
                          src={ver.preview_url}
                          name={item.name}
                          type={item.type}
                          seed={`${item.model_id}-${ver.version_id}`}
                        />
                        <div className="civitai-cover-badges">
                          <span className="civitai-badge-dark">{item.type || 'LORA'}</span>
                          {hasUpdate && <span className="pill tone-info">有新版本</span>}
                          {item.nsfw && <span className="pill tone-warn">NSFW</span>}
                          {inDrive && (
                            <span className="civitai-badge-drive">
                              <Check size={11} aria-hidden="true" />
                              已在 Drive
                            </span>
                          )}
                        </div>
                        {ver.base_model && (
                          <span className="civitai-cover-base">{ver.base_model}</span>
                        )}
                      </div>

                      <div className="civitai-card-body">
                        <div className="civitai-card-head">
                          <h3 className="civitai-card-title" title={item.name}>
                            {item.name}
                          </h3>
                          {modelUrl && (
                            <a
                              href={modelUrl}
                              target="_blank"
                              rel="noreferrer"
                              className="civitai-ext-link"
                              title="在 Civitai 打开模型页"
                              aria-label={`在 Civitai 打开 ${item.name}`}
                            >
                              <ArrowUpRight size={14} />
                            </a>
                          )}
                        </div>

                        <div className="civitai-stats-row">
                          <span className="truncate">@{item.creator || 'unknown'}</span>
                          <span className="civitai-stat-pill">
                            <Download size={11} aria-hidden="true" />
                            {formatCompactCount(item.stats?.downloadCount)}
                          </span>
                          {item.stats?.thumbsUpCount != null ? (
                            <span className="civitai-stat-pill">
                              <ThumbsUp size={11} aria-hidden="true" />
                              {formatCompactCount(item.stats.thumbsUpCount)}
                            </span>
                          ) : item.stats?.rating ? (
                            <span className="civitai-stat-pill">
                              <Star size={11} aria-hidden="true" />
                              {Number(item.stats.rating).toFixed(1)}
                            </span>
                          ) : null}
                        </div>

                        {versions.length > 1 ? (
                          <select
                            className="civitai-ver-select"
                            aria-label={`${item.name} 版本`}
                            value={String(ver.version_id || '')}
                            onChange={e =>
                              setSelectedVersions(prev => ({ ...prev, [item.model_id]: e.target.value }))
                            }
                          >
                            {versions.map(v => (
                              <option key={v.version_id} value={String(v.version_id)}>
                                {v.name}{v.base_model ? ` · ${v.base_model}` : ''}{v.already_in_drive ? ' (已在 Drive)' : ''}
                              </option>
                            ))}
                          </select>
                        ) : ver.name ? (
                          <div className="muted small truncate">版本：{ver.name}</div>
                        ) : null}

                        <div className="row wrap" style={{ gap: '5px' }}>
                          <span className="pill tone-muted">{formatSize(ver.size_bytes)}</span>
                          {ver.recommended_weight != null && (
                            <span className="pill tone-info">推荐权重 {ver.recommended_weight}</span>
                          )}
                        </div>

                        <TriggerCopyChips triggers={triggers} limit={6} setNotice={setNotice} />

                        <div className="civitai-card-actions">
                          <Button
                            primary={!inDrive}
                            className="civitai-pull-btn"
                            disabled={Boolean(pullingKey) || !ver.version_id || pull.running}
                            onClick={() =>
                              handlePull({
                                key: pullKey,
                                label: `${item.name} (${ver.filename || ver.name || ver.version_id})`,
                                versionId: ver.version_id,
                                payload: {
                                  input: modelUrl || String(ver.version_id),
                                  version_id: ver.version_id,
                                  filename: ver.filename || undefined,
                                  kind: defaultDriveKindForCivitaiType(item.type, item.kind),
                                  family: ver.family || ver.base_model || undefined,
                                  trigger_words: triggers,
                                  recommended_weight: ver.recommended_weight ?? 0.8,
                                },
                              })
                            }
                          >
                            <Download size={14} aria-hidden="true" />
                            {isPulling ? '入队拉取中…' : pull.label || (inDrive ? '重新拉取到 Drive' : '一键拉取到 Drive')}
                          </Button>
                        </div>
                      </div>
                    </article>
                  );
                })}
              </div>

              {(totalPages > 1 || page > 1) && (
                <div className="civitai-pager">
                  <Button
                    className="mini-btn"
                    disabled={page <= 1 || searching}
                    onClick={() => setPage(p => Math.max(1, p - 1))}
                  >
                    <ChevronLeft size={14} />
                    上一页
                  </Button>
                  <span className="muted small">
                    第 {page} / {totalPages} 页{searchMeta?.totalItems ? `（共 ${searchMeta.totalItems} 项）` : ''}
                  </span>
                  <Button
                    className="mini-btn"
                    disabled={page >= totalPages || searching}
                    onClick={() => setPage(p => p + 1)}
                  >
                    下一页
                    <ChevronRight size={14} />
                  </Button>
                </div>
              )}
            </>
          ) : (
            <Empty>未找到匹配的 Civitai 模型，试试更换关键词、底模或切换到「链接 / ID / AIR 解析」。</Empty>
          )}
        </div>
      )}

      {subTab === 'resolve' && (
        <div className="stack" style={{ gap: '12px' }}>
          <form className="stack" style={{ gap: '8px' }} onSubmit={handleResolve}>
            <Field
              label="粘贴任意 Civitai 模型链接 / 版本链接 / 下载直链 / 数字 ID / urn:air:..."
              hint="支持如 https://civitai.com/models/2543841、?modelVersionId=3430983、2543841 或 urn:air:sdxl:lora:civitai:2543841@3430983"
            >
              <div className="civitai-resolve-row">
                <input
                  type="text"
                  ref={resolveField}
                  value={resolveInput}
                  onChange={e => { setResolveInput(e.target.value); setPasteHint(''); }}
                  placeholder="https://civitai.com/models/2543841 或 3430983 或 urn:air:..."
                />
                <Button
                  title="从剪贴板粘贴"
                  onClick={async () => {
                    setPasteHint(await pasteInto(resolveField.current, text => setResolveInput(text.trim())));
                  }}
                >
                  <ClipboardPaste size={15} />
                  粘贴
                </Button>
                <Button primary type="submit" disabled={resolving || !resolveInput.trim()}>
                  <Search size={15} />
                  {resolving ? '解析中…' : '解析模型'}
                </Button>
              </div>
            </Field>

            {pasteHint && <small role="status">{pasteHint}</small>}
            {inputHint.kind !== 'empty' && (
              <div className="row wrap" style={{ gap: '6px' }}>
                <span className={`pill ${inputHint.valid ? 'tone-info' : 'tone-warn'}`}>
                  {inputHint.label}
                </span>
              </div>
            )}
          </form>

          <ErrorBox error={resolveError} />

          {resolvedModel && currentResolvedVersion && (
            <div className="civitai-resolve-card stack">
              <div className="civitai-resolve-head">
                <div className="civitai-resolve-thumb">
                  <CivitaiCover
                    src={currentResolvedVersion.preview_url}
                    name={resolvedModel.name}
                    type={resolvedModel.type}
                    seed={`${resolvedModel.model_id}-${currentResolvedVersion.version_id}`}
                  />
                </div>
                <div className="grow stack" style={{ gap: '6px', minWidth: 0 }}>
                  <div className="row between wrap" style={{ gap: '6px' }}>
                    <strong className="civitai-resolve-title">{resolvedModel.name}</strong>
                    <div className="row wrap" style={{ gap: '5px' }}>
                      <span className="pill tone-muted">{resolvedModel.type || 'LORA'}</span>
                      {pullStatus(currentResolvedVersion).installed && (
                        <span className="pill tone-ok">
                          <Check size={11} />
                          已在 Drive
                        </span>
                      )}
                    </div>
                  </div>
                  <div className="muted small">
                    作者 @{resolvedModel.creator || 'unknown'} · 模型 #{resolvedModel.model_id} · 版本 #{currentResolvedVersion.version_id} · {formatSize(currentResolvedVersion.size_bytes)}
                  </div>
                  {currentResolvedVersion.sha256 && (
                    <div className="civitai-sha-row">
                      <span className="muted small">SHA-256：</span>
                      <code className="truncate">{currentResolvedVersion.sha256}</code>
                      <button
                        type="button"
                        className="trigger-copy-chip"
                        onClick={() =>
                          copyWithFeedback(currentResolvedVersion.sha256, {
                            trim: true,
                            flashCopied,
                            setNotice,
                            successMsg: formatCivitaiCopiedMsg('已复制 SHA-256'),
                            fallbackMsg: formatCivitaiFallbackMsg,
                          })
                        }
                      >
                        {copiedWord === currentResolvedVersion.sha256 ? <Check size={11} /> : <Copy size={11} />}
                        复制
                      </button>
                    </div>
                  )}
                  {words(resolvedModel.tags).length > 0 && (
                    <div className="row wrap" style={{ gap: '5px' }}>
                      {words(resolvedModel.tags).slice(0, 6).map(t => (
                        <span key={t} className="pill tone-muted">{t}</span>
                      ))}
                    </div>
                  )}
                </div>
              </div>

              {resolvedModel.versions.length > 1 && (
                <Field label="选择版本">
                  <select
                    value={String(resolvedVerId)}
                    onChange={e => {
                      const found = resolvedModel.versions.find(v => String(v.version_id) === e.target.value);
                      if (found) syncResolveFieldsFromVersion(resolvedModel, found);
                    }}
                  >
                    {resolvedModel.versions.map(v => (
                      <option key={v.version_id} value={String(v.version_id)}>
                        {v.name} · {v.base_model || '未知底模'} · {formatSize(v.size_bytes)}{v.already_in_drive ? ' (已在 Drive)' : ''}
                      </option>
                    ))}
                  </select>
                </Field>
              )}

              <div className="grid-two">
                <Field label="保存文件名">
                  <input value={editFilename} onChange={e => setEditFilename(e.target.value)} placeholder="model.safetensors" />
                </Field>
                <Field label="Drive 目标分类">
                  <select value={editKind} onChange={e => setEditKind(e.target.value)}>
                    {PULL_DRIVE_KINDS.map(([k, lbl]) => <option key={k} value={k}>{lbl}</option>)}
                  </select>
                </Field>
                <Field label="底模家族 (Family)">
                  <input value={editFamily} onChange={e => setEditFamily(e.target.value)} placeholder="Illustrious / SDXL 1.0 / Anima / MOSS" />
                </Field>
                <NumberField
                  label="推荐 LoRA 权重"
                  min={-2}
                  max={2}
                  step={0.05}
                  value={editWeight}
                  onChange={v => setEditWeight(v)}
                />
              </div>

              <Field label="触发词（逗号分隔，拉取后自动写入模型元数据）">
                <input
                  value={editTriggers}
                  onChange={e => setEditTriggers(e.target.value)}
                  placeholder="trigger_word_1, trigger_word_2"
                />
              </Field>

              <TriggerCopyChips
                triggers={editTriggers}
                label="快捷复制："
                showCopyAll={false}
                setNotice={setNotice}
              />

              <div className="row between wrap" style={{ gap: '8px' }}>
                <a
                  href={getCivitaiModelUrl({ model_id: resolvedModel.model_id, version_id: currentResolvedVersion.version_id })}
                  target="_blank"
                  rel="noreferrer"
                  className="button"
                >
                  查看 Civitai 原页面
                  <ArrowUpRight size={14} />
                </a>
                <Button
                  primary
                  disabled={Boolean(pullingKey) || pullStatus(currentResolvedVersion).running}
                  onClick={() =>
                    handlePull({
                      key: `resolve:${currentResolvedVersion.version_id}`,
                      label: `${resolvedModel.name} (${editFilename || currentResolvedVersion.filename})`,
                      versionId: currentResolvedVersion.version_id,
                      payload: {
                        input: resolveInput.trim(),
                        version_id: currentResolvedVersion.version_id,
                        filename: editFilename.trim() || undefined,
                        kind: editKind || 'loras',
                        family: editFamily.trim() || undefined,
                        trigger_words: words(editTriggers),
                        recommended_weight: editWeight === '' ? 0.8 : Number(editWeight),
                      },
                    })
                  }
                >
                  <Download size={15} />
                  {pullingKey === `resolve:${currentResolvedVersion.version_id}` ? '正在加入拉取队列…' : pullStatus(currentResolvedVersion).label || '一键拉取到 Drive'}
                </Button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
