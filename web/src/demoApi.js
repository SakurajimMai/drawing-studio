import { createInitialDemoState, makeDemoArtworkSvg } from './demoData.js';
import {
  civitaiDemoApi,
  cloneDemoValue as clone,
  resetCivitaiDemoState,
} from './civitaiDemo.js';
import {
  createDemoRouter,
  defaultDemoRouter,
  registerDemoRoute,
  listDemoRoutes,
} from './demo/router.js';
import { registerCoreDemoRoutes } from './demo/coreRoutes.js';
import { registerOAuthDemoRoutes } from './demo/oauthRoutes.js';
import { buildDemoCbzBytes, registerStudioDemoRoutes } from './demo/studioRoutes.js';

export {
  buildDemoCbzBytes,
  createDemoRouter,
  registerDemoRoute,
  listDemoRoutes,
};

const getDefaultBaseUrl = () => {
  try {
    return import.meta.env.BASE_URL || '/';
  } catch {
    return '/';
  }
};

let state = createInitialDemoState(getDefaultBaseUrl());
const timers = new Set();

function clearTimers() {
  for (const id of timers) clearTimeout(id);
  timers.clear();
}

export function resetDemoState(baseUrl = getDefaultBaseUrl()) {
  clearTimers();
  resetCivitaiDemoState();
  state = createInitialDemoState(baseUrl);
  return state;
}

export function getDemoState() {
  return state;
}

const dispatchBrowserEvent = (name, detail) => {
  if (typeof window !== 'undefined' && typeof CustomEvent !== 'undefined') {
    window.dispatchEvent(detail !== undefined ? new CustomEvent(name, { detail }) : new Event(name));
  }
};

function registerCivitaiDemoRoutes(router) {
  const forwardCivitai = ({ rawPath, options, state: currentState }) =>
    civitaiDemoApi(rawPath, options, currentState);

  router.register(['GET', 'POST'], '/api/integrations/tokens', forwardCivitai);
  router.register(['GET', 'POST'], '/api/civitai/config', forwardCivitai);
  router.register('GET', '/api/civitai/search', forwardCivitai);
  router.register('POST', '/api/civitai/resolve', forwardCivitai);
  router.register('POST', '/api/civitai/pull', forwardCivitai);
  router.register('POST', '/api/civitai/upload', forwardCivitai);
  router.register('POST', '/api/civitai/posts', forwardCivitai);
  router.register('POST', '/api/civitai/posts/:id/publish', forwardCivitai);
  router.register('GET', '/api/civitai/posts/:id', forwardCivitai);
  router.register('GET', '/api/huggingface/search', forwardCivitai);
  router.register('POST', '/api/huggingface/resolve', forwardCivitai);
  router.register('POST', '/api/huggingface/pull', forwardCivitai);
  router.register('POST', '/api/huggingface/upload', forwardCivitai);
  router.register('GET', '/api/loras', forwardCivitai);
}

registerCoreDemoRoutes(defaultDemoRouter);
registerStudioDemoRoutes(defaultDemoRouter);
registerOAuthDemoRoutes(defaultDemoRouter);
registerCivitaiDemoRoutes(defaultDemoRouter);

export async function demoApi(rawPath, options = {}) {
  return defaultDemoRouter.dispatch(rawPath, options, {
    state,
    getState: getDemoState,
    timers,
    clone,
    dispatchBrowserEvent,
  });
}

export async function demoUpload(file) {
  let url = '';
  if (
    typeof URL !== 'undefined' &&
    typeof URL.createObjectURL === 'function' &&
    typeof Blob !== 'undefined' &&
    file instanceof Blob
  ) {
    url = URL.createObjectURL(file);
  }
  if (!url) {
    url = makeDemoArtworkSvg({
      title: file?.name || 'uploaded.png',
      subtitle: 'Demo 本地参考素材',
      badge: 'UPLOAD',
      width: 896,
      height: 1152,
      palette: 'amber',
      style: 'poster',
    });
  }
  return { path: url, filename: file?.name || 'upload.png', url };
}

export async function demoDownload(path, name) {
  const cbzMatch = String(path).match(/^\/api\/manga\/([^/]+)\/cbz/);
  if (cbzMatch) {
    const book = (state.mangaBooks || []).find(b => b.id === decodeURIComponent(cbzMatch[1]));
    return demoPostDownload(
      '/api/studio/export-booklet',
      {
        title: book?.title || name || 'Demo Booklet',
        author: book?.author || 'Drawing Studio Demo',
        reading_direction: book?.reading_mode === 'rtl' ? 'rtl' : 'ltr',
        item_ids: book?.page_ids || ['demo-page-1'],
        page_images: book?.page_ids?.map(id => state.gallery.find(g => g.id === id)?.url),
      },
      name || `${book?.title || 'manga'}.cbz`,
    );
  }
  const m = String(path).match(/^\/api\/gallery\/([^/]+)\/download/);
  const item = m ? state.gallery.find(i => i.id === decodeURIComponent(m[1])) : null;
  const href = item?.media_url || item?.url || makeDemoArtworkSvg({ title: name || 'drawing-studio-demo' });
  if (typeof document === 'undefined') return;
  const a = document.createElement('a');
  a.href = href;
  a.download = name || item?.filename || 'drawing-studio-demo.svg';
  a.click();
}

export async function demoPostDownload(_path, body = {}, name = 'doujinshi_booklet.cbz') {
  if (typeof document === 'undefined' || typeof Blob === 'undefined' || typeof URL === 'undefined') return;
  const zipBytes = buildDemoCbzBytes(body);
  const blob = new Blob([zipBytes], { type: 'application/vnd.comicbook+zip' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}
