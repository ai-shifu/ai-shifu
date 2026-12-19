import { readFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { once } from 'node:events';
import { expect, test, type Page, type WebSocketRoute } from '@playwright/test';
import { build } from 'esbuild';
import { compile } from 'sass';
import chat from '../../i18n/en-US/modules/chat.json';
import { liveFollowUpMessageId } from '@/lib/live-follow-up-message-ids';
import { installVoicePeer } from './live-voice-gpt-peer';
import type {
  LiveFollowUpSession,
  LiveFollowUpTurnReport,
} from '@/lib/live-voice-follow-up';

test.use({
  launchOptions: async ({ launchOptions }, provide) => {
    await provide({
      ...launchOptions,
      args: [
        ...(launchOptions.args ?? []),
        '--use-fake-device-for-media-stream',
        '--use-fake-ui-for-media-stream',
      ],
    });
  },
});

const endpoint =
  'wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContentConstrained';

async function bundleComposer() {
  const bundle = await build({
    entryPoints: ['e2e/live-voice-session.harness.tsx'],
    outfile: 'composer.js',
    bundle: true,
    write: false,
    jsx: 'automatic',
    define: { 'process.env.NODE_ENV': '"production"' },
    plugins: [
      {
        name: 'live-composer',
        setup(builder) {
          builder.onLoad({ filter: /\.module\.scss$/ }, ({ path }) => ({
            loader: 'local-css',
            contents: compile(path).css,
          }));
          // Keep the Live request builders, excluding application login and stores.
          builder.onLoad({ filter: /\/lib\/request\.ts$/ }, () => ({
            contents: `export default {
            get: path => fetch(path).then(r => r.json()),
            post: (path, body) => fetch(path, {method: 'POST', body: JSON.stringify(body)}).then(r => r.json())
          }`,
          }));
        },
      },
    ],
  });
  return bundle.outputFiles;
}

// AudioWorklet modules load outside page.route. Serve the production worklet
// on loopback so Chromium can use a real secure-context audio graph.
const server = createServer((request, response) => {
  if (request.url === '/worklets/live-follow-up-audio.js') {
    response.setHeader('Content-Type', 'text/javascript');
    response.end(readFileSync('public/worklets/live-follow-up-audio.js'));
  } else {
    response.setHeader('Content-Type', 'text/html');
    response.end(
      '<style>body{--primary:#0f63ee}button{border:0;padding:0}</style><div id="root"></div>',
    );
  }
});

test.beforeAll(async () => {
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
});
test.afterAll(() => {
  server.close();
});

function testOrigin() {
  const address = server.address();
  if (!address || typeof address === 'string')
    throw new Error('Missing test server');
  return 'http://127.0.0.1:' + address.port;
}
async function openComposer(page: Page, provider: 'google' | 'openai') {
  await page.emulateMedia({ reducedMotion: 'no-preference' });
  await page.goto(testOrigin() + '?' + provider);
  await renderComposer(page);
}

async function renderComposer(page: Page) {
  for (const file of await bundleComposer()) {
    if (file.path.endsWith('.css'))
      await page.addStyleTag({ content: file.text });
    else await page.addScriptTag({ content: file.text });
  }
}

async function checkVoiceEvents(
  page: Page,
  provider: 'google' | 'openai',
  muted: boolean[],
) {
  const base = {
    shifu_bid: 'course',
    outline_bid: 'lesson',
    surface: 'read_content',
    learning_mode: 'read',
    live_provider: provider,
  };
  const event = (suffix: string, data: object) => ({
    name: 'learner_voice_follow_up_' + suffix,
    data: { ...base, ...data },
  });
  const connection = { connection_reason: 'user_start' };
  const success = { outcome: 'success', error_code: 'none' };
  const expected = [
    event('attempt', connection),
    event('result', { ...connection, ...success }),
    event('microphone_result', { enabled: true, ...success }),
    ...muted.map(value => event('mute_change', { muted: value })),
    event('session_end', {
      had_exchange: false,
      end_reason: 'user_end',
      duration_ms: expect.any(Number),
    }),
  ];
  const read = () =>
    page.evaluate(() =>
      window.voiceEvents.filter(item => !item.name.endsWith('_readiness')),
    );
  await expect.poll(read).toHaveLength(expected.length);
  const events = await read();
  // Exact payloads exclude transcripts, device IDs, SDP and raw provider data.
  expect(events).toEqual(expect.arrayContaining(expected));
  expect(
    events
      .filter(item => item.name.endsWith('_mute_change'))
      .map(item => item.data.muted),
  ).toEqual(muted);
  expect(events.at(-1)?.name).toBe('learner_voice_follow_up_session_end');
}

function teacherAudio(amplitude: number) {
  const pcm = new Int16Array(24_000 * 2);
  for (let i = 0; i < pcm.length; i++) {
    pcm[i] = amplitude * Math.sin((2 * Math.PI * 440 * i) / 24_000);
  }
  const inlineData = {
    mimeType: 'audio/pcm;rate=24000',
    data: Buffer.from(pcm.buffer).toString('base64'),
  };
  return Buffer.from(
    JSON.stringify({
      serverContent: { modelTurn: { parts: [{ inlineData }] } },
    }),
  );
}

for (const endMuted of [true, false]) {
  test(`Live keeps the teacher audible on mute and ends with X while ${endMuted ? 'muted' : 'unmuted'}`, async ({
    page,
  }) => {
    const origin = testOrigin();
    const session: LiveFollowUpSession = {
      session_bid: 'session',
      ephemeral_token: 'auth_tokens/test-fixture',
      websocket_url: endpoint,
      setup: {
        setup: {
          model: 'models/gemini-3.8-live',
          sessionResumption: {},
          generationConfig: { responseModalities: ['AUDIO'] },
        },
      },
      history: null,
      expires_at: new Date(Date.now() + 600_000).toISOString(),
      expires_in_ms: 600_000,
      new_session_expires_at: new Date(Date.now() + 60_000).toISOString(),
      heartbeat_interval_ms: 30_000,
    };
    let sessions = 0;
    const endings: string[] = [];
    await page.route(origin + '/api/learn/**', route => {
      const request = route.request();
      const path = new URL(request.url()).pathname;
      if (path.endsWith('/readiness'))
        return route.fulfill({ json: { status: 'ready' } });
      if (path.endsWith('/owner'))
        return route.fulfill({
          json: { operation_status: 'missing', rotation_enabled: false },
        });
      if (path.endsWith('/session')) {
        sessions++;
        return route.fulfill({ json: session });
      }
      if (path.endsWith('/end') || path.endsWith('/finalize')) {
        expect(path).toContain('/session/session/');
        endings.push(request.postDataJSON().reason);
      }
      return route.fulfill({ json: {} });
    });

    let socket!: WebSocketRoute;
    let frames = 0;
    const streamEnds: number[] = [];
    const closes: (number | undefined)[] = [];
    const connections: string[] = [];
    // Intercept every socket locally. Never forward the synthetic audio.
    await page.routeWebSocket('**/*', ws => {
      socket = ws;
      connections.push(ws.url());
      ws.onClose(code => closes.push(code));
      ws.onMessage(data => {
        const message = JSON.parse(data.toString());
        if (message.setup) {
          expect(message).toEqual(session.setup);
          ws.send(Buffer.from(JSON.stringify({ setupComplete: {} })));
        }
        if (message.realtimeInput?.audio) {
          expect(message.realtimeInput.audio.mimeType).toBe(
            'audio/pcm;rate=16000',
          );
          expect(message.realtimeInput.audio.data).toBeTruthy();
          frames++;
        }
        if (message.realtimeInput?.audioStreamEnd) streamEnds.push(frames);
      });
    });

    await openComposer(page, 'google');
    const button = (name: string) =>
      page.getByRole('button', { name, exact: true });
    const start = button(chat.liveVoiceStartMicrophone);
    const end = button(chat.liveVoiceEnd);
    const audio = () => page.evaluate(() => window.readVoiceAudio());
    const ringScale = () =>
      end.evaluate(el => {
        const ring = getComputedStyle(el, '::after');
        return new DOMMatrix(ring.transform).a;
      });
    await start.click();
    await expect.poll(() => frames).toBeGreaterThan(2);
    socket.send(teacherAudio(4400));
    await page.waitForFunction(() => window.readVoiceAudio().rms > 0.07);

    await test.step('Mute stops learner PCM and keeps the input track available', async () => {
      await button(chat.liveVoiceMute).click();
      await expect.poll(() => streamEnds.length).toBe(1);
      expect((await audio()).tracks).toEqual([
        { enabled: false, readyState: 'live' },
      ]);
      await expect(end).toBeEnabled();
    });

    const quietScale =
      await test.step('Queued teacher audio continues and new teacher audio plays while muted', async () => {
        const mutedAt = (await audio()).time;
        // Allow several 40 ms capture frames and the analyser window to elapse.
        await page.waitForFunction(
          t => window.readVoiceAudio().time > t + 0.2,
          mutedAt,
        );
        expect((await audio()).rms).toBeGreaterThan(0.07);
        const scale = await ringScale();
        socket.send(teacherAudio(12500));
        await page.waitForFunction(() => window.readVoiceAudio().rms > 0.22);
        expect(frames).toBe(streamEnds[0]);
        expect(closes).toEqual([]);
        expect(endings).toEqual([]);
        return scale;
      });

    await test.step('The ring follows louder teacher audio while muted', async () => {
      // A silent breath can also expand the ring. Require a speech-level
      // signal as well as a visible increase in the rendered diameter.
      await expect
        .poll(() =>
          end.evaluate(el =>
            Number(el.style.getPropertyValue('--voice-level')),
          ),
        )
        .toBeGreaterThan(0.85);
      await expect.poll(ringScale).toBeGreaterThan(quietScale + 0.03);
    });

    await test.step('Unmute resumes capture on the same session and socket', async () => {
      await button(chat.liveVoiceUnmute).click();
      await expect.poll(() => frames).toBeGreaterThan(streamEnds[0] + 1);
      expect((await audio()).tracks).toEqual([
        { enabled: true, readyState: 'live' },
      ]);
      expect(sessions).toBe(1);
      expect(connections).toHaveLength(1);
      expect(connections[0].split('?')[0]).toBe(endpoint);
      expect(new URL(connections[0]).searchParams.get('access_token')).toBe(
        session.ephemeral_token,
      );
    });

    if (endMuted) {
      await button(chat.liveVoiceMute).click();
      await expect.poll(() => streamEnds.length).toBe(2);
    }
    await test.step('X ends voice chat and restores the start action', async () => {
      expect((await audio()).tracks[0].enabled).toBe(!endMuted);
      expect(closes).toEqual([]);
      expect(endings).toEqual([]);
      await end.click();
      await expect(start).toBeEnabled();
      await expect(end).toHaveCount(0);
      await expect.poll(() => endings).toEqual(['ended_by_user']);
    });
    await test.step('X closes the Gemini socket, releases the mic and stops playback', async () => {
      await expect.poll(() => closes).toEqual([1000]);
      await expect.poll(audio).toMatchObject({
        tracks: [{ readyState: 'ended' }],
        context: 'closed',
      });
    });
    await checkVoiceEvents(
      page,
      'google',
      endMuted ? [true, false, true] : [true, false],
    );
  });
}

// A delayed permission result still carries a live track that must be stopped.
for (const result of ['denied', 'cancelled'] as const) {
  test(`GPT microphone permission ${result} leaves no capture or paid attempt`, async ({
    page,
  }) => {
    const sessions: string[] = [];
    await page.routeWebSocket('**/*', ws => ws.close());
    await page.route(testOrigin() + '/api/learn/**', route => {
      const path = new URL(route.request().url()).pathname;
      if (path.endsWith('/session')) sessions.push(path);
      return route.fulfill({
        json: path.endsWith('/readiness')
          ? { status: 'ready' }
          : { operation_status: 'missing', rotation_enabled: false },
      });
    });
    await page.addInitScript(result => {
      const capture = navigator.mediaDevices.getUserMedia.bind(
        navigator.mediaDevices,
      );
      navigator.mediaDevices.getUserMedia = async constraints => {
        document.title = 'requesting permission';
        await new Promise<void>(resolve =>
          window.addEventListener('permission', () => resolve(), {
            once: true,
          }),
        );
        if (result === 'denied')
          throw new DOMException('Denied', 'NotAllowedError');
        return capture(constraints);
      };
    }, result);
    await openComposer(page, 'openai');
    const start = page.getByRole('button', {
      name: chat.liveVoiceStartMicrophone,
    });
    const cancel = page.getByRole('button', { name: chat.liveVoiceEnd });
    await expect(start).toBeEnabled();
    expect(await page.title()).toBe('');
    await start.click();
    await expect(page).toHaveTitle('requesting permission');
    await expect(cancel).toBeEnabled({ timeout: 3000 });
    expect(sessions).toHaveLength(0);
    if (result === 'cancelled') {
      await cancel.click();
      await expect(start).toBeEnabled();
    }
    await page.evaluate(() => window.dispatchEvent(new Event('permission')));
    await expect(start).toBeEnabled();
    await expect
      .poll(() =>
        page.evaluate(() =>
          window.readVoiceAudio().tracks.map(t => t.readyState),
        ),
      )
      .toEqual(result === 'denied' ? [] : ['ended']);
    const events = await page.evaluate(() =>
      window.voiceEvents.filter(e => e.name.endsWith('_microphone_result')),
    );
    expect(events).toEqual([
      {
        name: 'learner_voice_follow_up_microphone_result',
        data: {
          shifu_bid: 'course',
          outline_bid: 'lesson',
          learning_mode: 'read',
          surface: 'read_content',
          live_provider: 'openai',
          enabled: true,
          outcome: result === 'denied' ? 'failed' : 'cancelled',
          error_code: result === 'denied' ? 'microphone_denied' : 'none',
        },
      },
    ]);
    expect(sessions).toHaveLength(0);
  });
}

async function prepareGpt(page: Page, expiresIn = 900_000) {
  const account = {
    sessions: 0,
    validate: Promise.resolve(),
    registrations: [] as string[],
    rejectRestart: false,
    failHandover: false,
    failRegister: false,
    voiceOnlyServer: false,
    replacementGate: Promise.resolve(),
    savedSessions: [] as string[],
    starts: [] as Array<{
      initial_question?: string;
      operation: string;
      visible_messages?: Array<{ role: string; text: string }>;
    }>,
    savedAtAdmission: [] as number[],
    save: Promise.resolve(),
    ended: [] as string[],
    saved: [] as LiveFollowUpTurnReport[],
  };
  const context = page.context();
  await context.routeWebSocket('**/*', ws => {
    ws.close();
    throw new Error('GPT must not use a Gemini connection');
  });
  await context.route(testOrigin() + '/api/learn/**', async route => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    const respond = (json: object) => route.fulfill({ json });
    if (path.endsWith('/readiness')) {
      if (request.frame() === page.mainFrame())
        expect(new URL(request.url()).searchParams.get('provider')).toBe(
          'openai',
        );
      return respond({ status: 'ready' });
    }
    if (path.endsWith('/owner')) {
      return respond({
        operation_status: !account.sessions
          ? 'missing'
          : account.ended.length === account.sessions
            ? 'retired'
            : 'issued',
        admission_revision: account.sessions
          ? 'revision-' + account.sessions
          : null,
        rotation_enabled: true,
      });
    }
    if (path.endsWith('/session')) {
      const body = request.postDataJSON();
      if (body.operation === 'replace') await account.replacementGate;
      if (body.operation === 'replace' && account.rejectRestart)
        return respond({
          operation_status: 'rejected',
          error_code: 'restart_limit',
          request_bid: body.request_bid,
        });
      expect(body.operation).toBe(
        account.sessions > account.ended.length ? 'replace' : 'create',
      );
      account.starts.push(body);
      account.sessions++;
      account.savedAtAdmission.push(account.saved.length);
      const { webrtc_offer, request_bid, initial_question } =
        request.postDataJSON();
      if (typeof webrtc_offer !== 'string')
        return respond({ operation_status: 'rejected' });
      const answer =
        account.failHandover && body.operation === 'replace'
          ? 'invalid SDP'
          : await page.evaluate(
              sdp => window.voicePeer.answer(sdp),
              webrtc_offer,
            );
      return respond({
        session_bid: 'session-' + account.sessions,
        ...(initial_question &&
          !account.voiceOnlyServer && { registration_status: 'pending' }),
        request_bid,
        admission_revision: 'revision-' + account.sessions,
        operation_status: 'issued',
        rotation_enabled: true,
        ownership_timeout_ms: 10_000,
        live_provider: 'openai',
        webrtc_answer: answer,
        expires_at: new Date(Date.now() + expiresIn).toISOString(),
        expires_in_ms: expiresIn,
        heartbeat_interval_ms: 30_000,
      });
    }
    if (path.endsWith('/register')) {
      const session_bid = path.split('/').at(-2)!;
      if (account.failRegister)
        return respond({
          operation_status: 'rejected',
          error_code: 'ownership_conflict',
        });
      account.registrations.push(session_bid);
      return respond({
        ...request.postDataJSON(),
        session_bid,
        ownership_current: true,
        operation_status: 'issued',
        registration_status: 'registered',
      });
    }
    if (path.endsWith('/heartbeat')) await account.validate;
    if (path.endsWith('/turn')) {
      const turn = request.postDataJSON();
      const sessionBid = path.split('/').at(-2)!;
      await account.save;
      account.saved.push(turn);
      account.savedSessions.push(sessionBid);
      return respond({
        session_bid: sessionBid,
        turn_index: turn.turn_index,
        history_saved: true,
        ask_element_bid: liveFollowUpMessageId(
          sessionBid,
          turn.turn_index,
          'user',
        ),
        message_id: turn.message_id,
        replies: turn.replies.map((reply: { message_id: string }) => ({
          message_id: reply.message_id,
          element_bid: 'answer-' + reply.message_id,
        })),
        answer_element_bid: turn.replies.length
          ? 'answer-' + turn.replies[0].message_id
          : '',
      });
    }
    if (path.endsWith('/end') || path.endsWith('/finalize')) {
      const { reason, turns = [] } = request.postDataJSON();
      account.saved.push(...turns);
      account.savedSessions.push(...turns.map(() => path.split('/').at(-2)!));
      account.ended.push(reason);
    }
    return respond({});
  });
  await page.addInitScript(installVoicePeer);
  await openComposer(page, 'openai');
  const button = (name: string) =>
    page.getByRole('button', { name, exact: true });
  const start = button(chat.liveVoiceStartMicrophone);
  const end = button(chat.liveVoiceEnd);
  const mute = button(chat.liveVoiceMute);
  const unmute = button(chat.liveVoiceUnmute);
  const peer = () => page.evaluate(() => window.voicePeer.observe());
  const audio = () => page.evaluate(() => window.readVoiceAudio());
  await expect(start).toBeEnabled();
  expect(account.sessions).toBe(0);
  expect((await audio()).tracks).toEqual([]);
  return { account, start, end, mute, unmute, peer, audio };
}

