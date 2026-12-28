import { useEffect, useRef, useState } from 'react';
import { api, download, enc, patch, post, remove } from '../../api';

const base = '/api/studio/comics';
export const active = status => ['running', 'planning', 'pausing'].includes(status);
export const statusName = {
  draft: '分镜草稿', planning: 'AI 拆镜中', running: '制作中', pausing: '正在暂停',
  paused: '已暂停', failed: '制作中断', completed: '已成册',
};

export default function useComicJob(studio, refreshProjects) {
  const { comicDraft, setComicDraft } = studio;
  const id = comicDraft.id || '';
  const [jobs, setJobs] = useState([]);
  const [selected, setSelected] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [reload, setReload] = useState(0);
  const job = selected?.id === id ? selected : null;
  const serial = useRef(0);
  const revision = useRef(0);
  const select = next => setComicDraft(old => ({ ...old, id: next }));
  const merge = data => {
    if (data.unchanged) {
      setSelected(old => old && { ...old, task: data.task });
      return;
    }
    revision.current = data.revision;
    setSelected(data);
    setJobs(list => [data, ...list.filter(item => item.id !== data.id)]);
  };
  useEffect(() => {
    let alive = true;
    api(base).then(({ items }) => {
      if (alive) setJobs(items.filter(item => item.kind === studio.pipelineId));
    }).catch(e => { if (alive) setError(e.message); });
    return () => { alive = false; };
  }, [studio.pipelineId, reload]);

  useEffect(() => {
    const token = ++serial.current;
    let timer;
    setBusy(false);
    setError('');
    if (!id) {
      setSelected(null);
      return;
    }
    const load = async (initial = false) => {
      try {
        const data = await api(base + '/' + enc(id) + (initial ? '' : '?since=' + revision.current));
        if (serial.current !== token) return;
        setError('');
        merge(data);
        if (data.unchanged || active(data.status)) {
          timer = setTimeout(load, 1800);
        } else if (!initial) {
          window.dispatchEvent(new Event('studio:gallery-dirty'));
          refreshProjects?.();
        }
      } catch (e) {
        if (serial.current !== token) return;
        setError(e.message);
        if (!initial) timer = setTimeout(load, 4500);
      }
    };
    load(true);
    return () => { serial.current++; clearTimeout(timer); };
  }, [id, reload]);

  async function run(action) {
    if (busy) return false;
    const token = serial.current;
    setBusy(true);
    setError('');
    try {
      const result = await action();
      if (serial.current !== token) return false;
      if (result?.id) {
        merge(result);
        if (result.id !== id) select(result.id);
        else if (active(result.status)) setReload(n => n + 1);
      }
      return true;
    } catch (e) {
      if (serial.current === token) setError(e.message);
      return false;
    } finally {
      if (serial.current === token) setBusy(false);
    }
  }
  const path = base + '/' + enc(id);
  return {
    id, job, jobs, busy, error, select, reload: () => setReload(n => n + 1),
    create: (form, start) => run(() => post(base, { ...form, start })),
    start: (options = {}) => run(() => post(path + '/start', { revision: job.revision, ...options })),
    pause: () => run(() => post(path + '/pause')),
    edit: (page, panel, values) => run(() => patch(path + '/panels/' + page + '/' + panel,
      { ...values, revision: job.revision })),
    discard: () => run(async () => {
      await remove(path + '?revision=' + job.revision);
      setJobs(list => list.filter(item => item.id !== id));
      select('');
    }),
    exportCbz: chapter => run(() => download('/api/manga/' + enc(chapter.book_id) + '/cbz',
      (job.title + ' ' + chapter.label).replace(/[\\/:*?"<>|]/g, '_') + '.cbz')),
  };
}
