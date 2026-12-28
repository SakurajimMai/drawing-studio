import React, { useState, useEffect, useMemo, useCallback } from 'react';
import PageLayoutEditor, { EDITOR_BUBBLE_STYLES } from './PageLayoutEditor';
import {
  BookOpen,
  CheckSquare,
  Download,
  FolderOpen,
  Images,
  RefreshCw,
  Search,
  Sparkles,
  X,
} from 'lucide-react';
import { api, list } from '../../api';
import { Button, Field } from '../../ui';
import { TONE_MODES, getComposableStoryShots } from '../../creativeStudio';
import OrderedAssetChecklist from './OrderedAssetChecklist';
import AssetThumbPicker from './AssetThumbPicker';
import DramaVideoFinalizer from './DramaVideoFinalizer';
import {
  filterAndRankAssets,
  getShotKey,
  resolvePanelLinkedShot,
  selectOrderedBookletPageIds,
} from './projectDrafts';

const BOOKLET_PAGE_LIMIT = 120;
const MAX_BOOKLET_ITEMS = 300;

/**
 * Stage 4: Finalizer Panel.
 * Dispatches between Stage 4A (Visual Comic/Doujinshi halftone compositor, Webtoon strip & CBZ booklet)
 * and Stage 4B (`DramaVideoFinalizer`: Short Drama H3 video driver, timeline player & SRT export).
 */
