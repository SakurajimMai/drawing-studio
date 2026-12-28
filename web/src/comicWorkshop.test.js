import { test } from 'node:test';
import assert from 'node:assert/strict';
import { demoApi, resetDemoState, buildDemoCbzBytes } from './demoApi.js';

const base = '/api/studio/comics';
const request = (path, data, method = 'POST') => demoApi(base + path, { method, body: JSON.stringify(data) });

test('comic workshop demo plans chapters, pauses, updates and publishes real page ids', async () => {
  resetDemoState('/');
  const draft = await request('', { script: '第一话\n雨夜。灯亮。\n第二话\n阿澄：走吧。',
    project: '海岬', title: '出发', reading_order: 'rtl', kind: 'comic' });
  assert.equal(draft.total_pages, 2);
  assert.equal(draft.total_panels, 3);
  assert.equal(draft.chapters.length, 2);
  const path = '/' + draft.id;
  const job = await request(path + '/panels/0/1', { revision: draft.revision, dialogue: '天亮了。' }, 'PATCH');
  assert.equal(job.pages[0].panels[1].dialogue, '天亮了。');
  await request(path + '/start', {});
  const pause = await request(path + '/pause', {});
  assert.equal(pause.status, 'paused');
  await request(path + '/start', {});
  let result;
  for (let n = 0; n < 60; n++) {
    result = await demoApi(base + path);
    if (result.status !== 'running') break;
    await new Promise(resolve => setTimeout(resolve, 50));
  }
  assert.equal(result.status, 'completed');
  for (const [i, chapter] of result.chapters.entries()) {
    const book = await demoApi('/api/manga/' + chapter.book_id);
    assert.equal(book.page_count, 1);
    assert.equal(book.pages[0].id, result.pages[i].image_id);
  }
  await request(path, {}, 'DELETE');
  assert.equal((await demoApi(base)).items.length, 0);
});

test('length planning expands a synopsis and rejects losing lines', async () => {
  resetDemoState('/');
  const job = await request('', { script: '阿澄抬头看天。', target_pages: 3, characters: [{name: '阿澄'}] });
  assert.equal(job.total_pages, 3);
  assert.equal(job.total_panels, 9);
  assert.equal(job.pages[0].panels[0].characters[0], '阿澄');
  await assert.rejects(request('', { script: '一。二。三。四。五。', target_pages: 1 }), /至少/);
});

test('demo CBZ embeds composed raster images', () => {
  const bytes = buildDemoCbzBytes({ item_ids: ['one'], page_images: ['data:image/webp;base64,UklGRg=='] });
  assert.ok(new TextDecoder().decode(bytes).includes('001.webpRIFF'));
});
