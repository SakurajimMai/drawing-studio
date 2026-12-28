import React, { useState, useMemo } from 'react';
import {
  Check,
  Clock,
  FileText,
  Film,
  Image as ImageIcon,
  Loader2,
  Play,
  Sparkles,
  Video,
} from 'lucide-react';
import { saveBlobDownload, enc, IS_DEMO } from '../../api';
import { Button, Field, Modal } from '../../ui';
import OrderedAssetChecklist from './OrderedAssetChecklist';
import AssetThumbPicker, { resolveAssetThumbUrl } from './AssetThumbPicker';
import {
  buildDramaSrtSubtitles,
  estimateTimelineClipDuration,
  getShotKey,
} from './projectDrafts';

function resolveVideoPlayUrl(videoItem) {
  if (!videoItem) return '';
  if (videoItem.media_url) return videoItem.media_url;
  if (videoItem.url) return videoItem.url;
  if (!IS_DEMO && videoItem.id) return `/api/gallery/${enc(videoItem.id)}/download`;
  return '';
}

/**
 * Stage 4B Sub-Panel: Short Drama MiniMax H3 Video Driver, Visual First/Last/Clip Strip,
 * Episode Timeline Player, Total Duration Estimator & 1-Click .SRT Subtitle Exporter.
 */