async function openGpt(page: Page, expiresIn?: number) {
  const controls = await prepareGpt(page, expiresIn);
  const { start, peer, mute } = controls;
  await start.click();
  await expect
    .poll(peer, { timeout: 8000 })
    .toMatchObject({ channel: 'oai-events', state: 'open' });
  await expect(mute).toBeEnabled();
  await expect.poll(async () => (await peer()).received).toBeGreaterThan(0.05);
  return controls;
}

for (const failure of ['rejected', 'response lost'] as const) {
  test(`GPT startup ${failure} releases the microphone without retrying`, async ({
    page,
  }) => {
    const { start, audio, account } = await prepareGpt(page);
    let offers = 0;
    await page.route('**/session', route => {
      const { operation, request_bid, webrtc_offer } = route
        .request()
        .postDataJSON();
      if (operation === 'status') {
        expect(webrtc_offer).toBeUndefined();
        return route.fulfill({
          json: {
            operation_status: 'issued',
            request_bid,
            session_bid: 'lost-connection',
            ownership_current: true,
            admission_revision: 'lost-revision',
            rotation_enabled: true,
          },
        });
      }
      offers++;
      expect(webrtc_offer).toMatch(/^v=0/);
      return failure === 'response lost'
        ? route.abort('connectionreset')
        : route.fulfill({
            json: {
              operation_status: 'rejected',
              error_code: 'admission_unavailable',
              request_bid,
              rotation_enabled: true,
            },
          });
    });
    await start.click();
    await expect
      .poll(audio)
      .toMatchObject({ tracks: [{ readyState: 'ended' }], rms: 0 });
    await expect(start).toBeEnabled();
    const results = await page.evaluate(() =>
      window.voiceEvents
        .filter(event => event.name === 'learner_voice_follow_up_result')
        .map(event => event.data),
    );
    expect(results).toEqual([
      {
        shifu_bid: 'course',
        outline_bid: 'lesson',
        learning_mode: 'read',
        surface: 'read_content',
        live_provider: 'openai',
        connection_reason: 'user_start',
        outcome: 'failed',
        error_code: failure === 'rejected' ? 'server_error' : 'network_error',
      },
    ]);
    expect(account.ended).toEqual(
      failure === 'rejected' ? [] : ['connection_error'],
    );
    expect(offers).toBe(1);
    expect(account.saved).toEqual([]);
  });
}