export default function FinalizerPanel(props) {
  if (props.mode === 'video') {
    return <DramaVideoFinalizer {...props} />;
  }

  const {
    project,
    busyMsg,
    onlyProjectAssets,
    onChangeOnlyProjectAssets,
    galleryImages,
    assetCacheRef,
    mergeSelectedAssets,
    pageTemplates,
    activeTemplate,
    templateId,
    onChangeTemplateId,
    readingOrder,
    onChangeReadingOrder,
    toneMode,
    onChangeToneMode,
    gutter,
    onChangeGutter,
    background,
    onChangeBackground,
    pageFooter,
    onChangePageFooter,
    panelSlots,
    onChangePanelSlots,
    composedItem,
    bookletIds,
    onChangeBookletIds,
    bookletTitle,
    onChangeBookletTitle,
    bookletAuthor,
    onChangeBookletAuthor,
    onAutoFillPanels,
    shots,
    onComposePage,
    onExportBooklet,
    onPublishMangaBook,
    onViewGallery,
  } = props;

  const composableShots = useMemo(() => getComposableStoryShots(shots), [shots]);

  // Booklet selector state supporting search, project filter & paginated loading up to 300 pages
  const [bookletQuery, setBookletQuery] = useState('');
  const [bookletScope, setBookletScope] = useState(() =>
    onlyProjectAssets && String(project || '').trim() ? 'project' : 'all',
  );
  const [bookletBasePool, setBookletBasePool] = useState([]);
  const [bookletPool, setBookletPool] = useState([]);
  const [bookletPage, setBookletPage] = useState(1);
  const [bookletHasMore, setBookletHasMore] = useState(false);
  const [bookletLoading, setBookletLoading] = useState(false);

  const loadBookletGallery = useCallback(
    async (targetPage = 1, append = false) => {
      setBookletLoading(true);
      try {
        const cleanProj = bookletScope === 'project' ? String(project || '').trim() : '';
        const params = new URLSearchParams({
          media_type: 'image',
          paginated: 'true',
          limit: String(BOOKLET_PAGE_LIMIT),
          page: String(targetPage),
          order: 'desc',
        });
        if (cleanProj) params.set('project', cleanProj);
        if (bookletQuery.trim()) params.set('q', bookletQuery.trim());
        const res = await api(`/api/gallery?${params.toString()}`);
        const rows = list(res).filter(x => x.media_type !== 'video');
        for (const r of rows) if (r?.id) assetCacheRef?.current?.set(r.id, r);
        if (!bookletQuery.trim() && !append) {
          setBookletBasePool(rows.slice(0, MAX_BOOKLET_ITEMS));
        }
        setBookletPool(prev => {
          if (!append) return rows.slice(0, MAX_BOOKLET_ITEMS);
          const seen = new Set(prev.map(x => x.id));
          const merged = [...prev];
          for (const r of rows) {
            if (r?.id && !seen.has(r.id) && merged.length < MAX_BOOKLET_ITEMS) {
              seen.add(r.id);
              merged.push(r);
            }
          }
          return merged;
        });
        const totalLoaded = (append ? targetPage : 1) * BOOKLET_PAGE_LIMIT;
        setBookletHasMore(Boolean(res?.has_more) && totalLoaded < MAX_BOOKLET_ITEMS);
        setBookletPage(targetPage);
      } catch {
      } finally {
        setBookletLoading(false);
      }
    },
    [bookletScope, project, bookletQuery, assetCacheRef],
  );

  useEffect(() => {
    const timer = setTimeout(() => {
      loadBookletGallery(1, false);
    }, bookletQuery ? 180 : 0);
    return () => clearTimeout(timer);
  }, [bookletScope, bookletQuery, project, composedItem?.id, loadBookletGallery]);

  const mergedBookletCandidates = useMemo(() => {
    const byId = new Map();
    for (const r of bookletPool) if (r?.id) byId.set(r.id, r);
    for (const r of bookletBasePool) if (r?.id && !byId.has(r.id)) byId.set(r.id, r);
    for (const r of galleryImages || []) if (r?.id && !byId.has(r.id)) byId.set(r.id, r);
    const filtered = filterAndRankAssets(Array.from(byId.values()), {
      mediaType: 'image',
      project,
      projectScope: bookletScope,
      query: bookletQuery,
    });
    return mergeSelectedAssets(filtered, bookletIds);
  }, [bookletPool, bookletBasePool, galleryImages, project, bookletScope, bookletQuery, mergeSelectedAssets, bookletIds]);

  const handleSelectOrderedPages = () => {
    const orderedIds = selectOrderedBookletPageIds(mergedBookletCandidates, {
      project,
      onlyProject: bookletScope === 'project',
      query: bookletQuery,
      maxPages: MAX_BOOKLET_ITEMS,
    });
    onChangeBookletIds(orderedIds);
  };

  return (
    <div className="stack">
      <div className="row between wrap" style={{ gap: '8px' }}>
        <div>
          <h3>漫画整页拼版、黑白网点纸滤镜与同人志 CBZ 封装</h3>
          <p className="muted small">
            可视化点击画布分格或下方分格卡替换图片、交换分格与编辑多行对白气泡，服务端一键合成网点纸并封装标准 .cbz 电子书。
          </p>
        </div>
        <div className="row wrap" style={{ gap: '6px' }}>
          <label className="row small" style={{ gap: '5px', cursor: 'pointer' }}>
            <input
              type="checkbox"
              checked={onlyProjectAssets}
              onChange={e => onChangeOnlyProjectAssets(e.target.checked)}
            />
            <span>仅显示当前项目素材</span>
          </label>
          <Button primary className="mini-btn" onClick={onAutoFillPanels}>
            <Images size={13} />
            按分镜出图自动填入分格
          </Button>
        </div>
      </div>

      <div className="studio-composer-grid">
        <div className="stack" style={{ gap: '8px' }}>
          <PageLayoutEditor {...props} />
          <small className="muted" style={{ textAlign: 'center', display: 'block' }}>
            {activeTemplate?.name}（{readingOrder === 'rtl' ? '右→左日漫序' : '左→右条漫序'}）
          </small>
        </div>

        <div className="stack" style={{ gap: '10px' }}>
          <div className="grid-two">
            <Field label="漫画 / 条漫拼版模板">
              <select
                value={templateId}
                onChange={e => {
                  onChangePanelSlots(old => old.map(s => ({ ...s, box: undefined, layer: 0 })));
                  onChangeTemplateId(e.target.value);
                }}
              >
                {pageTemplates.map(tpl => (
                  <option key={tpl.id} value={tpl.id}>
                    {tpl.name}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="网点纸与墨线渲染模式">
              <select value={toneMode} onChange={e => onChangeToneMode(e.target.value)}>
                {TONE_MODES.map(([v, n]) => (
                  <option key={v} value={v}>
                    {n}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="阅读动线与气泡默认锚点">
              <select value={readingOrder} onChange={e => onChangeReadingOrder(e.target.value)}>
                <option value="rtl">日漫 / 同人志右起阅读（右→左日漫序）</option>
                <option value="ltr">条漫 / 国漫左起阅读（左→右条漫序）</option>
              </select>
            </Field>
            <div className="grid-two">
              <Field label="分格间距 (px)">
                <input
                  type="number"
                  min={0}
                  max={80}
                  value={gutter}
                  onChange={e => onChangeGutter(Number(e.target.value))}
                />
              </Field>
              <Field label="页脚页码（选填）">
                <input
                  value={pageFooter}
                  onChange={e => onChangePageFooter(e.target.value)}
                  placeholder="如 — 01 —"
                />
              </Field>
            </div>
          </div>

          <div className="stack" style={{ gap: '8px' }}>
            {(activeTemplate?.panels || []).map((pan, idx) => {
              const slot = panelSlots[idx] || { imageId: '', dialogue: '', bubbleStyle: 'speech' };
              const matchedShot = resolvePanelLinkedShot(slot, idx, composableShots, galleryImages);
              return (
                <div key={idx} className="studio-panel-slot-card">
                  <div className="row between wrap" style={{ gap: '6px' }}>
                    <strong>
                      #{idx + 1} · {pan.label}
                    </strong>
                    {matchedShot && (
                      <span className="pill tone-muted">关联：{matchedShot.title}</span>
                    )}
                  </div>

                  <AssetThumbPicker
                    compact
                    mediaType="image"
                    project={project}
                    defaultProjectOnly={onlyProjectAssets}
                    targetShotId={getShotKey(matchedShot)}
                    targetFrameKind="first"
                    value={slot.imageId || ''}
                    initialAssets={galleryImages}
                    assetCacheRef={assetCacheRef}
                    ariaLabel={`${pan.label} 选择图库图片`}
                    modalTitle={`选择 #${idx + 1}（${pan.label}）分格图片`}
                    placeholder="从图库选择本分格画面…"
                    onChange={nextId =>
                      onChangePanelSlots(old =>
                        old.map((s, i) => (i === idx ? { ...s, imageId: nextId } : s)),
                      )
                    }
                  />

                  <div className="row wrap" style={{ gap: '8px' }}>
                    <input
                      aria-label={`${pan.label} 气泡台词`}
                      value={slot.dialogue || ''}
                      onChange={e =>
                        onChangePanelSlots(old =>
                          old.map((s, i) => (i === idx ? { ...s, dialogue: e.target.value } : s)),
                        )
                      }
                      placeholder="输入本分格台词对白或拟声词（留空不画气泡）…"
                      style={{
                        flex: '1 1 200px',
                        padding: '6px 9px',
                        borderRadius: '7px',
                        border: '1px solid var(--line)',
                        background: 'var(--surface)',
                      }}
                    />
                    <select
                      aria-label={`${pan.label} 气泡形状`}
                      value={slot.bubbleStyle || 'speech'}
                      onChange={e =>
                        onChangePanelSlots(old =>
                          old.map((s, i) =>
                            i === idx ? { ...s, bubbleStyle: e.target.value } : s,
                          ),
                        )
                      }
                      style={{
                        padding: '6px 9px',
                        borderRadius: '7px',
                        border: '1px solid var(--line)',
                        background: 'var(--surface)',
                      }}
                    >
                      {EDITOR_BUBBLE_STYLES.map(([v, n]) => (
                        <option key={v} value={v}>
                          {n}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>
              );
            })}
          </div>

          <div className="row wrap end" style={{ gap: '8px' }}>
            <Field label="纸张底色">
              <select value={background} onChange={e => onChangeBackground(e.target.value)}>
                <option value="#ffffff">纯白印刷纸 (#FFFFFF)</option>
                <option value="#f8f5ee">日漫暖米道林纸 (#F8F5EE)</option>
                <option value="#111318">暗夜条漫黑底 (#111318)</option>
              </select>
            </Field>
            <Button primary disabled={!!busyMsg} onClick={onComposePage}>
              <Sparkles size={15} />
              合成整页漫画并归档入库
            </Button>
          </div>
        </div>
      </div>

      {composedItem && (
        <div className="studio-composed-preview">
          <img
            src={composedItem.thumbnail_url || composedItem.preview_url}
            alt="最新合成页预览"
          />
          <div className="grow">
            <strong>
              最新合成作品已入库：{composedItem.width}×{composedItem.height}
            </strong>
            <p className="small muted">{composedItem.params?.prompt || composedItem.filename}</p>
          </div>
          <Button className="mini-btn" onClick={onViewGallery}>
            前往漫画书架查看
          </Button>
        </div>
      )}

      <div className="studio-char-card">
        <div className="row between wrap" style={{ gap: '8px' }}>
          <div>
            <h3>同人志成册页码编排与标准 CBZ / 条漫长图导出</h3>
            <small className="muted">
              支持 65–300 页长篇刊物分页检索与页序自动识别（封面 → P01..Pn），一键导出带 ComicInfo.xml 元数据的 .cbz 电子书或竖屏条漫长图。
            </small>
          </div>
          <div className="row wrap" style={{ gap: '6px' }}>
            <Button
              primary
              className="mini-btn"
              disabled={!mergedBookletCandidates.length}
              onClick={handleSelectOrderedPages}
            >
              <CheckSquare size={13} />
              按 P01..Pn 页序一键全选
            </Button>
            {bookletIds.length > 0 && (
              <Button className="mini-btn" onClick={() => onChangeBookletIds([])}>
                清空已选 ({bookletIds.length})
              </Button>
            )}
          </div>
        </div>

        <div className="studio-picker-toolbar">
          <div className="studio-picker-scope-tabs" role="tablist" aria-label="成册素材筛选范围">
            <button
              type="button"
              role="tab"
              aria-selected={bookletScope === 'project'}
              disabled={!String(project || '').trim()}
              className={`studio-scope-tab ${bookletScope === 'project' ? 'active' : ''}`}
              onClick={() => setBookletScope('project')}
            >
              <FolderOpen size={13} />
              当前项目{project ? `（${project}）` : ''}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={bookletScope === 'all'}
              className={`studio-scope-tab ${bookletScope === 'all' ? 'active' : ''}`}
              onClick={() => setBookletScope('all')}
            >
              全部素材
            </button>
          </div>

          <div className="studio-picker-search">
            <Search size={14} className="muted" />
            <input
              type="search"
              aria-label="搜索成册页码与素材"
              value={bookletQuery}
              onChange={e => setBookletQuery(e.target.value)}
              placeholder="搜索 P01..Pn 页码 / 封面 / 提示词 / 文件名…"
            />
            {bookletQuery && (
              <button
                type="button"
                className="studio-picker-clear-q"
                aria-label="清空页码搜索"
                onClick={() => setBookletQuery('')}
              >
                <X size={13} />
              </button>
            )}
          </div>

          <span className="pill tone-muted">
            已选 {bookletIds.length} 页 / 候选 {mergedBookletCandidates.length} 项
          </span>
        </div>

        <div className="grid-two">
          <Field label="刊物 / 作品标题 (Title)">
            <input
              value={bookletTitle}
              onChange={e => onChangeBookletTitle(e.target.value)}
              placeholder={project || '例如：星屑残响 Vol.1'}
            />
          </Field>
          <Field label="作者 / 同人社团 (Circle / Writer)">
            <input
              value={bookletAuthor}
              onChange={e => onChangeBookletAuthor(e.target.value)}
              placeholder="例如：Drawing Studio Circle"
            />
          </Field>
        </div>

        <OrderedAssetChecklist
          items={mergedBookletCandidates}
          selectedIds={bookletIds}
          onChangeIds={onChangeBookletIds}
          unitWord="页"
          moveLabelPrefix="页码"
          emptyText="当前筛选下暂无图片素材，先在步骤 3 生成漫画分格或切换到「全部素材」即可打包成册。"
        />

        {(bookletHasMore || bookletLoading) && (
          <div className="row" style={{ justifyContent: 'center' }}>
            <Button
              className="mini-btn"
              disabled={bookletLoading}
              onClick={() => loadBookletGallery(bookletPage + 1, true)}
            >
              <RefreshCw size={13} />
              {bookletLoading
                ? '正在加载更多页码…'
                : `加载更多页码素材（已载入 ${bookletPool.length} / 上限 ${MAX_BOOKLET_ITEMS} 页）`}
            </Button>
          </div>
        )}

        <div className="row wrap end" style={{ gap: '8px' }}>
          <Button
            disabled={!!busyMsg || !bookletIds.length}
            onClick={() => onExportBooklet('webtoon_strip')}
          >
            拼接为竖屏条漫长图 ({bookletIds.length})
          </Button>
          <Button
            disabled={!!busyMsg || !bookletIds.length}
            onClick={() => onExportBooklet('cbz')}
          >
            <Download size={15} />
            导出 .CBZ 漫画包 ({bookletIds.length} 页)
          </Button>
          {onPublishMangaBook && (
            <Button
              primary
              disabled={!!busyMsg || !bookletIds.length}
              onClick={() => onPublishMangaBook(true)}
            >
              <BookOpen size={15} />
              上架至漫画书架并阅读 ({bookletIds.length} 页)
            </Button>
          )}
        </div>
      </div>
    </div>
  );
}
