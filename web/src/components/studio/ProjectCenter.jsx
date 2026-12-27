import React, { useState } from 'react';
import { Archive, BookOpen, Copy, FolderOpen, Plus, Save, Trash2, Users } from 'lucide-react';
import { api, post, remove, enc, IS_DEMO } from '../../api';
import { Button, IconButton, loadStoredJson } from '../../ui';
import { loadProject, projectIndex, removeProject, makeId } from './projectDrafts';

const libraryKey = 'studio-cast-library';
const date = t => new Date(t).toLocaleString('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' });

export default function ProjectCenter({ studio: s, open, galleryProjects }) {
  const [tab, setTab] = useState('');
  const [drafts, setDrafts] = useState([]);
  const [versions, setVersions] = useState([]);
  const [library, setLibrary] = useState(() => loadStoredJson(libraryKey, []));
  const [name, setName] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);
  const run = async action => {
    setBusy(true);
    setNotice('');
    try { await action(); } catch (err) { setNotice(err.message); }
    finally { setBusy(false); }
  };
  const loadVersions = async () => setVersions(IS_DEMO ? loadStoredJson('studio-demo-versions', []) : await api('/api/studio/versions'));
  const changeTab = key => run(async () => {
    setTab(tab === key ? '' : key);
    if (key === 'projects') setDrafts(projectIndex());
    if (key === 'versions') await loadVersions();
  });
  const saveVersion = () => run(async () => {
    if (!s.project.trim()) throw new Error('请填写项目名');
    if (IS_DEMO) {
      const version = { ...s.snapshot, draft: s.snapshot, id: makeId(), created_at: new Date().toISOString() };
      localStorage.setItem('studio-demo-versions', JSON.stringify([version, ...versions]));
    } else await post('/api/studio/versions', s.snapshot);
    await loadVersions();
    setNotice(IS_DEMO ? '演示版本已保存在本机' : '已保存到工作室');
  });
  const editLibrary = next => run(() => {
    localStorage.setItem(libraryKey, JSON.stringify(next));
    setLibrary(next);
  });
  const copy = data => open({ ...data, draftId: makeId() });
  const thumbnail = id => s.assetCacheRef.current.get(id)?.thumbnail_url || (!IS_DEMO && id ? '/api/gallery/' + enc(id) + '/thumbnail' : '');
  const tabs = [['projects', FolderOpen, '项目中心'], ['versions', Archive, '版本'], ['cast', Users, '角色库']];
  return <section className="project-center">
    <div className="row wrap">
      {tabs.map(([key, Icon, label]) => <Button key={key} className="mini-btn" primary={tab === key}
        disabled={busy || !!s.busyMsg} aria-expanded={tab === key} onClick={() => changeTab(key)}>
        <Icon size={15} />{label}
      </Button>)}
      <input className="chapter-name" maxLength={40} value={s.chapter} onChange={e => s.setChapter(e.target.value)}
        aria-label="章节名" placeholder="话号或集数" />
      <small className={s.saveFailed ? 'book-alert' : 'muted'}>{s.saveFailed ? '本机保存失败，请保存版本' : '已存本机'}</small>
    </div>
    {notice && <div className="small" role="status">{notice}</div>}
    {tab === 'projects' && <div className="project-list">
      <div className="row wrap">
        <input list="studio-folders" placeholder="新项目或已有文件夹名" value={name} onChange={e => setName(e.target.value)} />
        <datalist id="studio-folders">{galleryProjects.projects?.map(p => <option key={p.name} value={p.name} />)}</datalist>
        <Button disabled={!name.trim() || !!s.busyMsg} onClick={() => open({ pipelineId: s.pipelineId, project: name.trim(), script: '', shots: [], characters: [] })}><Plus size={14} />新建</Button>
        <Button disabled={!!s.busyMsg} onClick={() => copy({ ...s.snapshot, project: name.trim() || s.project, chapter: '新章节', stage: 'cast', submitted: {}, shots: [], panelSlots: [], script: '', shotBindings: {}, concatVideoIds: [], bookletIds: [], bookletTitle: '', timeline: {} })}>
          <BookOpen size={14} />沿用角色新建章节
        </Button>
      </div>
      {drafts.map(d => <div className="row" key={d.draftId}>
        <div className="project-label"><strong>{d.project || '未命名'} {d.chapter}</strong>
          <small>{s.pipelines.find(p => p.id === d.pipelineId)?.name} · {d.count} 镜 · {date(d.saved)}</small>
        </div>
        {s.snapshot.draftId === d.draftId ? <span className="pill tone-info">编辑中</span> : <>
          <Button disabled={!!s.busyMsg} onClick={() => run(() => open(loadProject(d.draftId)))}>打开</Button>
          <IconButton icon={Trash2} label="删除本机草稿" onClick={() => run(() => {
            if (confirm('仅删除这份本机草稿？')) { removeProject(d.draftId); setDrafts(projectIndex()); }
          })} />
        </>}
      </div>)}
    </div>}
    {tab === 'versions' && <div className="project-list">
      <div><Button primary disabled={busy} onClick={saveVersion}><Save size={14} />保存当前版本</Button></div>
      {versions.map(v => <div key={v.id} className="row">
        <div className="project-label"><strong>{v.project} {v.chapter}</strong><small>{date(v.created_at)}</small></div>
        <Button disabled={busy || !!s.busyMsg} onClick={() => run(async () => {
          const version = IS_DEMO ? v : await api('/api/studio/versions/' + enc(v.id));
          copy(version.draft);
        })}><Copy size={14} />恢复副本</Button>
        <IconButton icon={Trash2} label="移除版本" onClick={() => run(async () => {
          if (!confirm('确定删除这个存档版本？')) return;
          if (IS_DEMO) localStorage.setItem('studio-demo-versions', JSON.stringify(versions.filter(i => i.id !== v.id)));
          else await remove('/api/studio/versions/' + enc(v.id));
          await loadVersions();
        })} />
      </div>)}
    </div>}
    {tab === 'cast' && <div className="project-list">
      {s.characters.map((c, i) => <div className="row wrap" key={c.id || i}>
        {thumbnail(c.reference) && <img src={thumbnail(c.reference)} alt={c.name} />}
        <strong>{c.name}</strong>
        <select aria-label={c.name + '参考图'} value={c.reference || ''} onChange={e => s.updateCharacter(i, { reference: e.target.value })}>
          <option value="">选择参考图</option>
          {s.mergeSelectedAssets(s.galleryImages, [c.reference]).map(img => <option key={img.id} value={img.id}>{(img.params?.prompt || img.filename || img.id).slice(0, 30)}</option>)}
        </select>
        <Button onClick={() => editLibrary([{ ...c, id: makeId() }, ...library])}><Save size={14} />存入角色库</Button>
      </div>)}
      <small className="muted">本机角色库 · {library.length}</small>
      {library.map(c => <div key={c.id} className="row">
        {thumbnail(c.reference) && <img src={thumbnail(c.reference)} alt={c.name} />}
        <div className="project-label"><strong>{c.name}</strong><small>{c.outfit} {c.lora_name}</small></div>
        <Button onClick={() => s.setCharacters(prev => [...prev, { ...c, id: makeId() }])}><Plus size={14} />加入</Button>
        <IconButton icon={Trash2} label="移出角色库" onClick={() => editLibrary(library.filter(x => x.id !== c.id))} />
      </div>)}
    </div>}
  </section>;
}
