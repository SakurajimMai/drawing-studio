import React, { useState, useEffect, useMemo, useCallback } from 'react';
import { Check, Film, FolderOpen, Image as ImageIcon, RefreshCw, Search, Sparkles, X } from 'lucide-react';
import { api, list, enc, IS_DEMO } from '../../api';
import { Button, Modal } from '../../ui';
import {
  doesAssetMatchShot,
  extractAssetPageTag,
  filterAndRankAssets,
  formatCleanAssetCaption,
} from './projectDrafts';

const PAGE_LIMIT = 120;
const MAX_PICKER_ITEMS = 300;

export function resolveAssetThumbUrl(asset, idFallback = '') {
  if (asset) {
    if (asset.thumbnail_url) return asset.thumbnail_url;
    if (asset.preview_url) return asset.preview_url;
    if (asset.media_type !== 'video' && asset.url) return asset.url;
  }
  const id = asset?.id || idFallback;
  if (!IS_DEMO && id) {
    return `/api/gallery/${enc(id)}/thumbnail`;
  }
  return '';
}

/**
 * Visual Thumbnail Asset Picker replacing all blind text-only <select> dropdowns in Creative Studio.
 * Renders an inline selected-asset card (48x48 or 56x56 thumbnail, filename/shot/page badge,
 * dimensions or duration pill, quick "更换素材" & "清空" buttons) and opens a paginated visual
 * Thumbnail Grid Picker Modal supporting up to 300 gallery items.
 */
