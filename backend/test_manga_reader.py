"""Tests for Manga & Doujinshi Bookshelf, Gallery/Manga separation, CBZ import/export, and edge cases."""
from __future__ import annotations

import io
import os
import tempfile
import unittest
import zipfile
from pathlib import Path

import httpx
from PIL import Image

if 'DRAWING_DATA' not in os.environ:
    os.environ['DRAWING_DATA'] = tempfile.mkdtemp(prefix='drawing-test-manga-')

from . import main
from .auth import Auth
from .database import Database
from .gallery import Gallery
from .manga import natural_sort_key, parse_comic_info_xml_safe
from .test_gallery_projects import FakeDrive


def _png_bytes(size=(600, 850), color=(40, 90, 160)) -> bytes:
    buf = io.BytesIO()
    Image.new('RGB', size, color).save(buf, format='PNG')
    return buf.getvalue()


class MangaBookshelfAndSeparationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

        self.orig_db = main.db
        self.orig_auth = main.auth
        self.orig_drive = main.drive
        self.orig_gallery = main.gallery
        self.orig_data = main.DATA

        self.db = Database(self.root / 'studio.sqlite3')
        self.db.save('settings', {
            'id': 'main',
            'password_hash': main.password_hash('test-pass'),
            'prune_local_after_archive': False,
        })
        self.drive = FakeDrive()
        self.gallery = Gallery(self.db, self.drive, self.root, settings=lambda: self.db.get('settings', 'main') or {})

        main.DATA = self.root
        main.db = self.db
        main.auth = Auth(self.db)
        main.drive = self.drive
        main.gallery = self.gallery

        token = main.auth.login('test-pass')
        self.cookies = {'drawing_session': token}

    async def asyncTearDown(self):
        await self.gallery.close()
        main.DATA = self.orig_data
        main.db = self.orig_db
        main.auth = self.orig_auth
        main.drive = self.orig_drive
        main.gallery = self.orig_gallery

    async def test_gallery_and_manga_separation_crud_and_chapter_siblings(self):
        # 1. Seed pure gallery illustrations + manga pages
        illust1 = await self.gallery.archive('t-ill-1', _png_bytes((800, 1100), (180, 90, 90)), 'illust1.png', {'prompt': 'portrait 1'}, project='插画集')
        illust2 = await self.gallery.archive('t-ill-2', _png_bytes((800, 1100), (90, 160, 120)), 'illust2.png', {'prompt': 'portrait 2'}, project='插画集')

        p1 = await self.gallery.archive('t-m-1', _png_bytes((1200, 1700), (40, 40, 50)), 'c1_p1.png', {'prompt': 'cover'}, project='星屑同人本')
        p2 = await self.gallery.archive('t-m-2', _png_bytes((1200, 1700), (80, 80, 90)), 'c1_p2.png', {'mode': 'studio_compose', 'prompt': 'composed page'}, project='星屑同人本')
        self.db.save('gallery', {'id': p2['id'], 'tags': ['漫画拼版', 'screentone']})
        p3 = await self.gallery.archive('t-m-3', _png_bytes((1792, 1200), (120, 90, 40)), 'c1_spread.png', {'prompt': 'spread cg'}, project='星屑同人本')

        ch2_p1 = await self.gallery.archive('t-m-4', _png_bytes((1200, 1700), (70, 90, 150)), 'c2_p1.png', {'prompt': 'ch2 cover'}, project='星屑同人本')

        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url='https://studio.local', cookies=self.cookies)
        self.addAsyncCleanup(client.aclose)

        # Before creating a book: composed page p2 is already recognized as manga asset & excluded when exclude_manga=true
        gal_sep_before = (await client.get('/api/gallery?exclude_manga=true&paginated=true&page=1&limit=20')).json()
        sep_before_ids = {i['id'] for i in gal_sep_before['items']}
        self.assertIn(illust1['id'], sep_before_ids)
        self.assertNotIn(p2['id'], sep_before_ids)

        # Discovery surfaces uncollected p2 and the '星屑同人本' project
        shelf0 = (await client.get('/api/manga')).json()
        self.assertEqual(shelf0['total'], 0)
        self.assertIn(p2['id'], {x['id'] for x in shelf0['uncollected_pages']})
        self.assertIn('星屑同人本', {x['project'] for x in shelf0['suggested_projects']})

        # 2. Publish Chapter 1 (Doujinshi RTL) and Chapter 2 in the same series
        c1_resp = await client.post('/api/manga', json={
            'title': '星屑残响 第一卷',
            'kind': 'doujinshi',
            'author': 'Studio Circle',
            'series': '星屑残响',
            'chapter_label': '第1话',
            'project': '星屑同人本',
            'reading_mode': 'rtl',
            'double_page': True,
            'hide_pages_in_gallery': True,
            'page_ids': [p1['id'], p2['id'], p3['id']],
        })
        self.assertEqual(c1_resp.status_code, 201, c1_resp.text)
        c1 = c1_resp.json()
        self.assertEqual(c1['page_count'], 3)
        self.assertEqual(c1['reading_mode'], 'rtl')
        self.assertTrue(c1['double_page'])
        self.assertEqual(c1['cover_id'], p1['id'])

        c2_resp = await client.post('/api/manga', json={
            'title': '星屑残响 第二卷',
            'kind': 'doujinshi',
            'series': '星屑残响',
            'chapter_label': '第2话',
            'page_ids': [ch2_p1['id']],
        })
        self.assertEqual(c2_resp.status_code, 201)
        c2 = c2_resp.json()

        # 3. Verify Gallery (exclude_manga=true) ONLY contains illust1 & illust2!
        gal_clean = (await client.get('/api/gallery?exclude_manga=true&paginated=true&page=1&limit=20')).json()
        self.assertEqual(gal_clean['total'], 2)
        self.assertEqual({i['id'] for i in gal_clean['items']}, {illust1['id'], illust2['id']})

        # Legacy / default /api/gallery without exclude_manga still returns all 6 records cleanly
        gal_all = (await client.get('/api/gallery?paginated=true&page=1&limit=20')).json()
        self.assertEqual(gal_all['total'], 6)

        # 4. Verify prev_book / next_book chapter navigation
        c1_detail = (await client.get(f"/api/manga/{c1['id']}")).json()
        self.assertIsNone(c1_detail['prev_book'])
        self.assertEqual(c1_detail['next_book']['id'], c2['id'])

        c2_detail = (await client.get(f"/api/manga/{c2['id']}")).json()
        self.assertEqual(c2_detail['prev_book']['id'], c1['id'])
        self.assertIsNone(c2_detail['next_book'])

        # 5. Reorder pages and toggle favorite via PATCH
        patched = await client.patch(f"/api/manga/{c1['id']}", json={
            'favorite': True,
            'page_ids': [p3['id'], p2['id'], p1['id']],
            'cover_id': p3['id'],
        })
        self.assertEqual(patched.status_code, 200)
        self.assertTrue(patched.json()['favorite'])
        self.assertEqual([pg['id'] for pg in patched.json()['pages']], [p3['id'], p2['id'], p1['id']])

        # 6. Removing c2 from shelf (delete_pages=false) keeps ch2_p1 alive and restores it to gallery
        del_resp = await client.delete(f"/api/manga/{c2['id']}")
        self.assertEqual(del_resp.status_code, 200)
        self.assertIsNotNone(self.db.get('gallery', ch2_p1['id']))
        gal_after_unbind = (await client.get('/api/gallery?exclude_manga=true&paginated=true&page=1&limit=20')).json()
        self.assertIn(ch2_p1['id'], {i['id'] for i in gal_after_unbind['items']})

    async def test_cbz_export_and_import_roundtrip_natural_sort_and_security_guards(self):
        p1 = await self.gallery.archive('t-1', _png_bytes((500, 700), (200, 60, 60)), 'page1.png', {'prompt': 'p1'})
        p2 = await self.gallery.archive('t-2', _png_bytes((500, 700), (60, 180, 90)), 'page2.png', {'prompt': 'p2'})

        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url='https://studio.local', cookies=self.cookies)
        self.addAsyncCleanup(client.aclose)

        created = (await client.post('/api/manga', json={
            'title': '机房巡逻志',
            'kind': 'doujinshi',
            'author': 'Mai Studio',
            'series': '机房系列',
            'summary': '同人志阅读导出回环测试',
            'reading_mode': 'rtl',
            'page_ids': [p1['id'], p2['id']],
        })).json()

        # Export CBZ from Bookshelf
        cbz_resp = await client.get(f"/api/manga/{created['id']}/cbz")
        self.assertEqual(cbz_resp.status_code, 200)
        self.assertEqual(cbz_resp.headers['content-type'], 'application/vnd.comicbook+zip')

        # Import a custom CBZ with natural numbering (1.png, 2.png, 10.png) + __MACOSX junk + traversal entry
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(
                'ComicInfo.xml',
                '<?xml version="1.0" encoding="utf-8"?>'
                '<ComicInfo><Title>导入测试刊</Title><Writer>测试社团</Writer><Manga>YesAndRightToLeft</Manga></ComicInfo>',
            )
            zf.writestr('__MACOSX/._01.png', b'junk')
            zf.writestr('../evil.png', _png_bytes((100, 100), (0, 0, 0)))
            zf.writestr('chapter/10.png', _png_bytes((400, 620), (10, 20, 200)))
            zf.writestr('chapter/2.png', _png_bytes((400, 560), (20, 200, 10)))
            zf.writestr('chapter/1.png', _png_bytes((400, 500), (200, 20, 10)))

        imp_resp = await client.post(
            '/api/manga/import-cbz',
            files={'file': ('imported_doujin.cbz', buf.getvalue(), 'application/vnd.comicbook+zip')},
            data={'project': 'CBZ归档'},
        )
        self.assertEqual(imp_resp.status_code, 201, imp_resp.text)
        imported = imp_resp.json()
        self.assertEqual(imported['title'], '导入测试刊')
        self.assertEqual(imported['author'], '测试社团')
        self.assertEqual(imported['reading_mode'], 'rtl')
        self.assertEqual(imported['page_count'], 3)
        # Verify natural sort order: 1.png (h=500) -> 2.png (h=560) -> 10.png (h=620)
        self.assertEqual([pg['height'] for pg in imported['pages']], [500, 560, 620])

        # Imported CBZ pages must not leak into separated Artwork Gallery
        gal_clean = (await client.get('/api/gallery?exclude_manga=true&paginated=true')).json()
        imported_ids = {pg['id'] for pg in imported['pages']}
        self.assertFalse(imported_ids & {g['id'] for g in gal_clean['items']})

        # Error & security edge cases
        bad_zip = await client.post(
            '/api/manga/import-cbz',
            files={'file': ('broken.cbz', b'not-a-zip', 'application/octet-stream')},
        )
        self.assertEqual(bad_zip.status_code, 400)

        empty_zip_buf = io.BytesIO()
        with zipfile.ZipFile(empty_zip_buf, 'w') as zf:
            zf.writestr('readme.txt', 'no images here')
        empty_cbz = await client.post(
            '/api/manga/import-cbz',
            files={'file': ('empty.cbz', empty_zip_buf.getvalue(), 'application/zip')},
        )
        self.assertEqual(empty_cbz.status_code, 400)

        # XML entity bomb rejection & mixed-type natural sort safety
        xxe_xml = b'<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol">]><ComicInfo><Title>&lol;</Title></ComicInfo>'
        self.assertEqual(parse_comic_info_xml_safe(xxe_xml), {})
        mixed_names = ['p10.png', '2.png', 'cover.png', '1.png', 'p2.png']
        self.assertEqual(sorted(mixed_names, key=natural_sort_key), ['1.png', '2.png', 'cover.png', 'p2.png', 'p10.png'])

        # Validation guards on POST /api/manga
        no_pages = await client.post('/api/manga', json={'title': '空书', 'page_ids': []})
        self.assertEqual(no_pages.status_code, 400)

        missing_page = await client.post('/api/manga', json={'title': '缺失页', 'page_ids': ['non-existent-id']})
        self.assertEqual(missing_page.status_code, 404)

        bad_body = await client.post('/api/manga', content=b'["array"]', headers={'content-type': 'application/json'})
        self.assertEqual(bad_body.status_code, 400)

    async def test_deleted_gallery_pages_project_rename_index_stats_and_pruned_cbz_export(self):
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url='https://studio.local', cookies=self.cookies)
        self.addAsyncCleanup(client.aclose)

        # 1. Duplicate page_ids are deduplicated cleanly
        p1 = await self.gallery.archive('t-del-1', _png_bytes((600, 850), (110, 50, 70)), 'd1.png', {'prompt': 'd1'}, project='旧漫本名')
        p2 = await self.gallery.archive('t-del-2', _png_bytes((600, 850), (50, 110, 70)), 'd2.png', {'prompt': 'd2'}, project='旧漫本名')
        p3 = await self.gallery.archive('t-del-3', _png_bytes((600, 850), (70, 50, 130)), 'd3.png', {'prompt': 'd3'}, project='替补新页')

        book_resp = await client.post('/api/manga', json={
            'title': '删页与重命名测试刊',
            'kind': 'doujinshi',
            'project': '旧漫本名',
            'page_ids': [p1['id'], p2['id'], p1['id']],
        })
        self.assertEqual(book_resp.status_code, 201)
        book = book_resp.json()
        self.assertEqual(book['page_ids'], [p1['id'], p2['id']])
        self.assertEqual(book['page_count'], 2)

        # 2. Renaming project updates manga_books.project too
        ren = await client.patch('/api/gallery/projects/旧漫本名', json={'name': '新漫本名'})
        self.assertEqual(ren.status_code, 200)
        by_new_proj = (await client.get('/api/manga?project=新漫本名')).json()
        self.assertEqual(by_new_proj['total'], 1)
        self.assertEqual(by_new_proj['items'][0]['project'], '新漫本名')

        # 3. list_projects uses gallery_index without calling db.list('gallery')
        orig_list = self.db.list
        gallery_full_scans = []

        def _guarded_list(kind):
            if kind == 'gallery':
                gallery_full_scans.append(kind)
            return orig_list(kind)

        self.db.list = _guarded_list
        try:
            proj_stats = self.gallery.list_projects()
        finally:
            self.db.list = orig_list
        self.assertEqual(gallery_full_scans, [], 'list_projects() must read gallery_index instead of full records scan')
        self.assertEqual(proj_stats['gallery_only']['total'], 1)  # only p3 is outside hidden book

        # 4. Pruned local originals: export CBZ re-fetches all pages from Drive cleanly
        self.db.save('settings', {
            'id': 'main',
            'password_hash': main.password_hash('test-pass'),
            'prune_local_after_archive': True,
        })
        for pid in (p1['id'], p2['id']):
            row = self.db.get('gallery', pid)
            await self.gallery.retry_archive(row)
        await self.gallery.prune_local_originals()
        self.assertFalse(Path(self.db.get('gallery', p1['id'])['local_path']).exists())
        self.assertFalse(Path(self.db.get('gallery', p2['id'])['local_path']).exists())

        pruned_cbz = await client.get(f"/api/manga/{book['id']}/cbz")
        self.assertEqual(pruned_cbz.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(pruned_cbz.content), 'r') as zf:
            img_entries = [n for n in zf.namelist() if n.endswith('.png')]
            self.assertEqual(len(img_entries), 2)

        # 5. Delete ALL underlying gallery images of the book -> page_ids becomes [] (no dead IDs!)
        batch_del = await client.post('/api/gallery/batch', json={'ids': [p1['id'], p2['id']], 'action': 'delete'})
        self.assertEqual(batch_del.status_code, 409)
        self.assertIn('删页与重命名测试刊', batch_del.text)
        self.assertTrue(self.db.get('gallery', p1['id']))
        batch_del = await client.post('/api/gallery/batch', json={
            'ids': [p1['id'], p2['id']], 'action': 'delete', 'confirm_manga': True,
        })
        self.assertEqual(batch_del.status_code, 200)

        empty_detail = (await client.get(f"/api/manga/{book['id']}")).json()
        self.assertEqual(empty_detail['page_count'], 0)
        self.assertEqual(empty_detail['page_ids'], [])
        self.assertEqual(empty_detail['cover_id'], '')
        self.assertEqual(empty_detail['missing_page_count'], 2)

        # Metadata PATCH on 0-page book must succeed (no IndexError)
        fav_patch = await client.patch(f"/api/manga/{book['id']}", json={'favorite': True})
        self.assertEqual(fav_patch.status_code, 200)
        self.assertTrue(fav_patch.json()['favorite'])
        self.assertEqual(fav_patch.json()['missing_page_count'], 2)

        # Re-assigning a live page via PATCH works cleanly
        recover_patch = await client.patch(f"/api/manga/{book['id']}", json={'page_ids': [p3['id']]})
        self.assertEqual(recover_patch.status_code, 200)
        self.assertEqual(recover_patch.json()['page_count'], 1)
        self.assertEqual(recover_patch.json()['page_ids'], [p3['id']])

        # Deleting project clears manga_books.project cleanly
        del_proj = await client.delete('/api/gallery/projects/新漫本名?unassign=true')
        self.assertEqual(del_proj.status_code, 200)
        after_proj_del = (await client.get(f"/api/manga/{book['id']}")).json()
        self.assertEqual(after_proj_del['project'], '')

    async def test_chapter_integrity_and_sync(self):
        def add(project, page, chapter=''):
            return self.db.save('gallery', {
                'project': project, 'params': {'page': page, 'chapter': chapter},
            })['id']
        for project, pages in [('漏', [1, 3]), ('重', [1, 2, 2]), ('含草稿', [1, 2, 3, None])]:
            for page in pages:
                add(project, page)
        chapters = [[add('双话', p, c) for p in [1, 2]] for c in [1, 2]]
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url='https://studio.local', cookies=self.cookies) as client:
            shelf = (await client.get('/api/manga')).json()
            self.assertEqual(len(shelf['items']), 3)
            self.assertEqual({i['project']: i['page_count'] for i in shelf['items']}, {'双话': 2, '含草稿': 3})
            self.assertTrue(all(p['issues'] for p in shelf['suggested_projects'] if p['project'] in {'漏','重'}))
            books = [b for b in shelf['items'] if b['project'] == '双话']
            self.assertCountEqual([b['page_ids'] for b in books], chapters)
            book = next(b for b in books if b['page_ids'] == chapters[0])
            url = '/api/manga/' + book['id']
            edited = await client.patch(url, json=dict(book, summary='更新'))
            self.assertTrue(edited.json()['auto_managed'])
            extra = add('双话', 3, 1)
            await client.get('/api/manga')
            self.assertEqual((await client.get(url)).json()['page_ids'], chapters[0]+[extra])
            await client.patch(url, json={'page_ids': chapters[0][::-1]})
            self.assertEqual((await client.patch(url, json={'auto_managed': True})).status_code, 400)
            await client.patch(url, json={'page_ids': chapters[0]})
            self.assertTrue((await client.patch(url, json={'auto_managed': True})).json()['auto_managed'])
            await client.get('/api/manga')
            self.assertEqual((await client.get(url)).json()['page_ids'], chapters[0]+[extra])
            self.db.delete('gallery', chapters[0][1])
            await client.get('/api/manga')
            self.assertEqual((await client.patch(url, json={'favorite': True})).json()['missing_slots'], [2])
            self.assertEqual((await client.get(url + '/cbz')).status_code, 409)

    async def test_work_versions_and_progress(self):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url='https://studio.local', cookies=self.cookies) as client:
            path = '/api/studio/versions'
            draft = dict(project='工作室', chapter='01', pipelineId='comic', script='夜', characters=[],
                         shots=[dict(shotId='fixed')], panelSlots=[dict(rx=.25, ry=.15)])
            saved = await client.post(path, json=draft)
            self.assertEqual(saved.status_code, 201, saved.text)
            version = path + '/' + saved.json()['id']
            self.assertEqual((await client.get(version)).json()['draft'], draft)
            self.assertEqual(len((await client.get(path)).json()), 1)
            await client.delete(version)
            self.assertEqual((await client.get(version)).status_code, 404)
            self.db.save('gallery', {'id': 'long', 'params': {}})
            book = (await client.post('/api/manga', json={'kind':'webtoon','page_ids':['long']})).json()
            url = '/api/manga/' + book['id']
            pos = dict(pageId='long', bookmarks=['long'], offset=.67, completed=False, updatedAt=100)
            self.assertEqual((await client.post(url + '/progress',json=pos)).status_code, 200)
            await client.post(url+'/progress',json=dict(pos,updatedAt=50,offset=.04))
            progress = (await client.get(url)).json()['progress']
            self.assertEqual(progress['offset'], .67)
            self.assertFalse(progress['completed'])
            self.assertEqual(progress['bookmarks'], ['long'])
            self.assertEqual((await client.post(url+'/progress',json=dict(pos, pageId='bad'))).status_code, 409)

    async def test_webtoon_roundtrip_and_partial_export(self):
        pages = [(await self.gallery.archive('x', _png_bytes((32,48)), f'{i}.png', {}))['id'] for i in range(3)]
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url='https://studio.local', cookies=self.cookies) as client:
            book = (await client.post('/api/manga', json={
                'kind':'webtoon', 'page_ids':pages, 'chapter_label':'第七话', 'reading_mode':'webtoon',
            })).json()
            url = '/api/manga/' + book['id'] + '/cbz'
            package = await client.get(url)
            imported = (await client.post('/api/manga/import-cbz', files={'file': ('book.cbz', package.content)})).json()
            for key in ['kind','chapter_label','reading_mode','page_count']:
                self.assertEqual(book[key], imported[key])
            page_url = '/api/gallery/' + pages[1]
            self.assertEqual((await client.delete(page_url)).status_code, 409)
            self.assertEqual((await client.delete(page_url+'?confirm_manga=true')).status_code, 200)
            self.assertEqual((await client.get(url)).status_code, 409)
            self.assertEqual((await client.get(url+'?allow_incomplete=true')).status_code, 200)

    async def test_reverse_timestamp_paged_projects_auto_bookshelf_chinese_chapter_nav_and_72p_volume(self):
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url='https://studio.local', cookies=self.cookies)
        self.addAsyncCleanup(client.aclose)

        # 1. Seed standalone illustrations (including a 4-image normal portrait project that must NOT be falsely flagged as manga)
        for i in range(4):
            await self.gallery.archive(
                f't-port-{i}',
                _png_bytes((768, 1024), (100 + i * 10, 80, 120)),
                f'portrait_{i}.png',
                {'workflow_id': 'anima-skin25d', 'prompt': f'Scene illustration portrait {i}'},
                project='人物立绘合集',
            )

        # 2. Import completed comic chapters in REVERSE timestamp order (page N imported first, page 1 imported last!)
        ch1_by_page = {}
        for pg in (4, 3, 2, 1):
            rec = await self.gallery.archive(
                'import',
                _png_bytes((1120, 1680), (pg * 40, 60, 90)),
                f'random_{pg}.png',
                {'project': '白昼残响·第一幕', 'page': pg, 'title': f'白昼残响 · 第{pg}页', 'prompt': f'《白昼残响》第一幕 第{pg}页'},
                project='白昼残响·第一幕',
            )
            ch1_by_page[pg] = rec['id']

        ch2_by_page = {}
        for pg in (3, 1, 2):
            rec = await self.gallery.archive(
                'import',
                _png_bytes((1120, 1680), (50, pg * 50, 90)),
                f'random2_{pg}.png',
                {'project': '白昼残响·第二幕', 'page': pg, 'title': f'白昼残响·第二幕 · 第{pg}页', 'prompt': f'《白昼残响》第二幕 第{pg}页'},
                project='白昼残响·第二幕',
            )
            ch2_by_page[pg] = rec['id']

        ch3_by_page = {}
        for pg in (2, 1):
            rec = await self.gallery.archive(
                'import',
                _png_bytes((1120, 1680), (80, 80, pg * 70)),
                f'random3_{pg}.png',
                {'project': '白昼残响·第三幕', 'page': pg, 'prompt': f'《白昼残响》第三幕 第{pg}页'},
                project='白昼残响·第三幕',
            )
            ch3_by_page[pg] = rec['id']

        # Also seed an unassigned duplicate comic page (params.page=1) -> must be excluded from Artwork Gallery
        loose_paged = await self.gallery.archive(
            'import',
            _png_bytes((1120, 1680), (30, 30, 30)),
            'loose.png',
            {'page': 1, 'title': '白昼残响·番外 · 第1页', 'prompt': '《白昼残响》番外 第1页'},
        )

        # 3. Verify Artwork Gallery (exclude_manga=true) cleanly shows ONLY the 4 standalone portraits!
        gal_only = (await client.get('/api/gallery?exclude_manga=true&paginated=true&page=1&limit=50')).json()
        self.assertEqual(gal_only['total'], 4)
        self.assertNotIn(loose_paged['id'], {g['id'] for g in gal_only['items']})

        proj_resp = (await client.get('/api/gallery/projects')).json()
        self.assertEqual(proj_resp['gallery_only']['total'], 4)
        self.assertEqual([p['name'] for p in proj_resp['gallery_only']['projects']], ['人物立绘合集'])

        # 4. Verify Manga Bookshelf automatically materialized all 3 completed chapters with P01 cover & 1..N order
        shelf = (await client.get('/api/manga')).json()
        self.assertEqual(shelf['total'], 3)
        self.assertNotIn('人物立绘合集', {s['project'] for s in shelf['suggested_projects']})
        by_title = {b['title']: b for b in shelf['items']}

        b1 = by_title['白昼残响·第一幕']
        self.assertEqual(b1['cover_id'], ch1_by_page[1], 'Cover MUST be Page 1, not the earliest-timestamp Page 4!')
        self.assertEqual(b1['page_ids'], [ch1_by_page[1], ch1_by_page[2], ch1_by_page[3], ch1_by_page[4]])
        self.assertEqual(b1['series'], '白昼残响')
        self.assertEqual(b1['chapter_label'], '第一幕')

        b2 = by_title['白昼残响·第二幕']
        self.assertEqual(b2['page_ids'], [ch2_by_page[1], ch2_by_page[2], ch2_by_page[3]])

        b3 = by_title['白昼残响·第三幕']
        self.assertEqual(b3['page_ids'], [ch3_by_page[1], ch3_by_page[2]])

        # Verify Chinese numeral chapter order: 第一幕 -> 第二幕 -> 第三幕 (even though Unicode '三' < '二'!)
        b2_detail = (await client.get(f"/api/manga/{b2['id']}")).json()
        self.assertEqual(b2_detail['prev_book']['id'], b1['id'])
        self.assertEqual(b2_detail['next_book']['id'], b3['id'])

        # 5. Explicitly unchecking hide_pages_in_gallery=False exposes intrinsic manga pages back to Artwork Gallery
        unhide_resp = await client.patch(f"/api/manga/{b3['id']}", json={'hide_pages_in_gallery': False})
        self.assertEqual(unhide_resp.status_code, 200)
        gal_with_b3 = (await client.get('/api/gallery?exclude_manga=true&paginated=true&page=1&limit=50')).json()
        self.assertEqual(gal_with_b3['total'], 6)

        # 6. Deleting an auto-managed book dismisses it instead of unwanted auto-recreation, and surfaces it sorted in suggested_projects
        del_b1 = await client.delete(f"/api/manga/{b1['id']}")
        self.assertEqual(del_b1.status_code, 200)
        shelf_after_del = (await client.get('/api/manga')).json()
        self.assertEqual(shelf_after_del['total'], 2)
        suggested_b1 = next(s for s in shelf_after_del['suggested_projects'] if s['project'] == '白昼残响·第一幕')
        self.assertEqual(suggested_b1['page_ids'], [ch1_by_page[1], ch1_by_page[2], ch1_by_page[3], ch1_by_page[4]])

        # 7. Volumes > 64 pages (e.g. 72-page tankobon/doujinshi) are supported cleanly
        many_ids = []
        for idx in range(1, 73):
            r = await self.gallery.archive('t-72', _png_bytes((320, 450), (60, 80, 100)), f'vol_{idx:03d}.png', {'page': idx}, project='长篇单行本')
            many_ids.append(r['id'])
        big_book = await client.post('/api/manga', json={'title': '72页长篇同人本', 'kind': 'doujinshi', 'project': '长篇单行本', 'page_ids': many_ids})
        self.assertEqual(big_book.status_code, 201, big_book.text)
        self.assertEqual(big_book.json()['page_count'], 72)
        volume = await client.post('/api/studio/export-booklet', json={'item_ids': many_ids})
        self.assertEqual(volume.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(volume.content)) as archive:
            self.assertEqual([n for n in archive.namelist() if n != 'ComicInfo.xml'],
                             [f'{i:03d}.png' for i in range(1, 73)])
        over_limit = await client.post('/api/studio/export-booklet', json={'item_ids': many_ids * 5})
        self.assertEqual(over_limit.status_code, 400)

        # 8. Legacy gallery_index schema without is_manga column rebuilds automatically on Database init
        with self.db.connect() as conn:
            conn.execute('DROP TABLE gallery_index')
            conn.execute(
                'CREATE TABLE gallery_index (id TEXT PRIMARY KEY, created_at TEXT, updated_at TEXT, project TEXT, '
                'media_type TEXT, favorite INTEGER, archive_status TEXT, drive_file_id TEXT, parent_id TEXT, '
                'date_prefix TEXT, tags_json TEXT, model_refs_json TEXT, lora_refs_json TEXT, search_text TEXT, summary_json TEXT)'
            )
        reopened_db = Database(self.root / 'studio.sqlite3')
        with reopened_db.connect() as conn:
            cols = {r['name'] for r in conn.execute('PRAGMA table_info(gallery_index)')}
        self.assertIn('is_manga', cols)
        self.assertGreater(len(reopened_db.list_gallery_summaries(exclude_video=True)), 75)

    async def test_delete_impact_preflight_serialization_status_auto_sync_and_rich_bookmarks(self):
        p1 = await self.gallery.archive('t-imp-1', _png_bytes((600, 850), (40, 80, 120)), 'imp_01.png', {'page': 1, 'chapter': '第1话'}, project='苍穹残响')
        p2 = await self.gallery.archive('t-imp-2', _png_bytes((600, 850), (60, 100, 140)), 'imp_02.png', {'page': 2, 'chapter': '第1话'}, project='苍穹残响')
        p3 = await self.gallery.archive('t-imp-3', _png_bytes((600, 850), (80, 120, 160)), 'imp_03.png', {'page': 3, 'chapter': '第1话'}, project='苍穹残响')
        free_img = await self.gallery.archive('t-free', _png_bytes((600, 850), (180, 90, 60)), 'solo.png', {'prompt': 'standalone'}, project='独立插画')

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app),
            base_url='https://studio.local',
            cookies=self.cookies,
        ) as client:
            # Materialize auto-managed chapter 1 via GET /api/manga, plus a manual anthology volume referencing p2
            shelf = (await client.get('/api/manga')).json()
            auto_book = next(b for b in shelf['items'] if b['project'] == '苍穹残响')
            self.assertTrue(auto_book['auto_managed'])
            self.assertTrue(auto_book['auto_sync'])
            self.assertEqual(auto_book['serialization_status'], '')

            manual_book = (await client.post('/api/manga', json={
                'title': '苍穹精选集',
                'series': '苍穹残响',
                'chapter_label': '特辑',
                'serialization_status': 'ongoing',
                'page_ids': [p2['id']],
            })).json()
            self.assertEqual(manual_book['serialization_status'], 'ongoing')

            # Invalid serialization_status returns 400
            bad_status = await client.post('/api/manga', json={
                'title': '坏状态',
                'serialization_status': 'paused_forever',
                'page_ids': [p1['id']],
            })
            self.assertEqual(bad_status.status_code, 400)

            # 1. POST /api/gallery/delete-impact preflight
            bad_impact = await client.post('/api/gallery/delete-impact', json={'ids': 'not-a-list'})
            self.assertEqual(bad_impact.status_code, 400)

            safe_impact = (await client.post('/api/gallery/delete-impact', json={'ids': [free_img['id']]})).json()
            self.assertEqual(safe_impact, {'affected': False, 'books': []})

            hit_impact = (await client.post('/api/gallery/delete-impact', json={'ids': [p2['id'], p3['id']]})).json()
            self.assertTrue(hit_impact['affected'])
            impact_by_id = {b['id']: b for b in hit_impact['books']}
            self.assertEqual(impact_by_id[auto_book['id']]['slots'], ['P02', 'P03'])
            self.assertEqual(impact_by_id[auto_book['id']]['chapter_label'], '第1话')
            self.assertEqual(impact_by_id[manual_book['id']]['slots'], ['P01'])
            self.assertEqual(impact_by_id[manual_book['id']]['series'], '苍穹残响')

            # 2. Metadata-only PATCH via /api/manga/books/{book_id} preserves auto_sync / auto_managed!
            meta_patched = await client.patch(f"/api/manga/books/{auto_book['id']}", json={
                'title': '苍穹残响 第一话（精校版）',
                'series': '苍穹残响',
                'chapter_label': '第1话',
                'author': 'Studio Raven',
                'summary': '修订单元数据不打断自动追更',
                'reading_direction': 'ltr',
                'kind': 'comic',
                'serialization_status': 'completed',
                'cover_image_id': p3['id'],
            })
            self.assertEqual(meta_patched.status_code, 200, meta_patched.text)
            mp = meta_patched.json()
            self.assertTrue(mp['auto_managed'])
            self.assertTrue(mp['auto_sync'])
            self.assertEqual(mp['serialization_status'], 'completed')
            self.assertEqual(mp['publication'], 'complete')
            self.assertEqual(mp['reading_mode'], 'ltr')
            self.assertEqual(mp['reading_direction'], 'ltr')
            self.assertEqual(mp['cover_id'], p3['id'])
            self.assertEqual(mp['cover_image_id'], p3['id'])

            # Auto-sync still picks up newly added page 4 after metadata-only edit!
            p4 = await self.gallery.archive('t-imp-4', _png_bytes((600, 850), (100, 140, 180)), 'imp_04.png', {'page': 4, 'chapter': '第1话'}, project='苍穹残响')
            await client.get('/api/manga')
            reloaded_auto = (await client.get(f"/api/manga/books/{auto_book['id']}")).json()
            self.assertEqual(reloaded_auto['page_ids'], [p1['id'], p2['id'], p3['id'], p4['id']])
            self.assertEqual(reloaded_auto['serialization_status'], 'completed')
            self.assertTrue(reloaded_auto['auto_sync'])

            # Explicit auto_sync: False turns off auto_sync without reordering pages
            off_resp = await client.patch(f"/api/manga/books/{auto_book['id']}", json={'auto_sync': False})
            self.assertEqual(off_resp.status_code, 200)
            self.assertFalse(off_resp.json()['auto_sync'])
            self.assertFalse(off_resp.json()['auto_managed'])

            # Re-enable auto_sync: True, then verify reordering page_ids turns off auto_sync automatically
            on_resp = await client.patch(f"/api/manga/books/{auto_book['id']}", json={'auto_sync': True})
            self.assertEqual(on_resp.status_code, 200)
            self.assertTrue(on_resp.json()['auto_sync'])

            reordered = await client.patch(f"/api/manga/books/{auto_book['id']}", json={
                'page_ids': [p4['id'], p3['id'], p2['id'], p1['id']],
            })
            self.assertEqual(reordered.status_code, 200)
            self.assertFalse(reordered.json()['auto_sync'])
            self.assertFalse(reordered.json()['auto_managed'])

            # 3. Structured in-reader bookmarks round-trip on PUT /api/manga/books/{book_id}/progress
            rich_bookmarks = [
                {
                    'page': (i % 4) + 1,
                    'scroll_ratio': round((i % 10) * 0.1, 2),
                    'label': f'高光分镜 #{i + 1}',
                    'created_at': f'2026-12-27T02:{i:02d}:00Z',
                }
                for i in range(35)
            ]
            prog_put = await client.put(f"/api/manga/books/{auto_book['id']}/progress", json={
                'current_page': 2,
                'scroll_ratio': 0.42,
                'completed': False,
                'bookmarks': rich_bookmarks,
            })
            self.assertEqual(prog_put.status_code, 200, prog_put.text)
            prog_body = prog_put.json()
            self.assertEqual(prog_body['current_page'], 2)
            self.assertEqual(prog_body['pageIndex'], 1)
            self.assertEqual(prog_body['pageId'], p3['id'])  # 2nd page in reversed [p4, p3, p2, p1]
            self.assertEqual(prog_body['total_pages'], 4)
            self.assertEqual(prog_body['scroll_ratio'], 0.42)
            self.assertEqual(prog_body['offset'], 0.42)
            self.assertFalse(prog_body['completed'])
            # Capped cleanly at 30 entries with exact dict fields preserved
            self.assertEqual(len(prog_body['bookmarks']), 30)
            self.assertEqual(prog_body['bookmarks'][0], {
                'page': 1,
                'scroll_ratio': 0.0,
                'label': '高光分镜 #1',
                'created_at': '2026-12-27T02:00:00Z',
            })

            # Subsequent progress update omitting bookmarks preserves existing saved bookmarks
            prog_next = await client.put(f"/api/manga/{auto_book['id']}/progress", json={
                'current_page': 4,
                'scroll_ratio': 1.0,
                'completed': True,
            })
            self.assertEqual(prog_next.status_code, 200)
            self.assertTrue(prog_next.json()['completed'])
            self.assertEqual(len(prog_next.json()['bookmarks']), 30)

            # Out-of-bounds bookmark page or scroll_ratio returns 400
            bad_bm_page = await client.put(f"/api/manga/books/{auto_book['id']}/progress", json={
                'current_page': 1,
                'bookmarks': [{'page': 99, 'scroll_ratio': 0.2, 'label': '越界'}],
            })
            self.assertEqual(bad_bm_page.status_code, 400)
            bad_bm_ratio = await client.put(f"/api/manga/books/{auto_book['id']}/progress", json={
                'current_page': 1,
                'bookmarks': [{'page': 1, 'scroll_ratio': 1.5, 'label': '越界'}],
            })
            self.assertEqual(bad_bm_ratio.status_code, 400)


if __name__ == '__main__':
    unittest.main()