test('GPT mute silences outbound speech only, unmute reuses the peer and End works while muted', async ({
  page,
}) => {
  const { account, start, end, mute, unmute, peer, audio } =
    await openGpt(page);
  const level = () =>
    end.evaluate(el => Number(el.style.getPropertyValue('--voice-level')));
  await expect.poll(level).toBeGreaterThan(0.5);
  await page.evaluate(() => window.voicePeer.speak(0.15));
  await expect.poll(async () => (await audio()).rms).toBeGreaterThan(0.04);
  await mute.click();
  await expect(unmute).toBeEnabled();
  await expect.poll(async () => (await peer()).received).toBeLessThan(0.001);
  expect((await audio()).rms).toBeGreaterThan(0.04);
  await page.evaluate(() => window.voicePeer.speak(0));
  await expect.poll(level).toBeLessThan(0.35);
  await page.evaluate(() => window.voicePeer.speak(0.7));
  await expect.poll(async () => (await audio()).rms).toBeGreaterThan(0.15);
  await expect.poll(level).toBeGreaterThan(0.8);
  expect((await peer()).received).toBeLessThan(0.001);
  await unmute.click();
  await expect.poll(async () => (await peer()).received).toBeGreaterThan(0.05);
  await mute.click();
  await expect(unmute).toBeEnabled();
  await end.click();
  await expect(start).toBeEnabled();
  await expect.poll(() => account.ended).toEqual(['ended_by_user']);
  await expect.poll(peer).toMatchObject({ state: 'closed' });
  await expect
    .poll(audio)
    .toMatchObject({ tracks: [{ readyState: 'ended' }], rms: 0 });
  expect(account.sessions).toBe(1);
  await checkVoiceEvents(page, 'openai', [true, false, true]);
});

test('another Live tab cannot displace GPT, even with server rotation enabled', async ({
  page,
  context,
}) => {
  const { account, end, mute } = await openGpt(page);
  const other = await context.newPage();
  await openComposer(other, 'google');
  const start = other.getByRole('button', {
    name: chat.liveVoiceStartMicrophone,
  });
  await expect(other.getByText(chat.liveVoiceBusy)).toBeVisible();
  await expect(start).toBeDisabled();
  await expect(start.locator('.lucide-audio-lines')).toHaveCSS('opacity', '1');
  const color = () =>
    start.evaluate(el => getComputedStyle(el, '::before').backgroundColor);
  const blockedColor = await color();
  await expect(
    other.getByRole('button', { name: chat.liveVoiceSend }),
  ).toHaveCount(0);
  await start.evaluate((el: HTMLButtonElement) => el.click());
  await expect(mute).toBeEnabled();
  const events = await other.evaluate(() => window.voiceEvents);
  expect(
    events.every(item => item.name === 'learner_voice_follow_up_readiness'),
  ).toBe(true);
  expect(events.filter(item => item.data.state === 'busy')).toEqual([
    {
      name: 'learner_voice_follow_up_readiness',
      data: {
        shifu_bid: 'course',
        outline_bid: 'lesson',
        surface: 'read_content',
        learning_mode: 'read',
        live_provider: 'google',
        state: 'busy',
        initial: false,
      },
    },
  ]);
  expect(account.sessions).toBe(1);
  expect(account.ended).toEqual([]);
  await end.click();
  await expect.poll(() => account.ended).toEqual(['ended_by_user']);
  await expect(start).toBeEnabled();
  await expect(other.getByText(chat.liveVoiceBusy)).toHaveCount(0);
  expect(await color()).not.toBe(blockedColor);
});

async function setHidden(page: Page, hidden: boolean) {
  // Headless tabs all report visible. Dispatch the same event as tab changes.
  await page.evaluate(hidden => {
    Object.defineProperties(document, {
      hidden: { configurable: true, value: hidden },
      visibilityState: {
        configurable: true,
        value: hidden ? 'hidden' : 'visible',
      },
    });
    document.dispatchEvent(new Event('visibilitychange'));
  }, hidden);
}

const example = {
  user_transcript: 'What next?',
  replies: [{ text: 'First step.' }],
};

async function playExample(page: Page) {
  await page.evaluate(turn => {
    window.voicePeer.caption('input', turn.user_transcript, 0, 100);
    window.voicePeer.speak(0.4);
    const now = window.voicePeer.elapsed();
    window.voicePeer.caption('output', turn.replies[0].text, now, now + 100);
  }, example);
  await page.waitForFunction(() => window.readVoiceAudio().rms > 0.08);
  await expect(
    page.getByText(example.replies[0].text, { exact: true }),
  ).toBeVisible();
}

test('GPT stops both directions when hidden and resumes only after ownership validation', async ({
  page,
}) => {
  const { account, start, end, mute, peer, audio } = await openGpt(page);
  await playExample(page);
  await setHidden(page, true);
  await expect.poll(async () => (await peer()).received).toBeLessThan(0.001);
  await expect
    .poll(audio)
    .toMatchObject({ tracks: [{ readyState: 'ended' }], rms: 0 });
  await setHidden(page, false);
  await expect(start).toBeEnabled();
  expect(await peer()).toMatchObject({ state: 'open' });
  expect((await audio()).tracks).toMatchObject([{ readyState: 'ended' }]);
  expect((await audio()).rms).toBe(0);
  expect(account.ended).toEqual([]);
  const validation = Promise.withResolvers<void>();
  account.validate = validation.promise;
  const checking = page.waitForRequest('**/heartbeat');
  await start.click();
  await checking;
  expect((await peer()).received).toBeLessThan(0.001);
  expect((await audio()).rms).toBe(0);
  validation.resolve();
  await expect(mute).toBeEnabled();
  await page.evaluate(() =>
    window.voicePeer.caption('output', 'Unheard.', 250, 450),
  );
  await expect.poll(async () => (await peer()).received).toBeGreaterThan(0.05);
  expect((await audio()).rms).toBe(0);
  await end.click();
  await expect.poll(() => account.ended).toEqual(['ended_by_user']);
  expect(account.saved).toMatchObject([example]);
  expect(account.sessions).toBe(1);
  const events = await page.evaluate(() => window.voiceEvents);
  expect(
    events
      .filter(e => e.name.endsWith('_microphone_result'))
      .map(e => e.data.outcome),
  ).toEqual(['success', 'success']);
  expect(events.filter(e => e.name.endsWith('_attempt'))).toHaveLength(1);
});

test('GPT disconnect stops playback and capture without another connection', async ({
  page,
}) => {
  const { account, start, audio } = await openGpt(page);
  await playExample(page);
  await page.evaluate(() => window.voicePeer.disconnect());
  await expect(start).toBeEnabled();
  await expect
    .poll(audio)
    .toMatchObject({ tracks: [{ readyState: 'ended' }], rms: 0 });
  await expect.poll(() => account.ended).toHaveLength(1);
  expect(account.saved).toMatchObject([example]);
  expect(
    await page.evaluate(
      () =>
        window.voiceEvents.find(item => item.name.endsWith('_session_end'))
          ?.data.end_reason,
    ),
  ).toBe('connection_error');
  expect(account.sessions).toBe(1);
});

async function reopen(
  page: Page,
  {
    saved,
    savedSessions,
  }: { saved: LiveFollowUpTurnReport[]; savedSessions: string[] },
) {
  await page.addInitScript(
    saved => {
      window.savedVoiceHistory = saved.flatMap(turn => {
        const payload = {
          interaction_mode: 'live_voice',
          live_provider: 'openai',
          live_session_bid: turn.session,
          live_turn_index: turn.turn_index,
          anchor_element_bid: 'anchor',
        };
        const ask = 'ask-' + turn.message_id;
        return [
          {
            type: 'ask' as const,
            element_bid: ask,
            content: turn.user_transcript,
            payload: { ...payload, live_message_id: turn.message_id },
          },
          ...(turn.replies ?? []).map(reply => ({
            type: 'answer' as const,
            element_bid: 'answer-' + reply.message_id,
            content: reply.text,
            payload: {
              ...payload,
              live_message_id: reply.message_id,
              ask_element_bid: ask,
            },
          })),
        ];
      });
    },
    saved.map((turn, i) => ({ ...turn, session: savedSessions[i] })),
  );
  await page.reload();
  await renderComposer(page);
}

