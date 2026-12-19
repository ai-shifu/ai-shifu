import {
  createLiveFollowUpSession,
  endLiveFollowUpSession,
  getLiveFollowUpOperationStatus,
  getLiveFollowUpOwner,
  registerGptLiveSession,
  type LiveFollowUpOperationResult,
  type LiveFollowUpSessionRequest,
} from '@/lib/live-voice-follow-up';

import {
  createLiveFollowUpRequestBid,
  LiveFollowUpSessionAdmission,
} from './live-follow-up-session-admission';

jest.mock('@/lib/live-voice-follow-up', () => ({
  ...jest.requireActual('@/lib/live-voice-follow-up'),
  createLiveFollowUpSession: jest.fn(),
  endLiveFollowUpSession: jest.fn(),
  getLiveFollowUpOperationStatus: jest.fn(),
  getLiveFollowUpOwner: jest.fn(),
  registerGptLiveSession: jest.fn(),
}));
jest.mock('@/lib/request', () => ({
  __esModule: true,
  default: { post: jest.fn() },
}));

const target: LiveFollowUpSessionRequest = {
  anchor_element_bid: 'anchor-1',
  preview_mode: false,
  learning_mode: 'read',
  surface: 'read_content',
};
const current = () => true;

describe('Live follow-up controlled admission', () => {
  const create = jest.mocked(createLiveFollowUpSession);
  const status = jest.mocked(getLiveFollowUpOperationStatus);
  const issued = (requestBid?: string) => ({
    session_bid: 'session-1',
    ephemeral_token: 'auth_tokens/secret',
    websocket_url: 'wss://example.invalid',
    setup: { setup: { systemInstruction: 'private prompt' } },
    history: null,
    expires_at: '2026-09-05T01:15:00Z',
    new_session_expires_at: '2026-09-05T01:01:00Z',
    heartbeat_interval_ms: 15_000,
    ...(requestBid && {
      request_bid: requestBid,
      operation_status: 'issued' as const,
      admission_revision: 'revision-1',
      rotation_enabled: true,
    }),
  });
  const statusResult = (
    patch: Partial<LiveFollowUpOperationResult> = {},
  ): LiveFollowUpOperationResult => ({
    request_bid: create.mock.calls[0][2].request_bid!,
    operation_status: 'issued',
    session_bid: 'session-1',
    admission_revision: 'revision-1',
    ownership_current: true,
    rotation_enabled: true,
    ...patch,
  });
  let admission: LiveFollowUpSessionAdmission;

  beforeEach(() => {
    jest.resetAllMocks();
    jest.mocked(getLiveFollowUpOwner).mockResolvedValue({
      operation_status: 'missing',
      admission_revision: null,
      rotation_enabled: false,
    });
    admission = new LiveFollowUpSessionAdmission();
    create.mockImplementation(async (_course, _outline, payload) =>
      issued(payload.request_bid),
    );
  });

  afterEach(() => {
    jest.restoreAllMocks();
    jest.useRealTimers();
  });

  const gptOffer = { ...target, webrtc_offer: 'sdp' };
  const startGpt = () =>
    admission.create('course', 'lesson', gptOffer, current);

  it.each(['issued', 'mismatched', 'replaced', 'failed'])(
    'retires only its own issued lost GPT offer (%s)',
    async state => {
      const end = jest.mocked(endLiveFollowUpSession).mockResolvedValue({});
      create.mockRejectedValueOnce(new TypeError('connection lost'));
      status.mockImplementationOnce(async () =>
        statusResult({
          ...(state === 'mismatched' ? { request_bid: 'other' } : {}),
          operation_status: state === 'failed' ? 'failed' : 'issued',
          ownership_current: state !== 'replaced',
          rotation_enabled: false,
        }),
      );

      await expect(startGpt()).rejects.toHaveProperty(
        'reason',
        'response_lost',
      );
      expect(create).toHaveBeenCalledTimes(1);
      expect(status).toHaveBeenCalledTimes(1);
      expect(end.mock.calls).toEqual(
        state === 'issued'
          ? [['session-1', 'connection_error', expect.any(AbortSignal)]]
          : [],
      );
    },
  );

  it('preserves a pending GPT offer and retry hint while retiring it in the background', async () => {
    jest.useFakeTimers();
    const end = jest.mocked(endLiveFollowUpSession).mockResolvedValue({});
    create.mockImplementationOnce(async () =>
      statusResult({ operation_status: 'pending', retry_after_ms: 350 }),
    );
    status.mockImplementationOnce(async () => statusResult());
    await expect(startGpt()).rejects.toMatchObject({
      reason: 'pending',
      retryAfterMs: 350,
    });
    await jest.advanceTimersByTimeAsync(349);
    expect(status).not.toHaveBeenCalled();
    await jest.advanceTimersByTimeAsync(1);
    expect(status).toHaveBeenCalledTimes(1);
    expect(end).toHaveBeenCalledWith(
      'session-1',
      'connection_error',
      expect.any(AbortSignal),
    );
    expect(create).toHaveBeenCalledTimes(1);
  });

  it('reports failure before resolving a missing lost offer and holds manual Send until retirement', async () => {
    jest.useFakeTimers();
    let confirmEnd!: () => void;
    const end = jest.mocked(endLiveFollowUpSession).mockImplementationOnce(
      () =>
        new Promise(resolve => {
          confirmEnd = () => resolve({});
        }),
    );
    create.mockRejectedValueOnce(new TypeError('connection lost'));
    status
      .mockImplementationOnce(async () =>
        statusResult({ operation_status: 'missing', ownership_current: false }),
      )
      .mockImplementationOnce(async () =>
        statusResult({ operation_status: 'pending', retry_after_ms: 100 }),
      )
      .mockImplementationOnce(async () => statusResult());
    const lost = admission.create(
      'course',
      'lesson',
      { ...gptOffer, initial_question: 'retained draft' },
      current,
    );
    await expect(lost).rejects.toHaveProperty('reason', 'response_lost');
    expect(status).toHaveBeenCalledTimes(1);
    expect(end).not.toHaveBeenCalled();

    create.mockImplementationOnce(async (_, __, body) => ({
      session_bid: 'new',
      webrtc_answer: 'answer',
      request_bid: body.request_bid,
      heartbeat_interval_ms: 3000,
      expires_at: '',
      expires_in_ms: 15000,
    }));
    const retry = admission.create(
      'course',
      'lesson',
      {
        ...gptOffer,
        webrtc_offer: 'new-sdp',
        initial_question: 'retained draft',
      },
      current,
    );
    await jest.advanceTimersByTimeAsync(599);
    expect(status).toHaveBeenCalledTimes(2);
    expect(end).not.toHaveBeenCalled();
    expect(create).toHaveBeenCalledTimes(1);
    await jest.advanceTimersByTimeAsync(1);
    expect(end).toHaveBeenCalledWith(
      'session-1',
      'connection_error',
      expect.any(AbortSignal),
    );
    expect(create).toHaveBeenCalledTimes(1);
    expect(
      status.mock.calls.map(([, , requestBid, probeTarget]) => ({
        requestBid,
        probeTarget,
      })),
    ).toEqual(
      Array.from({ length: 3 }, () => ({
        requestBid: create.mock.calls[0][2].request_bid,
        probeTarget: target,
      })),
    );

    confirmEnd();
    await expect(retry).resolves.toMatchObject({ session_bid: 'new' });
    expect(create).toHaveBeenCalledTimes(2);
    expect(create.mock.calls[1][2].request_bid).not.toBe(
      create.mock.calls[0][2].request_bid,
    );
  });

  it('bounds a missing operation and releases a deliberate new attempt', async () => {
    jest.useFakeTimers();
    create.mockRejectedValueOnce(new TypeError('connection lost'));
    status.mockImplementation(async () =>
      statusResult({ operation_status: 'missing', ownership_current: false }),
    );
    await expect(startGpt()).rejects.toHaveProperty('reason', 'response_lost');

    create.mockResolvedValueOnce({
      session_bid: 'new',
      webrtc_answer: 'answer',
      heartbeat_interval_ms: 3000,
      expires_at: '',
    });
    const retry = startGpt();
    await jest.advanceTimersByTimeAsync(14_999);
    expect(create).toHaveBeenCalledTimes(1);
    await jest.advanceTimersByTimeAsync(1);
    await expect(retry).resolves.toHaveProperty('session_bid', 'new');
    expect(endLiveFollowUpSession).not.toHaveBeenCalled();
    expect(jest.getTimerCount()).toBe(0);
  });

  it('aborts a stalled status probe at the recovery deadline', async () => {
    jest.useFakeTimers();
    create.mockRejectedValueOnce(new TypeError('connection lost'));
    status.mockImplementationOnce(
      (_course, _outline, _request, _target, signal) =>
        new Promise((_, reject) => {
          signal?.addEventListener('abort', () => reject(signal.reason));
        }),
    );
    await expect(startGpt()).rejects.toHaveProperty('reason', 'response_lost');

    create.mockResolvedValueOnce({
      session_bid: 'new',
      webrtc_answer: 'answer',
      heartbeat_interval_ms: 3000,
      expires_at: '',
    });
    const retry = startGpt();
    await jest.advanceTimersByTimeAsync(14_999);
    expect(status.mock.calls[0][4]?.aborted).toBe(false);
    expect(create).toHaveBeenCalledTimes(1);
    await jest.advanceTimersByTimeAsync(1);
    await expect(retry).resolves.toHaveProperty('session_bid', 'new');
    expect(status.mock.calls[0][4]?.aborted).toBe(true);
    expect(endLiveFollowUpSession).not.toHaveBeenCalled();
  });

  it('holds a new GPT POST behind a stalled offer and aborts the old request before recovery', async () => {
    jest.useFakeTimers();
    create.mockImplementationOnce(
      (_course, _outline, _body, signal) =>
        new Promise((_, reject) => {
          signal?.addEventListener('abort', () => reject(signal.reason));
        }),
    );
    status.mockImplementationOnce(async () =>
      statusResult({ operation_status: 'failed', ownership_current: false }),
    );
    const first = expect(startGpt()).rejects.toHaveProperty(
      'reason',
      'response_lost',
    );
    await jest.advanceTimersByTimeAsync(1);
    expect(create).toHaveBeenCalledTimes(1);

    create.mockResolvedValueOnce({
      session_bid: 'new',
      webrtc_answer: 'answer',
      heartbeat_interval_ms: 3000,
      expires_at: '',
    });
    const retry = startGpt();
    await jest.advanceTimersByTimeAsync(19_998);
    expect(create.mock.calls[0][3]?.aborted).toBe(false);
    expect(create).toHaveBeenCalledTimes(1);
    await jest.advanceTimersByTimeAsync(1);
    await first;
    await expect(retry).resolves.toHaveProperty('session_bid', 'new');
    expect(create.mock.calls[0][3]?.aborted).toBe(true);
    expect(create).toHaveBeenCalledTimes(2);
    expect(endLiveFollowUpSession).not.toHaveBeenCalled();
  });

  it('does not block the next GPT attempt on a definitively rejected offer', async () => {
    create.mockImplementationOnce(async (_, __, body) =>
      statusResult({
        request_bid: body.request_bid,
        operation_status: 'rejected',
        error_code: 'restart_limit',
      }),
    );
    await expect(startGpt()).rejects.toHaveProperty('reason', 'restart_limit');
    create.mockResolvedValueOnce({
      session_bid: 'new',
      webrtc_answer: 'answer',
      heartbeat_interval_ms: 3000,
      expires_at: '',
    });
    await expect(startGpt()).resolves.toHaveProperty('session_bid', 'new');
    expect(status).not.toHaveBeenCalled();
  });

  it('admits fresh typed GPT starts after End without a credential lookup or retaining the draft', async () => {
    const payload = {
      ...target,
      webrtc_offer: 'sdp',
      initial_question: 'private text',
    };
    create.mockImplementation(async (_, __, body) => ({
      session_bid: 'gpt',
      webrtc_answer: 'answer',
      request_bid: body.request_bid,
      heartbeat_interval_ms: 3000,
      expires_at: '',
      expires_in_ms: 15000,
    }));
    await admission.create('course', 'lesson', payload, current);
    expect(create.mock.calls[0][2]).toMatchObject(payload);
    expect(JSON.stringify(admission)).not.toMatch(/private text|sdp/);
    jest.mocked(getLiveFollowUpOwner).mockResolvedValue({
      operation_status: 'retired',
      admission_revision: 'old',
      rotation_enabled: true,
    });
    const report = jest.fn();
    await admission.create('course', 'lesson', payload, current, report);
    expect(report).toHaveBeenCalledWith('user_start');
    expect(create.mock.calls[1][2].operation).toBe('create');
    expect(status).not.toHaveBeenCalled();
    expect(create).toHaveBeenCalledTimes(2);
  });

  it('replaces only the matching GPT owner and reconciles a lost registration without resending input', async () => {
    const payload = {
      ...target,
      webrtc_offer: 'sdp',
      initial_question: 'private text',
      visible_messages: [{ role: 'user' as const, text: 'private context' }],
      operation: 'replace' as const,
      replace_session_bid: 'prior',
      expected_admission_revision: 'r1',
    };
    jest.mocked(getLiveFollowUpOwner).mockResolvedValue({
      operation_status: 'issued',
      admission_revision: 'r1',
      rotation_enabled: false,
    });
    create.mockImplementation(async (_, __, body) => ({
      session_bid: 'session-1',
      webrtc_answer: 'answer',
      request_bid: body.request_bid,
      admission_revision: 'revision-1',
      registration_status: 'pending',
      heartbeat_interval_ms: 3000,
      expires_at: '',
      expires_in_ms: 15000,
    }));
    const session = await admission.create(
      'course',
      'lesson',
      payload,
      current,
    );
    expect(create.mock.calls[0][2]).toMatchObject(payload);
    expect(JSON.stringify(admission)).not.toMatch(/private|sdp/);
    jest
      .mocked(registerGptLiveSession)
      .mockRejectedValueOnce(new Error('lost'));
    status.mockResolvedValueOnce(
      statusResult({ registration_status: 'registered' }),
    );
    await admission.register(session);
    jest
      .mocked(registerGptLiveSession)
      .mockResolvedValueOnce(
        statusResult({
          operation_status: 'rejected',
          error_code: 'admission_unavailable',
        }),
      )
      .mockResolvedValueOnce(
        statusResult({ registration_status: 'registered' }),
      );
    status.mockResolvedValueOnce(
      statusResult({ registration_status: 'pending' }),
    );
    await admission.register(session);
    expect(registerGptLiveSession).toHaveBeenCalledTimes(3);
    expect(status.mock.calls[0][3]).toEqual({
      ...target,
      operation: 'replace',
      replace_session_bid: 'prior',
      expected_admission_revision: 'r1',
    });
    expect(create).toHaveBeenCalledTimes(1);
    await expect(
      admission.create(
        'course',
        'lesson',
        { ...payload, expected_admission_revision: 'wrong' },
        current,
      ),
    ).rejects.toHaveProperty('reason', 'ownership_conflict');
    expect(create).toHaveBeenCalledTimes(1);
  });

  it('uses the start of the GPT request as a conservative expiry bound', async () => {
    const now = jest.spyOn(performance, 'now').mockReturnValue(0);
    create.mockImplementationOnce(async () => {
      now.mockReturnValue(4000);
      return {
        session_bid: 's',
        webrtc_answer: 'sdp',
        expires_at: '',
        expires_in_ms: 5000,
        heartbeat_interval_ms: 3000,
      };
    });
    const session = await admission.create(
      'course',
      'lesson',
      { ...target, webrtc_offer: 'sdp' },
      current,
    );
    expect(session.expires_in_ms).toBe(1000);
  });

  it('generates a timestamped cryptographically random UUIDv7', () => {
    const timestamp = Date.parse('2026-09-05T00:00:00Z');
    const id = createLiveFollowUpRequestBid(timestamp);
    expect(id).toMatch(
      /^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/,
    );
    expect(parseInt(id.replaceAll('-', '').slice(0, 12), 16)).toBe(timestamp);
    expect(createLiveFollowUpRequestBid(timestamp)).not.toBe(id);
  });

  it('a fresh page replaces a retired server-discovered revision, never an old token', async () => {
    jest.mocked(getLiveFollowUpOwner).mockResolvedValue({
      operation_status: 'retired',
      admission_revision: 'old-revision',
      rotation_enabled: true,
    });
    const reason = jest.fn();
    const session = await admission.create(
      'course-1',
      'outline-1',
      target,
      current,
      reason,
    );
    expect(create).toHaveBeenCalledTimes(1);
    expect(create.mock.calls[0][2]).toEqual({
      ...target,
      operation: 'takeover',
      expected_admission_revision: 'old-revision',
      request_bid: expect.any(String),
    });
    expect(status).not.toHaveBeenCalled();
    expect(reason).toHaveBeenCalledWith('takeover');
    expect(session.previous_admission_revision).toBe('old-revision');
    expect(JSON.stringify(admission)).not.toMatch(/secret|prompt|history/);
  });

  it.each([true, false])(
    'does not displace the active owner with rotation=%s',
    async rotation_enabled => {
      jest.mocked(getLiveFollowUpOwner).mockResolvedValue({
        operation_status: 'issued',
        admission_revision: 'current',
        rotation_enabled,
      });
      await expect(
        admission.create('course', 'lesson', target, current),
      ).rejects.toHaveProperty('reason', 'ownership_conflict');
      expect(create).not.toHaveBeenCalled();
    },
  );

  it('waits only for the original pending issuance and never follows a new owner', async () => {
    jest.useFakeTimers();
    try {
      // The previous request reached the server but its reply was lost.
      create.mockRejectedValueOnce(new Error('lost response'));
      await expect(
        admission.create('course-1', 'outline-1', target, current),
      ).rejects.toThrow('lost response');
      status.mockResolvedValueOnce(
        statusResult({ operation_status: 'pending' }),
      );
      const owner = jest.mocked(getLiveFollowUpOwner);
      owner
        .mockResolvedValueOnce({
          operation_status: 'pending',
          admission_revision: 'revision-1',
          rotation_enabled: true,
        })
        .mockResolvedValueOnce({
          operation_status: 'issued',
          admission_revision: 'new',
          rotation_enabled: true,
        });
      const pending = admission.create(
        'course-1',
        'outline-1',
        target,
        current,
        undefined,
        false,
      );
      const rejected = expect(pending).rejects.toHaveProperty(
        'reason',
        'ownership_conflict',
      );
      await jest.advanceTimersByTimeAsync(499);
      expect(status).toHaveBeenCalledWith(
        'course-1',
        'outline-1',
        create.mock.calls[0][2].request_bid,
        target,
      );
      expect(owner).toHaveBeenCalledTimes(2);
      await jest.advanceTimersByTimeAsync(1);
      await rejected;
      expect(owner).toHaveBeenCalledTimes(3);
      expect(create).toHaveBeenCalledTimes(1);
    } finally {
      jest.useRealTimers();
    }
  });

  it('does not retry a rejected takeover or mint after cancellation during discovery', async () => {
    let active = true;
    jest.mocked(getLiveFollowUpOwner).mockImplementationOnce(async () => {
      active = false;
      return {
        operation_status: 'issued',
        admission_revision: 'old',
        rotation_enabled: true,
      };
    });
    await expect(
      admission.create('course-1', 'outline-1', target, () => active),
    ).rejects.toHaveProperty('name', 'AbortError');
    expect(create).not.toHaveBeenCalled();
  });

  it('automatic renewal cannot seize the new owner discovered after another page takes over', async () => {
    await admission.create('course-1', 'outline-1', target, current);
    jest.mocked(getLiveFollowUpOwner).mockResolvedValue({
      operation_status: 'issued',
      admission_revision: 'another-page',
      rotation_enabled: true,
    });
    status.mockResolvedValueOnce(statusResult({ ownership_current: false }));
    await expect(
      admission.create(
        'course-1',
        'outline-1',
        target,
        current,
        undefined,
        false,
      ),
    ).rejects.toHaveProperty('reason', 'ownership_conflict');
    expect(create).toHaveBeenCalledTimes(1);
  });

  it('queries metadata once after a lost takeover response without repeating issuance', async () => {
    jest.mocked(getLiveFollowUpOwner).mockResolvedValue({
      operation_status: 'retired',
      admission_revision: 'previous-revision',
      rotation_enabled: true,
    });
    create.mockRejectedValueOnce(new Error('lost response'));
    status.mockResolvedValueOnce({
      request_bid: 'metadata-only',
      operation_status: 'issued',
      ownership_current: true,
      rotation_enabled: true,
    });
    await expect(
      admission.create('course', 'outline', target, current),
    ).rejects.toThrow('lost response');
    expect(create).toHaveBeenCalledTimes(1);
    expect(status).toHaveBeenCalledTimes(1);
    expect(status).toHaveBeenCalledWith(
      'course',
      'outline',
      create.mock.calls[0][2].request_bid,
      expect.objectContaining({
        operation: 'takeover',
        expected_admission_revision: 'previous-revision',
      }),
    );
  });

  it('creates once with no status, token cache, or caller-supplied ownership', async () => {
    const session = await admission.create(
      'course-1',
      'outline-1',
      { ...target, replace_session_bid: 'untrusted-owner' },
      current,
    );
    expect(session.ephemeral_token).toBe('auth_tokens/secret');
    expect(status).not.toHaveBeenCalled();
    expect(create).toHaveBeenCalledWith('course-1', 'outline-1', {
      ...target,
      operation: 'create',
      request_bid: expect.any(String),
    });
    expect(JSON.stringify(admission)).not.toMatch(/secret|prompt|history/);
  });

  it('looks up the original immutable target before replacing across courses', async () => {
    await admission.create('course-1', 'outline-1', target, current);
    status.mockResolvedValueOnce(statusResult());
    await admission.create(
      'course-2',
      'outline-2',
      { ...target, anchor_element_bid: 'anchor-2' },
      current,
    );
    expect(status).toHaveBeenCalledWith(
      'course-1',
      'outline-1',
      create.mock.calls[0][2].request_bid,
      target,
    );
    expect(create.mock.calls[1]).toEqual([
      'course-2',
      'outline-2',
      {
        ...target,
        anchor_element_bid: 'anchor-2',
        operation: 'create',
        request_bid: expect.any(String),
        replace_session_bid: 'session-1',
        expected_admission_revision: 'revision-1',
      },
    ]);
  });

  it('recovers a lost create response by metadata, never by re-minting its ID', async () => {
    create.mockRejectedValueOnce(new Error('lost response'));
    await expect(
      admission.create('course-1', 'outline-1', target, current),
    ).rejects.toThrow('lost response');
    const firstId = create.mock.calls[0][2].request_bid;
    status.mockResolvedValueOnce(statusResult());
    await admission.create('course-1', 'outline-1', target, current);
    expect(status.mock.calls[0][2]).toBe(firstId);
    expect(create.mock.calls[1][2].request_bid).not.toBe(firstId);
    expect(create.mock.calls[1][2].replace_session_bid).toBe('session-1');
  });

  it.each(['pending', 'rejected', 'issued'] as const)(
    'does not create after a blocked/non-owned status: %s',
    async operation_status => {
      await admission.create('course-1', 'outline-1', target, current);
      status.mockResolvedValueOnce(
        statusResult({
          operation_status,
          ownership_current: false,
          error_code: 'admission_unavailable',
          retry_after_ms: 800,
        }),
      );
      await expect(
        admission.create('course-1', 'outline-1', target, current),
      ).rejects.toHaveProperty(
        'reason',
        operation_status === 'pending'
          ? 'pending'
          : operation_status === 'rejected'
            ? 'admission_unavailable'
            : 'ownership_conflict',
      );
      expect(create).toHaveBeenCalledTimes(1);
    },
  );

  it('allows missing expired operation metadata to proceed through fresh server admission', async () => {
    await admission.create('course-1', 'outline-1', target, current);
    status.mockResolvedValueOnce(statusResult({ operation_status: 'missing' }));
    await admission.create('course-1', 'outline-1', target, current);
    expect(create.mock.calls[1][2]).not.toHaveProperty('replace_session_bid');
  });

  it('keeps the previous recovery identity after a definite pre-mint rejection', async () => {
    await admission.create('course-1', 'outline-1', target, current);
    const firstId = create.mock.calls[0][2].request_bid;
    status.mockResolvedValue(statusResult());
    create.mockImplementationOnce(async (_course, _outline, payload) => ({
      request_bid: payload.request_bid!,
      operation_status: 'rejected',
      error_code: 'capacity_exceeded',
      rotation_enabled: true,
      retry_after_ms: 2000,
      capacity_scopes: ['user_credentials', 'user_mint_rate'],
    }));
    await expect(
      admission.create('course-1', 'outline-1', target, current),
    ).rejects.toMatchObject({
      reason: 'capacity_exceeded',
      retryAfterMs: 2000,
      capacityScopes: ['user_credentials', 'user_mint_rate'],
    });
    await admission.create('course-1', 'outline-1', target, current);
    expect(status.mock.calls[1][2]).toBe(firstId);
  });

  it('applies clock correction to the next manual GPT start without replaying the offer', async () => {
    const clock = jest.spyOn(Date, 'now').mockReturnValue(1000);
    const serverTime = '2026-09-05T00:00:00Z';
    create.mockImplementationOnce(async (_course, _outline, payload) => ({
      request_bid: payload.request_bid!,
      operation_status: 'rejected',
      error_code: 'stale_request',
      rotation_enabled: false,
      server_time: serverTime,
    }));
    const start = (offer: string) =>
      admission.create(
        'course',
        'lesson',
        { ...target, webrtc_offer: offer },
        current,
      );
    await expect(start('initial')).rejects.toHaveProperty(
      'reason',
      'stale_request',
    );
    expect(create).toHaveBeenCalledTimes(1);

    clock.mockReturnValue(3500);
    create.mockResolvedValueOnce({
      session_bid: 'second',
      webrtc_answer: 'answer',
      expires_at: '',
      heartbeat_interval_ms: 3000,
    });
    await expect(start('fresh')).resolves.toHaveProperty(
      'session_bid',
      'second',
    );
    expect(
      create.mock.calls.map(([, , payload]) => payload.webrtc_offer),
    ).toEqual(['initial', 'fresh']);
    const corrected = create.mock.calls[1][2].request_bid!;
    expect(parseInt(corrected.replaceAll('-', '').slice(0, 12), 16)).toBe(
      Date.parse(serverTime) + 2500,
    );
    expect(status).not.toHaveBeenCalled();
  });

  it('corrects clock only once after a confirmed pre-mint stale request', async () => {
    jest.spyOn(Date, 'now').mockReturnValue(1000);
    create.mockImplementationOnce(async (_course, _outline, payload) => ({
      request_bid: payload.request_bid!,
      operation_status: 'rejected',
      error_code: 'stale_request',
      rotation_enabled: true,
      server_time: '2026-09-05T00:00:00Z',
    }));
    await admission.create('course-1', 'outline-1', target, current);
    expect(create).toHaveBeenCalledTimes(2);
    const corrected = create.mock.calls[1][2].request_bid!;
    expect(parseInt(corrected.replaceAll('-', '').slice(0, 12), 16)).toBe(
      Date.parse('2026-09-05T00:00:00Z'),
    );
    expect(status).not.toHaveBeenCalled();
  });

  it('does not loop on repeated stale rejection or correct other failures', async () => {
    create.mockImplementation(async (_course, _outline, payload) => ({
      request_bid: payload.request_bid!,
      operation_status: 'rejected',
      error_code: 'stale_request',
      rotation_enabled: true,
      server_time: '2026-09-05T00:00:00Z',
    }));
    await expect(
      admission.create('course-1', 'outline-1', target, current),
    ).rejects.toHaveProperty('reason', 'stale_request');
    expect(create).toHaveBeenCalledTimes(2);
  });

  it('does not expose metadata-only replay as a usable session', async () => {
    create.mockImplementationOnce(async (_course, _outline, payload) => ({
      request_bid: payload.request_bid!,
      operation_status: 'issued',
      rotation_enabled: true,
      ownership_current: true,
      session_bid: 'session-1',
      admission_revision: 'revision-1',
    }));
    await expect(
      admission.create('course-1', 'outline-1', target, current),
    ).rejects.toHaveProperty('reason', 'response_lost');
    expect(create).toHaveBeenCalledTimes(1);
    status.mockResolvedValueOnce(statusResult());
    await admission.create('course-1', 'outline-1', target, current);
    expect(create.mock.calls[1][2].replace_session_bid).toBe('session-1');
  });

  it('recovers the successor identity after a post-admission provider failure', async () => {
    await admission.create('course-1', 'outline-1', target, current);
    status.mockResolvedValueOnce(statusResult());
    create.mockImplementationOnce(async (_course, _outline, payload) => ({
      request_bid: payload.request_bid!,
      operation_status: 'failed',
      session_bid: 'session-2',
      admission_revision: 'revision-2',
      ownership_current: true,
      rotation_enabled: true,
    }));
    await expect(
      admission.create('course-1', 'outline-1', target, current),
    ).rejects.toHaveProperty('reason', 'response_lost');
    const failedId = create.mock.calls[1][2].request_bid!;
    status.mockResolvedValueOnce({
      ...statusResult(),
      request_bid: failedId,
      operation_status: 'failed',
      session_bid: 'session-2',
      admission_revision: 'revision-2',
    });
    await admission.create('course-1', 'outline-1', target, current);
    expect(status.mock.calls[1][2]).toBe(failedId);
    expect(create.mock.calls[2][2]).toMatchObject({
      replace_session_bid: 'session-2',
      expected_admission_revision: 'revision-2',
    });
  });

  it('cancels after status without minting or consuming a new identity', async () => {
    await admission.create('course-1', 'outline-1', target, current);
    let active = true;
    status.mockImplementationOnce(async () => {
      active = false;
      return statusResult();
    });
    await expect(
      admission.create('course-2', 'outline-2', target, () => active),
    ).rejects.toHaveProperty('name', 'AbortError');
    expect(create).toHaveBeenCalledTimes(1);
  });

  it('returns a late successful session for targeted controller cleanup only', async () => {
    let resolveFirst!: (value: ReturnType<typeof issued>) => void;
    create.mockImplementationOnce(
      () => new Promise(resolve => (resolveFirst = resolve)),
    );
    const first = admission.create('course-1', 'outline-1', target, current);
    await Promise.resolve();
    status.mockResolvedValueOnce(statusResult());
    const second = await admission.create(
      'course-2',
      'outline-2',
      target,
      current,
    );
    resolveFirst(issued(create.mock.calls[0][2].request_bid));
    await expect(first).resolves.toHaveProperty('session_bid', 'session-1');
    status.mockResolvedValueOnce({
      ...statusResult(),
      request_bid: second.request_bid!,
    });
    await admission.create('course-2', 'outline-2', target, current);
    expect(status.mock.calls[1][2]).toBe(second.request_bid);
  });

  it('lets known legacy sessions use the existing expiry guard without status calls', async () => {
    create.mockResolvedValueOnce(issued());
    await admission.create('course-1', 'outline-1', target, current);
    await admission.create('course-1', 'outline-1', target, current);
    expect(status).not.toHaveBeenCalled();
  });

  it('does not retain a definitively rejected legacy capacity request', async () => {
    create.mockRejectedValueOnce(
      Object.assign(new Error('capacity'), { code: 4018 }),
    );
    await expect(
      admission.create('course-1', 'outline-1', target, current),
    ).rejects.toHaveProperty('code', 4018);
    await admission.create('course-1', 'outline-1', target, current);
    expect(status).not.toHaveBeenCalled();
  });

  it('expires unknown metadata only after the complete operation retention', async () => {
    const now = jest.spyOn(performance, 'now').mockReturnValue(0);
    create.mockRejectedValueOnce(new Error('legacy response lost'));
    await expect(
      admission.create('course-1', 'outline-1', target, current),
    ).rejects.toThrow();
    now.mockReturnValue(20 * 60_000);
    await admission.create('course-1', 'outline-1', target, current);
    expect(status).not.toHaveBeenCalled();
  });
});
