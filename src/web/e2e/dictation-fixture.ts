import { expect, type Locator, type Page, type Route } from '@playwright/test';

const courseId = 'fixture-course';
const lessonId = 'fixture-lesson';
const courseApi = `/api/learn/shifu/${courseId}`;
const lesson = {
  bid: lessonId,
  title: 'Sample lesson',
  status: 'in_progress',
  is_paid: false,
  type: 'trial',
  children: [],
};

export const image = {
  name: 'fixture.png',
  mimeType: 'image/png',
  buffer: Buffer.from(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jhTcAAAAASUVORK5CYII=',
    'base64',
  ),
};

export type DictationFixture = {
  microphone?: 'speech' | 'silence' | 'denied';
  siteEnabled?: boolean;
  locale?: string;
  liveSession?: (route: Route) => Promise<void>;
  transcribe?: (route: Route) => Promise<void>;
  submit?: (route: Route) => Promise<void>;
};

// The minimum recording is 250 ms of mono 16 kHz PCM16. Wait for the
// worklet to deliver it even when the audio thread starts late.
export async function waitForRecording(stop: Locator) {
  await expect(stop).toBeEnabled();
  await stop
    .page()
    .waitForFunction(() => Reflect.get(window, 'recordedBytes')?.() >= 8000);
}

