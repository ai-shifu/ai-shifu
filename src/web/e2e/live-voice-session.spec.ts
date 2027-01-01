import { readFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { once } from 'node:events';
import { expect, test, type WebSocketRoute } from '@playwright/test';
import { build } from 'esbuild';
import { compile } from 'sass';
import chat from '../../i18n/en-US/modules/chat.json';
import type { LiveAskSession } from '@/lib/live-voice-ask';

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
    const address = server.address();
    if (!address || typeof address === 'string')
      throw new Error('Missing test server');
    const origin = 'http://127.0.0.1:' + address.port;
    const session: LiveAskSession = {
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

    await page.emulateMedia({ reducedMotion: 'no-preference' });
    await page.goto(origin);
    for (const file of await bundleComposer()) {
      if (file.path.endsWith('.css'))
        await page.addStyleTag({ content: file.text });
      else await page.addScriptTag({ content: file.text });
    }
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
    const waveform = page.locator('[data-microphone-waveform]');
    await start.click();
    await expect.poll(() => frames).toBeGreaterThan(2);
    await expect(waveform).toBeVisible();
    const path = waveform.locator('path');
    const initial = await path.getAttribute('d');
    await expect.poll(() => path.getAttribute('d')).not.toBe(initial);
    const input = page.getByRole('textbox');
    await input.click();
    await expect(input).toBeFocused();
    await expect(waveform).toBeHidden();
    await input.blur();
    await expect(waveform).toBeVisible();
    socket.send(teacherAudio(4400));
    await page.waitForFunction(() => window.readVoiceAudio().rms > 0.07);

    await test.step('Mute stops learner PCM and keeps the input track available', async () => {
      await button(chat.liveVoiceMute).click();
      await expect.poll(() => streamEnds.length).toBe(1);
      await expect(waveform).toHaveCount(0);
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
      await expect(waveform).toBeVisible();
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
      await expect(waveform).toHaveCount(0);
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
  });
}
