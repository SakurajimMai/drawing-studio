// A local draft keeps its identity even when the author renames a chapter.
export const DRAFT_INDEX = 'studio-projects-v2';
const prefix = 'studio-draft:';
export const makeId = () => Date.now().toString(36) + '-' + Math.random().toString(36).slice(2);
export const identifyShot = shot => shot.shotId ? shot : { ...shot, shotId: makeId() };

export function projectIndex(storage = localStorage) {
  const rows = JSON.parse(storage.getItem(DRAFT_INDEX) || '[]');
  return Array.isArray(rows) ? rows : [];
}

export function loadProject(id, storage = localStorage) {
  return JSON.parse(storage.getItem(prefix + id) || 'null');
}

export function storeProject(data, storage = localStorage) {
  const { draftId, pipelineId, project, chapter, shots } = data;
  const item = { draftId, pipelineId, project, chapter, count: shots.length, saved: Date.now() };
  const index = projectIndex(storage).filter(r => r.draftId !== draftId);
  storage.setItem(prefix + draftId, JSON.stringify(data));
  storage.setItem(DRAFT_INDEX, JSON.stringify([item, ...index]));
}

export function removeProject(id, storage = localStorage) {
  storage.setItem(DRAFT_INDEX, JSON.stringify(projectIndex(storage).filter(r => r.draftId !== id)));
  storage.removeItem(prefix + id);
}

export function recentProject(pipeline, storage = localStorage) {
  try {
    const recent = projectIndex(storage).find(r => r.pipelineId === pipeline);
    return recent && loadProject(recent.draftId, storage);
  } catch { return null; }
}
