import { parseGoogleClientJson } from '../oauthHelpers.js';

const DRIVE_FILE_DEMO_SCOPES = [
  'https://www.googleapis.com/auth/drive.file',
  'https://www.googleapis.com/auth/userinfo.email',
  'openid',
];

function maskDemoClientId(cid) {
  const clean = String(cid || '').trim();
  if (!clean) return '';
  return clean.length > 22 ? `${clean.slice(0, 8)}...${clean.slice(-20)}` : `${clean.slice(0, 8)}...`;
}

export function syncDemoColabState(state, clone) {
  if (!state._demoSharedClient) {
    state._demoSharedClient = {
      client_id: 'demo-shared-client.apps.googleusercontent.com',
      has_client_secret: true,
      client_kind: 'installed',
      source: 'shared',
    };
  }
  if (!state.oauthCompletedFlows) {
    state.oauthCompletedFlows = {};
  }
  const sharedMeta = state._demoSharedClient;
  const sharedConfigured = Boolean(sharedMeta?.client_id);
  state.oauth.shared_client = {
    configured: sharedConfigured,
    client_id_preview: sharedConfigured ? maskDemoClientId(sharedMeta.client_id) : '',
    has_client_secret: Boolean(sharedMeta?.has_client_secret),
    client_kind: sharedConfigured ? (sharedMeta.client_kind || 'installed') : '',
    source: sharedConfigured ? (sharedMeta.source || 'shared') : '',
  };

  const enrichStatusClientFields = rec => {
    const hasOwn = Boolean(rec.configured && rec.client_id_preview);
    const hasAny = Boolean(hasOwn || rec.has_client_id || sharedConfigured);
    const preview = rec.client_id_preview || (sharedConfigured ? state.oauth.shared_client.client_id_preview : '');
    const kind = rec.client_kind || (sharedConfigured ? state.oauth.shared_client.client_kind : 'installed') || 'installed';
    const source = rec.configured ? (rec.client_source || 'self') : (sharedConfigured ? 'shared' : (rec.client_source || ''));
    return {
      ...rec,
      has_client_id: hasAny,
      client_id_preview: preview,
      has_client_secret: Boolean(rec.has_client_secret ?? state.oauth.shared_client.has_client_secret),
      client_kind: hasAny ? kind : '',
      client_source: hasAny ? source : '',
      can_one_click: hasAny,
    };
  };

  state.oauth.drive = enrichStatusClientFields(state.oauth.drive);

  const activeId = state.settings.active_colab_account || 'default';
  if (!Array.isArray(state.oauth.colab_accounts) || !state.oauth.colab_accounts.length) {
    state.oauth.colab_accounts = [{ ...clone(state.oauth.colab), id: 'default', label: '主账号 (default)', active: true }];
  }
  state.oauth.colab_accounts = state.oauth.colab_accounts.map(acc =>
    enrichStatusClientFields({
      ...acc,
      active: acc.id === activeId,
    }),
  );
  const activeRec = state.oauth.colab_accounts.find(a => a.id === activeId) || state.oauth.colab_accounts[0];
  state.oauth.active_colab_account = activeRec.id;
  state.oauth.colab = clone(activeRec);
  state.settings = {
    ...state.settings,
    active_colab_account: activeRec.id,
    colab_configured: !!activeRec.configured,
    colab_account_email: activeRec.account_email || '',
    colab_accounts: state.oauth.colab_accounts.map(({ id, label, configured, account_email, active }) => ({
      id,
      label,
      configured: !!configured,
      account_email: account_email || '',
      active: !!active,
    })),
  };
}

