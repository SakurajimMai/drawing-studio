import React from 'react';
import { Upload, Clock, FileText, Brush, LayoutGrid } from 'lucide-react';
import { Button, IconButton, Field, NumberField, Section } from '../../ui';
import { H3VideoInputsSection } from './H3VideoMatrixSection';
import RegionalComicSection from './RegionalComicSection';

export default function DrawMediaAndPromptSection({
  params: p,
  setParams,
  set,
  tab,
  setTab,
  showHistory,
  setShowHistory,
  history,
  isVideoRefine,
  isImageSeedvr2,
  isAnySeedvr2,
  isAnyVideo,
  isH3Video,
  videoMode,
  galleryVideos,
  uploading,
  refs,
  kfs,
  kfIndices,
  timing,
  selectedWorkflow,
  isLayoutPrompt,
  parsedLayout,
  onInvalidateEpoch,
  onFileChange,
  onUploadSourceVideo,
  onUploadReferences,
  onUploadKeyframes,
  onSetKeyframeFrame,
  onOpenMaskEditor,
  onOpenLayoutModal,
  onOpenParser,
  onOpenStudio,
  setNotice,
}) {
  return (
    <>
      {isVideoRefine && (
        <Section title="选择待精修视频">
          <div className="stack" style={{ gap: '12px' }}>
            <Field label="从图库选择已生成视频">
              <select
                aria-label="从图库选择待精修视频"
                value={p.source_video_id || ''}
                onChange={e => {
                  const vid = e.target.value;
                  const found = galleryVideos.find(v => v.id === vid);
                  setParams(old => ({ ...old, source_video_id: vid, source_video: found ? found.filename || '' : '', parent_id: vid || undefined }));
                }}
              >
                <option value="">请选择图库视频，或下方上传本地文件…</option>
                {galleryVideos.map(v => (
                  <option key={v.id} value={v.id}>
                    {v.width}×{v.height} · {(v.duration || 0).toFixed(1)}s · {(v.params?.prompt || v.filename || v.id).slice(0, 28)}
                  </option>
                ))}
              </select>
            </Field>
            <label className="upload-field">
              <Upload size={17} />
              <span>{uploading === 'source_video' ? '正在上传源视频…' : p.source_video ? '更换上传视频' : '上传本地待精修视频（mp4 / webm）'}</span>
              <input
                aria-label="SeedVR2 待精修视频"
                type="file"
                accept="video/mp4,video/webm,video/quicktime"
                disabled={!!uploading}
                onChange={e => { onUploadSourceVideo(e.target.files[0]); e.target.value = ''; }}
              />
            </label>
            {p.source_video && <p className="file-path">当前源视频：{p.source_video}</p>}
          </div>
        </Section>
      )}

      {!isAnyVideo && ['img2img', 'inpaint', 'hires', 'upscale', 'seedvr2', 'supir'].includes(p.mode) && (
        <Section title={isImageSeedvr2 ? '选择待精修图片' : '参考图片与重绘'}>
          <div className="stack">
            <label className="upload-field">
              <Upload size={17} />
              <span>{uploading === 'input_image' ? '正在上传…' : p.input_image ? (isImageSeedvr2 ? '更换待精修图片' : '更换参考图片') : (isImageSeedvr2 ? '上传待精修图片' : '上传参考图片')}</span>
              <input type="file" accept="image/*" disabled={!!uploading} onChange={e => onFileChange('input_image', e.target.files[0])} />
            </label>
            {p.input_image && <p className="file-path">已选择：{p.input_image}</p>}
            {p.mode === 'inpaint' && (
              <>
                <div className="row" style={{ gap: '8px', alignItems: 'center' }}>
                  <label className="upload-field" style={{ flex: 1 }}>
                    <Upload size={17} />
                    {uploading === 'mask' ? '正在上传…' : p.mask ? '更换蒙版' : '上传蒙版（白色区域重绘）'}
                    <input type="file" accept="image/*" disabled={!!uploading} onChange={e => onFileChange('mask', e.target.files[0])} />
                  </label>
                  <Button disabled={!p.input_image} onClick={onOpenMaskEditor}>
                    <Brush size={16} />
                    画蒙版
                  </Button>
                </div>
                {p.mask && <p className="file-path">蒙版：{p.mask}</p>}
              </>
            )}
            {!isImageSeedvr2 && (
              <NumberField label="降噪强度 Denoise" min={0} max={1} step={0.05} value={p.denoise} onChange={v => set('denoise', v)} />
            )}
          </div>
        </Section>
      )}

      <H3VideoInputsSection
        videoMode={videoMode}
        params={p}
        setParams={setParams}
        set={set}
        setTab={setTab}
        galleryVideos={galleryVideos}
        uploading={uploading}
        refs={refs}
        kfs={kfs}
        kfIndices={kfIndices}
        timing={timing}
        onInvalidateEpoch={onInvalidateEpoch}
        onUploadSourceVideo={onUploadSourceVideo}
        onUploadReferences={onUploadReferences}
        onUploadKeyframes={onUploadKeyframes}
        onSetKeyframeFrame={onSetKeyframeFrame}
      />

      {!isAnySeedvr2 && (
        <Section
          title={isH3Video ? '视频运镜与音效提示词' : '提示词'}
          action={
            <div className="row" style={{ gap: '4px' }}>
              {!isH3Video && (
                <Button className="mini-btn" onClick={onOpenLayoutModal} title="MOSS 原生 JSON 像素坐标排版编辑器">
                  <LayoutGrid size={14} />
                  坐标排版
                </Button>
              )}
              <IconButton icon={FileText} label="识别文本正负提示词" onClick={onOpenParser} />
              <IconButton icon={Clock} label="提示词历史" onClick={() => setShowHistory(!showHistory)} />
            </div>
          }
        >
          <div className="tabs">
            <button type="button" className={tab === 'prompt' ? 'active' : ''} onClick={() => setTab('prompt')}>正向提示词</button>
            {!isH3Video && (
              <button type="button" className={tab === 'negative_prompt' ? 'active' : ''} onClick={() => setTab('negative_prompt')}>负向提示词</button>
            )}
          </div>
          <textarea
            className="prompt"
            aria-label={tab === 'prompt' ? '正向提示词' : '负向提示词'}
            placeholder={isH3Video ? '描述镜头运动、动作过渡；可用换行加 Audio: 描述背景声效…' : tab === 'prompt' ? '描述你想画的内容…' : '不希望出现的内容…'}
            value={p[tab] || ''}
            onChange={e => set(tab, e.target.value)}
          />
          <div className="row between muted small" style={{ marginTop: '6px' }}>
            <span>{isH3Video ? '支持末尾换行写 Audio: 音效描述' : tab === 'prompt' ? 'Prompt' : 'Negative prompt'}</span>
            <span>{(p[tab] || '').length} 字符</span>
          </div>

          <RegionalComicSection
            params={p}
            setParams={setParams}
            set={set}
            tab={tab}
            isH3Video={isH3Video}
            selectedWorkflow={selectedWorkflow}
            isLayoutPrompt={isLayoutPrompt}
            parsedLayout={parsedLayout}
            onOpenLayoutModal={onOpenLayoutModal}
            onOpenStudio={onOpenStudio}
            setNotice={setNotice}
          />

          {showHistory && (
            <div className="history-list">
              {history.length ? (
                history.map((h, i) => (
                  <button type="button" key={i} onClick={() => { set('prompt', h); setTab('prompt'); setShowHistory(false); }}>
                    {h}
                  </button>
                ))
              ) : (
                <p className="muted">生成后会保留最近的提示词。</p>
              )}
            </div>
          )}
        </Section>
      )}
    </>
  );
}
