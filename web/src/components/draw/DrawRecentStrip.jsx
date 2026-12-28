import React, { useState, useEffect, useMemo, useCallback } from 'react';
import {
  ChevronDown, ChevronUp, Copy, Cpu, ExternalLink, Image as ImageIcon,
  Layers, Maximize2, Sparkles, Wand2,
} from 'lucide-react';
import { api, enc, list } from '../../api';
import { Button, Modal, loadStoredJson } from '../../ui';
import { defaultParams } from '../../defaultParams';

function isVideoItem(item) {
  return item?.media_type === 'video' || /\.(mp4|webm)$/i.test(item?.filename || '');
}

export default function DrawRecentStrip({
  tasks = [],
  activeTasks = [],
  setParams,
  onInvalidateEpoch,
  onOpenUpscale,
  onOpenStudio,
  navigate,
  setNotice,
}) {
  const [expanded, setExpanded] = useState(() => loadStoredJson('studio-draw-recent-open', true));
  const [galleryItems, setGalleryItems] = useState([]);
  const [loadingInitial, setLoadingInitial] = useState(true);
  const [previewItem, setPreviewItem] = useState(null);

  const fetchRecentGallery = useCallback(async () => {
    try {
      const res = await api('/api/gallery?limit=6&page=1&paginated=true&exclude_manga=true&order=desc');
      const rows = Array.isArray(res?.items) ? res.items : list(res);
      setGalleryItems(rows.slice(0, 6));
    } catch {
      // Keep existing strip items on transient errors
    } finally {
      setLoadingInitial(false);
    }
  }, []);

  useEffect(() => {
    fetchRecentGallery();
    const onDirty = () => fetchRecentGallery();
    window.addEventListener('studio:gallery-dirty', onDirty);
    window.addEventListener('studio:gallery-changed', onDirty);
    return () => {
      window.removeEventListener('studio:gallery-dirty', onDirty);
      window.removeEventListener('studio:gallery-changed', onDirty);
    };
  }, [fetchRecentGallery]);

  const toggleExpanded = () => {
    setExpanded(prev => {
      const next = !prev;
      try {
        localStorage.setItem('studio-draw-recent-open', JSON.stringify(next));
      } catch {}
      return next;
    });
  };

  // Merge live completed task results + recent non-manga gallery items (up to 6)
  const recentOutputs = useMemo(() => {
    const out = [];
    const seen = new Set();
    for (const t of Array.isArray(tasks) ? tasks : []) {
      if (t?.status !== 'completed' || !Array.isArray(t.results)) continue;
      for (const r of t.results) {
        if (!r?.id || seen.has(r.id) || r.manga_only) continue;
        seen.add(r.id);
        out.push({
          ...r,
          params: { ...(t.params || {}), ...(r.params || {}) },
        });
        if (out.length >= 6) return out;
      }
    }
    for (const item of galleryItems) {
      if (!item?.id || seen.has(item.id)) continue;
      seen.add(item.id);
      out.push(item);
      if (out.length >= 6) break;
    }
    return out;
  }, [tasks, galleryItems]);

  const runningTask = activeTasks.find(t => t.status === 'running') || activeTasks[0] || null;
  const livePct = useMemo(() => {
    if (!runningTask?.progress) return null;
    const val = Number(runningTask.progress.value) || 0;
    const max = Number(runningTask.progress.max) || 0;
    if (max <= 0) return null;
    return Math.min(100, Math.max(0, Math.round((val / max) * 100)));
  }, [runningTask]);

  const handleReuseParamsAndSeed = item => {
    const ip = item?.params || {};
    onInvalidateEpoch?.();
    setParams(old => ({
      ...defaultParams,
      ...old,
      ...ip,
      project: item.project || item.album || ip.project || old.project || '',
      workflow: ip.workflow_id || ip.workflow || old.workflow || '',
      workflow_id: ip.workflow_id || ip.workflow || old.workflow_id || '',
      seed: ip.seed !== undefined && ip.seed !== null ? ip.seed : old.seed,
      loras: Array.isArray(ip.loras) ? ip.loras.map(l => ({ ...l })) : old.loras || [],
      upscale: { ...defaultParams.upscale, ...(ip.upscale || {}) },
    }));
    setPreviewItem(null);
    setNotice?.(`已复用参数与种子${ip.seed != null ? ` (Seed: ${ip.seed})` : ''}`);
  };

  const handleSendToImg2Img = item => {
    const mediaSrc = item.url || item.preview_url || item.thumbnail_url || '';
    onInvalidateEpoch?.();
    setParams(old => ({
      ...old,
      mode: 'img2img',
      workflow: '',
      workflow_id: '',
      input_image: mediaSrc,
      image: mediaSrc,
      prompt: item.params?.prompt || old.prompt || '',
      negative_prompt: item.params?.negative_prompt || old.negative_prompt || '',
      denoise: typeof old.denoise === 'number' && old.denoise > 0 && old.denoise < 1 ? old.denoise : 0.62,
    }));
    setPreviewItem(null);
    setNotice?.('已将该作品带入「图生图」参考图槽位');
  };

  const handleQuickUpscale = item => {
    const mediaSrc = item.url || item.preview_url || item.thumbnail_url || '';
    onInvalidateEpoch?.();
    if (isVideoItem(item)) {
      setParams(old => ({
        ...old,
        mode: 'video_seedvr2',
        workflow: 'video-seedvr2',
        workflow_id: 'video-seedvr2',
        source_video: item.media_url || mediaSrc,
        source_video_id: item.id,
      }));
      setPreviewItem(null);
      setNotice?.('已切换至 SeedVR2 视频高清精修模式');
      return;
    }
    setParams(old => ({
      ...old,
      input_image: mediaSrc,
      image: mediaSrc,
      upscale: { ...(old.upscale || defaultParams.upscale), enabled: true },
    }));
    setPreviewItem(null);
    if (onOpenUpscale) {
      onOpenUpscale();
    } else {
      setNotice?.('已开启高清放大配置并载入该图');
    }
  };

  const handleOpenInStudio = item => {
    const targetPipeline = isVideoItem(item) ? 'short_drama' : 'comic';
    setPreviewItem(null);
    onOpenStudio?.(targetPipeline);
  };

  const handleOpenInGallery = item => {
    const id = item?.id;
    setPreviewItem(null);
    if (id && typeof window !== 'undefined') {
      window.dispatchEvent(new CustomEvent('studio:image', { detail: id }));
    } else {
      navigate?.('gallery');
    }
  };

  return (
    <section className="draw-recent-strip" aria-label="最近出图与实时队列">
      <div className="draw-recent-header">
        <div className="draw-recent-title-group">
          <span className="draw-recent-title">
            <Sparkles size={15} />
            <span>最近出图与实时队列</span>
          </span>
          <button
            type="button"
            className={`draw-queue-pill ${activeTasks.length > 0 ? 'is-active' : ''}`}
            onClick={() => navigate?.('tasks')}
            title="点击前往任务队列查看详情"
          >
            <i className="draw-queue-dot" aria-hidden="true" />
            <span>
              {activeTasks.length > 0
                ? `排队/生成中 ${activeTasks.length}${livePct !== null ? ` · ${livePct}%` : ''}`
                : '实时队列空闲'}
            </span>
          </button>
        </div>

        <div className="draw-recent-actions">
          <Button className="mini-btn" onClick={() => navigate?.('tasks')}>
            <Cpu size={13} />
            <span>任务队列</span>
          </Button>
          <Button className="mini-btn" onClick={toggleExpanded} aria-expanded={expanded}>
            <span>{expanded ? '收起' : `展开 (${recentOutputs.length})`}</span>
            {expanded ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
          </Button>
        </div>
      </div>

      {expanded && (
        <div className="draw-recent-body">
          {recentOutputs.length > 0 ? (
            <div className="draw-recent-thumbs">
              {recentOutputs.map(item => {
                const vid = isVideoItem(item);
                const specTag = vid
                  ? `▶ ${item.duration ? `${Number(item.duration).toFixed(1)}s` : '视频'}`
                  : item.width && item.height
                    ? `${item.width}×${item.height}`
                    : '作品';
                return (
                  <button
                    key={item.id}
                    type="button"
                    className="draw-recent-thumb-btn"
                    onClick={() => setPreviewItem(item)}
                    aria-label={`快速预览最近作品：${(item.params?.prompt || item.filename || item.id).slice(0, 32)}`}
                    title={item.params?.prompt || item.filename || '点击查看快捷操作'}
                  >
                    <img
                      src={item.thumbnail_url || item.preview_url || item.url}
                      alt={item.params?.prompt || '最近生成作品'}
                      loading="lazy"
                    />
                    <span className="draw-recent-thumb-tag">{specTag}</span>
                  </button>
                );
              })}
            </div>
          ) : (
            <div className="draw-recent-empty">
              {loadingInitial
                ? '正在同步最近生成作品缩略图…'
                : '暂无最近单图/视频记录，生成完成后将在此实时展示缩略图，免离开绘图台即可复用参数或高清放大。'}
            </div>
          )}
        </div>
      )}

      {previewItem && (
        <Modal
          title={isVideoItem(previewItem) ? '最近生成视频 · 快捷工作流操作' : '最近出图速览 · 快捷工作流操作'}
          onClose={() => setPreviewItem(null)}
        >
          <div className="stack">
            <div className="draw-quick-preview-layout">
              <div className="draw-quick-preview-media">
                {isVideoItem(previewItem) ? (
                  <video
                    src={previewItem.media_url || `/api/gallery/${enc(previewItem.id)}/media`}
                    poster={previewItem.thumbnail_url}
                    controls
                    playsInline
                    muted
                  />
                ) : (
                  <img
                    src={previewItem.preview_url || previewItem.url || previewItem.thumbnail_url}
                    alt={previewItem.params?.prompt || '最近出图预览'}
                  />
                )}
              </div>

              <div className="stack" style={{ gap: '8px' }}>
                <div className="row wrap" style={{ gap: '6px' }}>
                  {previewItem.width && previewItem.height && (
                    <span className="pill tone-info">
                      {previewItem.width} × {previewItem.height}
                    </span>
                  )}
                  {previewItem.params?.seed !== undefined && previewItem.params?.seed !== null && (
                    <span className="pill tone-muted">Seed: {previewItem.params.seed}</span>
                  )}
                  {(previewItem.params?.workflow_id || previewItem.params?.workflow || previewItem.params?.model) && (
                    <span className="pill tone-muted">
                      {previewItem.params.workflow_id || previewItem.params.workflow || previewItem.params.model}
                    </span>
                  )}
                </div>

                {previewItem.params?.prompt && (
                  <p
                    className="small"
                    style={{
                      maxHeight: '84px',
                      overflowY: 'auto',
                      padding: '8px 10px',
                      borderRadius: '8px',
                      background: 'var(--subtle)',
                      border: '1px solid var(--border)',
                      lineHeight: 1.5,
                    }}
                  >
                    {previewItem.params.prompt}
                  </p>
                )}

                <div className="draw-quick-action-grid">
                  <Button primary onClick={() => handleReuseParamsAndSeed(previewItem)}>
                    <Copy size={14} />
                    复用参数与种子
                  </Button>
                  {!isVideoItem(previewItem) && (
                    <Button onClick={() => handleSendToImg2Img(previewItem)}>
                      <Wand2 size={14} />
                      带入图生图
                    </Button>
                  )}
                  <Button onClick={() => handleQuickUpscale(previewItem)}>
                    <Maximize2 size={14} />
                    {isVideoItem(previewItem) ? '一键视频高清精修' : '一键高清放大'}
                  </Button>
                  <Button onClick={() => handleOpenInStudio(previewItem)}>
                    <Layers size={14} />
                    打开创作工坊
                  </Button>
                  <Button onClick={() => handleOpenInGallery(previewItem)}>
                    <ImageIcon size={14} />
                    去图库查看
                    <ExternalLink size={12} />
                  </Button>
                </div>
              </div>
            </div>
          </div>
        </Modal>
      )}
    </section>
  );
}