for (const parts of [['Mm-hmm.'], ['Mm', '-hmm.'], ['Mm', '-hmm', '.']]) {
  test(`GPT keeps one question through a ${parts.length}-fragment acknowledgment and reopens both replies`, async ({
    page,
  }) => {
    const { account, end, audio } = await openGpt(page);
    const messages = page.getByRole('listitem');
    await page.evaluate(() => {
      window.voicePeer.caption(
        'input',
        'What if',
        0,
        window.voicePeer.elapsed(),
      );
      window.voicePeer.speak(0.45);
    });
    await expect.poll(async () => (await audio()).rms).toBeGreaterThan(0.08);
    const at = await page.evaluate(() => window.voicePeer.elapsed());
    for (let i = 0; i < parts.length; i++) {
      await page.evaluate(
        ({ part, at, i }) =>
          window.voicePeer.caption(
            'output',
            part,
            at + i * 60,
            at + (i + 1) * 60,
          ),
        { part: parts[i], at, i },
      );
      if (i + 1 < parts.length)
        await page.waitForFunction(
          t => window.voicePeer.elapsed() >= t,
          at + (i + 1) * 85,
        );
    }
    await expect(messages).toHaveText(['What if', 'Mm-hmm.']);
    const identity = await messages.first().elementHandle();
    const stopped = await page.evaluate(() => {
      window.voicePeer.speak(0);
      const now = window.voicePeer.elapsed();
      window.voicePeer.caption('input', ' the list is empty?', now - 100, now);
      return now;
    });
    await expect(messages).toHaveText([
      'What if the list is empty?',
      'Mm-hmm.',
    ]);
    expect(await identity!.evaluate(el => el.isConnected)).toBe(true);
    await page.waitForFunction(
      t => window.voicePeer.elapsed() > t + 1150,
      stopped,
    );
    await page.evaluate(() => {
      const now = window.voicePeer.elapsed();
      window.voicePeer.speak(0.45);
      window.voicePeer.caption(
        'output',
        'The loop never runs.',
        now,
        now + 120,
      );
    });
    const expected = [
      'What if the list is empty?',
      'Mm-hmm.',
      'The loop never runs.',
    ];
    await expect(messages).toHaveText(expected);
    await end.click();
    await expect.poll(() => account.ended).toEqual(['ended_by_user']);
    await expect(messages).toHaveText(expected);
    await reopen(page, account);
    await expect(messages).toHaveText(expected);
    expect(account.sessions).toBe(1);
  });
}

for (const state of ['speaking', 'muted', 'paused'] as const) {
  test(`GPT expires once at the server deadline while ${state}`, async ({
    page,
  }) => {
    // A short remaining lifetime represents a delayed admission response.
    const { account, start, mute, peer, audio } = await openGpt(page, 5_000);
    await playExample(page);
    if (state === 'muted') await mute.click();
    if (state === 'paused') await setHidden(page, true);
    await expect.poll(() => account.ended).toEqual(['timeout']);
    expect(account.saved).toMatchObject([example]);
    await expect.poll(peer).toMatchObject({ state: 'closed' });
    await expect
      .poll(audio)
      .toMatchObject({ tracks: [{ readyState: 'ended' }], rms: 0 });
    if (state === 'paused') await setHidden(page, false);
    await expect(start).toBeEnabled();
    const events = await page.evaluate(() => window.voiceEvents);
    expect(
      events
        .filter(item => item.name.endsWith('_session_end'))
        .map(item => item.data.end_reason),
    ).toEqual(['timeout']);
    expect(account.sessions).toBe(1);
  });
}

test('cancelling the local GPT offer never submits it for admission', async ({
  page,
}) => {
  await page.addInitScript(() => {
    const rtc = RTCPeerConnection.prototype;
    rtc.setLocalDescription = new Proxy(rtc.setLocalDescription, {
      async apply(set, peer, args) {
        await Reflect.apply(set, peer, args);
        document.title = 'local offer ready';
        await new Promise<void>(resolve =>
          window.addEventListener('offer-ready', () => resolve(), {
            once: true,
          }),
        );
      },
    });
  });
  const { start, end, account, audio } = await prepareGpt(page);
  await start.click();
  await expect(page).toHaveTitle('local offer ready');
  await end.click();
  await expect(start).toBeEnabled();
  await page.evaluate(() => window.dispatchEvent(new Event('offer-ready')));
  await expect.poll(audio).toMatchObject({ tracks: [{ readyState: 'ended' }] });
  expect(account.sessions).toBe(0);
});

test('GPT cuts off audible speech before its first caption and keeps the interruption separate', async ({
  page,
}) => {
  const { account, peer, audio, end } = await openGpt(page);
  await page.evaluate(() => {
    const teacher = window.voicePeer;
    teacher.caption('input', 'What is a loop?', 0, teacher.elapsed());
    teacher.talk(false);
  });
  await expect.poll(async () => (await peer()).received).toBeLessThan(0.001);
  await page.evaluate(() => window.voicePeer.speak(0.4));
  await expect.poll(async () => (await audio()).rms).toBeGreaterThan(0.08);
  // Interrupt sustained speech, not two simultaneous starts in one frame.
  await page.waitForFunction(
    t => {
      const output = window.readVoiceAudio();
      return output.time > t + 0.65 && output.rms > 0.08;
    },
    (await audio()).time,
  );
  const onset = await page.evaluate(() => {
    window.voicePeer.talk(true);
    return window.voicePeer.elapsed();
  });
  // The teacher is still sending audio and no teacher caption has arrived.
  await expect
    .poll(async () => (await audio()).rms, { timeout: 1000 })
    .toBeLessThan(0.001);
  const stopped = await page.evaluate(start => {
    const teacher = window.voicePeer;
    const now = teacher.elapsed();
    teacher.caption('input', 'Can you show me?', start, now);
    teacher.caption('output', 'Unheard ending.', now, now + 60);
    teacher.speak(0);
    teacher.talk(false);
    return now;
  }, onset);
  await expect(page.getByRole('listitem')).toHaveText(
    ['What is a loop?', 'Can you show me?'],
    { timeout: 2000 },
  );
  // Include an actual silent interval in the remote stream between answers.
  await page.waitForFunction(
    t => window.voicePeer.elapsed() > t + 500,
    stopped,
  );
  await page.evaluate(() => {
    const teacher = window.voicePeer;
    const now = teacher.elapsed();
    teacher.caption('output', 'Repeat this step.', now, now + 100);
    teacher.speak(0.4);
  });
  await expect.poll(async () => (await audio()).rms).toBeGreaterThan(0.08);
  await expect(
    page.getByText('Repeat this step.', { exact: true }),
  ).toBeVisible();
  await end.click();
  await expect.poll(() => account.ended).toEqual(['ended_by_user']);
  expect(
    account.saved.map(turn => [
      turn.user_transcript,
      turn.replies?.[0]?.text ?? '',
    ]),
  ).toEqual([
    ['What is a loop?', ''],
    ['Can you show me?', 'Repeat this step.'],
  ]);
});

test('a long gap in the teacher captions does not split a single GPT reply', async ({
  page,
}) => {
  const { account, end, audio } = await openGpt(page);
  const quietAt = await page.evaluate(() => {
    const teacher = window.voicePeer;
    teacher.talk(false);
    teacher.caption('input', 'How do I start?', 0, teacher.elapsed());
    teacher.speak(0.4);
    const now = teacher.elapsed();
    teacher.caption('output', 'Begin here.', now, now + 100);
    return now;
  });
  await expect.poll(async () => (await audio()).rms).toBeGreaterThan(0.08);
  await expect(page.getByText('Begin here.')).toBeVisible();
  // A caption gap alone is not a speaker completion signal.
  await page.waitForFunction(
    t => window.voicePeer.elapsed() > t + 2500,
    quietAt,
  );
  await page.evaluate(() => {
    const teacher = window.voicePeer;
    teacher.speak(0.4);
    const now = teacher.elapsed();
    teacher.caption('output', ' Then count.', now, now + 100);
  });
  await expect.poll(async () => (await audio()).rms).toBeGreaterThan(0.08);
  await expect(page.getByRole('listitem')).toHaveText([
    'How do I start?',
    'Begin here. Then count.',
  ]);
  await end.click();
  await expect.poll(() => account.ended).toEqual(['ended_by_user']);
  expect(account.saved).toMatchObject([
    {
      user_transcript: 'How do I start?',
      replies: [{ text: 'Begin here. Then count.' }],
    },
  ]);
});

test('a GPT answer caption without teacher audio never becomes a heard answer', async ({
  page,
}) => {
  const { account, audio, end } = await openGpt(page);
  await page.evaluate(() => {
    window.voicePeer.caption('input', 'Can I repeat?', 0, 100);
    window.voicePeer.caption('output', 'Never played.', 110, 200);
  });
  await expect(page.getByText('Can I repeat?')).toBeVisible();
  await page.waitForFunction(() => window.voicePeer.elapsed() > 500);
  expect((await audio()).rms).toBeLessThan(0.001);
  await end.click();
  await expect.poll(() => account.ended).toEqual(['ended_by_user']);
  await expect(page.getByText('Never played.')).toHaveCount(0);
  expect(account.saved).toMatchObject([
    { user_transcript: 'Can I repeat?', replies: [] },
  ]);
  expect(
    await page.evaluate(
      () =>
        window.voiceEvents.find(item => item.name.endsWith('_session_end'))
          ?.data.had_exchange,
    ),
  ).toBe(false);
});

test('manual GPT restart waits for the prior turn before requesting new session history', async ({
  page,
}) => {
  const { account, start, end, mute, peer } = await openGpt(page);
  await playExample(page);
  // Make ownership immediately available. Only the pending write should
  // prevent the next admission from observing an incomplete transcript.
  await page.route('**/owner', route =>
    route.fulfill({
      json: {
        operation_status: 'retired',
        admission_revision: 'revision-1',
        rotation_enabled: true,
      },
    }),
  );
  const writing = page.waitForRequest('**/turn');
  const saved = Promise.withResolvers<void>();
  account.save = saved.promise;
  await end.click();
  await writing;
  await page.evaluate(() => {
    const original = RTCPeerConnection.prototype.setLocalDescription;
    RTCPeerConnection.prototype.setLocalDescription = async function (
      description,
    ) {
      const result = await original.call(this, description);
      if (description?.type === 'offer') document.title = 'local offer ready';
      return result;
    };
  });
  await start.click();
  await expect(page).toHaveTitle('local offer ready');
  expect(account.sessions).toBe(1);
  saved.resolve();
  await expect(mute).toBeEnabled();
  await expect.poll(async () => (await peer()).received).toBeGreaterThan(0.05);
  expect(account.saved).toMatchObject([example]);
  expect(account.savedAtAdmission).toEqual([0, 1]);
  const events = await page.evaluate(() => window.voiceEvents);
  expect(
    events
      .filter(
        e =>
          e.name.endsWith('_attempt') ||
          e.name === 'learner_voice_follow_up_result',
      )
      .map(e => e.data.connection_reason),
  ).toEqual(['user_start', 'user_start', 'user_start', 'user_start']);
  await end.click();
  await expect
    .poll(() => account.ended)
    .toEqual(['ended_by_user', 'ended_by_user']);
});

