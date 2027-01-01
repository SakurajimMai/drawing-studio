import { test } from 'node:test';
import assert from 'node:assert/strict';
import { demoApi, resetDemoState } from './demoApi.js';
import {
  buildDefaultRaceTargets,
  ensureValidRaceTargets,
  formatRaceLegBadge,
} from './machineState.js';

test('demoApi exposes all 39 public/builtin workflows and fetches details', async () => {
  resetDemoState('/');
  const workflows = await demoApi('/api/workflows');
  assert.equal(workflows.length, 39);
  const ids = new Set(workflows.map(w => w.id));
  assert.ok(ids.has('sdxl-txt2img'));
  assert.ok(ids.has('anima-base'));
  assert.ok(ids.has('moss-sft'));
  assert.ok(ids.has('h3-fl2va-keyframes-8step-int8'));

  const sft = await demoApi('/api/workflows/moss-sft');
  assert.equal(sft.id, 'moss-sft');
  assert.ok(sft.workflow);
});

test('demoApi manages runtime GPUs, models sync, and keys cleanly', async () => {
  resetDemoState('/');
  const runtime = await demoApi('/api/runtime');
  assert.equal(runtime.state, 'ready');
  assert.equal(runtime.gpu, 'G4');

  const stopped = await demoApi('/api/runtime/stop', { method: 'POST' });
  assert.equal(stopped.state, 'off');

  const restarted = await demoApi('/api/runtime/start', {
    method: 'POST',
    body: JSON.stringify({ gpu: 'A100', mode: 'persistent', high_ram: true }),
  });
  assert.equal(restarted.state, 'ready');
  assert.equal(restarted.gpu, 'A100');
  assert.equal(restarted.high_ram, true);

  const models = await demoApi('/api/models');
  assert.ok(models.length >= 10);
  const driveOnly = models.find(m => m.status === 'drive');
  assert.ok(driveOnly);
  const synced = await demoApi(`/api/models/${encodeURIComponent(driveOnly.id)}/sync`, { method: 'POST' });
  assert.equal(synced.status, 'ready');

  const createdKey = await demoApi('/api/keys', { method: 'POST', body: JSON.stringify({ name: 'test-key' }) });
  assert.ok(createdKey.key.startsWith('ds-demo_'));
  await demoApi(`/api/keys/${encodeURIComponent(createdKey.id)}`, { method: 'DELETE' });
  const keys = await demoApi('/api/keys');
  assert.ok(!keys.some(k => k.id === createdKey.id));
});

test('demoApi handles gallery filters, projects, upscaled parent compare, and task submission', async () => {
  resetDemoState('/');
  const projects = await demoApi('/api/gallery/projects');
  assert.ok(projects.total >= 7);
  assert.ok(projects.projects.some(p => p.name === '视频镜头'));

  const videos = await demoApi('/api/gallery?media_type=video&page=1&limit=20&paginated=true');
  assert.equal(videos.items.length, 1);
  assert.equal(videos.items[0].media_url, '/demo/h3-sample.mp4');

  const hd = await demoApi('/api/gallery/demo-gal-4-hd');
  assert.equal(hd.parent_id, 'demo-gal-4-src');
  const src = await demoApi(`/api/gallery/${hd.parent_id}`);
  assert.equal(src.id, 'demo-gal-4-src');

  const submitted = await demoApi('/api/tasks', {
    method: 'POST',
    body: JSON.stringify({
      workflow_id: 'moss-sft',
      prompt: 'demo test illustration',
      width: 896,
      height: 1280,
      steps: 28,
      project: '演示新建项目',
    }),
  });
  assert.equal(submitted.status, 'queued');

  await new Promise(resolve => setTimeout(resolve, 2350));
  const finished = await demoApi(`/api/tasks/${submitted.id}`);
  assert.equal(finished.status, 'completed');
  assert.equal(finished.results.length, 1);

  const afterGallery = await demoApi('/api/gallery?project=%E6%BC%94%E7%A4%BA%E6%96%B0%E5%BB%BA%E9%A1%B9%E7%9B%AE');
  assert.equal(afterGallery.total, 1);
  resetDemoState('/');
});

test('demoApi simulates OAuth status, manual PKCE start/exchange, import, test, and disconnect', async () => {
  resetDemoState('/');
  const st0 = await demoApi('/api/oauth/status');
  assert.equal(st0.colab.configured, true);
  assert.equal(st0.drive.configured, true);

  await demoApi('/api/oauth/drive', { method: 'DELETE' });
  const st1 = await demoApi('/api/oauth/status');
  assert.equal(st1.drive.configured, false);

  const started = await demoApi('/api/oauth/drive/start', {
    method: 'POST',
    body: JSON.stringify({ client_id: 'custom-cid.apps.googleusercontent.com', flow_mode: 'manual' }),
  });
  assert.ok(started.auth_url.includes('code_challenge_method=S256'));

  const exchanged = await demoApi('/api/oauth/drive/exchange', {
    method: 'POST',
    body: JSON.stringify({ flow_id: started.flow_id, code_or_url: 'http://127.0.0.1:8765/callback?code=demo-code' }),
  });
  assert.equal(exchanged.ok, true);
  assert.equal(exchanged.status.configured, true);

  const probed = await demoApi('/api/oauth/colab/test', { method: 'POST' });
  assert.equal(probed.ok, true);
  assert.ok(probed.message.includes('Colab'));
  resetDemoState('/');
});


