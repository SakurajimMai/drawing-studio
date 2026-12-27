import test from 'node:test';
import assert from 'node:assert/strict';
import { storeProject, recentProject, loadProject, identifyShot, removeProject, projectIndex } from './components/studio/projectDrafts.js';
import { currentProgress, saveMangaReadingProgress } from './mangaUtils.js';

function memory() {
  const map = new Map();
  return { getItem: k => map.get(k), setItem: (k, v) => map.set(k,v), removeItem: k => map.delete(k) };
}

test('parallel drafts retain scenes, panel edits and clip ids independently', () => {
  const storage = memory();
  const shots = [identifyShot({}), identifyShot({})];
  const bindings = { [shots[1].shotId]: { firstImageId:'keyframe' } };
  const data = { draftId:'a', pipelineId:'comic', project:'雪', chapter:'1',
    panelSlots:[{imageId:'a', cropX:30, rx:.23}], shotBindings:bindings, shots };
  storeProject(data, storage);
  storeProject({...data, draftId:'b', chapter:'2', shots:[]}, storage);
  assert.equal(recentProject('comic',storage).chapter,'2');
  const first = loadProject('a',storage);
  first.shots.shift();
  assert.equal(first.shotBindings[identifyShot(first.shots[0]).shotId].firstImageId,'keyframe');
  assert.equal(first.panelSlots[0].rx,.23);
  storeProject(first,storage);
  assert.equal(projectIndex(storage).length,2);
  removeProject('a',storage);
  assert.equal(recentProject('comic',storage).draftId,'b');
});

test('webtoon scroll and bookmarks follow page ids, newest device wins', () => {
  const saved = saveMangaReadingProgress('b',0,1,memory(),{pageId:'p',completed:false,offset:.5,bookmarks:['p']});
  assert.equal(saved.completed,false);
  const book = {page_ids:['p'],progress:{...saved, updatedAt:saved.updatedAt+40, offset:.8, completed:true}};
  assert.equal(currentProgress(book,saved).offset,.8);
  book.page_ids = ['cover','p','end'];
  const latest = currentProgress(book,saved);
  assert.equal(latest.pageIndex,1);
  assert.equal(latest.completed,false);
  assert.deepEqual(latest.bookmarks,['p']);
});