test('an unpublished prefix cannot appear above a newer student question', async ({
  page,
}) => {
  const { account, end, peer, audio } = await openGpt(page);
  await page.evaluate(() => {
    const voice = window.voicePeer;
    voice.caption('input', 'Which steps?', 0, voice.elapsed());
    voice.talk(false);
  });
  await expect.poll(async () => (await peer()).received).toBeLessThan(0.001);
  await page.evaluate(() => window.voicePeer.speak(0.4));
  await expect.poll(async () => (await audio()).rms).toBeGreaterThan(0.08);
  const heard = await page.evaluate(() => window.voicePeer.elapsed());
  await page.waitForFunction(t => window.voicePeer.elapsed() > t + 650, heard);
  const onset = await page.evaluate(() => {
    window.voicePeer.talk(true);
    return window.voicePeer.elapsed();
  });
  await expect.poll(async () => (await audio()).rms).toBeLessThan(0.001);
  await page.evaluate(
    ({ heard, onset }) => {
      const voice = window.voicePeer;
      voice.caption('input', 'Why?', onset, voice.elapsed());
      voice.caption('output', 'First gather the data.', heard, heard + 150);
      voice.caption(
        'output',
        ' Unheard suffix.',
        voice.elapsed(),
        voice.elapsed() + 100,
      );
    },
    { heard, onset },
  );
  await expect(page.getByRole('listitem')).toHaveText(
    ['Which steps?', 'Why?'],
    { timeout: 2500 },
  );
  // A pause inside the previous answer must not reopen playback while
  // the interrupting learner is still asking the second question.
  await page.evaluate(() => window.voicePeer.speak(0));
  await page.waitForFunction(
    t => window.readVoiceAudio().time > t + 0.3,
    (await audio()).time,
  );
  await page.evaluate(() => {
    const voice = window.voicePeer;
    const now = voice.elapsed();
    voice.speak(0.4);
    voice.caption('output', 'Discarded continuation.', now, now + 100);
  });
  await page.waitForFunction(
    t => window.readVoiceAudio().time > t + 0.3,
    (await audio()).time,
  );
  expect((await audio()).rms).toBeLessThan(0.001);
  await end.click();
  await expect.poll(() => account.ended).toHaveLength(1);
  expect(account.saved).toMatchObject([
    { replies: [], interrupted: true },
    { user_transcript: 'Why?', replies: [] },
  ]);
});

test('a caption in a silent gap cannot borrow playback from a later reply', async ({
  page,
}) => {
  const { account, audio, end } = await openGpt(page);
  await page.evaluate(() => {
    const voice = window.voicePeer;
    voice.caption('input', 'Can you repeat?', 0, 100);
    voice.caption('output', 'Not spoken.', 110, 200);
  });
  await page.waitForFunction(() => window.voicePeer.elapsed() > 1100);
  await page.evaluate(() => {
    const voice = window.voicePeer;
    const now = voice.elapsed();
    voice.caption('output', 'Heard reply.', now, now + 300);
    voice.speak(0.4);
  });
  await expect.poll(async () => (await audio()).rms).toBeGreaterThan(0.08);
  await expect(page.getByRole('listitem')).toHaveText(
    ['Can you repeat?', 'Heard reply.'],
    { timeout: 2500 },
  );
  await end.click();
  await expect.poll(() => account.ended).toHaveLength(1);
  expect(account.saved).toMatchObject([
    { replies: [{ text: 'Heard reply.' }] },
  ]);
});

test('GPT cannot activate media after an unconfirmed initial ownership check', async ({
  page,
}) => {
  const { account, start, audio } = await prepareGpt(page);
  await page.route('**/heartbeat', route => route.abort('connectionreset'));
  await start.click();
  await expect.poll(() => account.ended).toEqual(['connection_error']);
  await expect(start).toBeEnabled();
  expect(account.sessions).toBe(1);
  expect((await audio()).tracks).toMatchObject([{ readyState: 'ended' }]);
  expect(
    await page.evaluate(() =>
      window.voiceEvents.filter(e => e.name.endsWith('_session_end')),
    ),
  ).toEqual([]);
});

test('page exit hands off an outstanding GPT write even after End', async ({
  page,
}) => {
  const { account, end } = await openGpt(page);
  await playExample(page);
  const saving = Promise.withResolvers<void>();
  account.save = saving.promise;
  const writing = page.waitForRequest('**/turn');
  await end.click();
  await writing;
  const finalized = page.waitForRequest('**/finalize', { timeout: 3000 });
  await page.evaluate(() =>
    window.dispatchEvent(new PageTransitionEvent('pagehide')),
  );
  try {
    expect((await finalized).postDataJSON()).toMatchObject({
      turns: [example],
      reason: 'ended_by_user',
    });
  } finally {
    saving.resolve();
  }
});

test('a delayed second learner caption cannot silence the current GPT answer', async ({
  page,
}) => {
  const { account, end, audio } = await openGpt(page);
  await playExample(page);
  const quiet = await page.evaluate(() => {
    window.voicePeer.speak(0);
    window.voicePeer.talk(false);
    return window.voicePeer.elapsed();
  });
  await page.waitForFunction(t => window.voicePeer.elapsed() > t + 1150, quiet);
  const start = await page.evaluate(() => {
    window.voicePeer.talk(true);
    return window.voicePeer.elapsed();
  });
  await expect.poll(async () => (await audio()).rms).toBeLessThan(0.001);
  const answer = await page.evaluate(() => {
    window.voicePeer.speak(0.4);
    return window.voicePeer.elapsed();
  });
  await expect.poll(async () => (await audio()).rms).toBeGreaterThan(0.08);
  await page.evaluate(
    ({ start, answer }) => {
      window.voicePeer.caption('input', 'And then?', start, answer);
    },
    { start, answer },
  );
  await expect(page.getByText('And then?', { exact: true })).toBeVisible();
  await page.evaluate(
    t => window.voicePeer.caption('output', 'Next step.', t, t + 100),
    answer,
  );
  await expect(page.getByText('Next step.', { exact: true })).toBeVisible({
    timeout: 3000,
  });
  expect((await audio()).rms).toBeGreaterThan(0.08);
  await end.click();
  await expect.poll(() => account.ended).toHaveLength(1);
  expect(account.saved).toMatchObject([
    example,
    { user_transcript: 'And then?', replies: [{ text: 'Next step.' }] },
  ]);
});

for (const outcome of ['denied', 'cancelled'] as const) {
  test(
    'GPT resume microphone ' +
      outcome +
      ' records one additional microphone result',
    async ({ page }) => {
      const { account, start, end } = await openGpt(page);
      await setHidden(page, true);
      await setHidden(page, false);
      await page.evaluate(outcome => {
        navigator.mediaDevices.getUserMedia = async () => {
          document.title = 'resuming capture';
          if (outcome === 'denied')
            throw new DOMException('denied', 'NotAllowedError');
          return new Promise<MediaStream>(() => {});
        };
      }, outcome);
      await start.click();
      await expect(page).toHaveTitle('resuming capture');
      if (outcome === 'denied') {
        await expect(page.getByRole('alert')).toContainText(
          chat.liveVoiceMicrophoneOptional,
          { timeout: 2000 },
        );
        expect(account.ended).toEqual([]);
        await sendTyped(page, 'Let me type');
        await expect(page.getByRole('textbox')).toHaveValue('');
      }
      await end.click();
      await expect.poll(() => account.ended).toHaveLength(1);
      const events = await page.evaluate(() => window.voiceEvents);
      expect(
        events
          .filter(e => e.name.endsWith('_microphone_result'))
          .map(e => e.data),
      ).toEqual(
        [
          { outcome: 'success', error_code: 'none' },
          {
            outcome: outcome === 'denied' ? 'failed' : 'cancelled',
            error_code: outcome === 'denied' ? 'microphone_denied' : 'none',
          },
        ].map(result => ({
          ...result,
          shifu_bid: 'course',
          outline_bid: 'lesson',
          learning_mode: 'read',
          surface: 'read_content',
          live_provider: 'openai',
          enabled: true,
        })),
      );
      expect(
        events.filter(e => e.name === 'learner_voice_follow_up_result'),
      ).toHaveLength(1);
      expect(events.filter(e => e.name.endsWith('_resume'))).toHaveLength(
        outcome === 'denied' ? 1 : 0,
      );
      expect(account.sessions).toBe(1);
    },
  );
}

test('GPT keeps a new question separate after muting through the answer', async ({
  page,
}) => {
  const { account, mute, unmute, end } = await openGpt(page);
  const dialogue = [
    'What is a loop?',
    'It repeats a step.',
    'Can you show me?',
  ];
  await page.evaluate(question => {
    const voice = window.voicePeer;
    voice.caption('input', question, 0, voice.elapsed());
    voice.talk(false);
  }, dialogue[0]);
  await mute.click();
  await expect(unmute).toBeEnabled();
  await speakAnswer(page, dialogue[1]);
  const heard = await page.evaluate(() => window.voicePeer.elapsed());
  await page.waitForFunction(t => window.voicePeer.elapsed() > t + 1000, heard);
  await page.evaluate(() => window.voicePeer.speak(0));
  await unmute.click();
  await page.evaluate(question => {
    const voice = window.voicePeer;
    voice.talk(true);
    const now = voice.elapsed();
    voice.caption('input', question, now, now + 80);
  }, dialogue[2]);
  await expect(page.getByRole('listitem')).toHaveText(dialogue, {
    timeout: 3000,
  });
  await end.click();
  await expect.poll(() => account.saved.length).toBe(2);
  await reopen(page, account);
  await expect(page.getByRole('listitem')).toHaveText(dialogue);
});

