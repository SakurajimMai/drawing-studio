import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  parseGoogleClientJson,
  validateCredentialJson,
  hasGlobalOAuthClient,
  canOneClickAuthorize,
  computeFlowPollDelayMs,
  extractClipboardAuthInput,
} from './oauthHelpers.js';

test('parseGoogleClientJson handles GCP installed, web, and flat payloads', () => {
  const desktop = parseGoogleClientJson(JSON.stringify({
    installed: {
      client_id: '12345.apps.googleusercontent.com',
      client_secret: 'sec-desk',
      redirect_uris: ['http://localhost'],
    },
  }));
  assert.equal(desktop.kind, 'installed');
  assert.equal(desktop.client_kind, 'installed');
  assert.equal(desktop.client_id, '12345.apps.googleusercontent.com');
  assert.equal(desktop.client_secret, 'sec-desk');
  assert.equal(desktop.redirect_uri, 'http://localhost');

  const web = parseGoogleClientJson({
    web: {
      client_id: 'web-cid.apps.googleusercontent.com',
      redirect_uris: ['https://draw.example.com/api/oauth/drive/callback'],
    },
  });
  assert.equal(web.kind, 'web');
  assert.equal(web.client_kind, 'web');
  assert.equal(web.redirect_uri, 'https://draw.example.com/api/oauth/drive/callback');

  const flat = parseGoogleClientJson({ client_id: 'flat-cid.apps.googleusercontent.com' });
  assert.equal(flat.kind, 'flat');

  assert.throws(() => parseGoogleClientJson('{"client_secret":"only"}'), /client_id/);
});

test('validateCredentialJson enforces client_id and refresh_token', () => {
  const ok = validateCredentialJson('{"client_id":"cid","refresh_token":"1//abc"}');
  assert.equal(ok.client_id, 'cid');
  assert.throws(() => validateCredentialJson('{"client_id":"cid"}'), /refresh_token/);
  assert.throws(() => validateCredentialJson('{not json'), /JSON/);
});

test('hasGlobalOAuthClient and canOneClickAuthorize detect shared and cross-purpose clients', () => {
  assert.equal(hasGlobalOAuthClient(null), false);
  assert.equal(hasGlobalOAuthClient({ drive: { has_client_id: false }, colab: { has_client_id: false } }), false);
  assert.equal(hasGlobalOAuthClient({ shared_client: { configured: true } }), true);
  assert.equal(hasGlobalOAuthClient({ drive: { has_client_id: true } }), true);
  assert.equal(hasGlobalOAuthClient({ colab: { has_client_id: true } }), true);
  assert.equal(hasGlobalOAuthClient({ colab_accounts: [{ id: 'work2', has_client_id: true }] }), true);

  assert.equal(canOneClickAuthorize({ can_one_click: false, has_client_id: false }, false), false);
  assert.equal(canOneClickAuthorize({ can_one_click: true, has_client_id: false }, false), true);
  assert.equal(canOneClickAuthorize({ has_client_id: true }, false), true);
  assert.equal(canOneClickAuthorize({ has_client_id: false }, true), true);
});

test('computeFlowPollDelayMs returns 2000ms for browser callback flows and clamps device interval to 2500-5000ms', () => {
  assert.equal(computeFlowPollDelayMs(null), 0);
  assert.equal(computeFlowPollDelayMs({ flow_id: 'f1', flow_mode: 'loopback' }), 2000);
  assert.equal(computeFlowPollDelayMs({ flow_id: 'f2', flow_mode: 'web_callback' }), 2000);
  assert.equal(computeFlowPollDelayMs({ flow_id: 'f3', flow_mode: 'device', interval: 1 }), 2500);
  assert.equal(computeFlowPollDelayMs({ flow_id: 'f4', flow_mode: 'device', interval: 3 }), 3000);
  assert.equal(computeFlowPollDelayMs({ flow_id: 'f5', flow_mode: 'device', interval: 8 }), 5000);
});

test('extractClipboardAuthInput accepts callback URLs and codes while rejecting empty or original auth URL', () => {
  assert.equal(extractClipboardAuthInput('   ').ok, false);
  const authReq = extractClipboardAuthInput(
    'https://accounts.google.com/o/oauth2/v2/auth?client_id=abc&response_type=code&redirect_uri=http%3A%2F%2F127.0.0.1%3A8765%2Fcallback',
  );
  assert.equal(authReq.ok, false);
  assert.match(authReq.reason, /授权发起链接/);

  const cbUrl = extractClipboardAuthInput('  http://127.0.0.1:8765/callback?state=st1&code=4/0AdQt8q  ');
  assert.equal(cbUrl.ok, true);
  assert.equal(cbUrl.value, 'http://127.0.0.1:8765/callback?state=st1&code=4/0AdQt8q');

  const rawCode = extractClipboardAuthInput('4/0AdQt8qhExampleAuthCode');
  assert.equal(rawCode.ok, true);
  assert.equal(rawCode.value, '4/0AdQt8qhExampleAuthCode');
});