function applyDemoOAuthLogin(state, clone, purpose, aid) {
  const targetRecord =
    purpose === 'colab'
      ? state.oauth.colab_accounts.find(a => a.id === (aid || state.oauth.active_colab_account || 'default')) ||
        state.oauth.colab_accounts[0]
      : state.oauth[purpose];
  targetRecord.configured = true;
  targetRecord.has_client_id = true;
  targetRecord.has_refresh_token = true;
  targetRecord.token_valid = true;
  targetRecord.account_email =
    purpose === 'colab'
      ? targetRecord.id && targetRecord.id !== 'default'
        ? `colab-${targetRecord.id}@example.com`
        : 'colab-demo@example.com'
      : 'drive-demo@example.com';
  if (purpose !== 'colab') {
    state.settings[`${purpose}_configured`] = true;
    state.settings[`${purpose}_account_email`] = targetRecord.account_email;
  }
  syncDemoColabState(state, clone);
  return purpose === 'colab'
    ? state.oauth.colab_accounts.find(a => a.id === targetRecord.id) || state.oauth.colab
    : state.oauth[purpose];
}

function resolvePurposeRecord(state, clone, purpose, search, body) {
  if (!['colab', 'drive'].includes(purpose)) {
    throw new Error(`不支持的授权目标：${purpose}`);
  }
  syncDemoColabState(state, clone);
  const aid =
    purpose === 'colab'
      ? search.get('account_id') || body.account_id || state.oauth.active_colab_account || 'default'
      : '';
  const record =
    purpose === 'colab'
      ? state.oauth.colab_accounts.find(a => a.id === aid) || state.oauth.colab_accounts[0]
      : state.oauth[purpose];
  return { aid, record };
}