test('GPT typed entry hears a spoken answer with no microphone and can enable it later', async ({
  page,
}) => {
  const { account, start, end, mute, audio, peer } = await prepareGpt(page);
  const draft = page.getByRole('textbox');
  await draft.fill('  What is a loop?  ');
  expect(account.sessions).toBe(0);
  await draft.press('Enter');
  await expect(page.getByRole('listitem')).toHaveText(['What is a loop?'], {
    timeout: 4000,
  });
  await expect(draft).toHaveValue('');
  expect(account.starts).toMatchObject([
    { initial_question: 'What is a loop?' },
  ]);
  // A typed start advances the Live clock without opening a microphone.
  await expect
    .poll(() => page.evaluate(() => window.voicePeer.packetsReceived()), {
      timeout: 3000,
    })
    .toBeGreaterThan(2);
  expect((await peer()).received).toBeLessThan(0.001);
  expect(await page.evaluate(() => window.voicePeer.updates())).toEqual([]);
  expect((await audio()).tracks).toEqual([]);
  await page.evaluate(() => {
    const now = window.voicePeer.elapsed();
    window.voicePeer.speak(0.4);
    window.voicePeer.caption('output', 'A repeated step.', now, now + 100);
  });
  await expect.poll(async () => (await audio()).rms).toBeGreaterThan(0.08);
  await expect(page.getByRole('listitem')).toHaveText([
    'What is a loop?',
    'A repeated step.',
  ]);
  await page.evaluate(() => window.voicePeer.talk(false));
  await start.click();
  await expect(mute).toBeEnabled();
  expect((await audio()).rms).toBeGreaterThan(0.05);
  await page.evaluate(() => window.voicePeer.talk(true));
  await expect.poll(async () => (await peer()).received).toBeGreaterThan(0.05);
  expect(account.sessions).toBe(1);
  await end.click();
  await expect.poll(() => account.saved.length).toBe(1);
  expect(account.saved[0]).toMatchObject({
    user_transcript: 'What is a loop?',
    replies: [{ text: 'A repeated step.' }],
  });
});
const longQuestion = ' apple'.repeat(492).trim();

async function sendTyped(page: Page, text: string) {
  const draft = page.getByRole('textbox');
  await draft.fill(text);
  await draft.press('Enter');
}

async function speakAnswer(page: Page, answer: string) {
  await page.evaluate(text => {
    const now = window.voicePeer.elapsed();
    window.voicePeer.caption('output', text, now, now + 100);
    window.voicePeer.speak(0.45);
  }, answer);
  await expect
    .poll(() => page.evaluate(() => window.readVoiceAudio().rms), {
      timeout: 4000,
    })
    .toBeGreaterThan(0.08);
  await expect(page.getByText(answer, { exact: true })).toBeVisible({
    timeout: 3000,
  });
}

const typedEvents = (page: Page) =>
  page.evaluate(() =>
    window.voiceEvents.filter(
      ({ name }) => name.includes('_text_') || name.includes('_restart_'),
    ),
  );
const typedEvent = (suffix: string, data: object) => ({
  name: 'learner_voice_follow_up_' + suffix,
  data: {
    shifu_bid: 'course',
    outline_bid: 'lesson',
    learning_mode: 'read',
    surface: 'read_content',
    live_provider: 'openai',
    ...data,
  },
});

test('GPT Send during setup uses the original call once and accepts speech before a late receipt', async ({
  page,
}) => {
  const { account, start, end, mute } = await prepareGpt(page);
  const validation = Promise.withResolvers<void>();
  account.validate = validation.promise;
  const checking = page.waitForRequest('**/heartbeat');
  await start.click();
  await checking;
  await sendTyped(page, 'Say "why"?');
  expect(account.starts).toHaveLength(1);
  expect(account.starts[0].initial_question).toBeUndefined();
  await page.getByRole('textbox').fill('Next draft');
  await page.evaluate(() => window.voicePeer.talk(false));
  validation.resolve();
  await expect(mute).toBeEnabled();
  await expect
    .poll(() => page.evaluate(() => window.voicePeer.updates().length))
    .toBe(1);
  const [update] = await page.evaluate(() => window.voicePeer.updates());
  expect(update).toMatchObject({
    type: 'session.thinking.append',
    event_id: expect.any(String),
    delegation_id: null,
    content: 'The student typed "Say \\"why\\"?". Reply aloud now.',
  });
  await speakAnswer(page, 'Here is why.');
  await page.evaluate(id => {
    for (let n = 0; n < 2; n++)
      window.voicePeer.emit({
        type: 'session.thinking.appended',
        client_event_id: id,
      });
  }, update.event_id);
  await expect
    .poll(() => typedEvents(page))
    .toEqual([
      typedEvent('text_submit', {
        submission_method: 'keyboard',
        interrupted: false,
      }),
      typedEvent('text_reply', { outcome: 'audible' }),
      typedEvent('text_delivery', { outcome: 'accepted' }),
    ]);
  await expect(page.getByRole('textbox')).toHaveValue('Next draft');
  await expect(page.getByRole('listitem')).toHaveText([
    'Say "why"?',
    'Here is why.',
  ]);
  await expect(end).toHaveCount(0);
  await page.getByRole('textbox').clear();
  await end.click();
  expect(account.sessions).toBe(1);
});

test('GPT editing leaves the muted call playing until Send and a rejection preserves the newer draft', async ({
  page,
}) => {
  const { account, mute, unmute, end, audio } = await openGpt(page);
  await playExample(page);
  await mute.click();
  const draft = page.getByRole('textbox');
  await draft.fill('Ask instead');
  await expect(end).toHaveCount(0);
  expect((await audio()).rms).toBeGreaterThan(0.08);
  await expect(unmute).toBeEnabled();
  await page
    .getByRole('button', { name: chat.liveVoiceSend, exact: true })
    .click();
  await expect.poll(async () => (await audio()).rms).toBeLessThan(0.001);
  await expect(draft).toHaveValue('');
  await draft.fill('Keep editing');
  await page.waitForFunction(() => window.voicePeer.updates().length === 1);
  await page.evaluate(() => {
    const [update] = window.voicePeer.updates();
    window.voicePeer.emit({
      type: 'error',
      error: { client_event_id: 'stale' },
    });
    window.voicePeer.emit({
      type: 'error',
      error: { client_event_id: update.event_id },
    });
  });
  await expect(page.getByRole('alert')).toContainText(
    chat.liveVoiceErrors.textFailed,
  );
  await expect(draft).toHaveValue('Keep editing');
  await expect(unmute).toBeEnabled();
  expect(await typedEvents(page)).toEqual([
    typedEvent('text_submit', {
      submission_method: 'button',
      interrupted: true,
    }),
    typedEvent('text_delivery', { outcome: 'rejected' }),
    typedEvent('text_reply', { outcome: 'rejected' }),
  ]);
  await expect(end).toHaveCount(0);
  await page.getByRole('textbox').clear();
  await end.click();
  await expect.poll(() => account.saved.length).toBe(2);
  await reopen(page, account);
  await expect(page.getByRole('listitem')).toHaveText([
    'What next?',
    'First step.',
    'Ask instead',
  ]);
});

test('GPT typed start enforces the shared UTF-16 boundary, retains denial and never appends startup input', async ({
  page,
}) => {
  const { account, start, end, audio } = await prepareGpt(page);
  const full = '🙂'.repeat(4000);
  await sendTyped(page, full + 'a');
  await expect(page.getByRole('textbox')).toHaveValue(full + 'a');
  expect(account.sessions).toBe(0);
  await sendTyped(page, '  ' + full + '  ');
  await expect(page.getByRole('textbox')).toHaveValue('');
  expect(account.starts).toMatchObject([
    { operation: 'create', initial_question: full },
  ]);
  await page.evaluate(() => {
    window.voicePeer.emit({ type: 'session.started' });
    navigator.mediaDevices.getUserMedia = async () => {
      throw new DOMException('denied', 'NotAllowedError');
    };
  });
  await start.click();
  await expect(page.getByRole('alert')).toContainText(
    chat.liveVoiceMicrophoneOptional,
  );
  expect((await audio()).tracks).toEqual([]);
  await speakAnswer(page, 'Still listening.');
  expect(await page.evaluate(() => window.voicePeer.updates())).toEqual([]);
  await sendTyped(page, 'Follow up');
  await expect(page.getByRole('textbox')).toHaveValue('');
  await expect
    .poll(() => page.evaluate(() => window.voicePeer.updates().length))
    .toBe(1);
  await end.click();
  expect(account.sessions).toBe(1);
});

test('GPT replaces a muted call for one long question and preserves the visible exchange', async ({
  page,
}) => {
  const { account, mute, unmute, end } = await openGpt(page);
  await playExample(page);
  await mute.click();
  await sendTyped(page, longQuestion);
  await expect(page.getByRole('textbox')).toHaveValue('', { timeout: 5000 });
  await expect(unmute).toBeEnabled();
  expect(account.starts).toMatchObject([
    { operation: 'create' },
    {
      operation: 'replace',
      replace_session_bid: 'session-1',
      expected_admission_revision: 'revision-1',
      initial_question: longQuestion,
      visible_messages: [
        { role: 'user', text: 'What next?' },
        { role: 'assistant', text: 'First step.' },
      ],
    },
  ]);
  expect(account.registrations).toEqual(['session-2']);
  await speakAnswer(page, 'Count each apple.');
  expect(await page.evaluate(() => window.voicePeer.updates())).toEqual([]);
  expect(await typedEvents(page)).toEqual([
    typedEvent('restart_attempt', {}),
    typedEvent('text_submit', {
      submission_method: 'keyboard',
      interrupted: true,
    }),
    typedEvent('restart_result', { outcome: 'success' }),
    typedEvent('text_reply', { outcome: 'audible' }),
  ]);
  await end.click();
  await expect.poll(() => account.saved.length).toBe(2);
  await reopen(page, account);
  await expect(page.getByRole('listitem')).toHaveText([
    'What next?',
    'First step.',
    longQuestion,
    'Count each apple.',
  ]);
});

