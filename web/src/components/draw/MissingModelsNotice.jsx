import React from 'react';
import { Download } from 'lucide-react';
import { Button, Modal, ErrorBox, TaskStatus, formatSize } from '../../ui';

export function MissingModelsInlineNotice({
  unindexedBuiltinModels = [],
  missingSynced = [],
  runtimeReady = false,
  downloadingMissing = false,
  syncingBatch = false,
  onDownloadMissing,
  onPreSyncMissing,
  onNavigateModels,
}) {
  return (
    <>
      {unindexedBuiltinModels.length > 0 && (
        <div className="res-vram-warn" role="status">
          <div>
            有 {unindexedBuiltinModels.length} 个模型尚未在 Google Drive 索引中（{unindexedBuiltinModels.map(r => r.filename).join('、')}）；若尚未上传至 Drive，可直接点击下方按钮从官方仓库流式下载入库。
          </div>
          <div className="row wrap" style={{ gap: '8px', marginTop: '6px' }}>
            <Button
              primary
              className="mini-btn"
              disabled={downloadingMissing}
              onClick={() => onDownloadMissing(false)}
            >
              <Download size={13} />
              {downloadingMissing ? '正在入队…' : '一键下载缺失模型到 Drive'}
            </Button>
            <Button className="mini-btn" onClick={onNavigateModels}>
              前往模型库 / 查看队列
            </Button>
          </div>
        </div>
      )}
      {missingSynced.length > 0 && runtimeReady && (
        <div className="row wrap" style={{ gap: '8px', alignItems: 'center' }}>
          <Button
            className="mini-btn"
            disabled={syncingBatch}
            onClick={onPreSyncMissing}
          >
            <Download size={13} />
            {syncingBatch ? '入队中…' : `一键预同步缺失模型 (${missingSynced.length})`}
          </Button>
        </div>
      )}
    </>
  );
}

export function PreSyncModelsModal({
  preSyncModal,
  syncingBatch,
  downloadingMissing,
  autoSubmitAfterSync,
  setAutoSubmitAfterSync,
  error,
  onClose,
  onSkipAndSubmit,
  onDownloadMissing,
  onNavigateModels,
  onTriggerPreSync,
}) {
  if (!preSyncModal) return null;

  return (
    <Modal title="工作流所需模型尚未全部就绪" onClose={() => !syncingBatch && onClose()}>
      <div className="stack">
        <p className="muted small">
          当前工作流「<strong>{preSyncModal.title}</strong>」依赖 {preSyncModal.totalCount} 个模型（已就绪 {preSyncModal.readyCount} 个）。直接提交生图将在任务内串行等待；建议先统一送入「模型」页同步队列下载：
        </p>
        {preSyncModal.missingSynced.length > 0 && (
          <div className="presync-list">
            {preSyncModal.missingSynced.map(m => (
              <div key={m.id} className="presync-row">
                <div className="row between" style={{ gap: '8px', alignItems: 'center' }}>
                  <span className="row grow" style={{ gap: '6px', minWidth: 0 }}>
                    <span className="pill tone-muted">{m.role}</span>
                    <strong className="truncate">{m.name}</strong>
                  </span>
                  <span className="row" style={{ gap: '6px', flexShrink: 0 }}>
                    {m.size != null && <small className="muted">{formatSize(m.size)}</small>}
                    <TaskStatus task={{ stage: m.stage, status: m.stage }} model />
                  </span>
                </div>
              </div>
            ))}
          </div>
        )}
        {preSyncModal.unindexed.length > 0 && (
          <div className="res-vram-warn" role="status">
            <div>
              以下 {preSyncModal.unindexed.length} 个模型尚未在 Google Drive 索引中：
              {preSyncModal.unindexed.map(u => `${u.role}「${u.filename}」`).join('、')}。
              如 GPU 未预装，请先上传至 Drive 对应目录并「扫描新模型」。
            </div>
          </div>
        )}
        {preSyncModal.missingSynced.length > 0 && preSyncModal.unindexed.length === 0 && (
          <label className="row" style={{ gap: '8px', cursor: 'pointer' }}>
            <input
              type="checkbox"
              checked={autoSubmitAfterSync}
              onChange={e => setAutoSubmitAfterSync(e.target.checked)}
            />
            <span className="small">全部模型同步就绪后自动提交本次生图</span>
          </label>
        )}
        <ErrorBox error={error} />
        <div className="row wrap" style={{ gap: '8px', justifyContent: 'flex-end' }}>
          <Button disabled={syncingBatch} onClick={() => onSkipAndSubmit(preSyncModal.payload)}>
            跳过预检，直接提交任务
          </Button>
          {preSyncModal.unindexed.length > 0 && (
            <>
              <Button
                primary={!preSyncModal.missingSynced.length}
                disabled={syncingBatch || downloadingMissing}
                onClick={() => onDownloadMissing(true)}
              >
                <Download size={15} />
                {downloadingMissing ? '正在入队…' : '下载缺失模型到 Drive'}
              </Button>
              <Button disabled={syncingBatch} onClick={onNavigateModels}>
                前往模型库扫描
              </Button>
            </>
          )}
          {preSyncModal.missingSynced.length > 0 && (
            <>
              <Button
                disabled={syncingBatch}
                onClick={() => onTriggerPreSync({ ...preSyncModal, goModels: false, allowAutoGen: autoSubmitAfterSync })}
              >
                {syncingBatch ? '入队中…' : '后台同步（留在本页）'}
              </Button>
              <Button
                primary
                disabled={syncingBatch}
                onClick={() => onTriggerPreSync({ ...preSyncModal, goModels: true, allowAutoGen: autoSubmitAfterSync })}
              >
                <Download size={15} />
                {syncingBatch ? '正在入队…' : `一键同步所需模型 (${preSyncModal.missingSynced.length})`}
              </Button>
            </>
          )}
        </div>
      </div>
    </Modal>
  );
}