test('demoApi manages dynamic Colab multi-account slots and runtime capacity retry policy', async () => {
  await demoApi('/api/runtime/stop', { method: 'POST' });

  const created = await demoApi('/api/oauth/colab/accounts', {
    method: 'POST',
    body: JSON.stringify({ account_id: 'work2', label: '备用工作号' }),
  });
  assert.equal(created.ok, true);
  assert.equal(created.account.id, 'work2');

  await demoApi('/api/oauth/colab/import', {
    method: 'POST',
    body: JSON.stringify({
      account_id: 'work2',
      credential_json: {
        client_id: 'cid-work2-demo',
        refresh_token: '1//ref-work2',
        account_email: 'work2-custom@example.com',
      },
    }),
  });
  const stAfterImport = await demoApi('/api/oauth/status');
  assert.equal(stAfterImport.colab.account_email, 'colab-demo@example.com');
  const work2Slot = stAfterImport.colab_accounts.find(a => a.id === 'work2');
  assert.equal(work2Slot.configured, true);
  assert.equal(work2Slot.account_email, 'work2-custom@example.com');

  await demoApi('/api/oauth/colab/active', {
    method: 'POST',
    body: JSON.stringify({ account_id: 'work2' }),
  });
  const st = await demoApi('/api/oauth/status');
  assert.equal(st.active_colab_account, 'work2');
  assert.equal(st.colab.account_email, 'work2-custom@example.com');

  await demoApi('/api/runtime/start', {
    method: 'POST',
    body: JSON.stringify({
      gpu: 'A100',
      mode: 'temporary',
      account_id: 'work2',
      gpu_strategy: 'fallback',
      fallback_gpus: ['A100', 'G4'],
      min_vram_gb: 40,
      auto_retry: true,
      max_retries: 10,
      retry_interval: 20,
    }),
  });
  const rt = await demoApi('/api/runtime');
  assert.equal(rt.state, 'ready');
  assert.equal(rt.colab_account, 'work2');
  assert.equal(rt.gpu_strategy, 'fallback');
  assert.deepEqual(rt.candidate_gpus, ['A100', 'G4']);
  assert.equal(rt.min_vram_gb, 40);
  assert.equal(rt.retry_max, 10);
  assert.equal(rt.retry_interval, 20);

  await assert.rejects(
    demoApi('/api/oauth/colab/active', {
      method: 'POST',
      body: JSON.stringify({ account_id: 'default' }),
    }),
    /不可切换/
  );

  await demoApi('/api/runtime/stop', { method: 'POST' });
  const deleted = await demoApi('/api/oauth/colab/accounts/work2', { method: 'DELETE' });
  assert.equal(deleted.ok, true);
  assert.equal(deleted.active_colab_account, 'default');
});