test('GPT refusal keeps the original muted peer and editable draft without a wait estimate', async ({
  page,
}) => {
  const { account, mute, unmute, peer, end } = await openGpt(page);
  await mute.click();
  account.rejectRestart = true;
  await sendTyped(page, longQuestion);
  await expect(page.getByRole('alert')).toContainText(
    chat.liveVoiceErrors.restartLimit,
    { timeout: 4000 },
  );
  expect(await typedEvents(page)).toEqual([
    typedEvent('restart_attempt', {}),
    typedEvent('restart_result', { outcome: 'refused' }),
  ]);
  await expect(page.getByRole('textbox')).toHaveValue(longQuestion);
  await expect(unmute).toBeEnabled();
  expect((await peer()).state).toBe('open');
  await sendTyped(page, 'Shorter');
  await expect(page.getByRole('textbox')).toHaveValue('');
  expect(account.sessions).toBe(1);
  await end.click();
});

test('GPT handover failure ends the call and manual Send starts a fresh typed call', async ({
  page,
}) => {
  const { account, end, peer } = await openGpt(page);
  account.failHandover = true;
  await sendTyped(page, longQuestion);
  await expect.poll(() => account.ended.length, { timeout: 5000 }).toBe(2);
  await expect(page.getByRole('textbox')).toHaveValue(longQuestion);
  await expect(end).toHaveCount(0);
  await expect(page.getByRole('listitem')).toHaveCount(0);
  expect(await typedEvents(page)).toEqual([
    typedEvent('restart_attempt', {}),
    typedEvent('restart_result', { outcome: 'failed' }),
  ]);
  await page
    .getByRole('button', { name: chat.liveVoiceSend, exact: true })
    .click();
  await expect(page.getByRole('textbox')).toHaveValue('');
  expect(account.starts).toMatchObject([
    { operation: 'create' },
    { operation: 'replace', initial_question: longQuestion },
    { operation: 'create', initial_question: longQuestion },
  ]);
  expect(account.registrations).toEqual(['session-3']);
  expect((await peer()).received).toBeLessThan(0.001);
  await speakAnswer(page, 'Restarted.');
  await end.click();
});

test('GPT missing reply times out once despite a receipt, then answers on the same call', async ({
  page,
}) => {
  const { account, end } = await prepareGpt(page);
  await sendTyped(page, 'First');
  await expect(page.getByRole('textbox')).toHaveValue('');
  await sendTyped(page, 'Second');
  await page.waitForFunction(() => window.voicePeer.updates().length === 1);
  await page.evaluate(() =>
    window.voicePeer.emit({
      type: 'session.thinking.appended',
      client_event_id: window.voicePeer.updates()[0].event_id,
    }),
  );
  await expect(page.getByRole('alert')).toContainText(
    chat.liveVoiceErrors.replyTimeout,
    { timeout: 23000 },
  );
  expect(
    (await typedEvents(page)).filter(event => event.data.outcome === 'timeout'),
  ).toHaveLength(1);
  await sendTyped(page, 'Third');
  await expect(page.getByRole('textbox')).toHaveValue('');
  await speakAnswer(page, 'Third answer.');
  expect(account.sessions).toBe(1);
  await end.click();
  await expect.poll(() => account.saved.length).toBe(3);
  await reopen(page, account);
  await expect(page.getByRole('listitem')).toHaveText([
    'First',
    'Second',
    'Third',
    'Third answer.',
  ]);
});

for (const failure of ['voiceOnlyServer', 'failRegister'] as const)
  test(
    'GPT failed startup registration keeps only an editable draft for ' +
      failure,
    async ({ page }) => {
      const { account, end } = await prepareGpt(page);
      account[failure] = true;
      await sendTyped(page, 'Unsaved draft');
      await expect.poll(() => account.ended.length).toBe(1);
      await expect(page.getByRole('textbox')).toHaveValue('Unsaved draft');
      await expect(page.getByRole('listitem')).toHaveCount(0);
      expect(account.saved).toEqual([]);
      expect(await typedEvents(page)).toEqual([]);
      await expect(end).toHaveCount(0);
    },
  );

test('GPT long Send while Start is connecting goes only to the replacement', async ({
  page,
}) => {
  const { account, start, end, mute, peer } = await prepareGpt(page);
  const validation = Promise.withResolvers<void>();
  account.validate = validation.promise;
  const checking = page.waitForRequest('**/heartbeat');
  await start.click();
  await checking;
  await sendTyped(page, longQuestion);
  expect(account.starts).toHaveLength(1);
  expect(account.starts[0].initial_question).toBeUndefined();
  validation.resolve();
  await expect(page.getByRole('textbox')).toHaveValue('');
  await expect(mute).toBeEnabled();
  expect(account.starts).toMatchObject([
    { operation: 'create' },
    { operation: 'replace', initial_question: longQuestion },
  ]);
  expect(account.registrations).toEqual(['session-2']);
  await expect.poll(async () => (await peer()).received).toBeGreaterThan(0.02);
  expect(await page.evaluate(() => window.voicePeer.updates())).toEqual([]);
  await expect(page.getByRole('listitem')).toHaveText([longQuestion]);
  await end.click();
});

test('GPT local Send failure leaves the old answer playing and the draft editable', async ({
  page,
}) => {
  const { end, audio } = await openGpt(page);
  await playExample(page);
  await page.evaluate(() => {
    RTCDataChannel.prototype.send = () => {
      throw new DOMException('full', 'OperationError');
    };
  });
  await sendTyped(page, 'Try again');
  await expect(page.getByRole('alert')).toContainText(
    chat.liveVoiceErrors.textFailed,
  );
  expect((await audio()).rms).toBeGreaterThan(0.08);
  await expect(page.getByRole('textbox')).toHaveValue('Try again');
  await expect(page.getByRole('listitem')).toHaveText([
    'What next?',
    'First step.',
  ]);
  expect(await typedEvents(page)).toEqual([]);
  await expect(end).toHaveCount(0);
  await page.getByRole('textbox').clear();
  await end.click();
});

test('GPT typed resume checks ownership and restores suspended playback without the microphone', async ({
  page,
}) => {
  const { account, end, audio, peer } = await openGpt(page);
  await setHidden(page, true);
  // Simulate the operating system suspending the app's audio in the background.
  await page.evaluate(() => window.suspendVoiceAudio());
  expect((await audio()).context).toBe('suspended');
  await setHidden(page, false);
  const validation = Promise.withResolvers<void>();
  account.validate = validation.promise;
  const checking = page.waitForRequest('**/heartbeat');
  await sendTyped(page, 'Resume by typing');
  await checking;
  expect(await page.evaluate(() => window.voicePeer.updates())).toEqual([]);
  validation.resolve();
  await expect(page.getByRole('textbox')).toHaveValue('');
  await page.waitForFunction(() => window.voicePeer.updates().length === 1);
  await speakAnswer(page, 'Welcome back.');
  expect((await audio()).tracks).toMatchObject([{ readyState: 'ended' }]);
  expect((await peer()).received).toBeLessThan(0.001);
  expect(account.sessions).toBe(1);
  await end.click();
  await expect.poll(() => account.saved.length).toBe(1);
  expect(account.saved[0].turn_index).toBe(1);
});

test('GPT keeps the draft when playback resume fails and sends only on manual retry', async ({
  page,
}) => {
  const { account, end, audio } = await openGpt(page);
  const draft = page.getByRole('textbox');
  const send = page.getByRole('button', {
    name: chat.liveVoiceSend,
    exact: true,
  });
  await setHidden(page, true);
  await page.evaluate(() => window.suspendVoiceAudio(true));
  await setHidden(page, false);

  await draft.fill('What should I do next?');
  await send.click();
  await expect(page.getByRole('alert')).toContainText(
    chat.liveVoiceErrors.textFailed,
  );
  await expect(draft).toHaveValue('What should I do next?');
  expect(await page.evaluate(() => window.voicePeer.updates())).toEqual([]);
  expect(await typedEvents(page)).toEqual([]);
  expect((await audio()).context).toBe('suspended');

  await send.click();
  await expect(draft).toHaveValue('');
  await page.waitForFunction(() => window.voicePeer.updates().length === 1);
  await speakAnswer(page, 'Try the next step.');
  expect(account.sessions).toBe(1);
  expect(account.ended).toEqual([]);
  await end.click();
});

test('GPT typed resume supersedes pending mic permission and allows a later Start', async ({
  page,
}) => {
  const permission = Promise.withResolvers<void>();
  let requests = 0;
  await page.exposeFunction('waitForVoiceMicrophonePermission', () => {
    requests++;
    return permission.promise;
  });
  const { account, start, end, mute, audio, peer } = await prepareGpt(page);
  const draft = page.getByRole('textbox');
  await sendTyped(page, 'First question');
  await expect(draft).toHaveValue('');
  await setHidden(page, true);
  await setHidden(page, false);
  await start.click();
  await expect.poll(() => requests, { timeout: 3000 }).toBe(1);

  await draft.fill('Another question');
  await page
    .getByRole('button', { name: chat.liveVoiceSend, exact: true })
    .click();
  await expect(draft).toHaveValue('');
  await page.waitForFunction(() => window.voicePeer.updates().length === 1);

  permission.resolve();
  await expect
    .poll(audio, { timeout: 3000 })
    .toMatchObject({ tracks: [{ readyState: 'ended' }] });
  expect((await peer()).received).toBeLessThan(0.001);

  await start.click();
  await expect(mute).toBeEnabled({ timeout: 3000 });
  await expect.poll(async () => (await peer()).received).toBeGreaterThan(0.05);
  expect((await audio()).tracks).toMatchObject([
    { readyState: 'ended' },
    { enabled: true, readyState: 'live' },
  ]);
  expect(requests).toBe(2);
  expect(
    await page.evaluate(() =>
      window.voiceEvents.filter(e => e.name.endsWith('_microphone_result')),
    ),
  ).toEqual(
    ['cancelled', 'success'].map(outcome =>
      typedEvent('microphone_result', {
        enabled: true,
        error_code: 'none',
        outcome,
      }),
    ),
  );
  expect(account.sessions).toBe(1);
  expect(account.ended).toEqual([]);
  await end.click();
});

