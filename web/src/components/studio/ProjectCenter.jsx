import React, { useState, useEffect, useMemo, useCallback } from 'react';
import {
  Archive,
  BookOpen,
  Check,
  Cloud,
  Copy,
  FolderOpen,
  Plus,
  Save,
  Search,
  Trash2,
  UserPlus,
  Users,
  WifiOff,
  X,
} from 'lucide-react';
import { api, list, post, patch, remove, enc } from '../../api';
import { Button, loadStoredJson } from '../../ui';
import AssetThumbPicker, { resolveAssetThumbUrl } from './AssetThumbPicker';
import {
  loadProject,
  projectIndex,
  removeProject,
  makeId,
  getCharacterRefImageId,
  normalizeGlobalCharacter,
  toServerCharacterPayload,
  summarizeStudioVersion,
} from './projectDrafts';

const LIBRARY_KEY = 'studio-cast-library';
const MIGRATED_KEY = 'studio-cast-library-migrated-v1';

const formatDate = t =>
  t
    ? new Date(t).toLocaleString('zh-CN', {
        month: 'numeric',
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
      })
    : '';

export default function ProjectCenter({ studio: s, open, galleryProjects, setGlobalNotice }) {
  const [tab, setTab] = useState('');
  const [drafts, setDrafts] = useState([]);
  const [versions, setVersions] = useState([]);
  const [versionNote, setVersionNote] = useState('');
  const [library, setLibrary] = useState(() =>
    (loadStoredJson(LIBRARY_KEY, []) || []).map(normalizeGlobalCharacter).filter(Boolean),
  );
  const [libraryOnline, setLibraryOnline] = useState(true);
  const [castSearch, setCastSearch] = useState('');
  const [name, setName] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(null); // { kind: 'draft'|'version'|'char', id }

  const persistLocalFallback = useCallback(items => {
    try {
      localStorage.setItem(LIBRARY_KEY, JSON.stringify(items));
    } catch {}
  }, []);

  const syncCharacterLibrary = useCallback(async () => {
    try {
      const serverRes = await api('/api/studio/characters');
      let serverChars = list(serverRes).map(normalizeGlobalCharacter).filter(Boolean);

      // One-time seamless migration of legacy localStorage 'studio-cast-library' items
      const alreadyMigrated = (() => {
        try {
          return localStorage.getItem(MIGRATED_KEY) === '1';
        } catch {
          return true;
        }
      })();
      if (!alreadyMigrated) {
        const localLegacy = (loadStoredJson(LIBRARY_KEY, []) || [])
          .map(normalizeGlobalCharacter)
          .filter(Boolean);
        if (localLegacy.length > 0) {
          const payloadItems = localLegacy.map(toServerCharacterPayload).filter(Boolean);
          if (payloadItems.length > 0) {
            const migratedRes = await post('/api/studio/characters', { items: payloadItems });
            const migratedList = list(migratedRes);
            if (migratedList.length) {
              const refreshed = await api('/api/studio/characters').catch(() => migratedList);
              serverChars = list(refreshed).map(normalizeGlobalCharacter).filter(Boolean);
            }
          }
        }
        try {
          localStorage.setItem(MIGRATED_KEY, '1');
        } catch {}
      }

      setLibrary(serverChars);
      setLibraryOnline(true);
      persistLocalFallback(serverChars);

      // Warm asset metadata cache for character reference avatars
      const missingRefIds = serverChars
        .map(getCharacterRefImageId)
        .filter(id => id && !s.assetCacheRef.current.has(id));
      if (missingRefIds.length) {
        Promise.all(
          [...new Set(missingRefIds)].slice(0, 12).map(id =>
            api(`/api/gallery/${enc(id)}`).catch(() => null),
          ),
        ).then(rows => {
          for (const r of rows) if (r?.id) s.assetCacheRef.current.set(r.id, r);
        });
      }
      return serverChars;
    } catch {
      const fallback = (loadStoredJson(LIBRARY_KEY, []) || [])
        .map(normalizeGlobalCharacter)
        .filter(Boolean);
      setLibrary(fallback);
      setLibraryOnline(false);
      return fallback;
    }
  }, [persistLocalFallback, s.assetCacheRef]);

  useEffect(() => {
    const onSaveRequest = e => {
      const char = e?.detail;
      if (!char?.name) return;
      saveCharToGlobalLibrary(char);
    };
    window.addEventListener('studio:save-global-char', onSaveRequest);
    return () => window.removeEventListener('studio:save-global-char', onSaveRequest);
  });

  const run = async action => {
    setBusy(true);
    setNotice('');
    try {
      await action();
    } catch (err) {
      setNotice(err.message || '操作失败');
    } finally {
      setBusy(false);
    }
  };

  const loadVersions = async () => {
    const res = await api('/api/studio/versions');
    setVersions(list(res));
  };

  const changeTab = key =>
    run(async () => {
      const nextTab = tab === key ? '' : key;
      setTab(nextTab);
      setConfirmDelete(null);
      if (nextTab === 'projects') setDrafts(projectIndex());
      if (nextTab === 'versions') await loadVersions();
      if (nextTab === 'cast') await syncCharacterLibrary();
    });

  const saveVersion = () =>
    run(async () => {
      if (!s.project.trim()) throw new Error('请先填写顶部归档项目名称');
      const payload = {
        ...s.snapshot,
        note: versionNote.trim().slice(0, 160),
      };
      await post('/api/studio/versions', payload);
      setVersionNote('');
      await loadVersions();
      setNotice('版本快照已保存至工作室服务端');
    });

  const saveCharToGlobalLibrary = char =>
    run(async () => {
      const payload = toServerCharacterPayload({
        ...char,
        id: char.global_id || (String(char.id || '').startsWith('demo-char-') ? char.id : undefined),
      });
      if (!payload) throw new Error('请先填写角色名称');
      try {
        const saved = await post('/api/studio/characters', payload);
        const norm = normalizeGlobalCharacter(saved?.item || saved);
        setLibrary(prev => {
          const next = [norm, ...prev.filter(x => x.id !== norm.id)];
          persistLocalFallback(next);
          return next;
        });
        setLibraryOnline(true);
        const msg = `已将「${norm.name}」同步至全局角色资产库`;
        setNotice(msg);
        setGlobalNotice?.(msg);
      } catch {
        const offlineChar = normalizeGlobalCharacter({ ...payload, id: payload.id || makeId() });
        setLibrary(prev => {
          const next = [offlineChar, ...prev.filter(x => x.id !== offlineChar.id)];
          persistLocalFallback(next);
          return next;
        });
        setLibraryOnline(false);
        setNotice(`网络离线，已将「${offlineChar.name}」暂存至本机角色库`);
      }
    });

  const updateGlobalCharRef = (charObj, nextRefId) =>
    run(async () => {
      try {
        const updated = await patch(`/api/studio/characters/${enc(charObj.id)}`, {
          ref_image_id: nextRefId,
          refImageId: nextRefId,
        });
        const norm = normalizeGlobalCharacter(updated);
        setLibrary(prev => {
          const next = prev.map(x => (x.id === charObj.id ? norm : x));
          persistLocalFallback(next);
          return next;
        });
      } catch {
        setLibrary(prev => {
          const next = prev.map(x =>
            x.id === charObj.id
              ? { ...x, ref_image_id: nextRefId, refImageId: nextRefId, reference: nextRefId }
              : x,
          );
          persistLocalFallback(next);
          return next;
        });
      }
    });

  const deleteGlobalChar = charId =>
    run(async () => {
      try {
        await remove(`/api/studio/characters/${enc(charId)}`);
      } catch {}
      setLibrary(prev => {
        const next = prev.filter(x => x.id !== charId);
        persistLocalFallback(next);
        return next;
      });
      setConfirmDelete(null);
      setNotice('已从全局角色库移除');
    });

  const importCharToProject = libChar => {
    const refId = getCharacterRefImageId(libChar);
    s.setCharacters(prev => {
      const existingIdx = prev.findIndex(c => String(c.name || '').trim() === libChar.name);
      const imported = {
        id: existingIdx >= 0 ? prev[existingIdx].id : `char_${makeId()}`,
        global_id: libChar.id,
        name: libChar.name,
        gender_tag: libChar.gender_tag || '1girl',
        appearance: libChar.appearance || '',
        outfit: libChar.outfit || '',
        ref_image_id: refId,
        refImageId: refId,
        reference: refId,
        trigger_words: Array.isArray(libChar.trigger_words) ? libChar.trigger_words : [],
        lora_id: libChar.lora_id || '',
        lora_name: libChar.lora_name || '',
        lora_weight: libChar.lora_weight ?? 0.8,
      };
      if (existingIdx >= 0) {
        return prev.map((c, idx) => (idx === existingIdx ? imported : c));
      }
      return [...prev, imported];
    });
    setNotice(`已选入「${libChar.name}」到本剧角色设定`);
  };

  const filteredLibrary = useMemo(() => {
    const q = castSearch.trim().toLowerCase();
    if (!q) return library;
    return library.filter(c =>
      [c.name, c.appearance, c.outfit, c.notes, c.lora_name, ...(c.tags || [])]
        .filter(Boolean)
        .join(' ')
        .toLowerCase()
        .includes(q),
    );
  }, [library, castSearch]);

  const copy = data => open({ ...data, draftId: makeId() });
  const resolveThumb = refId => {
    if (!refId) return '';
    const cached =
      s.galleryImages.find(g => g.id === refId) || s.assetCacheRef.current.get(refId);
    return resolveAssetThumbUrl(cached, refId);
  };

  const tabs = [
    ['projects', FolderOpen, '项目中心'],
    ['versions', Archive, '版本存档'],
    ['cast', Users, '全局角色库'],
  ];

  return (
    <section className="project-center">
      <div className="row wrap">
        {tabs.map(([key, Icon, label]) => (
          <Button
            key={key}
            className="mini-btn"
            primary={tab === key}
            disabled={busy || !!s.busyMsg}
            aria-expanded={tab === key}
            onClick={() => changeTab(key)}
          >
            <Icon size={15} />
            {label}
          </Button>
        ))}
        <input
          className="chapter-name"
          maxLength={40}
          value={s.chapter}
          onChange={e => s.setChapter(e.target.value)}
          aria-label="章节名"
          placeholder="话号或集数（如 第1话）"
        />
        <small className={s.saveFailed ? 'book-alert' : 'muted'}>
          {s.saveFailed ? '本机保存失败，请保存版本' : '已自动存本机'}
        </small>
      </div>

      {notice && (
        <div className="studio-inline-notice small" role="status">
          {notice}
        </div>
      )}

      {tab === 'projects' && (
        <div className="project-list">
          <div className="row wrap">
            <input
              list="studio-folders"
              placeholder="新项目或已有文件夹名"
              value={name}
              onChange={e => setName(e.target.value)}
            />
            <datalist id="studio-folders">
              {galleryProjects.projects?.map(p => (
                <option key={p.name} value={p.name} />
              ))}
            </datalist>
            <Button
              disabled={!name.trim() || !!s.busyMsg}
              onClick={() =>
                open({
                  pipelineId: s.pipelineId,
                  project: name.trim(),
                  script: '',
                  shots: [],
                  characters: [],
                })
              }
            >
              <Plus size={14} />
              新建企划
            </Button>
            <Button
              disabled={!!s.busyMsg}
              onClick={() =>
                copy({
                  ...s.snapshot,
                  project: name.trim() || s.project,
                  chapter: '新章节',
                  stage: 'cast',
                  submitted: {},
                  shots: [],
                  panelSlots: [],
                  script: '',
                  shotBindings: {},
                  concatVideoIds: [],
                  bookletIds: [],
                  bookletTitle: '',
                  timeline: {},
                })
              }
            >
              <BookOpen size={14} />
              沿用角色新建章节
            </Button>
          </div>

          {drafts.map(d => {
            const isConfirming =
              confirmDelete?.kind === 'draft' && confirmDelete?.id === d.draftId;
            return (
              <div className="row wrap" key={d.draftId}>
                <div className="project-label">
                  <strong>
                    {d.project || '未命名'} {d.chapter}
                  </strong>
                  <small>
                    {s.pipelines.find(p => p.id === d.pipelineId)?.name || d.pipelineId} ·{' '}
                    {d.count} 镜 · {formatDate(d.saved)}
                  </small>
                </div>
                {s.snapshot.draftId === d.draftId ? (
                  <span className="pill tone-info">当前编辑中</span>
                ) : (
                  <div className="row wrap" style={{ gap: 6 }}>
                    <Button
                      className="mini-btn"
                      disabled={!!s.busyMsg}
                      onClick={() => run(() => open(loadProject(d.draftId)))}
                    >
                      打开
                    </Button>
                    {isConfirming ? (
                      <>
                        <Button
                          className="mini-btn studio-danger-btn"
                          onClick={() => {
                            removeProject(d.draftId);
                            setDrafts(projectIndex());
                            setConfirmDelete(null);
                          }}
                        >
                          <Check size={13} />
                          确认删除
                        </Button>
                        <Button className="mini-btn" onClick={() => setConfirmDelete(null)}>
                          取消
                        </Button>
                      </>
                    ) : (
                      <Button
                        className="mini-btn"
                        aria-label="删除本机草稿"
                        onClick={() => setConfirmDelete({ kind: 'draft', id: d.draftId })}
                      >
                        <Trash2 size={13} />
                        删除
                      </Button>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      {tab === 'versions' && (
        <div className="project-list">
          <div className="row wrap">
            <input
              aria-label="版本备注"
              maxLength={160}
              value={versionNote}
              onChange={e => setVersionNote(e.target.value)}
              placeholder="填写版本备注（如：初版分镜 / 精修对白 / 定稿拼版）…"
            />
            <Button primary disabled={busy} onClick={saveVersion}>
              <Save size={14} />
              保存当前版本
            </Button>
          </div>

          {versions.length === 0 ? (
            <div className="muted small">暂无存档版本，填写备注并点击「保存当前版本」即可随时回滚。</div>
          ) : (
            versions.map(v => {
              const summary = summarizeStudioVersion(v.draft, v);
              const isConfirming =
                confirmDelete?.kind === 'version' && confirmDelete?.id === v.id;
              return (
                <div key={v.id} className="studio-version-card">
                  <div className="project-label">
                    <div className="row wrap" style={{ gap: 6 }}>
                      <strong>
                        {v.project} {v.chapter}
                      </strong>
                      {summary.note && (
                        <span className="pill tone-info">{summary.note}</span>
                      )}
                    </div>
                    <div className="row wrap" style={{ gap: 6, marginTop: 4 }}>
                      <span className="pill tone-muted">
                        角色 {summary.character_count} · 分镜 {summary.shot_count} · 已填格{' '}
                        {summary.filled_panel_count}
                      </span>
                      <small className="muted">{formatDate(v.created_at)}</small>
                    </div>
                  </div>

                  <div className="row wrap" style={{ gap: 6 }}>
                    <Button
                      className="mini-btn"
                      disabled={busy || !!s.busyMsg}
                      onClick={() =>
                        run(async () => {
                          const full = v.draft
                            ? v
                            : await api('/api/studio/versions/' + enc(v.id));
                          copy(full.draft);
                        })
                      }
                    >
                      <Copy size={13} />
                      恢复副本
                    </Button>
                    {isConfirming ? (
                      <>
                        <Button
                          className="mini-btn studio-danger-btn"
                          disabled={busy}
                          onClick={() =>
                            run(async () => {
                              await remove('/api/studio/versions/' + enc(v.id));
                              setConfirmDelete(null);
                              await loadVersions();
                            })
                          }
                        >
                          <Check size={13} />
                          确认删除
                        </Button>
                        <Button className="mini-btn" onClick={() => setConfirmDelete(null)}>
                          取消
                        </Button>
                      </>
                    ) : (
                      <Button
                        className="mini-btn"
                        aria-label="移除版本"
                        onClick={() => setConfirmDelete({ kind: 'version', id: v.id })}
                      >
                        <Trash2 size={13} />
                        删除
                      </Button>
                    )}
                  </div>
                </div>
              );
            })
          )}
        </div>
      )}

      {tab === 'cast' && (
        <div className="project-list studio-cast-center">
          <div className="studio-cast-section">
            <div className="row between wrap">
              <strong className="small">本剧角色设定（{s.characters.length} 位）</strong>
              <small className="muted">绑定定妆参考图并一键同步至跨项目全局角色资产库</small>
            </div>
            <div className="stack" style={{ gap: 8, marginTop: 6 }}>
              {s.characters.map((c, i) => {
                const refId = getCharacterRefImageId(c);
                return (
                  <div className="studio-project-cast-row" key={c.id || i}>
                    <div className="studio-cast-row-title">
                      <strong>{c.name}</strong>
                      <small className="muted truncate">
                        {[c.appearance, c.outfit].filter(Boolean).join(' · ') || '未填写外貌锚点'}
                      </small>
                    </div>
                    <div className="studio-cast-row-picker">
                      <AssetThumbPicker
                        compact
                        mediaType="image"
                        project={s.project}
                        value={refId}
                        initialAssets={s.galleryImages}
                        assetCacheRef={s.assetCacheRef}
                        ariaLabel={`${c.name} 参考图`}
                        modalTitle={`选择「${c.name}」角色定妆参考图`}
                        placeholder="绑定角色定妆参考图"
                        onChange={nextId =>
                          s.updateCharacter(i, {
                            refImageId: nextId,
                            ref_image_id: nextId,
                            reference: nextId,
                          })
                        }
                      />
                    </div>
                    <Button
                      className="mini-btn"
                      disabled={busy}
                      onClick={() => saveCharToGlobalLibrary(c)}
                    >
                      <Save size={13} />
                      存入全局库
                    </Button>
                  </div>
                );
              })}
            </div>
          </div>

          <div className="studio-cast-section">
            <div className="row between wrap" style={{ gap: 8 }}>
              <div className="row wrap" style={{ gap: 6 }}>
                <strong className="small">跨项目全局角色资产库（{library.length}）</strong>
                <span className={`pill ${libraryOnline ? 'tone-ok' : 'tone-warn'}`}>
                  {libraryOnline ? (
                    <>
                      <Cloud size={11} /> 服务端已同步
                    </>
                  ) : (
                    <>
                      <WifiOff size={11} /> 离线本地模式
                    </>
                  )}
                </span>
              </div>
              <div className="studio-picker-search compact">
                <Search size={13} className="muted" />
                <input
                  type="search"
                  aria-label="搜索全局角色库"
                  value={castSearch}
                  onChange={e => setCastSearch(e.target.value)}
                  placeholder="搜索角色名 / 外貌 / 服装…"
                />
                {castSearch && (
                  <button
                    type="button"
                    className="studio-picker-clear-q"
                    aria-label="清空角色搜索"
                    onClick={() => setCastSearch('')}
                  >
                    <X size={12} />
                  </button>
                )}
              </div>
            </div>

            {filteredLibrary.length === 0 ? (
              <div className="muted small" style={{ paddingTop: 8 }}>
                {castSearch
                  ? '没有匹配的全局角色资产。'
                  : '全局角色库暂无角色，可将上方「本剧角色设定」一键存入全局库跨剧复用。'}
              </div>
            ) : (
              <div className="studio-global-cast-grid">
                {filteredLibrary.map(c => {
                  const refId = getCharacterRefImageId(c);
                  const avatarUrl = resolveThumb(refId);
                  const isConfirming =
                    confirmDelete?.kind === 'char' && confirmDelete?.id === c.id;

                  return (
                    <div key={c.id} className="studio-global-char-card">
                      <div className="studio-global-char-top">
                        <div className="studio-global-char-avatar">
                          {avatarUrl ? (
                            <img src={avatarUrl} alt={c.name} loading="lazy" />
                          ) : (
                            <span>{String(c.name || '?').slice(0, 1)}</span>
                          )}
                        </div>
                        <div className="studio-global-char-info">
                          <div className="row wrap" style={{ gap: 5 }}>
                            <strong>{c.name}</strong>
                            {c.gender_tag && (
                              <span className="pill tone-muted">{c.gender_tag}</span>
                            )}
                            {c.lora_name && (
                              <span className="pill tone-info">{c.lora_name}</span>
                            )}
                          </div>
                          {c.appearance && (
                            <small className="studio-line-clamp">外貌：{c.appearance}</small>
                          )}
                          {c.outfit && (
                            <small className="studio-line-clamp">服装：{c.outfit}</small>
                          )}
                        </div>
                      </div>

                      <AssetThumbPicker
                        compact
                        mediaType="image"
                        project={s.project}
                        value={refId}
                        initialAssets={s.galleryImages}
                        assetCacheRef={s.assetCacheRef}
                        ariaLabel={`${c.name} 全局参考图`}
                        modalTitle={`更换「${c.name}」全局参考图`}
                        placeholder="未绑定参考图"
                        onChange={nextId => updateGlobalCharRef(c, nextId)}
                      />

                      <div className="row between wrap" style={{ gap: 6 }}>
                        <Button
                          primary
                          className="mini-btn"
                          onClick={() => importCharToProject(c)}
                        >
                          <UserPlus size={13} />
                          选入本剧角色设定
                        </Button>
                        {isConfirming ? (
                          <div className="row" style={{ gap: 4 }}>
                            <Button
                              className="mini-btn studio-danger-btn"
                              disabled={busy}
                              onClick={() => deleteGlobalChar(c.id)}
                            >
                              <Check size={12} />
                              确认删除
                            </Button>
                            <Button
                              className="mini-btn"
                              onClick={() => setConfirmDelete(null)}
                            >
                              取消
                            </Button>
                          </div>
                        ) : (
                          <Button
                            className="mini-btn"
                            aria-label={`移出全局角色库 ${c.name}`}
                            onClick={() => setConfirmDelete({ kind: 'char', id: c.id })}
                          >
                            <Trash2 size={13} />
                            移除
                          </Button>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