export default function AssetThumbPicker({
  value = '',
  onChange,
  mediaType = 'image',
  project = '',
  defaultProjectOnly = false,
  targetShotId = '',
  targetFrameKind = '',
  initialAssets = [],
  assetCacheRef,
  ariaLabel = '选择素材',
  modalTitle,
  placeholder,
  selectLabel = '选择素材',
  changeLabel = '更换素材',
  clearLabel = '清空',
  compact = false,
  disabled = false,
}) {
  const [open, setOpen] = useState(false);
  const [projectScope, setProjectScope] = useState(() =>
    defaultProjectOnly && String(project || '').trim() ? 'project' : 'all',
  );
  const [query, setQuery] = useState('');
  const [baseItems, setBaseItems] = useState([]);
  const [fetchedItems, setFetchedItems] = useState([]);
  const [page, setPage] = useState(1);
  const [totalCount, setTotalCount] = useState(0);
  const [hasMore, setHasMore] = useState(false);
  const [loading, setLoading] = useState(false);
  const [fetchErr, setFetchErr] = useState('');
  const [resolvedSelected, setResolvedSelected] = useState(null);

  const selectedAsset = useMemo(() => {
    if (!value) return null;
    return (
      (initialAssets || []).find(a => a?.id === value) ||
      fetchedItems.find(a => a?.id === value) ||
      assetCacheRef?.current?.get(value) ||
      (resolvedSelected?.id === value ? resolvedSelected : null)
    );
  }, [value, initialAssets, fetchedItems, assetCacheRef, resolvedSelected]);

  // Fetch metadata for selected asset ID if not in local cache yet
  useEffect(() => {
    if (!value || selectedAsset) return;
    let alive = true;
    api(`/api/gallery/${enc(value)}`)
      .then(item => {
        if (!alive || !item?.id) return;
        assetCacheRef?.current?.set(item.id, item);
        setResolvedSelected(item);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [value, selectedAsset, assetCacheRef]);

  const loadGalleryPage = useCallback(
    async (targetPage = 1, append = false) => {
      setLoading(true);
      setFetchErr('');
      try {
        const cleanProj = projectScope === 'project' ? String(project || '').trim() : '';
        const params = new URLSearchParams({
          media_type: mediaType,
          paginated: 'true',
          limit: String(PAGE_LIMIT),
          page: String(targetPage),
          order: 'desc',
        });
        if (cleanProj) params.set('project', cleanProj);
        if (query.trim()) params.set('q', query.trim());

        const res = await api(`/api/gallery?${params.toString()}`);
        const rows = list(res).filter(x =>
          mediaType === 'video' ? x.media_type === 'video' : x.media_type !== 'video',
        );
        for (const row of rows) {
          if (row?.id) assetCacheRef?.current?.set(row.id, row);
        }

        if (!query.trim() && !append) {
          setBaseItems(rows.slice(0, MAX_PICKER_ITEMS));
        }

        setFetchedItems(prev => {
          if (!append) return rows.slice(0, MAX_PICKER_ITEMS);
          const seen = new Set(prev.map(x => x.id));
          const merged = [...prev];
          for (const r of rows) {
            if (r?.id && !seen.has(r.id) && merged.length < MAX_PICKER_ITEMS) {
              seen.add(r.id);
              merged.push(r);
            }
          }
          return merged;
        });

        const serverTotal = Number(res?.total);
        setTotalCount(Number.isFinite(serverTotal) ? serverTotal : rows.length);
        const currentTotalLoaded = (append ? targetPage : 1) * PAGE_LIMIT;
        setHasMore(Boolean(res?.has_more) && currentTotalLoaded < MAX_PICKER_ITEMS);
        setPage(targetPage);
      } catch (err) {
        setFetchErr(err?.message || '加载图库素材失败');
      } finally {
        setLoading(false);
      }
    },
    [mediaType, project, projectScope, query, assetCacheRef],
  );

  useEffect(() => {
    if (!open) return;
    const timer = setTimeout(() => {
      loadGalleryPage(1, false);
    }, query ? 180 : 0);
    return () => clearTimeout(timer);
  }, [open, projectScope, query, loadGalleryPage]);

  const combinedPool = useMemo(() => {
    const byId = new Map();
    for (const item of fetchedItems) {
      if (item?.id) byId.set(item.id, item);
    }
    for (const item of baseItems) {
      if (item?.id && !byId.has(item.id)) byId.set(item.id, item);
    }
    for (const item of initialAssets || []) {
      if (item?.id && !byId.has(item.id)) byId.set(item.id, item);
    }
    if (selectedAsset?.id && !byId.has(selectedAsset.id)) {
      byId.set(selectedAsset.id, selectedAsset);
    }
    return Array.from(byId.values());
  }, [fetchedItems, baseItems, initialAssets, selectedAsset]);

  const visibleAssets = useMemo(
    () =>
      filterAndRankAssets(combinedPool, {
        mediaType,
        project,
        projectScope,
        query,
        targetShotId,
        targetFrameKind,
      }).slice(0, MAX_PICKER_ITEMS),
    [combinedPool, mediaType, project, projectScope, query, targetShotId, targetFrameKind],
  );

  const defaultEmptyText =
    placeholder || (mediaType === 'video' ? '尚未选择视频片段' : '尚未选择图片素材');
  const resolvedModalTitle =
    modalTitle || (mediaType === 'video' ? '选择图库视频片段' : '选择图库图片素材');

  const thumbUrl = resolveAssetThumbUrl(selectedAsset, value);
  const selectedPageTag = extractAssetPageTag(selectedAsset);
  const selectedMatchesShot = doesAssetMatchShot(selectedAsset, targetShotId, targetFrameKind);
  const selectedTitle = selectedAsset
    ? formatCleanAssetCaption(selectedAsset, selectedAsset.id)
    : value
      ? `素材 ${value}`
      : defaultEmptyText;

  return (
    <>
      <div
        className={`studio-thumb-picker-inline ${compact ? 'compact' : ''} ${value ? 'has-value' : 'is-empty'}`}
        aria-label={ariaLabel}
      >
        <button
          type="button"
          className="studio-thumb-picker-preview"
          disabled={disabled}
          onClick={() => setOpen(true)}
          title={value ? `${changeLabel}：${selectedTitle}` : `${selectLabel}（可视化缩略图网格）`}
        >
          <span className="studio-thumb-avatar">
            {value && thumbUrl ? (
              <img src={thumbUrl} alt={selectedAsset?.filename || value} loading="lazy" />
            ) : mediaType === 'video' ? (
              <Film size={compact ? 16 : 18} />
            ) : (
              <ImageIcon size={compact ? 16 : 18} />
            )}
            {value && mediaType === 'video' && (
              <span className="studio-thumb-kind-dot">VIDEO</span>
            )}
          </span>

          <span className="studio-thumb-meta">
            <strong className="truncate">{selectedTitle}</strong>
            <span className="studio-thumb-pills">
              {value ? (
                <>
                  {selectedMatchesShot && (
                    <span className="pill tone-ok">匹配当前分镜</span>
                  )}
                  {selectedPageTag && (
                    <span className="pill tone-info">{selectedPageTag}</span>
                  )}
                  {selectedAsset?.width && selectedAsset?.height ? (
                    <span className="pill tone-muted">
                      {selectedAsset.width}×{selectedAsset.height}
                    </span>
                  ) : null}
                  {mediaType === 'video' && selectedAsset?.duration != null ? (
                    <span className="pill tone-muted">
                      {Number(selectedAsset.duration).toFixed(1)}s
                    </span>
                  ) : null}
                  {selectedAsset?.project ? (
                    <span className="pill tone-muted">{selectedAsset.project}</span>
                  ) : null}
                </>
              ) : (
                <small className="muted">点击打开缩略图库直观挑选</small>
              )}
            </span>
          </span>
        </button>

        <div className="studio-thumb-actions">
          <Button
            className="mini-btn"
            disabled={disabled}
            onClick={() => setOpen(true)}
          >
            {value ? changeLabel : selectLabel}
          </Button>
          {value && (
            <Button
              className="mini-btn"
              disabled={disabled}
              aria-label={`${ariaLabel} ${clearLabel}`}
              onClick={() => onChange?.('', null)}
            >
              <X size={13} />
              {clearLabel}
            </Button>
          )}
        </div>
      </div>

      {open && (
        <Modal
          wide
          className="studio-asset-picker-modal"
          title={resolvedModalTitle}
          onClose={() => setOpen(false)}
        >
          <div className="studio-picker-shell">
            <div className="studio-picker-toolbar">
              <div className="studio-picker-scope-tabs" role="tablist" aria-label="素材范围筛选">
                <button
                  type="button"
                  role="tab"
                  aria-selected={projectScope === 'project'}
                  disabled={!String(project || '').trim()}
                  className={`studio-scope-tab ${projectScope === 'project' ? 'active' : ''}`}
                  onClick={() => setProjectScope('project')}
                >
                  <FolderOpen size={13} />
                  当前项目{project ? `（${project}）` : ''}
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={projectScope === 'all'}
                  className={`studio-scope-tab ${projectScope === 'all' ? 'active' : ''}`}
                  onClick={() => setProjectScope('all')}
                >
                  全部素材
                </button>
              </div>

              <div className="studio-picker-search">
                <Search size={14} className="muted" />
                <input
                  type="search"
                  aria-label="搜索图库素材"
                  value={query}
                  onChange={e => setQuery(e.target.value)}
                  placeholder="搜索提示词 / 分镜号 / P01 页码 / 文件名…"
                />
                {query && (
                  <button
                    type="button"
                    className="studio-picker-clear-q"
                    aria-label="清空搜索词"
                    onClick={() => setQuery('')}
                  >
                    <X size={13} />
                  </button>
                )}
              </div>

              <div className="row wrap" style={{ gap: 6 }}>
                <span className="pill tone-muted">
                  显示 {visibleAssets.length}
                  {totalCount > visibleAssets.length ? ` / 共 ${totalCount}` : ''} 项
                </span>
                {value && (
                  <Button
                    className="mini-btn"
                    onClick={() => {
                      onChange?.('', null);
                      setOpen(false);
                    }}
                  >
                    <X size={13} />
                    清空绑定
                  </Button>
                )}
              </div>
            </div>

            {fetchErr && (
              <div className="small book-alert" role="alert">
                {fetchErr}
              </div>
            )}

            {visibleAssets.length === 0 && !loading ? (
              <div className="empty" style={{ padding: '28px 16px' }}>
                <p className="muted">
                  {projectScope === 'project' && project
                    ? `项目「${project}」下暂无匹配的${mediaType === 'video' ? '视频片段' : '图片素材'}。`
                    : `未找到匹配的${mediaType === 'video' ? '视频片段' : '图片素材'}。`}
                </p>
                {projectScope === 'project' && (
                  <Button
                    primary
                    className="mini-btn"
                    style={{ marginTop: 10 }}
                    onClick={() => setProjectScope('all')}
                  >
                    切换到「全部素材」查看
                  </Button>
                )}
              </div>
            ) : (
              <div className="studio-picker-grid" role="listbox" aria-label={resolvedModalTitle}>
                {visibleAssets.map(item => {
                  const isSelected = item.id === value;
                  const isShotMatch = doesAssetMatchShot(item, targetShotId, targetFrameKind);
                  const pageTag = extractAssetPageTag(item);
                  const imgSrc = resolveAssetThumbUrl(item);
                  const caption = formatCleanAssetCaption(item, item.id);

                  return (
                    <button
                      key={item.id}
                      type="button"
                      role="option"
                      aria-selected={isSelected}
                      className={`studio-picker-card ${isSelected ? 'selected' : ''} ${isShotMatch ? 'shot-matched' : ''}`}
                      onClick={() => {
                        onChange?.(item.id, item);
                        setOpen(false);
                      }}
                    >
                      <div className="studio-picker-card-thumb">
                        {imgSrc ? (
                          <img src={imgSrc} alt={item.filename || item.id} loading="lazy" />
                        ) : (
                          <div className="studio-picker-card-placeholder">
                            {mediaType === 'video' ? <Film size={24} /> : <ImageIcon size={24} />}
                          </div>
                        )}

                        <div className="studio-picker-card-badges-top">
                          {isShotMatch && (
                            <span className="studio-shot-match-badge">
                              <Sparkles size={11} />
                              匹配当前分镜
                            </span>
                          )}
                          {pageTag && (
                            <span className="studio-page-tag-badge">{pageTag}</span>
                          )}
                        </div>

                        {isSelected && (
                          <span className="studio-picker-selected-check" aria-hidden="true">
                            <Check size={13} />
                          </span>
                        )}

                        <div className="studio-picker-card-badges-bottom">
                          <span>
                            {item.width && item.height ? `${item.width}×${item.height}` : mediaType.toUpperCase()}
                          </span>
                          {item.media_type === 'video' && item.duration != null && (
                            <span>{Number(item.duration).toFixed(1)}s</span>
                          )}
                        </div>
                      </div>

                      <div className="studio-picker-card-body">
                        <strong className="studio-picker-card-title">{caption}</strong>
                        <small className="muted truncate">
                          {item.project ? `[${item.project}] ` : ''}
                          {item.filename || item.id}
                        </small>
                      </div>
                    </button>
                  );
                })}
              </div>
            )}

            {(hasMore || loading) && (
              <div className="row" style={{ justifyContent: 'center', paddingTop: 6 }}>
                <Button
                  disabled={loading}
                  onClick={() => loadGalleryPage(page + 1, true)}
                >
                  <RefreshCw size={14} />
                  {loading
                    ? '正在加载图库素材…'
                    : `加载更多素材（已载入 ${fetchedItems.length} / 上限 ${MAX_PICKER_ITEMS}）`}
                </Button>
              </div>
            )}
          </div>
        </Modal>
      )}
    </>
  );
}
