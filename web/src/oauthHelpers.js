export function parseGoogleClientJson(rawText) {
  let data;
  try {
    data = typeof rawText === 'string' ? JSON.parse(rawText) : rawText;
  } catch {
    throw new Error('客户端 JSON 格式无效，请检查内容是否为完整 JSON');
  }
  if (!data || typeof data !== 'object' || Array.isArray(data)) {
    throw new Error('OAuth 客户端配置必须是 JSON 对象');
  }
  const section = data.installed || data.web || data;
  if (!section || typeof section !== 'object' || Array.isArray(section)) {
    throw new Error('找不到有效的客户端配置字段');
  }
  const kind = data.installed
    ? 'installed'
    : data.web
      ? 'web'
      : String(section.client_kind || 'flat').trim() || 'flat';
  const client_id = String(section.client_id || '').trim();
  const client_secret = String(section.client_secret || '').trim();
  const redirects = Array.isArray(section.redirect_uris)
    ? section.redirect_uris.map(v => String(v || '').trim()).filter(Boolean)
    : [];
  if (!client_id) {
    throw new Error('JSON 中缺少 client_id');
  }
  return {
    kind,
    client_kind: kind,
    client_id,
    client_secret,
    redirect_uri: redirects[0] || '',
    redirect_uris: redirects,
  };
}

export function validateCredentialJson(rawText) {
  let data;
  try {
    data = typeof rawText === 'string' ? JSON.parse(rawText) : rawText;
  } catch {
    throw new Error('凭据 JSON 格式无效');
  }
  if (!data || typeof data !== 'object' || Array.isArray(data)) {
    throw new Error('凭据内容必须是 JSON 对象');
  }
  const client_id = String(data.client_id || '').trim();
  const refresh_token = String(data.refresh_token || '').trim();
  if (!client_id || !refresh_token) {
    throw new Error('凭据 JSON 必须包含 client_id 与 refresh_token');
  }
  return data;
}

export function hasGlobalOAuthClient(statuses) {
  return Boolean(
    statuses?.shared_client?.configured ||
      statuses?.drive?.has_client_id ||
      statuses?.colab?.has_client_id ||
      (Array.isArray(statuses?.colab_accounts) && statuses.colab_accounts.some(acc => acc?.has_client_id)),
  );
}

export function canOneClickAuthorize(info, hasGlobalClient = false) {
  return Boolean(info?.can_one_click || info?.has_client_id || hasGlobalClient);
}

export function computeFlowPollDelayMs(flow) {
  if (!flow?.flow_id) return 0;
  if (flow.flow_mode === 'device') {
    const rawMs = (Number(flow.interval) || 3) * 1000;
    return Math.min(5000, Math.max(2500, rawMs));
  }
  return 2000;
}

export function extractClipboardAuthInput(rawText) {
  const value = String(rawText ?? '').trim();
  if (!value) {
    return {
      ok: false,
      value: '',
      reason: '剪贴板为空，请先在浏览器复制跳转后的 127.0.0.1 回调地址或授权码',
    };
  }
  if (/^https?:\/\/accounts\.google\.com\/o\/oauth2\//i.test(value) && !/[?&]code=[^&]+/.test(value)) {
    return {
      ok: false,
      value: '',
      reason: '剪贴板中仍是授权发起链接，请先在浏览器点击「允许」，再复制跳转后的回调地址',
    };
  }
  return { ok: true, value, reason: '' };
}