export async function openDictationLesson(
  page: Page,
  options: DictationFixture,
  elements: { element_bid: string; content: string }[],
  followUp: 'disabled' | 'text' | 'live_voice',
  mode: 'read' | 'listen' = 'read',
) {
  const liveSessions: string[] = [];
  const questions: string[][] = [];
  const uploads: Buffer[] = [];
  const answers: unknown[] = [];
  await page.addInitScript(
    ({ microphone, locale }) => {
      localStorage.setItem('preferred_language', locale);
      localStorage.setItem(
        'token',
        JSON.stringify('synthetic-learner-session'),
      );
      localStorage.setItem('token_faked', '0');
      window.AudioWorkletNode = class extends AudioWorkletNode {
        constructor(...args: ConstructorParameters<typeof AudioWorkletNode>) {
          super(...args);
          if (args[1] !== 'live-follow-up-capture') return;
          let bytes = 0;
          Object.assign(window, { recordedBytes: () => bytes });
          this.port.addEventListener('message', ({ data }) => {
            if (data instanceof ArrayBuffer) bytes += data.byteLength;
          });
        }
      };
      const testSignals = { opens: 0, stops: 0 };
      Object.assign(window, { testSignals });
      Object.defineProperty(navigator.mediaDevices, 'getUserMedia', {
        value: async () => {
          testSignals.opens++;
          await Reflect.get(window, 'waitForMicrophone')?.();
          if (microphone === 'denied') {
            throw new DOMException('Permission was denied', 'NotAllowedError');
          }
          const context = new AudioContext();
          const output = context.createMediaStreamDestination();
          const tone = context.createOscillator();
          const volume = context.createGain();
          volume.gain.value = microphone === 'silence' ? 0 : 0.2;
          tone.connect(volume).connect(output);
          tone.start();
          await context.resume();
          const [track] = output.stream.getAudioTracks();
          const stop = track.stop.bind(track);
          track.stop = () => {
            if (track.readyState === 'ended') return;
            testSignals.stops++;
            stop();
            void context.close();
          };
          return output.stream;
        },
      });
    },
    {
      microphone: options.microphone ?? 'speech',
      locale: options.locale ?? 'en-US',
    },
  );
  const fixtures: Record<string, unknown> = {
    '/api/runtime-config': {},
    '/api/learn/live-follow-up/readiness': { status: 'ready' },
    '/api/user/info': {
      user_id: 'fixture-learner',
      nickname: 'Fixture Learner',
      language: options.locale ?? 'en-US',
      has_password: true,
    },
    '/api/user/profile-onboarding': {
      enabled: false,
      should_show: false,
      presentation: 'hidden',
      guided_available: false,
      handled: true,
      has_learner_profile: false,
      learner_profile: '',
      learner_profile_updated_at: null,
      max_length: 200,
    },
    [courseApi]: {
      bid: courseId,
      title: 'Synthetic lesson',
      description: 'Disposable course fixture',
      price: 0,
      tts_enabled: true,
      get dictation_enabled() {
        return options.siteEnabled ?? true;
      },
      default_listen_mode_enabled: false,
      is_owner: false,
    },
    [`${courseApi}/outline-item-tree`]: {
      outline_items: [
        {
          bid: 'fixture-chapter',
          title: 'Sample chapter',
          status: 'in_progress',
          type: 'chapter',
          is_paid: false,
          children: [{ ...lesson, follow_up_mode: followUp }],
        },
      ],
    },
    [`${courseApi}/records/${lessonId}`]: {
      elements,
      follow_up_mode: followUp,
    },
    [`${courseApi}/records/${lessonId}/reset-status`]: { can_reset: false },
    [`${courseApi}/run/${lessonId}`]: { is_running: false, running_time: 0 },
  };

  await page.route('**/api/**', async route => {
    const request = route.request();
    const { pathname } = new URL(request.url());
    if (pathname === '/api/i18n') return route.continue();
    if (pathname === '/api/config') {
      return route.fulfill({ json: { apiBaseUrl: '' } });
    }
    if (
      pathname === `${courseApi}/follow-up/${lessonId}/transcription` &&
      request.method() === 'POST'
    ) {
      const upload = request.postDataBuffer()!;
      const fields = Array.from(
        upload
          .toString()
          .matchAll(/Content-Disposition: form-data; name="([^"]+)"/gi),
        match => match[1],
      );
      expect(fields.sort()).toEqual(['file', 'preview_mode']);
      uploads.push(upload);
      if (options.transcribe) return options.transcribe(route);
      return route.fulfill({
        json: { code: 0, data: { text: 'spoken words' } },
      });
    }
    if (pathname === `${courseApi}/live-follow-up/${lessonId}/session`) {
      liveSessions.push(request.method());
      if (options.liveSession) return options.liveSession(route);
      return route.abort();
    }
    if (
      pathname === '/api/learn/live-follow-up/owner' &&
      request.method() === 'POST' &&
      options.liveSession
    ) {
      return route.fulfill({
        json: {
          code: 0,
          data: {
            operation_status: 'missing',
            admission_revision: null,
            rotation_enabled: false,
          },
        },
      });
    }
    if (pathname === '/api/learn/images/fixture-image.png') {
      return route.fulfill({ contentType: image.mimeType, body: image.buffer });
    }
    if (pathname === '/api/learn/images' && request.method() === 'POST') {
      return route.fulfill({
        json: { code: 0, data: '/api/learn/images/fixture-image.png' },
      });
    }
    if (
      pathname === `${courseApi}/run/${lessonId}` &&
      request.method() === 'PUT'
    ) {
      if (options.submit) return options.submit(route);
      const body = request.postDataJSON();
      if (body.input_type === 'ask') questions.push(body.input.input);
      else answers.push(body.input);
      return route.fulfill({
        contentType: 'text/event-stream',
        body: 'data: {"type":"break"}\n\n',
      });
    }
    if (!(pathname in fixtures) || request.method() !== 'GET')
      return route.continue();
    return route.fulfill({ json: { code: 0, data: fixtures[pathname] } });
  });
  await page.goto(`/c/${courseId}?lessonid=${lessonId}&mode=${mode}`);
  await expect(page.getByTestId('course-chat-page')).toBeVisible();
  if (mode === 'listen') {
    await expect(page.locator('.listen-slide-root')).toBeVisible();
  } else {
    await expect(page.locator('.listen-slide-root')).toHaveCount(0);
  }
  return {
    uploads,
    answers,
    questions,
    liveSessions,
    capture: () => page.evaluate(() => Reflect.get(window, 'testSignals')),
  };
}