test('demoApi supports shared client upload, 1-click auto/loopback/device start, and auto-completing flow polling without leaking secrets', async () => {
  resetDemoState('/');

  const clientSaved = await demoApi('/api/oauth/client', {
    method: 'POST',
    body: JSON.stringify({
      client_json: JSON.stringify({
        installed: {
          client_id: '987654321-shared.apps.googleusercontent.com',
          client_secret: 'GOCSPX-super-secret-do-not-leak',
          redirect_uris: ['http://localhost'],
        },
      }),
    }),
  });
  assert.equal(clientSaved.ok, true);
  assert.equal(clientSaved.shared_client.configured, true);
  assert.equal(clientSaved.shared_client.client_kind, 'installed');
  assert.equal(clientSaved.shared_client.has_client_secret, true);
  assert.ok(!JSON.stringify(clientSaved).includes('GOCSPX-super-secret-do-not-leak'));
  assert.equal(clientSaved.status.drive.can_one_click, true);
  assert.equal(clientSaved.status.colab.can_one_click, true);

  // Disconnect Drive and verify 1-click auto flow + polling auto-completes login
  await demoApi('/api/oauth/drive', { method: 'DELETE' });
  const stUnbound = await demoApi('/api/oauth/status');
  assert.equal(stUnbound.drive.configured, false);
  assert.equal(stUnbound.drive.can_one_click, true);

  const autoFlow = await demoApi('/api/oauth/drive/start', {
    method: 'POST',
    body: JSON.stringify({ flow_mode: 'auto', scope_mode: 'drive_file' }),
  });
  assert.equal(autoFlow.flow_mode, 'loopback');
  assert.equal(autoFlow.loopback_listening, true);
  assert.ok(autoFlow.auth_url.includes('drive.file'));

  const poll1 = await demoApi(`/api/oauth/flows/${encodeURIComponent(autoFlow.flow_id)}`);
  assert.equal(poll1.status, 'pending');
  assert.equal(poll1.loopback_listening, true);

  const poll2 = await demoApi(`/api/oauth/flows/${encodeURIComponent(autoFlow.flow_id)}`);
  assert.equal(poll2.status, 'completed');
  assert.equal(poll2.ok, true);
  assert.equal(poll2.account_email, 'drive-demo@example.com');
  assert.equal(poll2.oauth_status.configured, true);

  // Device flow mode also polls cleanly without leaking device_code
  const deviceFlow = await demoApi('/api/oauth/drive/start', {
    method: 'POST',
    body: JSON.stringify({ flow_mode: 'device', scope_mode: 'drive_file' }),
  });
  assert.equal(deviceFlow.flow_mode, 'device');
  assert.ok(deviceFlow.user_code.startsWith('DEMO-'));
  assert.equal(deviceFlow.verification_url, 'https://www.google.com/device');
  assert.equal('device_code' in deviceFlow, false);

  const devPoll1 = await demoApi(`/api/oauth/flows/${encodeURIComponent(deviceFlow.flow_id)}`);
  assert.equal(devPoll1.status, 'pending');
  const devPoll2 = await demoApi(`/api/oauth/flows/${encodeURIComponent(deviceFlow.flow_id)}`);
  assert.equal(devPoll2.status, 'completed');

  const expiredPoll = await demoApi('/api/oauth/flows/non-existent-flow');
  assert.equal(expiredPoll.status, 'expired');
  resetDemoState('/');
});

test('demoApi and machineState support multi-account GPU race orchestration and sanitized account discovery', async () => {
  resetDemoState('/');

  const accInfo = await demoApi('/api/runtime/accounts');
  assert.ok(accInfo.configured_count >= 2);
  assert.equal(accInfo.accounts.some(a => 'account_email' in a || 'path_hint' in a), false);

  const defaults = buildDefaultRaceTargets(accInfo.accounts, { preferredGpus: ['A100', 'G4'], defaultHighRam: true });
  assert.equal(defaults.length, 2);
  assert.equal(defaults[0].gpu, 'A100');
  assert.equal(defaults[0].high_ram, true);
  assert.equal(defaults[1].gpu, 'G4');
  assert.equal(defaults[1].high_ram, false);

  const deduped = ensureValidRaceTargets(
    [
      { account_id: 'default', gpu: 'A100', high_ram: true },
      { account_id: 'default', gpu: 'G4' },
    ],
    accInfo.accounts,
  );
  assert.equal(deduped.length, 2);
  assert.notEqual(deduped[0].account_id, deduped[1].account_id);

  assert.equal(formatRaceLegBadge({ state: 'won' }).badgeText, '已抢到并接管 ✓');
  assert.match(
    formatRaceLegBadge({ state: 'waiting_for_capacity', attempt: 1, retry_max: 20, next_retry_at: 120 }, 105).badgeText,
    /排队重试中 \(2\/21\) · 15s/,
  );

  await demoApi('/api/runtime/stop', { method: 'POST' });

  await assert.rejects(
    demoApi('/api/runtime/start', {
      method: 'POST',
      body: JSON.stringify({
        gpu_strategy: 'race',
        race_targets: [
          { account_id: 'default', gpu: 'A100' },
          { account_id: 'default', gpu: 'G4' },
        ],
      }),
    }),
    /同一 Colab 账号/,
  );

  const raced = await demoApi('/api/runtime/start', {
    method: 'POST',
    body: JSON.stringify({
      gpu_strategy: 'race',
      race_targets: [
        { account_id: 'default', gpu: 'A100', high_ram: true },
        { account_id: 'account2', gpu: 'G4' },
      ],
      auto_retry: true,
      max_retries: 25,
      retry_interval: 20,
    }),
  });
  assert.equal(raced.state, 'ready');
  assert.equal(raced.gpu_strategy, 'race');
  assert.equal(raced.winning_account, 'account2');
  assert.equal(raced.winning_gpu, 'G4');
  assert.equal(raced.colab_account, 'account2');
  assert.equal(raced.race_status.length, 2);

  const llmRaced = await demoApi('/api/llm/runtime/start', {
    method: 'POST',
    body: JSON.stringify({
      gpu_strategy: 'race',
      race_targets: [
        { account_id: 'default', gpu: 'L4' },
        { account_id: 'account2', gpu: 'A100' },
      ],
      auto_retry: true,
    }),
  });
  assert.equal(llmRaced.state, 'ready');
  assert.equal(llmRaced.winning_account, 'account2');
  assert.equal(llmRaced.winning_gpu, 'A100');
  resetDemoState('/');
});
