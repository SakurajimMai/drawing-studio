import { parseDemoBody } from '../civitaiDemo.js';

function normalizePathname(rawPath) {
  const clean = String(rawPath || '/').trim() || '/';
  if (clean === '/') return '/';
  return clean.endsWith('/') ? clean.slice(0, -1) : clean;
}

function escapeRegex(text) {
  return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/**
 * Compiles a route pattern supporting static segments, `:param` placeholders,
 * and trailing `*` wildcards (e.g. `/api/oauth/:purpose/start`, `/api/ext/*`).
 */
export function compileDemoRoutePattern(pathOrPattern) {
  const pattern = normalizePathname(pathOrPattern);
  if (pattern === '/') {
    return {
      pattern: '/',
      tier: 3,
      score: 10,
      match: pathname => (normalizePathname(pathname) === '/' ? {} : null),
    };
  }

  const segments = pattern.split('/').filter(Boolean);
  const paramNames = [];
  let hasParams = false;
  let hasWildcard = false;
  let score = 0;

  const regexParts = segments.map(seg => {
    if (seg === '*' || (seg.startsWith(':') && seg.endsWith('*'))) {
      hasWildcard = true;
      const name = seg === '*' ? 'wildcard' : seg.slice(1, -1) || 'wildcard';
      paramNames.push(name);
      score += 1;
      return '(.*)';
    }
    if (seg.startsWith(':') && seg.length > 1) {
      hasParams = true;
      paramNames.push(seg.slice(1));
      score += 3;
      return '([^/]+)';
    }
    score += 10;
    return escapeRegex(seg);
  });

  const tier = hasWildcard ? 1 : hasParams ? 2 : 3;
  const regex = new RegExp(`^/${regexParts.join('/')}$`);

  return {
    pattern,
    tier,
    score,
    match(pathname) {
      const m = normalizePathname(pathname).match(regex);
      if (!m) return null;
      const params = {};
      for (let i = 0; i < paramNames.length; i++) {
        const rawVal = m[i + 1] ?? '';
        try {
          params[paramNames[i]] = decodeURIComponent(rawVal);
        } catch {
          params[paramNames[i]] = rawVal;
        }
      }
      return params;
    },
  };
}

/**
 * Creates an extensible client-side Demo API router with specificity-aware
 * `:param` matching and automatic URL/query/JSON body parsing.
 */
export function createDemoRouter() {
  const routes = [];
  let seq = 0;

  function registerOne(method, pathOrPattern, handler) {
    if (typeof handler !== 'function') {
      throw new TypeError(`Demo route handler must be a function for ${method} ${pathOrPattern}`);
    }
    const normMethod = String(method || 'GET').trim().toUpperCase();
    const effectiveMethod = normMethod === '*' ? 'ANY' : normMethod;
    const compiled = compileDemoRoutePattern(pathOrPattern);
    const entry = {
      id: ++seq,
      method: effectiveMethod,
      pattern: compiled.pattern,
      compiled,
      handler,
    };

    const existingIdx = routes.findIndex(
      r => r.method === effectiveMethod && r.pattern === compiled.pattern,
    );
    if (existingIdx >= 0) {
      routes[existingIdx] = entry;
    } else {
      routes.push(entry);
    }

    return () => {
      const idx = routes.indexOf(entry);
      if (idx >= 0) routes.splice(idx, 1);
    };
  }

  function register(methodOrList, pathOrPattern, handler) {
    if (Array.isArray(methodOrList)) {
      const disposers = methodOrList.map(m => registerOne(m, pathOrPattern, handler));
      return () => disposers.forEach(fn => fn());
    }
    return registerOne(methodOrList, pathOrPattern, handler);
  }

  function match(method, pathname) {
    const normMethod = String(method || 'GET').toUpperCase();
    const normPath = normalizePathname(pathname);
    let best = null;
    let bestParams = null;

    for (const entry of routes) {
      if (entry.method !== normMethod && entry.method !== 'ANY') continue;
      const params = entry.compiled.match(normPath);
      if (!params) continue;

      if (!best) {
        best = entry;
        bestParams = params;
        continue;
      }

      const methodRankA = entry.method === normMethod ? 1 : 0;
      const methodRankB = best.method === normMethod ? 1 : 0;
      if (
        methodRankA > methodRankB ||
        (methodRankA === methodRankB && entry.compiled.tier > best.compiled.tier) ||
        (methodRankA === methodRankB &&
          entry.compiled.tier === best.compiled.tier &&
          entry.compiled.score > best.compiled.score) ||
        (methodRankA === methodRankB &&
          entry.compiled.tier === best.compiled.tier &&
          entry.compiled.score === best.compiled.score &&
          entry.id > best.id)
      ) {
        best = entry;
        bestParams = params;
      }
    }

    return best ? { route: best, params: bestParams } : null;
  }

  async function dispatch(rawPath, options = {}, extraContext = {}) {
    const method = String(options.method || 'GET').toUpperCase();
    const parsedUrl = new URL(rawPath, 'https://demo.local');
    const path = parsedUrl.pathname;
    const search = parsedUrl.searchParams;
    const query = Object.fromEntries(search.entries());
    const body = parseDemoBody(options);

    const hit = match(method, path);
    if (!hit) {
      throw new Error(`Demo 模式暂未模拟接口：${method} ${path}`);
    }

    return hit.route.handler({
      method,
      rawPath,
      url: parsedUrl,
      path,
      search,
      query,
      params: hit.params,
      body,
      options,
      ...extraContext,
    });
  }

  function listRoutes() {
    return routes.map(({ method, pattern }) => ({ method, pattern }));
  }

  return {
    register,
    match,
    dispatch,
    listRoutes,
  };
}

export const defaultDemoRouter = createDemoRouter();

export function registerDemoRoute(method, pathOrPattern, handler) {
  return defaultDemoRouter.register(method, pathOrPattern, handler);
}

export function listDemoRoutes() {
  return defaultDemoRouter.listRoutes();
}
