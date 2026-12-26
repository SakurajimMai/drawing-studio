import React from 'react';
import { BookOpen, Download, Images, Sparkles } from 'lucide-react';
import { Button, Field } from '../../ui';
import { BUBBLE_STYLES, TONE_MODES } from '../../creativeStudio';
import OrderedAssetChecklist from './OrderedAssetChecklist';
import DramaVideoFinalizer from './DramaVideoFinalizer';

/**
 * Stage 4: Finalizer Panel.
 * Dispatches between Stage 4A (Comic/Doujinshi halftone compositor, Webtoon strip & CBZ booklet)
 * and Stage 4B (`DramaVideoFinalizer`: Short Drama H3 video driver & FFmpeg episode concat).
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
    onComposePage,
    onExportBooklet,
    onPublishMangaBook,
    onViewGallery,
  } = props;

  return (
    <div className="stack">
      <div className="row between wrap" style={{ gap: '8px' }}>
        <div>
          <h3>漫画整页拼版、黑白网点纸滤镜与同人志 CBZ 封装</h3>
          <p className="muted small">
            将图库已生成的分格图置入标准版式，服务端自动完成裁切拼合、真·半色调网点化与对白气泡绘制，支持一键打包标准 .cbz 电子刊物。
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
          <Button className="mini-btn" onClick={onAutoFillPanels}>
            <Images size={13} />
            一键填入最新图库图片与台词
          </Button>
        </div>
      </div>

      <div className="studio-composer-grid">
        <div className="stack" style={{ gap: '8px' }}>
          <div
            className="studio-layout-minimap"
            aria-label="漫画版式缩略示意图"
            style={{
              aspectRatio: `${activeTemplate?.canvas_width || 1200} / ${activeTemplate?.canvas_height || 1700}`,
              maxHeight: '360px',
              margin: '0 auto',
            }}
          >
            {(activeTemplate?.panels || []).map((pan, idx) => {
              const [rx1, ry1, rx2, ry2] = pan.box;
              const chosenImg =
                galleryImages.find(g => g.id === panelSlots[idx]?.imageId) ||
                assetCacheRef.current.get(panelSlots[idx]?.imageId);
              return (
                <div
                  key={idx}
                  className="studio-minimap-cell"
                  style={{
                    left: `${rx1 * 100}%`,
                    top: `${ry1 * 100}%`,
                    width: `${(rx2 - rx1) * 100}%`,
                    height: `${(ry2 - ry1) * 100}%`,
                  }}
                >
                  {chosenImg && <img src={chosenImg.thumbnail_url || chosenImg.preview_url} alt={pan.label} />}
                  <span>#{idx + 1}</span>
                </div>
              );
            })}
          </div>
          <small className="muted" style={{ textAlign: 'center', display: 'block' }}>
            {activeTemplate?.name}（{readingOrder === 'rtl' ? '日漫右起 ←' : '左起 →'}）
          </small>
        </div>

        <div className="stack" style={{ gap: '10px' }}>
          <div className="grid-two">
            <Field label="漫画 / 条漫拼版模板">
              <select value={templateId} onChange={e => onChangeTemplateId(e.target.value)}>
                {pageTemplates.map(tpl => (
                  <option key={tpl.id} value={tpl.id}>{tpl.name}</option>
                ))}
              </select>
            </Field>
            <Field label="网点纸与墨线渲染模式">
              <select value={toneMode} onChange={e => onChangeToneMode(e.target.value)}>
                {TONE_MODES.map(([v, n]) => (
                  <option key={v} value={v}>{n}</option>
                ))}
              </select>
            </Field>
            <Field label="阅读动线与气泡默认锚点">
              <select value={readingOrder} onChange={e => onChangeReadingOrder(e.target.value)}>
                <option value="rtl">日漫 / 同人志右起阅读 (RTL)</option>
                <option value="ltr">条漫 / 国漫左起阅读 (LTR)</option>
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
              return (
                <div key={idx} className="studio-panel-slot-card">
                  <div className="row between wrap" style={{ gap: '8px' }}>
                    <strong>{pan.label}</strong>
                    <select
                      aria-label={`${pan.label} 选择图库图片`}
                      value={slot.imageId}
                      onChange={e =>
                        onChangePanelSlots(old =>
                          old.map((s, i) => (i === idx ? { ...s, imageId: e.target.value } : s)),
                        )
                      }
                      style={{ flex: '1 1 200px', padding: '5px 8px', borderRadius: '7px', border: '1px solid var(--line)', background: 'var(--subtle)' }}
                    >
                      <option value="">选择图库已生成图片…</option>
                      {galleryImages.map(img => (
                        <option key={img.id} value={img.id}>
                          {img.project ? `[${img.project}] ` : ''}{img.width}×{img.height} · {(img.params?.prompt || img.filename || img.id).slice(0, 26)}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="row wrap" style={{ gap: '8px' }}>
                    <input
                      aria-label={`${pan.label} 气泡台词`}
                      value={slot.dialogue}
                      onChange={e =>
                        onChangePanelSlots(old =>
                          old.map((s, i) => (i === idx ? { ...s, dialogue: e.target.value } : s)),
                        )
                      }
                      placeholder="输入本格式的台词对白或拟声词（留空不画气泡）…"
                      style={{ flex: '1 1 200px', padding: '6px 9px', borderRadius: '7px', border: '1px solid var(--line)', background: 'var(--surface)' }}
                    />
                    <select
                      aria-label={`${pan.label} 气泡形状`}
                      value={slot.bubbleStyle}
                      onChange={e =>
                        onChangePanelSlots(old =>
                          old.map((s, i) => (i === idx ? { ...s, bubbleStyle: e.target.value } : s)),
                        )
                      }
                      style={{ padding: '6px 9px', borderRadius: '7px', border: '1px solid var(--line)', background: 'var(--surface)' }}
                    >
                      {BUBBLE_STYLES.map(([v, n]) => (
                        <option key={v} value={v}>{n}</option>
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
          <img src={composedItem.thumbnail_url || composedItem.preview_url} alt="最新合成页预览" />
          <div className="grow">
            <strong>最新合成作品已入库：{composedItem.width}×{composedItem.height}</strong>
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
              勾选并调整页序（如：封面 → 三视图设定 → 内页 P01..Pn），一键导出带 ComicInfo.xml 元数据的 .cbz 电子书或竖屏长图。
            </small>
          </div>
          <Button
            className="mini-btn"
            onClick={() => onChangeBookletIds(galleryImages.slice(0, 12).map(g => g.id))}
          >
            一键载入最近 {Math.min(12, galleryImages.length)} 页
          </Button>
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
          items={mergeSelectedAssets(galleryImages.slice(0, 24), bookletIds)}
          selectedIds={bookletIds}
          onChangeIds={onChangeBookletIds}
          unitWord="页"
          moveLabelPrefix="页码"
          emptyText="当前筛选下暂无图片素材，先在步骤 3 生成漫画分格即可打包成册。"
        />

        <div className="row wrap end" style={{ gap: '8px' }}>
          <Button disabled={!!busyMsg || !bookletIds.length} onClick={() => onExportBooklet('webtoon_strip')}>
            拼接为竖屏条漫长图 ({bookletIds.length})
          </Button>
          <Button disabled={!!busyMsg || !bookletIds.length} onClick={() => onExportBooklet('cbz')}>
            <Download size={15} />
            导出 .CBZ 漫画包 ({bookletIds.length} 页)
          </Button>
          {onPublishMangaBook && (
            <Button primary disabled={!!busyMsg || !bookletIds.length} onClick={() => onPublishMangaBook(true)}>
              <BookOpen size={15} />
              上架至漫画书架并阅读 ({bookletIds.length} 页)
            </Button>
          )}
        </div>
      </div>
    </div>
  );
}
