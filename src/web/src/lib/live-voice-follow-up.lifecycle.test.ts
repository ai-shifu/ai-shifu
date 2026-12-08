import type { LiveFollowUpTurnReport } from './live-voice-follow-up';

const mockGetToken = jest.fn();
const mockLogout = jest.fn();
const mockToast = jest.fn();

jest.mock('@/store', () => ({
  useUserStore: {
    getState: () => ({ getToken: mockGetToken, logout: mockLogout }),
  },
}));
jest.mock('@/hooks/use-toast', () => ({
  toast: (...args: unknown[]) => mockToast(...args),
  toastOnce: jest.fn(),
}));
jest.mock('@/lib/debug-console', () => ({
  debugInfo: jest.fn(),
  debugWarn: jest.fn(),
  debugError: jest.fn(),
}));

const turn: LiveFollowUpTurnReport = {
  turn_index: 1,
  user_transcript: 'Final question',
  played_answer_transcript: 'Heard answer',
  interrupted: false,
  usage_metadata: null,
  latency_ms: 100,
};

const response = (body: unknown) => ({
  ok: true,
  status: 200,
  headers: new Headers(),
  json: async () => body,
});

describe('Live lifecycle reports through the shared request transport', () => {
  const originalFetch = global.fetch;
  const originalApiBaseUrl = process.env.NEXT_PUBLIC_API_BASE_URL;
  const originalLocation = {
    origin: window.location.origin,
    host: window.location.host,
  };
  let live: typeof import('./live-voice-follow-up');
  let environment: typeof import('@/config/environment');
  let requestLanguage: typeof import('./request-language');
  let fetchMock: jest.Mock;

  beforeEach(async () => {
    jest.resetModules();
    jest.clearAllMocks();
    mockGetToken.mockReturnValue('initial-token');
    window.location.pathname = '/';
    window.sessionStorage.clear();
    delete window.__HARNESS_RUN_ID__;
    fetchMock = jest.fn();
    global.fetch = fetchMock;
    live = await import('./live-voice-follow-up');
    environment = await import('@/config/environment');
    requestLanguage = await import('./request-language');
  });

  afterEach(() => {
    jest.restoreAllMocks();
    requestLanguage.clearPendingRequestLanguage();
    window.sessionStorage.clear();
    global.fetch = originalFetch;
    Object.assign(window.location, originalLocation);
    if (originalApiBaseUrl === undefined) {
      delete process.env.NEXT_PUBLIC_API_BASE_URL;
    } else {
      process.env.NEXT_PUBLIC_API_BASE_URL = originalApiBaseUrl;
    }
  });

  const createSession = async (apiBaseUrl = '') => {
    fetchMock
      .mockResolvedValueOnce(response({ apiBaseUrl }))
      .mockResolvedValueOnce(
        response({ code: 0, data: { session_bid: 'live/session' } }),
      );
    await expect(
      live.createLiveFollowUpSession('course', 'lesson', {
        preview_mode: false,
        anchor_element_bid: 'anchor',
        learning_mode: 'read',
        surface: 'read_content',
      }),
    ).resolves.toEqual({ session_bid: 'live/session' });
    expect(fetchMock.mock.calls[0][0]).toBe('/api/config');
    expect(environment.getCachedDynamicApiBaseUrl()).toBe(apiBaseUrl);
    fetchMock
      .mockReset()
      .mockResolvedValue(response({ code: 0, data: { ended: true } }));
  };

  it('keeps lifecycle writes on the customer host after discovery fails', async () => {
    process.env.NEXT_PUBLIC_API_BASE_URL = 'https://app.example.test';
    Object.assign(window.location, {
      origin: 'https://creator.example.test',
      host: 'creator.example.test',
    });
    jest.spyOn(console, 'warn').mockImplementation(() => undefined);
    fetchMock
      .mockResolvedValueOnce({ ...response({}), ok: false, status: 503 })
      .mockResolvedValueOnce(
        response({ code: 0, data: { session_bid: 'live/session' } }),
      );

    await live.createLiveFollowUpSession('course', 'lesson', {
      preview_mode: false,
      anchor_element_bid: 'anchor',
      learning_mode: 'read',
      surface: 'read_content',
    });

    expect(environment.getCachedDynamicApiBaseUrl()).toBe('');
    expect(fetchMock.mock.calls[1][0]).toMatch(
      /^https:\/\/creator\.example\.test\//,
    );
    fetchMock
      .mockReset()
      .mockResolvedValue(response({ code: 0, data: { ended: true } }));

    const result = live.finalizeLiveFollowUpSession(
      'live/session',
      [turn],
      'hidden',
    );

    // The cached same-origin result must be ready before this call yields.
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledWith(
      'https://creator.example.test/api/learn/live-follow-up/session/live%2Fsession/finalize',
      expect.objectContaining({ keepalive: true }),
    );
    await expect(result).resolves.toEqual({ ended: true });
  });

  it.each(['', 'https://api.example.test'])(
    'initiates native fetch before pagehide returns (base %s)',
    async apiBaseUrl => {
      await createSession(apiBaseUrl);
      mockGetToken.mockReturnValue('rotated-token');
      requestLanguage.setPendingRequestLanguage('fr-FR');
      window.sessionStorage.setItem('harness_run_id', 'lifecycle-test');
      let result: Promise<unknown> | undefined;
      const onPageHide = () => {
        result = live.finalizeLiveFollowUpSession(
          'live/session',
          [turn],
          'hidden',
        );
      };
      window.addEventListener('pagehide', onPageHide, { once: true });

      window.dispatchEvent(new Event('pagehide'));

      // No microtask or await before checking the real native-fetch boundary.
      expect(fetchMock).toHaveBeenCalledTimes(1);
      expect(fetchMock).toHaveBeenCalledWith(
        `${apiBaseUrl || window.location.origin}/api/learn/live-follow-up/session/live%2Fsession/finalize`,
        expect.objectContaining({
          method: 'POST',
          body: JSON.stringify({ turns: [turn], reason: 'hidden' }),
          credentials: 'include',
          keepalive: true,
          headers: expect.objectContaining({
            'Content-Type': 'application/json',
            Authorization: 'Bearer rotated-token',
            Token: 'rotated-token',
            'Accept-Language': 'fr-FR',
            'X-Request-ID': expect.any(String),
            'X-Harness-Run-ID': 'lifecycle-test',
          }),
        }),
      );
      await expect(result).resolves.toEqual({ ended: true });
      expect(mockToast).not.toHaveBeenCalled();
    },
  );

  it('starts end immediately and retains shared business-error handling', async () => {
    await createSession();
    fetchMock.mockResolvedValue(
      response({ code: 4018, message: 'Unavailable' }),
    );
    const result = live.endLiveFollowUpSession('live/session', 'hidden');
    const rejected = expect(result).rejects.toMatchObject({ code: 4018 });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0]).toEqual([
      `${window.location.origin}/api/learn/live-follow-up/session/live%2Fsession/end`,
      expect.objectContaining({
        body: JSON.stringify({ reason: 'hidden' }),
        keepalive: true,
        credentials: 'include',
      }),
    ]);
    await rejected;
    expect(mockToast).not.toHaveBeenCalled();
  });

  it.each([0, 1, 3])(
    'recovers a stalled native turn request (rejected finalizations=%i)',
    async rejectedFinalizations => {
      await createSession();
      jest.useFakeTimers();
      try {
        let finalizationRequests = 0;
        let turnRequests = 0;
        fetchMock.mockImplementation((url: string) => {
          if (url.endsWith('/turn')) {
            turnRequests += 1;
            if (turnRequests === 1) return new Promise(() => {});
            return Promise.resolve(response({ code: 0, data: {} }));
          }
          finalizationRequests += 1;
          if (finalizationRequests <= rejectedFinalizations) {
            return Promise.resolve({ ...response({}), ok: false, status: 503 });
          }
          return Promise.resolve(
            response({ code: 0, data: { finalized: true } }),
          );
        });
        const { LiveFollowUpTurnWriter } =
          await import('@/components/live-follow-up/live-follow-up-turn-writer');
        const committed = jest.fn();
        const writer = new LiveFollowUpTurnWriter(
          'live/session',
          committed,
          jest.fn(),
        );
        writer.enqueue(
          [1, 2].map(turnIndex => ({
            turnIndex,
            userTranscript: 'Final question',
            playedAnswerTranscript: 'Heard answer',
            fullAnswerTranscript: 'Heard answer',
            interrupted: false,
            usageMetadata: null,
            latencyMs: 100,
          })),
        );
        const finished = writer.finish('ended_by_user');
        const completion = expect(finished).resolves.toBeUndefined();
        await jest.advanceTimersByTimeAsync(4999);
        expect(fetchMock).toHaveBeenCalledTimes(1);
        expect(fetchMock.mock.calls[0][0]).toMatch(/\/turn$/);
        await jest.advanceTimersByTimeAsync(1);
        expect(fetchMock).toHaveBeenCalledTimes(2);
        await jest.advanceTimersByTimeAsync(
          Math.min(rejectedFinalizations, 2) * 1000,
        );
        await completion;

        expect(fetchMock).toHaveBeenCalledTimes(
          rejectedFinalizations === 3 ? 7 : 2 + rejectedFinalizations,
        );
        for (const call of fetchMock.mock.calls.filter(([url]) =>
          url.endsWith('/finalize'),
        )) {
          expect(call).toEqual([
            `${window.location.origin}/api/learn/live-follow-up/session/live%2Fsession/finalize`,
            expect.objectContaining({
              keepalive: true,
              credentials: 'include',
              body: JSON.stringify({
                turns: [turn, { ...turn, turn_index: 2 }],
                reason: 'ended_by_user',
              }),
            }),
          ]);
        }
        if (rejectedFinalizations === 3) {
          const recovered = fetchMock.mock.calls
            .filter(([url]) => url.endsWith('/turn'))
            .slice(1);
          expect(
            recovered.map(([, config]) => JSON.parse(config.body).turn_index),
          ).toEqual([1, 2]);
          recovered.forEach(([, config]) => {
            expect(config.credentials).toBe('include');
            expect(config.headers.Token).toBe('initial-token');
          });
        }
        expect(committed).toHaveBeenCalledTimes(2);
        expect(jest.getTimerCount()).toBe(0);
        expect(mockToast).not.toHaveBeenCalled();
      } finally {
        jest.useRealTimers();
      }
    },
  );

  it('retains shared authentication recovery for lifecycle requests', async () => {
    await createSession();
    fetchMock.mockResolvedValue(response({ code: 1001 }));
    await expect(
      live.endLiveFollowUpSession('live/session', 'hidden'),
    ).rejects.toMatchObject({ code: 1001 });
    expect(mockLogout).toHaveBeenCalledWith(false, { navigationPending: true });
  });

  it('rejects a cold relative keepalive without starting asynchronous preparation', async () => {
    await expect(
      live.finalizeLiveFollowUpSession('unknown-session', [turn], 'hidden'),
    ).rejects.toMatchObject({ code: -1, message: 'common.core.requestFailed' });
    expect(fetchMock).not.toHaveBeenCalled();
    expect(mockToast).not.toHaveBeenCalled();
  });

  it.each(['request', 'defaults'])(
    'supports an absolute keepalive URL without runtime configuration (%s)',
    async source => {
      const { Request } = await import('./request');
      fetchMock.mockResolvedValue(response({ code: 0, data: 'saved' }));
      const request = new Request(
        source === 'defaults' ? { keepalive: true } : {},
      );
      const result = request.post(
        'https://api.example.test/end',
        {},
        source === 'request' ? { keepalive: true } : {},
      );
      expect(fetchMock).toHaveBeenCalledTimes(1);
      expect(fetchMock.mock.calls[0][0]).toBe('https://api.example.test/end');
      await expect(result).resolves.toBe('saved');
    },
  );
});
