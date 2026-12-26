/**
 * Model synchronization status helpers, resumable byte progress formatting,
 * and GPU readiness sorting for catalog/Drive model lists.
 */

const TERMINAL_MODEL_STATUSES = new Set(['completed', 'failed', 'cancelled', 'interrupted', 'error']);

export const SYNCING_MODEL_STAGES = new Set(['queued_sync', 'downloading', 'verifying', 'syncing']);

export function resolveModelStage(model) {
  if (!model) return 'drive';
  return TERMINAL_MODEL_STATUSES.has(model.status)
    ? model.status
    : (model.stage || model.status || 'drive');
}

export function isCatalogModelReady(model) {
  if (!model) return false;
  const stage = TERMINAL_MODEL_STATUSES.has(model.status)
    ? model.status
    : (model.stage || model.status);
  return stage === 'ready';
}

export function formatRetainedSyncProgress(item, isModel = false) {
  if (!item || typeof item !== 'object') return null;
  const stage = String(item.stage || item.status || '').toLowerCase();
  if (!['failed', 'cancelled', 'error'].includes(stage)) return null;
  const downloaded = Number(item.downloaded_bytes);
  if (!Number.isFinite(downloaded) || downloaded <= 0) return null;
  const rawTotal = Number(item.total_bytes);
  const total = Number.isFinite(rawTotal) && rawTotal > 0 ? rawTotal : null;
  const rawProg = Number(item.download_progress);
  const percent =
    total != null
      ? Math.min(100, (downloaded / total) * 100)
      : Number.isFinite(rawProg) && rawProg >= 0
        ? Math.min(100, rawProg * 100)
        : null;
  const gb = bytes => (bytes / 1073741824).toFixed(2);
  const bytesText = total != null ? `${gb(downloaded)} / ${gb(total)} GB` : `${gb(downloaded)} GB`;
  const name = item.model_name || item.filename || (isModel ? item.name : '') || '';
  const summary = `断点已保留${!isModel && name ? ` · ${name}` : ''} · ${bytesText}${percent != null ? ` · ${Math.round(percent)}%` : ''} · 重试将自动续传`;
  return { name, downloaded, total, bytesText, percent, summary };
}

export function sortModelsReadyFirst(models = [], getStage) {
  const stageOf = typeof getStage === 'function' ? getStage : resolveModelStage;
  const rank = m => {
    const stage = stageOf(m);
    if (stage === 'ready') return 0;
    if (['downloading', 'verifying', 'syncing'].includes(stage)) return 1;
    if (stage === 'queued_sync') return 2;
    return 3;
  };
  return (Array.isArray(models) ? models : [])
    .map((item, idx) => ({ item, idx, rank: rank(item) }))
    .sort((a, b) => a.rank - b.rank || a.idx - b.idx)
    .map(entry => entry.item);
}