export function registerOAuthDemoRoutes(router) {
  router.register('GET', '/api/oauth/status', ({ state, clone }) => {
    syncDemoColabState(state, clone);
    return clone(state.oauth);
  });

  router.register('POST', '/api/oauth/client', ({ state, body, clone }) => {
    syncDemoColabState(state, clone);
    let cid = '';
    let hasSecret = false;
    let kind = 'flat';
    if (body.client_json) {
      const parsed = parseGoogleClientJson(body.client_json);
      cid = parsed.client_id;
      hasSecret = Boolean(parsed.client_secret);
      kind = parsed.client_kind || parsed.kind || 'installed';
    } else {
      cid = String(body.client_id || '').trim();
      if (!cid) throw new Error('请填写有效的 Google OAuth Client ID 或上传 client_secret.json');
      hasSecret = Boolean(String(body.client_secret || '').trim());
      kind = String(body.client_kind || 'flat').trim() || 'flat';
    }
    state._demoSharedClient = {
      client_id: cid,
      has_client_secret: hasSecret,
      client_kind: kind,
      source: 'shared',
    };
    syncDemoColabState(state, clone);
    return {
      ok: true,
      shared_client: clone(state.oauth.shared_client),
      status: clone(state.oauth),
    };
  });

  router.register('GET', '/api/oauth/flows/:flowId', ({ state, params, clone }) => {
    syncDemoColabState(state, clone);
    const { flowId } = params;
    if (state.oauthCompletedFlows?.[flowId]) {
      const done = state.oauthCompletedFlows[flowId];
      const oauthStatus =
        done.purpose === 'colab'
          ? state.oauth.colab_accounts.find(a => a.id === (done.account_id || 'default')) || state.oauth.colab
          : state.oauth[done.purpose];
      return {
        ...clone(done),
        oauth_status: clone(oauthStatus),
      };
    }
    const flow = state.oauthFlows[flowId];
    if (!flow) {
      return { flow_id: flowId, status: 'expired', ok: false };
    }
    flow.pollCount = (flow.pollCount || 0) + 1;
    if (['loopback', 'device', 'web_callback'].includes(flow.flowMode) && flow.pollCount >= 2) {
      delete state.oauthFlows[flowId];
      const updatedRecord = applyDemoOAuthLogin(state, clone, flow.purpose, flow.accountId);
      const doneEntry = {
        flow_id: flowId,
        status: 'completed',
        ok: true,
        purpose: flow.purpose,
        ...(flow.accountId ? { account_id: flow.accountId } : {}),
        account_email: updatedRecord.account_email,
      };
      state.oauthCompletedFlows[flowId] = doneEntry;
      return {
        ...clone(doneEntry),
        oauth_status: clone(updatedRecord),
      };
    }
    return {
      flow_id: flowId,
      status: 'pending',
      ok: false,
      purpose: flow.purpose,
      ...(flow.accountId ? { account_id: flow.accountId } : {}),
      flow_mode: flow.flowMode,
      loopback_listening: Boolean(flow.loopbackListening),
      user_code: flow.userCode || '',
      verification_url: flow.verificationUrl || '',
      expires_in: Math.max(1, 900 - flow.pollCount * 2),
    };
  });

  router.register('GET', '/api/oauth/colab/accounts', ({ state, clone }) => {
    syncDemoColabState(state, clone);
    return { active_colab_account: state.oauth.active_colab_account, accounts: clone(state.oauth.colab_accounts) };
  });

  router.register('POST', '/api/oauth/colab/accounts', ({ state, body, clone }) => {
    syncDemoColabState(state, clone);
    let aid = String(body.account_id || '').trim().toLowerCase();
    if (!aid) {
      let idx = 2;
      const used = new Set(state.oauth.colab_accounts.map(a => a.id));
      while (used.has(`account${idx}`)) idx += 1;
      aid = `account${idx}`;
    } else if (!/^[a-z0-9][a-z0-9_-]{0,31}$/.test(aid)) {
      throw new Error('账号槽位 ID 仅支持小写字母、数字、- 和 _');
    }
    const existing = state.oauth.colab_accounts.find(a => a.id === aid);
    const label = String(body.label || '').trim() || existing?.label || `账号 ${aid}`;
    if (existing) {
      existing.label = label;
    } else {
      state.oauth.colab_accounts.push({
        id: aid,
        label,
        active: false,
        configured: false,
        has_client_id: false,
        has_refresh_token: false,
        token_valid: false,
        account_email: '',
        client_id_masked: '',
        client_id_preview: '',
        client_secret_configured: false,
        default_manual_redirect_uri: state.oauth.colab?.default_manual_redirect_uri || 'http://127.0.0.1:8765/callback',
        scopes: [...(state.oauth.colab?.scopes || [])],
        callback_url: state.oauth.colab?.callback_url || '',
        updated_at: Math.floor(Date.now() / 1000),
      });
    }
    syncDemoColabState(state, clone);
    const acc = state.oauth.colab_accounts.find(a => a.id === aid);
    return { ok: true, created: !existing, account: clone(acc), colab_accounts: clone(state.oauth.colab_accounts) };
  });

  router.register('POST', '/api/oauth/colab/active', ({ state, body, clone }) => {
    syncDemoColabState(state, clone);
    const activeStates = new Set([
      'waiting_for_capacity',
      'allocating',
      'bootstrapping',
      'syncing',
      'starting',
      'starting_comfy',
      'ready',
      'unknown',
      'disconnected',
    ]);
    if (activeStates.has(state.runtime?.state)) {
      throw new Error('机器运行中不可切换 Colab 账号，请先关机');
    }
    const aid = String(body.account_id || 'default').trim();
    if (!state.oauth.colab_accounts.some(a => a.id === aid)) {
      throw new Error(`未找到 Colab 账号槽位：${aid}`);
    }
    state.settings.active_colab_account = aid;
    syncDemoColabState(state, clone);
    return { ok: true, active_colab_account: aid };
  });

  router.register('DELETE', '/api/oauth/colab/accounts/:accountId', ({ state, params, clone }) => {
    syncDemoColabState(state, clone);
    const aid = params.accountId;
    if (aid === 'default') throw new Error('主账号 (default) 不可删除');
    state.oauth.colab_accounts = state.oauth.colab_accounts.filter(a => a.id !== aid);
    if (state.settings.active_colab_account === aid) {
      state.settings.active_colab_account = 'default';
    }
    syncDemoColabState(state, clone);
    return {
      ok: true,
      deleted_account_id: aid,
      active_colab_account: state.settings.active_colab_account,
      colab_accounts: clone(state.oauth.colab_accounts),
    };
  });

  router.register('DELETE', '/api/oauth/:purpose', ({ state, params, search, body, clone }) => {
    const { purpose } = params;
    const { aid, record } = resolvePurposeRecord(state, clone, purpose, search, body);
    record.configured = false;
    record.has_refresh_token = false;
    record.token_valid = false;
    record.account_email = '';
    if (purpose !== 'colab') {
      state.settings[`${purpose}_configured`] = false;
      state.settings[`${purpose}_account_email`] = '';
    }
    syncDemoColabState(state, clone);
    const latestRecord =
      purpose === 'colab'
        ? state.oauth.colab_accounts.find(a => a.id === aid) || record
        : state.oauth[purpose];
    return { ok: true, purpose, status: clone(latestRecord) };
  });

  router.register('POST', '/api/oauth/:purpose/start', ({ state, params, search, body, clone }) => {
    const { purpose } = params;
    const { aid, record } = resolvePurposeRecord(state, clone, purpose, search, body);

    let explicitCid = String(body.client_id || '').trim();
    let explicitKind = '';
    if (body.client_json) {
      const parsed = parseGoogleClientJson(body.client_json);
      explicitCid = parsed.client_id;
      explicitKind = parsed.client_kind || parsed.kind || 'installed';
    }
    if (explicitCid) {
      state._demoSharedClient = {
        client_id: explicitCid,
        has_client_secret: Boolean(body.client_secret || state._demoSharedClient?.has_client_secret),
        client_kind: explicitKind || state._demoSharedClient?.client_kind || 'installed',
        source: 'shared',
      };
      syncDemoColabState(state, clone);
    }
    const cid =
      explicitCid ||
      state._demoSharedClient?.client_id ||
      (record.has_client_id ? 'demo-client-existing.apps.googleusercontent.com' : '');
    if (!cid) throw new Error(`请先导入全局 client_secret.json 或填写 ${purpose.toUpperCase()} Client ID`);

    const requestedMode = String(body.flow_mode || 'manual').trim() || 'manual';
    if (!['auto', 'loopback', 'device', 'manual', 'web_callback'].includes(requestedMode)) {
      throw new Error(`不支持的授权模式：${requestedMode}`);
    }
    const clientKind = explicitKind || record.client_kind || state._demoSharedClient?.client_kind || 'installed';
    const effectiveMode =
      requestedMode === 'auto' ? (clientKind === 'web' ? 'web_callback' : 'loopback') : requestedMode;

    const scopes =
      purpose === 'drive' && body.scope_mode === 'drive_file'
        ? [...DRIVE_FILE_DEMO_SCOPES]
        : [...(record.scopes || [])];

    const flowId = `demo-flow-${++state.seq}`;
    const flowState = `demo-state-${state.seq}`;

    if (effectiveMode === 'device') {
      const userCode = `DEMO-${1000 + (state.seq % 9000)}`;
      const verificationUrl = 'https://www.google.com/device';
      state.oauthFlows[flowId] = {
        purpose,
        accountId: aid,
        flowMode: 'device',
        clientId: cid,
        userCode,
        verificationUrl,
        scopes,
        pollCount: 0,
      };
      return {
        flow_id: flowId,
        purpose,
        ...(aid ? { account_id: aid } : {}),
        flow_mode: 'device',
        auth_url: verificationUrl,
        verification_url: verificationUrl,
        user_code: userCode,
        interval: 3,
        scopes: clone(scopes),
        expires_in: 900,
      };
    }

    const redirectUri =
      effectiveMode === 'web_callback'
        ? record.callback_url || `https://demo.drawing-studio.local/api/oauth/${purpose}/callback`
        : effectiveMode === 'loopback'
          ? 'http://127.0.0.1:8765/callback'
          : body.redirect_uri || record.default_manual_redirect_uri || 'http://127.0.0.1:8765/callback';
    const loopbackListening = effectiveMode === 'loopback';

    state.oauthFlows[flowId] = {
      purpose,
      accountId: aid,
      flowMode: effectiveMode,
      clientId: cid,
      redirectUri,
      state: flowState,
      scopes,
      loopbackListening,
      pollCount: 0,
    };
    const authUrl = `https://accounts.google.com/o/oauth2/v2/auth?client_id=${encodeURIComponent(cid)}&redirect_uri=${encodeURIComponent(redirectUri)}&response_type=code&scope=${encodeURIComponent(scopes.join(' '))}&code_challenge_method=S256&state=${encodeURIComponent(flowState)}`;
    return {
      flow_id: flowId,
      purpose,
      ...(aid ? { account_id: aid } : {}),
      flow_mode: effectiveMode,
      auth_url: authUrl,
      redirect_uri: redirectUri,
      loopback_listening: loopbackListening,
      state: flowState,
      scopes: clone(scopes),
      expires_in: 900,
    };
  });

  router.register('POST', '/api/oauth/:purpose/exchange', ({ state, params, search, body, clone }) => {
    const { purpose } = params;
    const { aid } = resolvePurposeRecord(state, clone, purpose, search, body);
    const flow = state.oauthFlows[body.flow_id];
    if (!flow || flow.purpose !== purpose) throw new Error('Demo 授权会话不存在或已过期');
    if (!String(body.code_or_url || '').trim()) throw new Error('请粘贴授权码或回调 URL');
    delete state.oauthFlows[body.flow_id];
    const updatedRecord = applyDemoOAuthLogin(state, clone, purpose, flow.accountId || aid);
    state.oauthCompletedFlows[body.flow_id] = {
      flow_id: body.flow_id,
      status: 'completed',
      ok: true,
      purpose,
      ...(flow.accountId || aid ? { account_id: flow.accountId || aid } : {}),
      account_email: updatedRecord.account_email,
    };
    return { ok: true, purpose, account_email: updatedRecord.account_email, status: clone(updatedRecord) };
  });

  router.register('POST', '/api/oauth/:purpose/import', ({ state, params, search, body, clone }) => {
    const { purpose } = params;
    const { record } = resolvePurposeRecord(state, clone, purpose, search, body);
    const cred =
      typeof body.credential_json === 'string'
        ? JSON.parse(body.credential_json)
        : body.credential_json || body;
    if (!cred?.client_id || !cred?.refresh_token) {
      throw new Error('凭据 JSON 必须包含 client_id 与 refresh_token');
    }
    record.configured = true;
    record.has_client_id = true;
    record.has_refresh_token = true;
    record.token_valid = true;
    record.account_email =
      cred.account_email ||
      (purpose === 'colab'
        ? record.id && record.id !== 'default'
          ? `colab-${record.id}@example.com`
          : 'colab-imported@example.com'
        : 'drive-imported@example.com');
    record.client_id_preview = `${String(cred.client_id).slice(0, 8)}...`;
    if (purpose === 'colab') {
      syncDemoColabState(state, clone);
    } else {
      state.settings[`${purpose}_configured`] = true;
      state.settings[`${purpose}_account_email`] = record.account_email;
    }
    return {
      ok: true,
      purpose,
      verified: body.verify !== false,
      account_email: record.account_email,
      status: clone(record),
    };
  });

  router.register('POST', '/api/oauth/:purpose/test', ({ state, params, search, body, clone }) => {
    const { purpose } = params;
    const { record } = resolvePurposeRecord(state, clone, purpose, search, body);
    if (!record.configured) throw new Error(`${purpose} 尚未配置凭据`);
    return purpose === 'colab'
      ? {
          ok: true,
          purpose: 'colab',
          account_email: record.account_email,
          balance: state.runtime.quota.balance,
          gpus: state.gpus.gpus.map(g => g.id),
          message: `[Demo] Colab 连通正常（可用 GPU：G4 / H100 / A100 / L4 / T4 · 余额 ${state.runtime.quota.balance} CU）`,
          status: clone(record),
        }
      : {
          ok: true,
          purpose: 'drive',
          account_email: record.account_email,
          message: `[Demo] Drive 连通正常（${record.account_email}）`,
          status: clone(record),
        };
  });
}