export default function DramaVideoFinalizer({
  project = '',
  chapter = '',
  busyMsg,
  onlyProjectAssets,
  onChangeOnlyProjectAssets,
  galleryImages = [],
  galleryVideos = [],
  assetCacheRef,
  mergeSelectedAssets,
  shots = [],
  shotStatuses = {},
  h3Route,
  onChangeH3Route,
  h3Precision,
  onChangeH3Precision,
  h3Tier,
  onChangeH3Tier,
  frameInterp,
  onChangeFrameInterp,
  shotBindings = {},
  onChangeShotBindings,
  concatVideoIds = [],
  timeline = {},
  setTimeline,
  onChangeConcatVideoIds,
  trimOverlapFrames,
  onChangeTrimOverlapFrames,
  onAutoMatchDramaBindings,
  onDriveShotVideo,
  onConcatDramaVideos,
  setNotice,
}) {
  const [previewVideo, setPreviewVideo] = useState(null);
  const [inlineErr, setInlineErr] = useState('');

  const allKnownVideos = useMemo(
    () =>
      mergeSelectedAssets(galleryVideos, [
        ...concatVideoIds,
        ...Object.values(shotBindings).flatMap(b => [b?.videoId, b?.sourceVideoId]),
      ]),
    [mergeSelectedAssets, galleryVideos, concatVideoIds, shotBindings],
  );

  const allKnownImages = useMemo(
    () =>
      mergeSelectedAssets(
        galleryImages,
        Object.values(shotBindings).flatMap(b => [b?.firstImageId, b?.lastImageId]),
      ),
    [mergeSelectedAssets, galleryImages, shotBindings],
  );

  const findImage = id =>
    id ? allKnownImages.find(x => x.id === id) || assetCacheRef?.current?.get(id) || null : null;
  const findVideo = id =>
    id ? allKnownVideos.find(x => x.id === id) || assetCacheRef?.current?.get(id) || null : null;

  const timelineStats = useMemo(() => {
    const rows = concatVideoIds.map((id, idx) => {
      const video = findVideo(id);
      const matchedShot =
        shots.find(s => shotBindings[getShotKey(s)]?.videoId === id) ||
        shots.find(s => getShotKey(s) && getShotKey(s) === String(video?.params?.studio_shot_id || '')) ||
        shots[idx] ||
        null;
      const clip = timeline[id] || {};
      const est = estimateTimelineClipDuration(clip, video, matchedShot, trimOverlapFrames, idx);
      return { id, video, matchedShot, clip, est };
    });

    const totalSec =
      rows.length > 0
        ? rows.reduce((sum, r) => sum + r.est.duration, 0)
        : shots.reduce((sum, s, idx) => {
            const est = estimateTimelineClipDuration({}, null, s, trimOverlapFrames, idx);
            return sum + est.duration;
          }, 0);

    return {
      rows,
      totalSeconds: Number(totalSec.toFixed(1)),
    };
  }, [concatVideoIds, timeline, trimOverlapFrames, shots, shotBindings, allKnownVideos]);

  const handleExportSrt = async () => {
    setInlineErr('');
    const built = buildDramaSrtSubtitles({
      concatVideoIds,
      timeline,
      videos: allKnownVideos,
      shots,
      shotBindings,
      trimOverlapFrames,
    });
    if (!built.srt) {
      setInlineErr('当前时间轴或分镜中暂无台词字幕内容，请先在时间轴或分镜台词栏填写字幕。');
      return;
    }
    const baseName =
      [project, chapter]
        .map(s => String(s || '').trim())
        .filter(Boolean)
        .join('_') || 'short_drama_subtitles';
    const blob = new Blob([built.srt], { type: 'text/plain;charset=utf-8' });
    await saveBlobDownload(blob, `${baseName}.srt`);
    setNotice?.(`已导出标准 SRT 字幕：${baseName}.srt（共 ${built.cueCount} 条时间轴字幕，总长 ${built.totalDuration}s）`);
  };

  return (
    <div className="stack">
      <div className="row between wrap" style={{ gap: '8px' }}>
        <div>
          <h3>短剧视频驱动与成片无痕拼装车间（MiniMax H3 + RIFE + FFmpeg）</h3>
          <p className="muted small">
            可视化绑定每镜首尾关键帧与生成片段，支持单镜内联视频预览、全片时长预估与一键导出标准 .SRT 时间轴字幕文件。
          </p>
        </div>
        <div className="row wrap" style={{ gap: '8px' }}>
          <label className="row small" style={{ gap: '5px', cursor: 'pointer' }}>
            <input
              type="checkbox"
              checked={onlyProjectAssets}
              onChange={e => onChangeOnlyProjectAssets(e.target.checked)}
            />
            <span>仅显示当前项目素材</span>
          </label>
          {onAutoMatchDramaBindings && (
            <Button primary className="mini-btn" onClick={onAutoMatchDramaBindings}>
              <Sparkles size={13} />
              按镜号自动匹配首尾帧与视频
            </Button>
          )}
        </div>
      </div>

      <div className="grid-two drama-controls">
        <Field label="H3 视频控制路线">
          <select value={h3Route} onChange={e => onChangeH3Route(e.target.value)}>
            <option value="keyframes">路线A · 首帧 / 首尾关键帧闭环（防崩脸漂移推荐）</option>
            <option value="continue">路线B · 承接上一镜视频尾段惯性续写</option>
            <option value="ref">多角色定妆参考图驱动 (Ref2V)</option>
          </select>
        </Field>
        <div className="grid-two">
          <Field label="模型精度与步数">
            <select
              value={`${h3Precision}:${h3Tier}`}
              onChange={e => {
                const [prec, tr] = e.target.value.split(':');
                onChangeH3Precision(prec);
                onChangeH3Tier(tr);
              }}
            >
              <option value="int8:fast8">INT8 · 8步极速（L4/A100 推荐）</option>
              <option value="int8:hq20">INT8 · 20步高画质</option>
              <option value="bf16:fast8">BF16 · 8步原精（G4/H100）</option>
            </select>
          </Field>
          <Field label="RIFE 丝滑补帧">
            <select value={frameInterp} onChange={e => onChangeFrameInterp(e.target.value)}>
              <option value="off">原生 24 fps</option>
              <option value="48">RIFE 48 fps (2×)</option>
              <option value="60">RIFE 60 fps</option>
            </select>
          </Field>
        </div>
      </div>

      <div className="stack" style={{ gap: '10px' }}>
        {shots.map((shot, idx) => {
          const key = getShotKey(shot);
          const bind = shotBindings[key] || {};
          const vidStatus = shotStatuses?.[key]?.video;
          const setBind = patch => {
            onChangeShotBindings(old => ({
              ...old,
              [key]: { ...(old[key] || {}), ...patch },
            }));
            if (patch.videoId) {
              onChangeConcatVideoIds(prev =>
                prev.includes(patch.videoId) ? prev : [...prev, patch.videoId],
              );
              if (shot.dialogue) {
                setTimeline(prev => ({
                  ...prev,
                  [patch.videoId]: {
                    ...(prev[patch.videoId] || {}),
                    subtitle: prev[patch.videoId]?.subtitle || shot.dialogue,
                  },
                }));
              }
            }
          };

          const firstObj = findImage(bind.firstImageId);
          const lastObj = findImage(bind.lastImageId);
          const clipObj = findVideo(bind.videoId);
          const firstThumb = bind.firstImageId ? resolveAssetThumbUrl(firstObj, bind.firstImageId) : '';
          const lastThumb = bind.lastImageId ? resolveAssetThumbUrl(lastObj, bind.lastImageId) : '';
          const clipThumb = bind.videoId ? resolveAssetThumbUrl(clipObj, bind.videoId) : '';

          return (
            <div key={key || idx} className="studio-shot-card">
              <div className="row between wrap" style={{ gap: '8px' }}>
                <div className="row wrap" style={{ gap: '6px' }}>
                  <strong>
                    {shot.title}（{shot.duration_seconds || 5}s）
                  </strong>
                  {vidStatus && vidStatus.state !== 'idle' && (
                    <span
                      className={`pill ${
                        vidStatus.state === 'completed'
                          ? 'tone-ok'
                          : vidStatus.state === 'failed'
                            ? 'tone-danger'
                            : 'tone-info'
                      }`}
                    >
                      {vidStatus.state === 'running' && (
                        <Loader2 size={11} className="studio-spin" />
                      )}{' '}
                      {vidStatus.label}
                    </span>
                  )}
                  {shot.dialogue && (
                    <span className="pill tone-muted truncate" style={{ maxWidth: 260 }}>
                      台词：{shot.dialogue}
                    </span>
                  )}
                </div>
                <Button
                  primary
                  className="mini-btn"
                  disabled={!!busyMsg || vidStatus?.state === 'queued' || vidStatus?.state === 'running'}
                  onClick={() => onDriveShotVideo(shot, idx)}
                >
                  <Film size={13} />
                  {vidStatus?.state === 'queued'
                    ? '视频排队中…'
                    : vidStatus?.state === 'running'
                      ? vidStatus.label || '视频生成中…'
                      : vidStatus?.state === 'failed'
                        ? '重试驱动本镜视频'
                        : '驱动生成本镜视频'}
                </Button>
              </div>

              {/* Visual First Frame / Last Frame / Clip Thumbnail Strip */}
              <div className="studio-drama-thumb-strip" aria-label={`${shot.title} 首尾帧与视频片段速览`}>
                <div className={`studio-strip-slot ${firstThumb ? 'filled' : ''}`}>
                  <div className="studio-strip-media">
                    {firstThumb ? (
                      <img src={firstThumb} alt="首帧缩略图" loading="lazy" />
                    ) : (
                      <ImageIcon size={18} />
                    )}
                    <span className="studio-strip-badge">首帧</span>
                  </div>
                  <small className="truncate">
                    {firstObj ? `${firstObj.width}×${firstObj.height}` : '未绑定首帧'}
                  </small>
                </div>

                <div className={`studio-strip-slot ${lastThumb ? 'filled' : ''}`}>
                  <div className="studio-strip-media">
                    {lastThumb ? (
                      <img src={lastThumb} alt="尾帧缩略图" loading="lazy" />
                    ) : (
                      <ImageIcon size={18} />
                    )}
                    <span className="studio-strip-badge">尾帧</span>
                  </div>
                  <small className="truncate">
                    {lastObj ? `${lastObj.width}×${lastObj.height}` : '选填尾帧'}
                  </small>
                </div>

                <div className={`studio-strip-slot ${bind.videoId ? 'filled is-video' : ''}`}>
                  <button
                    type="button"
                    className="studio-strip-media"
                    disabled={!clipObj}
                    title={clipObj ? '点击播放本镜生成视频' : '尚未绑定生成视频'}
                    onClick={() => clipObj && setPreviewVideo({ video: clipObj, title: shot.title })}
                  >
                    {clipThumb ? (
                      <img src={clipThumb} alt="视频缩略图" loading="lazy" />
                    ) : (
                      <Video size={18} />
                    )}
                    <span className="studio-strip-badge">视频片段</span>
                    {clipObj && (
                      <span className="studio-strip-play">
                        <Play size={12} />
                      </span>
                    )}
                  </button>
                  <small className="truncate">
                    {clipObj
                      ? `${Number(clipObj.duration || shot.duration_seconds || 5).toFixed(1)}s · 点击预览`
                      : '待生成或绑定'}
                  </small>
                </div>
              </div>

              {h3Route === 'continue' ? (
                <div className="studio-drama-pickers-grid">
                  <Field label="选择上一镜源视频（取尾帧惯性续写）">
                    <AssetThumbPicker
                      compact
                      mediaType="video"
                      project={project}
                      defaultProjectOnly={onlyProjectAssets}
                      value={bind.sourceVideoId || ''}
                      initialAssets={allKnownVideos}
                      assetCacheRef={assetCacheRef}
                      ariaLabel={`${shot.title} 上一镜源视频`}
                      modalTitle={`选择「${shot.title}」续写源视频`}
                      placeholder="从图库选择上一镜视频…"
                      onChange={nextId => setBind({ sourceVideoId: nextId })}
                    />
                  </Field>
                  <Field label="绑定目标收束尾帧（选填）">
                    <AssetThumbPicker
                      compact
                      mediaType="image"
                      project={project}
                      defaultProjectOnly={onlyProjectAssets}
                      targetShotId={key}
                      targetFrameKind="last"
                      value={bind.lastImageId || ''}
                      initialAssets={allKnownImages}
                      assetCacheRef={assetCacheRef}
                      ariaLabel={`${shot.title} 收束尾帧`}
                      modalTitle={`选择「${shot.title}」目标尾帧`}
                      placeholder="选填目标尾帧图片…"
                      onChange={nextId => setBind({ lastImageId: nextId })}
                    />
                  </Field>
                  <Field label="本镜已生成视频片段 (Generated Clip)">
                    <AssetThumbPicker
                      compact
                      mediaType="video"
                      project={project}
                      defaultProjectOnly={onlyProjectAssets}
                      targetShotId={key}
                      targetFrameKind="video"
                      value={bind.videoId || ''}
                      initialAssets={allKnownVideos}
                      assetCacheRef={assetCacheRef}
                      ariaLabel={`${shot.title} 已生成视频`}
                      modalTitle={`绑定「${shot.title}」已生成视频片段`}
                      placeholder="绑定本镜视频片段（自动加入时间轴）…"
                      onChange={nextId => setBind({ videoId: nextId })}
                    />
                  </Field>
                  <Field label="惯性重叠帧数（拼接时同步裁剪）">
                    <select
                      value={bind.continueFrames || 5}
                      onChange={e => {
                        const cf = Number(e.target.value);
                        setBind({ continueFrames: cf });
                        onChangeTrimOverlapFrames(cf);
                      }}
                    >
                      <option value={5}>5 帧重叠（约 0.21s · 动作灵敏）</option>
                      <option value={22}>22 帧重叠（约 0.92s · 强惯性连贯）</option>
                    </select>
                  </Field>
                </div>
              ) : (
                <div className="studio-drama-pickers-triple">
                  <Field label={h3Route === 'ref' ? '主角色参考图 1' : '首帧定妆图 (First Frame)'}>
                    <AssetThumbPicker
                      compact
                      mediaType="image"
                      project={project}
                      defaultProjectOnly={onlyProjectAssets}
                      targetShotId={key}
                      targetFrameKind="first"
                      value={bind.firstImageId || ''}
                      initialAssets={allKnownImages}
                      assetCacheRef={assetCacheRef}
                      ariaLabel={`${shot.title} 首帧图片`}
                      modalTitle={`选择「${shot.title}」首帧定妆图`}
                      placeholder="从图库选择首帧图片…"
                      onChange={nextId => setBind({ firstImageId: nextId })}
                    />
                  </Field>
                  <Field label={h3Route === 'ref' ? '副角色/场景参考图 2' : '尾帧收束图 (Last Frame · 选填)'}>
                    <AssetThumbPicker
                      compact
                      mediaType="image"
                      project={project}
                      defaultProjectOnly={onlyProjectAssets}
                      targetShotId={key}
                      targetFrameKind="last"
                      value={bind.lastImageId || ''}
                      initialAssets={allKnownImages}
                      assetCacheRef={assetCacheRef}
                      ariaLabel={`${shot.title} 尾帧图片`}
                      modalTitle={`选择「${shot.title}」尾帧收束图`}
                      placeholder="不绑尾帧（纯首帧单向驱动）"
                      onChange={nextId => setBind({ lastImageId: nextId })}
                    />
                  </Field>
                  <Field label="本镜生成片段 (Generated Clip)">
                    <AssetThumbPicker
                      compact
                      mediaType="video"
                      project={project}
                      defaultProjectOnly={onlyProjectAssets}
                      targetShotId={key}
                      targetFrameKind="video"
                      value={bind.videoId || ''}
                      initialAssets={allKnownVideos}
                      assetCacheRef={assetCacheRef}
                      ariaLabel={`${shot.title} 本镜视频片段`}
                      modalTitle={`选择「${shot.title}」已生成视频片段`}
                      placeholder="选择本镜生成视频…"
                      onChange={nextId => setBind({ videoId: nextId })}
                    />
                  </Field>
                </div>
              )}

              {shot.video_prompt && <small className="muted">{shot.video_prompt}</small>}
            </div>
          );
        })}
      </div>

      <div className="studio-char-card">
        <div className="row between wrap" style={{ gap: '8px' }}>
          <div>
            <div className="row wrap" style={{ gap: '8px' }}>
              <h3>短剧成片时间轴与无痕拼接（FFmpeg 音画合并 + SRT 字幕）</h3>
              <span className="pill tone-info" data-testid="drama-total-duration-pill">
                <Clock size={12} />
                全片预估总时长 {timelineStats.totalSeconds.toFixed(1)}s
              </span>
            </div>
            <small className="muted">
              按勾选顺序合并各镜头视频，支持逐段内联播放预览、裁剪起止秒数，并一键导出标准 .SRT 时间轴字幕文件。
            </small>
          </div>
          <div className="row wrap" style={{ gap: '8px', alignItems: 'flex-end' }}>
            <Field label="续写重叠帧裁剪">
              <select
                value={trimOverlapFrames}
                onChange={e => onChangeTrimOverlapFrames(Number(e.target.value))}
              >
                <option value={0}>不裁剪（0 帧 · 独立机位切换）</option>
                <option value={5}>裁剪每段开头 5 帧（路线B 5帧续写）</option>
                <option value={22}>裁剪每段开头 22 帧（路线B 22帧续写）</option>
              </select>
            </Field>
            <Button className="mini-btn" onClick={handleExportSrt}>
              <FileText size={14} />
              导出 .SRT 字幕文件
            </Button>
          </div>
        </div>

        {inlineErr && (
          <div className="small book-alert" role="alert">
            {inlineErr}
          </div>
        )}

        <OrderedAssetChecklist
          items={allKnownVideos}
          selectedIds={concatVideoIds}
          onChangeIds={onChangeConcatVideoIds}
          unitWord="段"
          moveLabelPrefix="镜头"
          showDuration
          emptyText="当前筛选下暂无已生成的视频片段，先在上方驱动生成或切换到「全部素材」即可编排成片时间轴。"
        />

        {timelineStats.rows.length > 0 && (
          <div className="studio-timeline-list">
            <div className="row between wrap">
              <strong>成片时间轴精修（共 {timelineStats.rows.length} 段）</strong>
              <span className="pill tone-ok">
                全片预估总时长：{timelineStats.totalSeconds.toFixed(1)} 秒
              </span>
            </div>

            {timelineStats.rows.map(({ id, video, matchedShot, clip, est }, i) => {
              const thumbSrc = resolveAssetThumbUrl(video, id);
              const playUrl = resolveVideoPlayUrl(video);
              const update = fields =>
                setTimeline(old => ({ ...old, [id]: { ...(old[id] || {}), ...fields } }));

              return (
                <div key={id} className="studio-timeline-clip-card">
                  <div className="row between wrap" style={{ gap: 8 }}>
                    <div className="row wrap" style={{ gap: 8, flex: 1, minWidth: 200 }}>
                      <button
                        type="button"
                        className="studio-timeline-thumb-btn"
                        disabled={!playUrl}
                        title={playUrl ? '点击内联播放预览该视频片段' : '暂无可播放地址'}
                        onClick={() =>
                          video && setPreviewVideo({ video, title: `第 ${i + 1} 段 · ${matchedShot?.title || video.filename || id}` })
                        }
                      >
                        {thumbSrc ? (
                          <img src={thumbSrc} alt={`第 ${i + 1} 段`} loading="lazy" />
                        ) : (
                          <Film size={16} />
                        )}
                        <span className="studio-strip-play">
                          <Play size={11} />
                        </span>
                      </button>

                      <div style={{ minWidth: 0, flex: 1 }}>
                        <div className="row wrap" style={{ gap: 6 }}>
                          <strong>第 {i + 1} 段</strong>
                          {matchedShot?.title && (
                            <span className="pill tone-muted">{matchedShot.title}</span>
                          )}
                          <span className="pill tone-info">
                            预估时长 {est.duration.toFixed(1)}s
                          </span>
                        </div>
                        <small className="muted truncate" style={{ display: 'block' }}>
                          {video?.filename || id} · 源片长 {est.rawDuration.toFixed(1)}s
                        </small>
                      </div>
                    </div>

                    {playUrl && (
                      <Button
                        className="mini-btn"
                        onClick={() =>
                          setPreviewVideo({
                            video,
                            title: `第 ${i + 1} 段 · ${matchedShot?.title || video?.filename || id}`,
                          })
                        }
                      >
                        <Play size={13} />
                        预览视频
                      </Button>
                    )}
                  </div>

                  <Field label={`第 ${i + 1} 段对白字幕（用于导出 .SRT 字幕文件）`}>
                    <input
                      maxLength={120}
                      aria-label={`第${i + 1}段字幕`}
                      placeholder={matchedShot?.dialogue || '输入本段字幕台词（留空则该段不输出字幕）…'}
                      value={clip.subtitle ?? matchedShot?.dialogue ?? ''}
                      onChange={e => update({ subtitle: e.target.value })}
                    />
                  </Field>

                  <div className="grid-two drama-controls">
                    <div className="grid-two">
                      <Field label="裁剪起点 (s)">
                        <input
                          type="number"
                          step=".1"
                          min="0"
                          value={clip.start ?? 0}
                          onChange={e => update({ start: e.target.value })}
                        />
                      </Field>
                      <Field label="裁剪终点 (s)">
                        <input
                          type="number"
                          step=".1"
                          min="0"
                          placeholder={`${est.rawDuration.toFixed(1)}（片尾）`}
                          value={clip.end ?? ''}
                          onChange={e => update({ end: e.target.value })}
                        />
                      </Field>
                    </div>
                    <Field label={`原声音量 ${clip.volume ?? 100}%`}>
                      <input
                        type="range"
                        min="0"
                        max="200"
                        value={clip.volume ?? 100}
                        onChange={e => update({ volume: Number(e.target.value) })}
                      />
                    </Field>
                  </div>
                </div>
              );
            })}
          </div>
        )}

        <div className="row wrap end" style={{ gap: '8px' }}>
          <Button
            primary
            disabled={!!busyMsg || concatVideoIds.length < 2}
            onClick={onConcatDramaVideos}
          >
            <Check size={15} />
            一键无痕拼接短剧成片 ({concatVideoIds.length} 段)
          </Button>
        </div>
      </div>

      {previewVideo && (
        <Modal
          title={`视频片段预览 · ${previewVideo.title}`}
          onClose={() => setPreviewVideo(null)}
        >
          <div className="stack">
            <div className="studio-video-player-box">
              <video
                key={previewVideo.video?.id}
                src={resolveVideoPlayUrl(previewVideo.video)}
                poster={resolveAssetThumbUrl(previewVideo.video)}
                controls
                autoPlay
                playsInline
              />
            </div>
            <div className="row between wrap">
              <span className="pill tone-muted">
                {previewVideo.video?.width}×{previewVideo.video?.height} ·{' '}
                {Number(previewVideo.video?.duration || 5).toFixed(1)}s
              </span>
              <small className="muted">
                {previewVideo.video?.filename || previewVideo.video?.id}
              </small>
            </div>
          </div>
        </Modal>
      )}
    </div>
  );
}