test('GPT freezes the visible dialogue and both tracks while replacement is uncertain', async ({
  page,
}) => {
  const { account, end, peer, mute } = await openGpt(page);
  account.rejectRestart = true;
  const gate = Promise.withResolvers<void>();
  account.replacementGate = gate.promise;
  const creating = page.waitForRequest('**/session');
  await sendTyped(page, longQuestion);
  await creating;
  await page.evaluate(() => {
    const now = window.voicePeer.elapsed();
    window.voicePeer.caption('input', 'Late fragment', now, now + 20);
    window.voicePeer.speak(0.4);
  });
  await expect
    .poll(async () => (await peer()).received, { timeout: 3000 })
    .toBeLessThan(0.001);
  await expect(page.getByRole('listitem')).toHaveCount(0);
  await page.evaluate(() => window.voicePeer.speak(0));
  gate.resolve();
  await expect(page.getByRole('alert')).toHaveText(
    chat.liveVoiceErrors.restartLimit,
  );
  await expect(mute).toBeEnabled();
  await expect.poll(async () => (await peer()).received).toBeGreaterThan(0.02);
  await expect(page.getByRole('textbox')).toHaveValue(longQuestion);
  await expect(end).toHaveCount(0);
  await page.getByRole('textbox').clear();
  await end.click();
});

test('GPT rechecks a paused call after mic denial and keeps typed replies audible', async ({
  page,
}) => {
  const { account, start, end } = await prepareGpt(page);
  await sendTyped(page, 'Starting');
  await expect(page.getByRole('textbox')).toHaveValue('');
  await setHidden(page, true);
  await setHidden(page, false);
  await page.evaluate(() => {
    navigator.mediaDevices.getUserMedia = async () => {
      throw new DOMException('Denied', 'NotAllowedError');
    };
  });
  await start.click();
  await expect(page.getByRole('alert')).toContainText(
    chat.liveVoiceMicrophoneOptional,
    { timeout: 2500 },
  );
  await sendTyped(page, 'Typing again');
  await expect(page.getByRole('textbox')).toHaveValue('');
  await speakAnswer(page, 'I can hear you.');
  expect(account.sessions).toBe(1);
  expect(account.ended).toEqual([]);
  await end.click();
});

test('GPT hiding the tab while permission is pending cancels capture and keeps the session', async ({
  page,
}) => {
  const { account, start, end } = await prepareGpt(page);
  await sendTyped(page, 'No mic');
  await expect(page.getByRole('textbox')).toHaveValue('');
  await page.evaluate(() => {
    navigator.mediaDevices.getUserMedia = async () => {
      document.title = 'Waiting for permission';
      return new Promise<MediaStream>(() => {});
    };
  });
  await start.click();
  await expect(page).toHaveTitle('Waiting for permission');
  await setHidden(page, true);
  await setHidden(page, false);
  await sendTyped(page, 'Still here');
  await expect(page.getByRole('textbox')).toHaveValue('', { timeout: 3500 });
  await speakAnswer(page, 'Keep going.');
  expect(account.sessions).toBe(1);
  expect(account.ended).toEqual([]);
  await end.click();
});

test('GPT hiding during a refused replacement keeps ownership and the draft paused', async ({
  page,
}) => {
  const { account, peer, end } = await openGpt(page);
  const gate = Promise.withResolvers<void>();
  account.rejectRestart = true;
  account.replacementGate = gate.promise;
  const starting = page.waitForRequest('**/session');
  await sendTyped(page, longQuestion);
  await starting;
  await setHidden(page, true);
  gate.resolve();
  await expect(page.getByRole('alert')).toContainText(
    chat.liveVoiceErrors.restartLimit,
    { timeout: 3000 },
  );
  await setHidden(page, false);
  await expect(page.getByRole('textbox')).toHaveValue(longQuestion);
  expect(account.ended).toEqual([]);
  await expect.poll(async () => (await peer()).received).toBeLessThan(0.001);
  await sendTyped(page, 'Shorter');
  await expect(page.getByRole('textbox')).toHaveValue('');
  expect(account.sessions).toBe(1);
  await end.click();
});

test('GPT records late receipts for paused and superseded updates without touching the current draft', async ({
  page,
}) => {
  const { end } = await prepareGpt(page);
  for (const text of ['first', 'second', 'third']) {
    await sendTyped(page, text);
    await expect(page.getByRole('textbox')).toHaveValue('');
  }
  await page.waitForFunction(() => window.voicePeer.updates().length === 2);
  await page.getByRole('textbox').fill('My edits');
  await setHidden(page, true);
  await page.evaluate(() => {
    const [old, latest] = window.voicePeer.updates();
    for (let n = 0; n < 2; n++) {
      window.voicePeer.emit({
        type: 'error',
        error: { client_event_id: old.event_id },
      });
      window.voicePeer.emit({
        type: 'session.thinking.appended',
        client_event_id: latest.event_id,
      });
    }
  });
  await expect
    .poll(
      async () =>
        (await typedEvents(page)).filter(e => e.name.endsWith('delivery')),
      { timeout: 2200 },
    )
    .toEqual([
      typedEvent('text_delivery', { outcome: 'rejected' }),
      typedEvent('text_delivery', { outcome: 'accepted' }),
    ]);
  await setHidden(page, false);
  await expect(page.getByRole('textbox')).toHaveValue('My edits');
  await expect(page.getByRole('alert')).toHaveCount(0);
  expect(
    (await typedEvents(page)).filter(e => e.name.endsWith('_reply')),
  ).toEqual(Array(3).fill(typedEvent('text_reply', { outcome: 'cancelled' })));
  await sendTyped(page, 'Fourth');
  await expect(page.getByRole('textbox')).toHaveValue('');
  await end.click();
});

test('GPT ending a pending replacement counts one cancellation', async ({
  page,
}) => {
  const { account, end } = await openGpt(page);
  const gate = Promise.withResolvers<void>();
  account.replacementGate = gate.promise;
  account.rejectRestart = true;
  const starting = page.waitForRequest('**/session');
  await sendTyped(page, longQuestion);
  await starting;
  await end.click();
  gate.resolve();
  await expect
    .poll(() => typedEvents(page))
    .toEqual([
      typedEvent('restart_attempt', {}),
      typedEvent('restart_result', { outcome: 'cancelled' }),
    ]);
  await expect(page.getByRole('textbox')).toHaveValue(longQuestion);
});

test('GPT preview supports typed replies without learner analytics', async ({
  page,
}) => {
  await page.addInitScript(() => {
    Object.assign(window, { voicePreview: true });
  });
  const { end } = await prepareGpt(page);
  await sendTyped(page, 'Preview input');
  await expect(page.getByRole('textbox')).toHaveValue('');
  await speakAnswer(page, 'Preview answer.');
  await end.click();
  expect(await typedEvents(page)).toEqual([]);
});

test('GPT retires a lost handover by request ID before a manual fresh Send', async ({
  page,
}) => {
  const { account, end } = await openGpt(page);
  let lostRequest = '';
  let probes = 0;
  const issued = Promise.withResolvers<void>();
  await page.route('**/session', async route => {
    const body = route.request().postDataJSON();
    if (body.operation === 'replace') {
      account.starts.push(body);
      account.sessions++;
      lostRequest = body.request_bid;
      return route.abort('connectionreset');
    }
    if (body.operation === 'status') {
      expect(body.request_bid).toBe(lostRequest);
      expect(JSON.stringify(body)).not.toMatch(
        /apple|webrtc_offer|visible_messages/,
      );
      probes++;
      if (probes === 3) await issued.promise;
      return route.fulfill({
        json: {
          operation_status: ['missing', 'pending', 'issued'][probes - 1],
          retry_after_ms: 100,
          request_bid: lostRequest,
          ...(probes === 3 && {
            session_bid: 'session-2',
            admission_revision: 'revision-2',
            ownership_current: true,
          }),
        },
      });
    }
    await route.fallback();
  });
  await sendTyped(page, longQuestion);
  await expect(page.getByRole('alert')).toContainText(
    chat.liveVoiceErrors.network_error,
    { timeout: 4500 },
  );
  await expect(page.getByRole('textbox')).toHaveValue(longQuestion);
  await expect.poll(() => probes, { timeout: 4500 }).toBe(3);
  await page
    .getByRole('button', { name: chat.liveVoiceSend, exact: true })
    .click();
  // Failure is visible before the lost offer is retired. Manual Send
  // waits for retirement and never posts the original SDP twice.
  expect(account.starts).toHaveLength(2);
  issued.resolve();
  await expect.poll(() => account.ended.length, { timeout: 4500 }).toBe(2);
  await expect(page.getByRole('textbox')).toHaveValue('');
  expect(account.starts.map(s => s.operation)).toEqual([
    'create',
    'replace',
    'create',
  ]);
  await speakAnswer(page, 'Here is the answer.');
  await end.click();
});

test('GPT finishing a replacement in the background keeps both directions paused', async ({
  page,
}) => {
  const { account, end, peer, audio } = await openGpt(page);
  const gate = Promise.withResolvers<void>();
  account.replacementGate = gate.promise;
  const starting = page.waitForRequest('**/session');
  await sendTyped(page, longQuestion);
  await starting;
  await setHidden(page, true);
  gate.resolve();
  await expect(page.getByRole('textbox')).toHaveValue('', { timeout: 4000 });
  await setHidden(page, false);
  await page.evaluate(() => window.voicePeer.speak(0.4));
  await page.waitForFunction(() => window.voicePeer.elapsed() > 500);
  expect((await audio()).rms).toBeLessThan(0.001);
  expect((await peer()).received).toBeLessThan(0.001);
  await page.evaluate(() => window.voicePeer.speak(0));
  await sendTyped(page, 'Follow up');
  await expect(page.getByRole('textbox')).toHaveValue('');
  expect(account.sessions).toBe(2);
  expect(account.registrations).toEqual(['session-2']);
  await end.click();
});

test('GPT classroom excludes typed entry and all typed events', async ({
  page,
}) => {
  await page.addInitScript(() => {
    Object.assign(window, { voiceClassroom: true });
  });
  const { account } = await prepareGpt(page);
  await sendTyped(page, 'Classroom');
  await expect(page.getByRole('textbox')).toHaveValue('Classroom');
  expect(account.sessions).toBe(0);
  expect(await typedEvents(page)).toEqual([]);
});
