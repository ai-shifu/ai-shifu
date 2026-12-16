import { TextEncoder, TextDecoder } from 'node:util';
import React from 'react';
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';

import {
  LiveFollowUpControlError,
  type GeminiLiveServerEvent,
} from '@/lib/live-voice-follow-up';

import {
  useLiveVoiceFollowUp,
  type LiveVoiceTranscript,
} from './use-live-voice-follow-up';

const mockTrackEvent = jest.fn();
const mockCreateSession = jest.fn();
const mockOperationStatus = jest.fn();
const mockOwner = jest.fn();
const mockHeartbeatSession = jest.fn();
const mockCommitTurn = jest.fn();
const mockFinalizeSession = jest.fn();
const mockEndSession = jest.fn();
const mockResolveWebSocketUrl = jest.fn();
const mockEncodeAudio = jest.fn();
const mockParseServerMessage = jest.fn();
const mockActivateAudio = jest.fn();
const mockRequestMicrophone = jest.fn();
const mockRequestExclusive = jest.fn();
const mockReleaseExclusive = jest.fn();
let mockReadiness = 'ready';
const mockRefreshReadiness = jest.fn();
jest.mock('./use-live-follow-up-readiness', () => ({
  useLiveFollowUpReadiness: () => ({
    readiness: mockReadiness,
    prepare: jest.fn(),
    refresh: mockRefreshReadiness,
  }),
}));

const mockAudio = {
  connectPeer: jest.fn(),
  setCallbacks: jest.fn(),
  clearPlayback: jest.fn(),
  enqueueOutput: jest.fn(),
  finishOutput: jest.fn(),
  setMuted: jest.fn(),
  setPeerOutputMuted: jest.fn(),
  setAuthorizationDeadline: jest.fn(),
  attachMicrophone: jest.fn(),
  stopMicrophone: jest.fn(),
  interruptPlayback: jest.fn().mockResolvedValue(undefined),
  pauseOutput: jest.fn().mockResolvedValue(undefined),
  resumeOutput: jest.fn().mockResolvedValue(undefined),
  stop: jest.fn().mockResolvedValue(undefined),
};

jest.mock('@/hooks/use-tracking', () => ({
  useTracking: () => ({ trackEvent: mockTrackEvent }),
}));

jest.mock('@/hooks/use-exclusive-audio', () => ({
  __esModule: true,
  default: () => ({
    requestExclusive: mockRequestExclusive,
    releaseExclusive: mockReleaseExclusive,
  }),
}));

jest.mock('./live-voice-follow-up-audio', () => ({
  LiveVoiceAudioUnavailableError: class extends Error {},
  LiveVoiceFollowUpAudio: {
    activate: (...args: unknown[]) => mockActivateAudio(...args),
    requestMicrophone: (...args: unknown[]) => mockRequestMicrophone(...args),
  },
}));

jest.mock('@/lib/request', () => ({ __esModule: true, default: jest.fn() }));

const mockNeedsGptRestart = jest.fn((text: string) =>
  jest.requireActual('./gpt-live-connection').needsGptRestart(text),
);
jest.mock('./gpt-live-connection', () => {
  const actual = jest.requireActual('./gpt-live-connection');
  return {
    ...actual,
    needsGptRestart: (text: string) => mockNeedsGptRestart(text),
  };
});

jest.mock('@/lib/live-voice-follow-up', () => ({
  LIVE_FOLLOW_UP_CAPACITY_ERROR_CODE: 4018,
  LiveFollowUpControlError: jest.requireActual('@/lib/live-voice-follow-up')
    .LiveFollowUpControlError,
  createLiveFollowUpSession: (...args: unknown[]) => mockCreateSession(...args),
  getLiveFollowUpOwner: () => mockOwner(),
  getLiveFollowUpOperationStatus: (...args: unknown[]) =>
    mockOperationStatus(...args),
  heartbeatLiveFollowUpSession: (...args: unknown[]) =>
    mockHeartbeatSession(...args),
  commitLiveFollowUpTurn: (...args: unknown[]) => mockCommitTurn(...args),
  finalizeLiveFollowUpSession: (...args: unknown[]) =>
    mockFinalizeSession(...args),
  endLiveFollowUpSession: (...args: unknown[]) => mockEndSession(...args),
  resolveGeminiLiveWebSocketUrl: (...args: unknown[]) =>
    mockResolveWebSocketUrl(...args),
  encodeGeminiLiveAudioMessage: (...args: unknown[]) =>
    mockEncodeAudio(...args),
  parseGeminiLiveServerMessage: (...args: unknown[]) =>
    mockParseServerMessage(...args),
  mergeLiveTranscript: (current: string, incoming: string) =>
    incoming.startsWith(current) ? incoming : current + incoming,
}));

class MockWebSocket {
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  static readonly CLOSING = 2;
  static readonly CLOSED = 3;

  readonly url: string;
  binaryType: BinaryType = 'blob';
  bufferedAmount = 0;
  readyState = MockWebSocket.CONNECTING;
  onopen: (() => void) | null = null;
  onmessage: ((event: MessageEvent) => void) | null = null;
  onerror: (() => void) | null = null;
  onclose: ((event: CloseEvent) => void) | null = null;
  send = jest.fn();

  constructor(url: string) {
    this.url = url;
    mockSockets.push(this);
  }

  close = jest.fn(() => {
    this.readyState = MockWebSocket.CLOSED;
  });

  open() {
    this.readyState = MockWebSocket.OPEN;
    this.onopen?.();
  }

  message(message: GeminiLiveServerEvent) {
    mockParseServerMessage.mockReturnValueOnce(message);
    this.onmessage?.(new MessageEvent('message', { data: '{}' }));
  }

  binaryMessage(message: GeminiLiveServerEvent) {
    mockParseServerMessage.mockReturnValueOnce(message);
    const data = new Uint8Array([123, 125]).buffer;
    this.onmessage?.(new MessageEvent('message', { data }));
    return data;
  }

  fail() {
    this.onerror?.();
  }

  serverClose(code = 1006) {
    this.readyState = MockWebSocket.CLOSED;
    this.onclose?.(new CloseEvent('close', { code }));
  }
}

const mockSockets: MockWebSocket[] = [];

const serverEvent = (
  overrides: Partial<GeminiLiveServerEvent> = {},
): GeminiLiveServerEvent => ({
  setupComplete: false,
  audioChunks: [],
  interimInputTranscripts: [],
  inputTranscripts: [],
  outputTranscripts: [],
  interrupted: false,
  turnComplete: false,
  generationComplete: false,
  usageMetadata: null,
  resumptionHandle: null,
  resumable: null,
  goAway: false,
  upstreamError: false,
  ...overrides,
});

const sessionResponse = (expiresAtMs = Date.now() + 15 * 60 * 1000) => ({
  session_bid: 'session-1',
  ephemeral_token: 'auth_tokens/browser-only',
  websocket_url:
    'wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContentConstrained',
  setup: {
    setup: {
      model: 'models/gemini-3.8-live',
      generationConfig: { responseModalities: ['AUDIO'] },
      sessionResumption: {},
      historyConfig: { initialHistoryInClientContent: true },
    },
  },
  history: {
    clientContent: {
      turns: [{ role: 'user', parts: [{ text: 'Earlier question' }] }],
      turnComplete: true as const,
    },
  },
  expires_at: new Date(expiresAtMs).toISOString(),
  new_session_expires_at: new Date(Date.now() + 30_000).toISOString(),
  heartbeat_interval_ms: 15_000,
});

const mockControlledAdmission = () => {
  mockCreateSession.mockImplementation((_shifu, _outline, request) => {
    const index = mockCreateSession.mock.calls.length;
    return Promise.resolve({
      ...sessionResponse(),
      session_bid: `session-${index}`,
      request_bid: request.request_bid,
      admission_revision: `revision-${index}`,
      rotation_enabled: true,
      operation_status: 'issued',
    });
  });
  mockOperationStatus.mockImplementation((_shifu, _outline, requestBid) => {
    const index =
      mockCreateSession.mock.calls.findIndex(
        ([, , request]) => request.request_bid === requestBid,
      ) + 1;
    return Promise.resolve({
      request_bid: requestBid,
      operation_status: 'issued',
      rotation_enabled: true,
      session_bid: `session-${index}`,
      admission_revision: `revision-${index}`,
      ownership_current: true,
    });
  });
};

const createDeferred = <T,>() => {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((nextResolve, nextReject) => {
    resolve = nextResolve;
    reject = nextReject;
  });
  return { promise, reject, resolve };
};

const Harness = ({
  shifuBid = 'course-1',
  outlineBid = 'lesson-1',
  anchorElementBid = 'element-1',
  previewMode = false,
  learningMode = 'read',
  sessionScope = learningMode,
  onTurnCommitted,
  onTextResult,
  question = 'Typed question',
}: {
  question?: string;
  shifuBid?: string;
  outlineBid?: string;
  anchorElementBid?: string;
  previewMode?: boolean;
  learningMode?: 'read' | 'listen';
  sessionScope?: 'read' | 'listen' | 'classroom';
  onTurnCommitted?: Parameters<
    typeof useLiveVoiceFollowUp
  >[0]['onTurnCommitted'];
  onTextResult?: (sent: boolean) => void;
}) => {
  const [transcripts, setTranscripts] = React.useState<LiveVoiceTranscript[]>(
    [],
  );
  React.useEffect(() => setTranscripts([]), [outlineBid, sessionScope]);
  const controller = useLiveVoiceFollowUp({
    shifuBid,
    outlineBid,
    previewMode,
    learningMode,
    sessionScope,
    onTurnCommitted,
    onTranscript: update =>
      setTranscripts(previous =>
        [
          ...previous.filter(
            item =>
              item.turnIndex !== update.turnIndex || item.role !== update.role,
          ),
          {
            role: update.role,
            turnIndex: update.turnIndex,
            text: update.text,
            final: update.final,
          },
        ].sort(
          (a, b) => a.turnIndex - b.turnIndex || (a.role === 'user' ? -1 : 1),
        ),
      ),
  });
  return (
    <div>
      <button
        type='button'
        onClick={() =>
          controller.startMicrophone({
            anchorElementBid,
            surface: previewMode ? 'teacher_preview' : 'read_content',
          })
        }
      >
        microphone
      </button>
      <button
        type='button'
        onClick={() => controller.stopMicrophone()}
      >
        edit
      </button>
      <button
        type='button'
        onClick={() => {
          void controller
            .sendText(
              {
                anchorElementBid,
                surface: previewMode ? 'teacher_preview' : 'read_content',
              },
              question,
              'keyboard',
            )
            .then(sent => onTextResult?.(sent));
        }}
      >
        text
      </button>
      <button
        type='button'
        onClick={() => {
          void controller
            .sendText(
              {
                anchorElementBid,
                surface: previewMode ? 'teacher_preview' : 'read_content',
              },
              'Next question',
              'button',
            )
            .then(sent => onTextResult?.(sent));
        }}
      >
        interrupt-text
      </button>
      <button
        type='button'
        onClick={() =>
          controller.start({
            anchorElementBid,
            surface: previewMode ? 'teacher_preview' : 'read_content',
          })
        }
      >
        start
      </button>
      <button
        type='button'
        onClick={() =>
          controller.start({
            anchorElementBid: '  ',
            surface: 'read_content',
          })
        }
      >
        start-invalid
      </button>
      <button
        type='button'
        onClick={controller.retry}
      >
        retry
      </button>
      <button
        type='button'
        onClick={controller.toggleMuted}
      >
        mute
      </button>
      <button
        type='button'
        onClick={controller.end}
      >
        end
      </button>
      <button
        type='button'
        onClick={controller.close}
      >
        close
      </button>
      <span data-testid='state'>{controller.state}</span>
      <button
        type='button'
        onClick={() => controller.pause()}
      >
        pause
      </button>
      <span data-testid='paused'>{String(controller.paused)}</span>
      <span data-testid='open'>{String(controller.open)}</span>
      <span data-testid='warning'>{String(controller.warning)}</span>
      <span data-testid='muted'>{String(controller.muted)}</span>
      <span data-testid='input-active'>{String(controller.inputActive)}</span>
      <span data-testid='microphone-pending'>
        {String(controller.microphonePending)}
      </span>
      <span data-testid='error'>{controller.errorCode || ''}</span>
      <span data-testid='diagnostic'>
        {controller.errorDiagnostic
          ? JSON.stringify(controller.errorDiagnostic)
          : ''}
      </span>
      <span data-testid='microphone-error'>
        {controller.microphoneError || ''}
      </span>
      <span data-testid='text-pending'>{String(controller.textPending)}</span>
      <span data-testid='end-reason'>{controller.endReason || ''}</span>
      <span data-testid='retryable'>{String(controller.retryable)}</span>
      <span data-testid='retry-at'>{String(controller.retryAvailableAt)}</span>
      <span data-testid='transcripts'>{JSON.stringify(transcripts)}</span>
    </div>
  );
};

const startAndOpen = async () => {
  fireEvent.click(screen.getByRole('button', { name: 'start' }));
  await waitFor(() => expect(mockSockets).toHaveLength(1));
  act(() => mockSockets[0].open());
};

const makeReady = async (socket = mockSockets.at(-1)!) => {
  act(() => socket.message(serverEvent({ setupComplete: true })));
  await waitFor(() =>
    expect(screen.getByTestId('state')).toHaveTextContent('listening'),
  );
};

describe('useLiveVoiceFollowUp browser-direct transport', () => {
  afterEach(() => jest.restoreAllMocks());

  const enableTakeover = () => {
    mockControlledAdmission();
    mockOwner.mockImplementation(async () => ({
      operation_status: 'issued',
      admission_revision: `revision-${mockCreateSession.mock.calls.length}`,
      rotation_enabled: true,
    }));
    mockCreateSession.mockImplementation(
      async (_course, _outline, payload) => ({
        ...sessionResponse(),
        session_bid: `session-${mockCreateSession.mock.calls.length}`,
        admission_revision: `revision-${mockCreateSession.mock.calls.length}`,
        request_bid: payload.request_bid,
        rotation_enabled: true,
        ownership_timeout_ms: 10_000,
        heartbeat_interval_ms: 3_000,
      }),
    );
  };

  it('starts a fresh page via owner discovery without microphone permission for keyboard', async () => {
    enableTakeover();
    render(<Harness />);
    expect(mockOwner).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'text' }));
    await waitFor(() => expect(mockSockets).toHaveLength(1));
    expect(mockCreateSession.mock.calls[0][2]).toMatchObject({
      operation: 'takeover',
      expected_admission_revision: 'revision-0',
    });
    expect(mockRequestMicrophone).not.toHaveBeenCalled();
    act(() => mockSockets[0].open());
    await makeReady();
    expect(mockSockets[0].send).toHaveBeenCalledWith(
      JSON.stringify({ realtimeInput: { text: 'Typed question' } }),
    );
    expect(mockTrackEvent).toHaveBeenCalledWith(
      'learner_voice_follow_up_result',
      {
        shifu_bid: 'course-1',
        outline_bid: 'lesson-1',
        learning_mode: 'read',
        surface: 'read_content',
        connection_reason: 'takeover',
        outcome: 'success',
        error_code: 'none',
      },
    );
  });

  it('keeps healthy heartbeats alive beyond setup and successful resumption deadlines', async () => {
    jest.useFakeTimers();
    enableTakeover();
    render(<Harness />);
    fireEvent.click(screen.getByRole('button', { name: 'microphone' }));
    await act(async () => {});
    act(() => mockSockets[0].open());
    await makeReady();
    for (let step = 0; step < 20; step++) {
      await act(async () => jest.advanceTimersByTime(3_000));
      expect(screen.getByTestId('state')).toHaveTextContent('listening');
    }
    act(() =>
      mockSockets[0].message(
        serverEvent({
          resumptionHandle: 'test-resumption-handle',
          resumable: true,
        }),
      ),
    );
    act(() => mockSockets[0].serverClose(1006));
    expect(mockSockets).toHaveLength(2);
    act(() => mockSockets[1].open());
    await makeReady();
    for (let step = 0; step < 20; step++) {
      await act(async () => jest.advanceTimersByTime(3_000));
      expect(screen.getByTestId('state')).toHaveTextContent('listening');
    }
    expect(screen.getByTestId('error')).toBeEmptyDOMElement();
    expect(mockCreateSession).toHaveBeenCalledTimes(1);
    expect(mockEndSession).not.toHaveBeenCalled();
    expect(
      mockTrackEvent.mock.calls.filter(
        ([event]) => event === 'learner_voice_follow_up_result',
      ),
    ).toHaveLength(1);
    expect(
      mockTrackEvent.mock.calls.filter(
        ([event]) => event === 'learner_voice_follow_up_session_end',
      ),
    ).toHaveLength(0);
  });

  it('still times out missing Gemini setup despite successful ownership heartbeats', async () => {
    jest.useFakeTimers();
    enableTakeover();
    render(<Harness />);
    fireEvent.click(screen.getByRole('button', { name: 'microphone' }));
    await act(async () => {});
    act(() => mockSockets[0].open());
    for (let step = 0; step < 6; step++) {
      await act(async () => jest.advanceTimersByTime(3_000));
      expect(screen.getByTestId('state')).toHaveTextContent('connecting');
    }
    await act(async () => jest.advanceTimersByTime(2_000));
    expect(screen.getByTestId('state')).toHaveTextContent('ended');
    expect(screen.getByTestId('error')).not.toBeEmptyDOMElement();
    expect(mockCreateSession).toHaveBeenCalledTimes(1);
  });

  it('renews one lost active connection without another permission request or repeated renewal', async () => {
    enableTakeover();
    render(<Harness />);
    fireEvent.click(screen.getByRole('button', { name: 'microphone' }));
    await waitFor(() => expect(mockSockets).toHaveLength(1));
    act(() => mockSockets[0].open());
    await makeReady();
    act(() => mockSockets[0].onclose?.({ code: 1006 } as CloseEvent));
    await waitFor(() => expect(mockSockets).toHaveLength(2));
    act(() => mockSockets[1].open());
    await makeReady();
    expect(mockRequestMicrophone).toHaveBeenCalledTimes(1);
    expect(mockTrackEvent).toHaveBeenCalledWith(
      'learner_voice_follow_up_renewal_attempt',
      {
        shifu_bid: 'course-1',
        outline_bid: 'lesson-1',
        learning_mode: 'read',
        surface: 'read_content',
        connection_reason: 'connection_lost',
      },
    );
    act(() => mockSockets[1].onclose?.({ code: 1006 } as CloseEvent));
    await waitFor(() =>
      expect(screen.getByTestId('state')).toHaveTextContent('ended'),
    );
    expect(mockCreateSession).toHaveBeenCalledTimes(2);
    expect(screen.getByTestId('diagnostic')).toHaveTextContent(
      '"websocketCloseCode":1006',
    );
    const staleClose = mockSockets[1].onclose;
    fireEvent.click(screen.getByRole('button', { name: 'retry' }));
    await waitFor(() => expect(mockSockets).toHaveLength(3));
    expect(screen.getByTestId('diagnostic')).toBeEmptyDOMElement();
    act(() => staleClose?.({ code: 1008 } as CloseEvent));
    expect(screen.getByTestId('diagnostic')).toBeEmptyDOMElement();
    expect(screen.getByTestId('state')).toHaveTextContent('connecting');
  });

  it('retains a paused owner beyond its authorization window and revalidates before input', async () => {
    jest.useFakeTimers();
    enableTakeover();
    render(<Harness />);
    fireEvent.click(screen.getByRole('button', { name: 'microphone' }));
    await act(async () => {});
    act(() => mockSockets[0].open());
    await makeReady();
    fireEvent.click(screen.getByRole('button', { name: 'pause' }));
    await act(async () => jest.advanceTimersByTime(60_000));
    expect(mockEndSession).not.toHaveBeenCalled();
    expect(mockCreateSession).toHaveBeenCalledTimes(1);
    expect(mockAudio.setAuthorizationDeadline).toHaveBeenLastCalledWith(0);
    const validation = createDeferred<object>();
    mockHeartbeatSession.mockReturnValueOnce(validation.promise);
    mockSockets[0].send.mockClear();
    fireEvent.click(screen.getByRole('button', { name: 'text' }));
    await act(async () => {});
    expect(mockSockets[0].send).not.toHaveBeenCalled();
    await act(async () => validation.resolve({}));
    expect(mockSockets[0].send).toHaveBeenCalled();
    expect(mockCreateSession).toHaveBeenCalledTimes(1);
    expect(mockEndSession).not.toHaveBeenCalled();
    expect(mockTrackEvent).toHaveBeenCalledWith(
      'learner_voice_follow_up_resume',
      expect.any(Object),
    );
  });

  it('ownership loss stops media without surfacing a retry control or automatically taking back', async () => {
    jest.useFakeTimers();
    enableTakeover();
    render(<Harness />);
    fireEvent.click(screen.getByRole('button', { name: 'microphone' }));
    await act(async () => {});
    act(() => mockSockets[0].open());
    await makeReady();
    mockHeartbeatSession.mockRejectedValue(
      new LiveFollowUpControlError('ownership_conflict'),
    );
    await act(async () => jest.advanceTimersByTime(3_000));
    expect(screen.getByTestId('state')).toHaveTextContent('ended');
    expect(screen.getByTestId('end-reason')).toHaveTextContent('replaced');
    expect(mockAudio.stop).toHaveBeenCalled();
    expect(mockCreateSession).toHaveBeenCalledTimes(1);
  });

  it.each(['rejected', 'expired'] as const)(
    'preserves the admission reason when ownership authorization is %s',
    async failure => {
      jest.useFakeTimers();
      enableTakeover();
      render(<Harness />);
      fireEvent.click(screen.getByRole('button', { name: 'microphone' }));
      await act(async () => {});
      act(() => mockSockets[0].open());
      await makeReady();
      if (failure === 'rejected') {
        mockHeartbeatSession.mockRejectedValue(
          new LiveFollowUpControlError('admission_unavailable'),
        );
      } else {
        mockHeartbeatSession.mockReturnValue(new Promise(() => {}));
      }
      await act(async () => jest.advanceTimersByTime(10_000));
      expect(screen.getByTestId('error')).toHaveTextContent('server_error');
      expect(screen.getByTestId('diagnostic')).toHaveTextContent(
        JSON.stringify({
          stage: 'heartbeat',
          reason: 'admission_unavailable',
        }),
      );
      expect(mockAudio.stop).toHaveBeenCalled();
      expect(mockCreateSession).toHaveBeenCalledTimes(1);
    },
  );

  it.each([false, true])(
    'renews an expired owner without reclaiming a newer revision (%s)',
    async replaced => {
      jest.useFakeTimers();
      enableTakeover();
      const response = createDeferred<any>();
      mockCreateSession.mockReturnValueOnce(response.promise);
      render(<Harness />);
      fireEvent.click(screen.getByRole('button', { name: 'microphone' }));
      await act(async () => {});
      await act(async () => jest.advanceTimersByTime(4_000));
      await act(async () =>
        response.resolve({
          ...sessionResponse(Date.now() + 16_000),
          session_bid: 'session-1',
          admission_revision: 'revision-1',
          request_bid: mockCreateSession.mock.calls[0][2].request_bid,
          rotation_enabled: true,
          expires_in_ms: 19_000,
          ownership_timeout_ms: 10_000,
          heartbeat_interval_ms: 3_000,
        }),
      );
      act(() => mockSockets[0].open());
      await makeReady();
      for (let step = 0; step < 5; step++) {
        await act(async () => jest.advanceTimersByTime(3_000));
      }
      // True expiry falls between conservative t=19s and receipt t=23s.
      mockHeartbeatSession.mockRejectedValueOnce(
        new LiveFollowUpControlError('ownership_conflict'),
      );
      if (replaced)
        mockOwner.mockResolvedValue({
          operation_status: 'issued',
          admission_revision: 'another-owner',
          rotation_enabled: true,
        });
      // Heartbeat at t=22s rejects before the local receipt deadline.
      await act(async () => jest.advanceTimersByTime(3_000));
      expect(mockCreateSession).toHaveBeenCalledTimes(replaced ? 1 : 2);
      expect(mockRequestMicrophone).toHaveBeenCalledTimes(1);
      if (!replaced) {
        act(() => mockSockets[1].open());
        await makeReady();
        expect(screen.getByTestId('error')).toBeEmptyDOMElement();
      }
    },
  );

  it.each([-1_200_000, -60_000, 60_000, 1_200_000])(
    'uses server-relative expiry despite initial skew %s and later clock changes',
    async skew => {
      jest.useFakeTimers();
      const serverNow = Date.now();
      jest.setSystemTime(serverNow + skew);
      mockCreateSession.mockResolvedValueOnce({
        ...sessionResponse(serverNow + 1000),
        expires_in_ms: 1000,
      });
      render(<Harness />);
      await startAndOpen();
      await makeReady();
      expect(screen.getByTestId('error')).toBeEmptyDOMElement();
      act(() => jest.setSystemTime(Date.now() - skew * 4));
      await act(async () => jest.advanceTimersByTime(999));
      expect(screen.getByTestId('state')).toHaveTextContent('listening');
      await act(async () => jest.advanceTimersByTime(2));
      expect(screen.getByTestId('state')).toHaveTextContent('ended');
      expect(screen.getByTestId('error')).toBeEmptyDOMElement();
      mockCreateSession.mockResolvedValueOnce({
        ...sessionResponse(serverNow + 901_000),
        expires_in_ms: 900_000,
      });
      await act(async () =>
        fireEvent.click(screen.getByRole('button', { name: 'microphone' })),
      );
      expect(mockCreateSession).toHaveBeenCalledTimes(2);
      expect(mockRequestMicrophone).toHaveBeenCalledTimes(1);
    },
  );

  it.each(['close', 'error', 'goAway', 'heartbeat', 'upstream'])(
    'handles delayed session responses on %s without expired resumption or early admission',
    async terminal => {
      jest.useFakeTimers();
      const response = createDeferred<
        ReturnType<typeof sessionResponse> & { expires_in_ms: number }
      >();
      mockCreateSession.mockReturnValueOnce(response.promise);
      render(<Harness />);
      fireEvent.click(screen.getByRole('button', { name: 'microphone' }));
      await act(async () => jest.advanceTimersByTime(4_000));
      await act(async () =>
        response.resolve({
          ...sessionResponse(Date.now() + 16_000),
          // Sampled by the server at t=2s, delivered at t=4s: true expiry t=20s.
          expires_in_ms: 18_000,
          heartbeat_interval_ms: 16_000,
        }),
      );
      act(() => mockSockets[0].open());
      await makeReady();
      act(() =>
        mockSockets[0].message(
          serverEvent({
            resumptionHandle: 'possibly-expired',
            resumable: true,
          }),
        ),
      );
      // Earliest possible expiry t=18s, receipt upper bound t=22s.
      if (terminal === 'heartbeat')
        mockHeartbeatSession.mockRejectedValueOnce(
          new Error('expired binding'),
        );
      await act(async () => jest.advanceTimersByTime(16_000));
      if (terminal === 'close') act(() => mockSockets[0].serverClose());
      else if (terminal === 'error') act(() => mockSockets[0].fail());
      else if (terminal === 'goAway')
        act(() => mockSockets[0].message(serverEvent({ goAway: true })));
      else if (terminal === 'upstream')
        act(() => mockSockets[0].message(serverEvent({ upstreamError: true })));
      expect(screen.getByTestId('error')).toBeEmptyDOMElement();
      expect(screen.getByTestId('microphone-pending')).toHaveTextContent(
        'true',
      );
      expect(mockAudio.setMuted).toHaveBeenLastCalledWith(true);
      expect(mockSockets).toHaveLength(1);
      expect(mockCreateSession).toHaveBeenCalledTimes(1);
      act(() =>
        mockActivateAudio.mock.calls[0][0].onInputFrame(
          new Int16Array(640).fill(1500).buffer,
        ),
      );
      expect(screen.getByTestId('input-active')).toHaveTextContent('false');
      await act(async () => jest.advanceTimersByTime(1_999));
      expect(mockCreateSession).toHaveBeenCalledTimes(1);
      await act(async () => jest.advanceTimersByTime(2));
      expect(mockCreateSession).toHaveBeenCalledTimes(2);
      expect(mockSockets).toHaveLength(2);
      expect(mockActivateAudio).toHaveBeenCalledTimes(1);
      expect(mockRequestMicrophone).toHaveBeenCalledTimes(1);
      act(() => mockSockets[1].open());
      await makeReady(mockSockets[1]);
      expect(screen.getByTestId('error')).toBeEmptyDOMElement();
      expect(screen.getByTestId('microphone-pending')).toHaveTextContent(
        'false',
      );
      expect(mockTrackEvent).toHaveBeenCalledWith(
        'learner_voice_follow_up_session_end',
        expect.objectContaining({ end_reason: 'timeout' }),
      );
      expect(mockTrackEvent).not.toHaveBeenCalledWith(
        'learner_voice_follow_up_result',
        expect.objectContaining({ outcome: 'failed' }),
      );
      expect(
        mockTrackEvent.mock.calls.filter(
          ([name]) => name === 'learner_voice_follow_up_renewal_attempt',
        ),
      ).toHaveLength(1);
    },
  );

  it('does not clear the credential cooldown when the device clock jumps forward', async () => {
    jest.useFakeTimers();
    mockCreateSession.mockResolvedValueOnce({
      ...sessionResponse(),
      expires_in_ms: 1000,
    });
    render(<Harness />);
    await startAndOpen();
    await makeReady();
    fireEvent.click(screen.getByRole('button', { name: 'end' }));
    act(() => jest.setSystemTime(Date.now() + 3_600_000));
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'microphone' })),
    );
    expect(mockCreateSession).toHaveBeenCalledTimes(1);
    expect(mockRequestMicrophone).not.toHaveBeenCalled();
    await act(async () => jest.advanceTimersByTime(1001));
    mockCreateSession.mockResolvedValueOnce({
      ...sessionResponse(),
      expires_in_ms: 900_000,
    });
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'microphone' })),
    );
    expect(mockCreateSession).toHaveBeenCalledTimes(2);
    expect(mockRequestMicrophone).toHaveBeenCalledTimes(1);
  });

  it.each([-1, Number.NaN, Number.POSITIVE_INFINITY, 900_001, '1000'])(
    'rejects an invalid server-relative lifetime %s',
    async lifetime => {
      mockCreateSession.mockResolvedValueOnce({
        ...sessionResponse(),
        expires_in_ms: lifetime,
      });
      render(<Harness />);
      await startAndOpen();
      act(() => mockSockets[0].message(serverEvent({ setupComplete: true })));
      expect(screen.getByTestId('state')).toHaveTextContent('ended');
      expect(screen.getByTestId('error')).toHaveTextContent('server_error');
    },
  );
  it.each(['checking', 'warming', 'unavailable'])(
    'rejects input before readiness (%s) without media or analytics',
    async readiness => {
      mockReadiness = readiness;
      const onTextResult = jest.fn();
      const { rerender } = render(<Harness onTextResult={onTextResult} />);
      fireEvent.click(screen.getByRole('button', { name: 'microphone' }));
      fireEvent.click(screen.getByRole('button', { name: 'text' }));
      await act(async () => {});
      expect(onTextResult).toHaveBeenCalledWith(false);
      expect(mockActivateAudio).not.toHaveBeenCalled();
      expect(mockRequestMicrophone).not.toHaveBeenCalled();
      expect(mockCreateSession).not.toHaveBeenCalled();
      expect(mockTrackEvent).not.toHaveBeenCalled();
      mockReadiness = 'ready';
      rerender(<Harness onTextResult={onTextResult} />);
      expect(mockCreateSession).not.toHaveBeenCalled();
      fireEvent.click(screen.getByRole('button', { name: 'text' }));
      expect(mockActivateAudio).toHaveBeenCalledTimes(1);
      await act(async () => {});
      expect(mockCreateSession).toHaveBeenCalledTimes(1);
      expect(mockRequestMicrophone).not.toHaveBeenCalled();
    },
  );
  it('shares one provisioning and first socket setup deadline', async () => {
    jest.useFakeTimers();
    const provisioned = createDeferred<ReturnType<typeof sessionResponse>>();
    const onTextResult = jest.fn();
    mockCreateSession.mockReturnValueOnce(provisioned.promise);
    render(<Harness onTextResult={onTextResult} />);
    fireEvent.click(screen.getByRole('button', { name: 'text' }));
    expect(mockActivateAudio).toHaveBeenCalledTimes(1);
    await act(async () => jest.advanceTimersByTime(19_000));
    await act(async () => provisioned.resolve(sessionResponse()));
    expect(mockSockets).toHaveLength(1);
    act(() => mockSockets[0].open());
    await act(async () => jest.advanceTimersByTime(1_000));
    expect(screen.getByTestId('state')).toHaveTextContent('ended');
    expect(screen.getByTestId('error')).toHaveTextContent('network_error');
    expect(onTextResult).toHaveBeenCalledWith(false);
    expect(mockSockets[0].send).not.toHaveBeenCalledWith(
      JSON.stringify({ realtimeInput: { text: 'Typed question' } }),
    );
    expect(mockTrackEvent).toHaveBeenCalledWith(
      'learner_voice_follow_up_result',
      {
        connection_reason: 'user_start',
        shifu_bid: 'course-1',
        outline_bid: 'lesson-1',
        learning_mode: 'read',
        surface: 'read_content',
        outcome: 'failed',
        error_code: 'network_error',
      },
    );
    expect(mockTrackEvent).not.toHaveBeenCalledWith(
      'learner_voice_follow_up_session_end',
      expect.anything(),
    );
  });

  it('uses monotonic time for the combined setup budget across wall-clock changes', async () => {
    jest.useFakeTimers();
    const provisioned = createDeferred<ReturnType<typeof sessionResponse>>();
    mockCreateSession.mockReturnValueOnce(provisioned.promise);
    render(<Harness />);
    fireEvent.click(screen.getByRole('button', { name: 'start' }));
    await act(async () => jest.advanceTimersByTime(19_000));
    act(() => jest.setSystemTime(Date.now() - 60_000));
    await act(async () => provisioned.resolve(sessionResponse()));
    act(() => mockSockets[0].open());
    await act(async () => jest.advanceTimersByTime(1_000));
    expect(screen.getByTestId('state')).toHaveTextContent('ended');
    expect(mockSockets[0].close).toHaveBeenCalledTimes(1);
  });

  it.each([
    ['capacity_exceeded', 'capacity_exceeded'],
    ['ownership_conflict', 'session_create_failed'],
    ['stale_request', 'session_create_failed'],
    ['operation_conflict', 'session_create_failed'],
    ['admission_unavailable', 'server_error'],
    ['pending', 'network_error'],
    ['response_lost', 'network_error'],
  ] as const)(
    'maps controlled admission %s without exposing provider data',
    async (reason, errorCode) => {
      jest.useFakeTimers();
      const requestedAt = Date.now();
      const onTextResult = jest.fn();
      mockCreateSession.mockRejectedValueOnce(
        new LiveFollowUpControlError(reason, 2_000, ['user_credentials']),
      );
      render(<Harness onTextResult={onTextResult} />);
      await act(async () =>
        fireEvent.click(screen.getByRole('button', { name: 'text' })),
      );
      expect(screen.getByTestId('error')).toHaveTextContent(errorCode);
      expect(screen.getByTestId('diagnostic')).toHaveTextContent(
        JSON.stringify({
          stage: 'session_create',
          capacityScopes:
            reason === 'capacity_exceeded' ? ['user_credentials'] : undefined,
          reason,
        }),
      );
      expect(screen.getByTestId('retry-at')).toHaveTextContent(
        String(requestedAt + 2_000),
      );
      expect(screen.getByTestId('retryable')).toHaveTextContent('false');
      expect(onTextResult).toHaveBeenCalledWith(false);
      fireEvent.click(screen.getByRole('button', { name: 'retry' }));
      expect(mockCreateSession).toHaveBeenCalledTimes(1);
      await act(async () => jest.advanceTimersByTime(2_000));
      expect(screen.getByTestId('retryable')).toHaveTextContent('true');
      expect(mockCreateSession).toHaveBeenCalledTimes(1);
      expect(mockTrackEvent.mock.calls).toEqual([
        [
          'learner_voice_follow_up_text_submit',
          {
            shifu_bid: 'course-1',
            outline_bid: 'lesson-1',
            learning_mode: 'read',
            surface: 'read_content',
            submission_method: 'keyboard',
            interrupted: false,
          },
        ],
        [
          'learner_voice_follow_up_attempt',
          {
            connection_reason: 'user_start',
            shifu_bid: 'course-1',
            outline_bid: 'lesson-1',
            learning_mode: 'read',
            surface: 'read_content',
          },
        ],
        [
          'learner_voice_follow_up_result',
          {
            connection_reason: 'user_start',
            shifu_bid: 'course-1',
            outline_bid: 'lesson-1',
            learning_mode: 'read',
            surface: 'read_content',
            outcome: 'failed',
            error_code: errorCode,
          },
        ],
      ]);
    },
  );

  it.each([Infinity, NaN, -1, 0, 600_000])(
    'bounds an admission retry hint (%s)',
    async retryAfterMs => {
      jest.useFakeTimers();
      const requestedAt = Date.now();
      mockCreateSession.mockRejectedValueOnce(
        new LiveFollowUpControlError('capacity_exceeded', retryAfterMs),
      );
      render(<Harness />);
      await act(async () =>
        fireEvent.click(screen.getByRole('button', { name: 'text' })),
      );
      expect(screen.getByTestId('retry-at')).toHaveTextContent(
        retryAfterMs === 600_000 ? String(requestedAt + 60_000) : 'null',
      );
      expect(screen.getByTestId('error')).toHaveTextContent(
        'capacity_exceeded',
      );
    },
  );

  it('replaces an explicitly ended controlled session without waiting for token expiry', async () => {
    mockControlledAdmission();
    render(<Harness />);
    await startAndOpen();
    await makeReady();
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'end' })),
    );
    expect(screen.getByTestId('retry-at')).toHaveTextContent('null');
    expect(mockCreateSession).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole('button', { name: 'text' }));
    fireEvent.click(screen.getByRole('button', { name: 'text' }));
    expect(mockActivateAudio).toHaveBeenCalledTimes(2);
    expect(mockRequestMicrophone).not.toHaveBeenCalled();
    await waitFor(() => expect(mockSockets).toHaveLength(2));
    expect(mockOperationStatus).toHaveBeenCalledTimes(1);
    expect(mockCreateSession).toHaveBeenLastCalledWith('course-1', 'lesson-1', {
      anchor_element_bid: 'element-1',
      preview_mode: false,
      learning_mode: 'read',
      surface: 'read_content',
      operation: 'create',
      request_bid: expect.any(String),
      replace_session_bid: 'session-1',
      expected_admission_revision: 'revision-1',
    });
    expect(mockEndSession.mock.invocationCallOrder[0]).toBeLessThan(
      mockOperationStatus.mock.invocationCallOrder[0],
    );
    act(() => mockSockets[1].open());
    await makeReady(mockSockets[1]);
    expect(
      mockSockets[1].send.mock.calls.filter(
        ([payload]) =>
          payload ===
          JSON.stringify({ realtimeInput: { text: 'Typed question' } }),
      ),
    ).toHaveLength(1);
    expect(
      mockTrackEvent.mock.calls.filter(
        ([name]) => name === 'learner_voice_follow_up_attempt',
      ),
    ).toHaveLength(2);
    expect(
      mockTrackEvent.mock.calls.filter(
        ([name]) => name === 'learner_voice_follow_up_session_end',
      ),
    ).toHaveLength(1);
  });

  it.each(['anchor', 'lesson'] as const)(
    'waits for old heard history before a controlled %s rotation in the same click',
    async scope => {
      mockControlledAdmission();
      const stopAudio = createDeferred<void>();
      const { rerender } = render(<Harness />);
      fireEvent.click(screen.getByRole('button', { name: 'text' }));
      await waitFor(() => expect(mockSockets).toHaveLength(1));
      act(() => mockSockets[0].open());
      await makeReady();
      act(() => {
        mockSockets[0].message(
          serverEvent({
            outputTranscripts: ['Heard answer'],
            audioChunks: [new ArrayBuffer(4)],
          }),
        );
        mockActivateAudio.mock.calls[0][0].onPlaybackProgress(1, 4);
      });
      mockAudio.stop.mockReturnValueOnce(stopAudio.promise);
      rerender(
        <Harness
          outlineBid={scope === 'lesson' ? 'lesson-2' : 'lesson-1'}
          anchorElementBid='element-2'
        />,
      );
      fireEvent.click(screen.getByRole('button', { name: 'interrupt-text' }));
      expect(mockSockets[0].close).toHaveBeenCalledTimes(1);
      expect(mockActivateAudio).toHaveBeenCalledTimes(2);
      expect(mockOperationStatus).not.toHaveBeenCalled();
      expect(mockCreateSession).toHaveBeenCalledTimes(1);
      await act(async () => stopAudio.resolve());
      expect(mockCommitTurn).toHaveBeenCalledWith(
        'session-1',
        expect.objectContaining({
          user_transcript: 'Typed question',
          played_answer_transcript: 'Heard answer',
        }),
      );
      expect(mockCommitTurn.mock.invocationCallOrder[0]).toBeLessThan(
        mockOperationStatus.mock.invocationCallOrder[0],
      );
      expect(mockCreateSession).toHaveBeenCalledTimes(2);
      expect(mockCreateSession.mock.calls[1][2]).toMatchObject({
        anchor_element_bid: 'element-2',
        replace_session_bid: 'session-1',
        expected_admission_revision: 'revision-1',
      });
      act(() => mockSockets[1].open());
      await makeReady(mockSockets[1]);
      expect(mockSockets[1].send).toHaveBeenCalledWith(
        JSON.stringify({ realtimeInput: { text: 'Next question' } }),
      );
      expect(mockSockets[1].send).not.toHaveBeenCalledWith(
        JSON.stringify({ realtimeInput: { text: 'Typed question' } }),
      );
      expect(mockRequestMicrophone).not.toHaveBeenCalled();
    },
  );

  it('allows a new anchor microphone click to retire an already open microphone', async () => {
    mockControlledAdmission();
    const { rerender } = render(<Harness />);
    fireEvent.click(screen.getByRole('button', { name: 'microphone' }));
    await waitFor(() => expect(mockSockets).toHaveLength(1));
    act(() => mockSockets[0].open());
    await makeReady();
    rerender(<Harness anchorElementBid='element-2' />);
    fireEvent.click(screen.getByRole('button', { name: 'microphone' }));
    expect(mockRequestMicrophone).toHaveBeenCalledTimes(2);
    await waitFor(() => expect(mockSockets).toHaveLength(2));
    expect(mockSockets[0].close).toHaveBeenCalledTimes(1);
    act(() => mockSockets[1].open());
    await makeReady(mockSockets[1]);
    expect(screen.getByTestId('muted')).toHaveTextContent('false');
    expect(mockEndSession).toHaveBeenCalledWith('session-1', 'replaced');
  });

  it('recovers an uncertain operation only on explicit retries without replaying its input', async () => {
    jest.useFakeTimers();
    mockControlledAdmission();
    mockCreateSession.mockImplementationOnce((_shifu, _outline, request) =>
      Promise.resolve({
        request_bid: request.request_bid,
        operation_status: 'pending',
        rotation_enabled: true,
      }),
    );
    mockOperationStatus.mockImplementationOnce((_shifu, _outline, requestBid) =>
      Promise.resolve({
        request_bid: requestBid,
        operation_status: 'pending',
        rotation_enabled: true,
        retry_after_ms: 1_000,
      }),
    );
    const onTextResult = jest.fn();
    render(<Harness onTextResult={onTextResult} />);
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'text' })),
    );
    expect(screen.getByTestId('error')).toHaveTextContent('network_error');
    expect(onTextResult).toHaveBeenCalledWith(false);
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'retry' })),
    );
    expect(mockCreateSession).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId('retryable')).toHaveTextContent('false');
    await act(async () => jest.advanceTimersByTime(1_000));
    expect(mockOperationStatus).toHaveBeenCalledTimes(1);
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'interrupt-text' })),
    );
    expect(mockOperationStatus).toHaveBeenCalledTimes(2);
    expect(mockCreateSession).toHaveBeenCalledTimes(2);
    expect(mockSockets).toHaveLength(1);
    act(() => mockSockets[0].open());
    await makeReady();
    expect(mockSockets[0].send).toHaveBeenCalledWith(
      JSON.stringify({ realtimeInput: { text: 'Next question' } }),
    );
    expect(mockSockets[0].send).not.toHaveBeenCalledWith(
      JSON.stringify({ realtimeInput: { text: 'Typed question' } }),
    );
    const common = {
      shifu_bid: 'course-1',
      outline_bid: 'lesson-1',
      learning_mode: 'read',
      surface: 'read_content',
    };
    expect(
      mockTrackEvent.mock.calls.filter(
        ([name]) => name === 'learner_voice_follow_up_attempt',
      ),
    ).toEqual(
      Array.from({ length: 3 }, () => [
        'learner_voice_follow_up_attempt',
        { ...common, connection_reason: 'user_start' },
      ]),
    );
    expect(
      mockTrackEvent.mock.calls.filter(
        ([name]) => name === 'learner_voice_follow_up_result',
      ),
    ).toEqual([
      [
        'learner_voice_follow_up_result',
        {
          connection_reason: 'user_start',
          ...common,
          outcome: 'failed',
          error_code: 'network_error',
        },
      ],
      [
        'learner_voice_follow_up_result',
        {
          connection_reason: 'user_start',
          ...common,
          outcome: 'failed',
          error_code: 'network_error',
        },
      ],
      [
        'learner_voice_follow_up_result',
        {
          connection_reason: 'user_start',
          ...common,
          outcome: 'success',
          error_code: 'none',
        },
      ],
    ]);
    expect(JSON.stringify(mockTrackEvent.mock.calls)).not.toMatch(
      /request_bid|revision|auth_tokens|Typed question|Next question/,
    );
  });

  it('uses server capacity retry timing after controlled end without reusing the old expiry', async () => {
    jest.useFakeTimers();
    mockControlledAdmission();
    render(<Harness />);
    await startAndOpen();
    await makeReady();
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'end' })),
    );
    mockOperationStatus.mockImplementationOnce((_shifu, _outline, requestBid) =>
      Promise.resolve({
        request_bid: requestBid,
        operation_status: 'rejected',
        rotation_enabled: true,
        error_code: 'capacity_exceeded',
        retry_after_ms: 2_000,
      }),
    );
    const requestedAt = Date.now();
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'text' })),
    );
    expect(screen.getByTestId('error')).toHaveTextContent('capacity_exceeded');
    expect(screen.getByTestId('retry-at')).toHaveTextContent(
      String(requestedAt + 2_000),
    );
    expect(mockCreateSession).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole('button', { name: 'retry' }));
    expect(mockOperationStatus).toHaveBeenCalledTimes(1);
    await act(async () => jest.advanceTimersByTime(2_000));
    expect(mockOperationStatus).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId('error')).toHaveTextContent('capacity_exceeded');
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'retry' })),
    );
    expect(mockCreateSession).toHaveBeenCalledTimes(2);
  });

  it('does not let a stale legacy response impose an expiry guard on a newer controlled session', async () => {
    jest.useFakeTimers();
    mockControlledAdmission();
    const oldResponse = createDeferred<ReturnType<typeof sessionResponse>>();
    mockCreateSession.mockReturnValueOnce(oldResponse.promise);
    render(<Harness />);
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'start' })),
    );
    await act(async () => jest.advanceTimersByTime(20_000));
    mockOperationStatus.mockImplementationOnce((_shifu, _outline, requestBid) =>
      Promise.resolve({
        request_bid: requestBid,
        operation_status: 'missing',
        rotation_enabled: true,
      }),
    );
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'retry' })),
    );
    act(() => mockSockets[0].open());
    await makeReady();
    const count = mockTrackEvent.mock.calls.length;
    await act(async () =>
      oldResponse.resolve({ ...sessionResponse(), session_bid: 'old-session' }),
    );
    expect(mockEndSession).toHaveBeenCalledWith(
      'old-session',
      'client_disconnected',
    );
    expect(mockSockets[0].close).not.toHaveBeenCalled();
    expect(screen.getByTestId('state')).toHaveTextContent('listening');
    expect(screen.getByTestId('retry-at')).toHaveTextContent('null');
    expect(mockTrackEvent).toHaveBeenCalledTimes(count);
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'end' })),
    );
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'text' })),
    );
    expect(mockCreateSession).toHaveBeenCalledTimes(3);
  });

  it('includes status lookup in the same 20 second provisioning budget', async () => {
    jest.useFakeTimers();
    mockControlledAdmission();
    render(<Harness />);
    await startAndOpen();
    await makeReady();
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'end' })),
    );
    const status = createDeferred<object>();
    mockOperationStatus.mockReturnValueOnce(status.promise);
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'text' })),
    );
    await act(async () => jest.advanceTimersByTime(19_000));
    await act(async () =>
      status.resolve({
        request_bid: mockCreateSession.mock.calls[0][2].request_bid,
        operation_status: 'issued',
        rotation_enabled: true,
        ownership_current: true,
        session_bid: 'session-1',
        admission_revision: 'revision-1',
      }),
    );
    expect(mockSockets).toHaveLength(2);
    act(() => mockSockets[1].open());
    await act(async () => jest.advanceTimersByTime(1_000));
    expect(screen.getByTestId('state')).toHaveTextContent('ended');
    expect(screen.getByTestId('error')).toHaveTextContent('network_error');
    expect(mockSockets[1].close).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId('retryable')).toHaveTextContent('true');
  });

  it('cannot revive expired setup when the timer callback was frozen', async () => {
    jest.useFakeTimers();
    mockControlledAdmission();
    const onTextResult = jest.fn();
    render(<Harness onTextResult={onTextResult} />);
    fireEvent.click(screen.getByRole('button', { name: 'text' }));
    await waitFor(() => expect(mockSockets).toHaveLength(1));
    act(() => mockSockets[0].open());
    const now = jest.spyOn(performance, 'now').mockReturnValue(20_001);
    try {
      await act(async () =>
        mockSockets[0].message(serverEvent({ setupComplete: true })),
      );
      expect(screen.getByTestId('state')).toHaveTextContent('ended');
      expect(screen.getByTestId('error')).toHaveTextContent('network_error');
      expect(onTextResult).toHaveBeenCalledWith(false);
      expect(mockSockets[0].send).not.toHaveBeenCalledWith(
        JSON.stringify({ realtimeInput: { text: 'Typed question' } }),
      );
      expect(mockTrackEvent).not.toHaveBeenCalledWith(
        'learner_voice_follow_up_result',
        expect.objectContaining({ outcome: 'success' }),
      );
    } finally {
      now.mockRestore();
    }
  });

  it('never mints after an operation status lookup outlives the startup deadline', async () => {
    jest.useFakeTimers();
    mockControlledAdmission();
    render(<Harness />);
    await startAndOpen();
    await makeReady();
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'end' })),
    );
    const status = createDeferred<object>();
    mockOperationStatus.mockReturnValueOnce(status.promise);
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'text' })),
    );
    await act(async () => jest.advanceTimersByTime(20_000));
    expect(screen.getByTestId('state')).toHaveTextContent('ended');
    const eventCount = mockTrackEvent.mock.calls.length;
    await act(async () =>
      status.resolve({
        request_bid: mockCreateSession.mock.calls[0][2].request_bid,
        operation_status: 'issued',
        rotation_enabled: true,
        ownership_current: true,
        session_bid: 'session-1',
        admission_revision: 'revision-1',
      }),
    );
    expect(mockCreateSession).toHaveBeenCalledTimes(1);
    expect(mockSockets).toHaveLength(1);
    expect(mockTrackEvent).toHaveBeenCalledTimes(eventCount);
  });

  it('preserves the new draft and refuses cross-lesson rotation if old history cannot finalize', async () => {
    jest.useFakeTimers();
    mockControlledAdmission();
    mockCommitTurn.mockReturnValue(new Promise(() => {}));
    mockFinalizeSession.mockReturnValue(new Promise(() => {}));
    const onTextResult = jest.fn();
    const { rerender } = render(<Harness onTextResult={onTextResult} />);
    await startAndOpen();
    await makeReady();
    act(() => {
      mockSockets[0].message(
        serverEvent({
          inputTranscripts: ['Previous question'],
          outputTranscripts: ['Heard answer'],
          audioChunks: [new ArrayBuffer(4)],
        }),
      );
      mockActivateAudio.mock.calls[0][0].onPlaybackProgress(1, 4);
    });
    rerender(
      <Harness
        outlineBid='lesson-2'
        anchorElementBid='element-2'
        onTextResult={onTextResult}
      />,
    );
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'text' })),
    );
    for (let elapsed = 0; elapsed < 25_000; elapsed += 1_000)
      await act(async () => jest.advanceTimersByTime(1_000));
    expect(screen.getByTestId('state')).toHaveTextContent('ended');
    expect(onTextResult).toHaveBeenCalledWith(false);
    expect(mockCreateSession).toHaveBeenCalledTimes(1);
    expect(mockOperationStatus).not.toHaveBeenCalled();
    expect(mockSockets).toHaveLength(1);
    expect(mockRequestMicrophone).not.toHaveBeenCalled();
  });

  it.each([false, true])(
    'does not retry a controlled heartbeat ownership failure while paused=%s',
    async paused => {
      jest.useFakeTimers();
      mockControlledAdmission();
      render(<Harness />);
      await startAndOpen();
      await makeReady();
      if (paused)
        await act(async () =>
          fireEvent.click(screen.getByRole('button', { name: 'pause' })),
        );
      mockHeartbeatSession.mockRejectedValueOnce(
        new LiveFollowUpControlError('ownership_conflict', 2_000),
      );
      await act(async () => jest.advanceTimersByTime(15_000));
      expect(screen.getByTestId('state')).toHaveTextContent('ended');
      expect(screen.getByTestId('error')).toHaveTextContent(
        'session_create_failed',
      );
      expect(mockHeartbeatSession).toHaveBeenCalledTimes(1);
      await act(async () => jest.advanceTimersByTime(1_000));
      expect(mockHeartbeatSession).toHaveBeenCalledTimes(1);
      expect(
        mockTrackEvent.mock.calls.filter(
          ([name]) => name === 'learner_voice_follow_up_session_end',
        ),
      ).toHaveLength(1);
    },
  );

  it('silently expires an idle controlled session and rotates only on the next explicit input', async () => {
    jest.useFakeTimers();
    mockControlledAdmission();
    mockCreateSession.mockImplementationOnce((_shifu, _outline, request) =>
      Promise.resolve({
        ...sessionResponse(Date.now() + 1_000),
        request_bid: request.request_bid,
        admission_revision: 'revision-1',
        rotation_enabled: true,
        operation_status: 'issued',
      }),
    );
    render(<Harness />);
    await startAndOpen();
    await makeReady();
    await act(async () => jest.advanceTimersByTime(1_001));
    expect(screen.getByTestId('state')).toHaveTextContent('ended');
    expect(screen.getByTestId('error')).toBeEmptyDOMElement();
    expect(screen.getByTestId('warning')).toHaveTextContent('false');
    expect(mockCreateSession).toHaveBeenCalledTimes(1);
    expect(mockOperationStatus).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'text' }));
    fireEvent.click(screen.getByRole('button', { name: 'text' }));
    await waitFor(() => expect(mockSockets).toHaveLength(2));
    expect(mockCreateSession).toHaveBeenCalledTimes(2);
    expect(mockOperationStatus).toHaveBeenCalledTimes(1);
    expect(mockRequestMicrophone).not.toHaveBeenCalled();
  });

  it('pauses both directions on explicit microphone-off and resumes only on input', async () => {
    render(<Harness />);
    fireEvent.click(screen.getByRole('button', { name: 'microphone' }));
    await waitFor(() => expect(mockSockets).toHaveLength(1));
    act(() => mockSockets[0].open());
    await makeReady();
    expect(screen.getByTestId('muted')).toHaveTextContent('false');
    fireEvent.click(screen.getByRole('button', { name: 'mute' }));
    expect(mockAudio.pauseOutput).toHaveBeenCalledTimes(1);
    expect(mockAudio.stopMicrophone).toHaveBeenCalled();
    expect(mockSockets[0].close).not.toHaveBeenCalled();
    expect(screen.getByTestId('paused')).toHaveTextContent('true');
    expect(screen.getByTestId('open')).toHaveTextContent('true');
    expect(mockTrackEvent).toHaveBeenCalledWith(
      'learner_voice_follow_up_pause',
      {
        shifu_bid: 'course-1',
        outline_bid: 'lesson-1',
        learning_mode: 'read',
        surface: 'read_content',
        reason: 'microphone_off',
      },
    );
    fireEvent.click(screen.getByRole('button', { name: 'pause' }));
    expect(screen.getByTestId('open')).toHaveTextContent('false');
    expect(mockAudio.pauseOutput).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole('button', { name: 'text' }));
    await waitFor(() =>
      expect(screen.getByTestId('paused')).toHaveTextContent('false'),
    );
    expect(mockCreateSession).toHaveBeenCalledTimes(1);
    expect(mockRequestMicrophone).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId('muted')).toHaveTextContent('true');
  });

  it.each([false, true])(
    'keeps first microphone input pending until setup is ready (preview=%s)',
    async previewMode => {
      render(<Harness previewMode={previewMode} />);
      fireEvent.click(screen.getByRole('button', { name: 'microphone' }));
      await waitFor(() =>
        expect(mockAudio.attachMicrophone).toHaveBeenCalled(),
      );
      const { onInputFrame } = mockActivateAudio.mock.calls[0][0];
      const speech = new Int16Array(640).fill(1500).buffer;
      expect(screen.getByTestId('microphone-pending')).toHaveTextContent(
        'true',
      );
      expect(mockAudio.setMuted).toHaveBeenLastCalledWith(true);
      act(() => mockSockets[0].open());
      act(() => onInputFrame(speech));
      expect(screen.getByTestId('input-active')).toHaveTextContent('false');
      expect(mockSockets[0].send).toHaveBeenCalledTimes(1);
      expect(
        mockTrackEvent.mock.calls.filter(
          ([name]) => name === 'learner_voice_follow_up_microphone_result',
        ),
      ).toHaveLength(0);
      await makeReady();
      expect(screen.getByTestId('microphone-pending')).toHaveTextContent(
        'false',
      );
      expect(mockAudio.setMuted).toHaveBeenLastCalledWith(false);
      const sendsAfterSetup = mockSockets[0].send.mock.calls.length;
      act(() => onInputFrame(speech));
      expect(screen.getByTestId('input-active')).toHaveTextContent('true');
      expect(mockSockets[0].send).toHaveBeenCalledTimes(sendsAfterSetup + 1);
      expect(
        mockTrackEvent.mock.calls.filter(
          ([name]) => name === 'learner_voice_follow_up_microphone_result',
        ),
      ).toEqual(
        previewMode
          ? []
          : [
              [
                'learner_voice_follow_up_microphone_result',
                {
                  shifu_bid: 'course-1',
                  outline_bid: 'lesson-1',
                  learning_mode: 'read',
                  surface: 'read_content',
                  enabled: true,
                  outcome: 'success',
                  error_code: 'none',
                },
              ],
            ],
      );
    },
  );

  it.each(['mute', 'pause', 'end'])(
    'cancels pending microphone readiness on %s without a late success',
    async action => {
      render(<Harness />);
      fireEvent.click(screen.getByRole('button', { name: 'microphone' }));
      await waitFor(() =>
        expect(mockAudio.attachMicrophone).toHaveBeenCalled(),
      );
      act(() => mockSockets[0].open());
      await act(async () =>
        fireEvent.click(screen.getByRole('button', { name: action })),
      );
      await act(async () =>
        mockSockets[0].message(serverEvent({ setupComplete: true })),
      );
      expect(screen.getByTestId('muted')).toHaveTextContent('true');
      expect(screen.getByTestId('microphone-pending')).toHaveTextContent(
        'false',
      );
      expect(
        mockTrackEvent.mock.calls.filter(
          ([name, payload]) =>
            name === 'learner_voice_follow_up_microphone_result' &&
            payload.enabled,
        ),
      ).toEqual([
        [
          'learner_voice_follow_up_microphone_result',
          {
            shifu_bid: 'course-1',
            outline_bid: 'lesson-1',
            learning_mode: 'read',
            surface: 'read_content',
            enabled: true,
            outcome: 'cancelled',
            error_code: 'none',
          },
        ],
      ]);
      expect(mockAudio.setMuted).not.toHaveBeenCalledWith(false);
    },
  );

  it('does not clear a pending permission when setup finishes first', async () => {
    const permission = createDeferred<MediaStream>();
    mockRequestMicrophone.mockReturnValueOnce(permission.promise);
    render(<Harness />);
    fireEvent.click(screen.getByRole('button', { name: 'microphone' }));
    await waitFor(() => expect(mockSockets).toHaveLength(1));
    act(() => mockSockets[0].open());
    await makeReady();
    expect(screen.getByTestId('microphone-pending')).toHaveTextContent('true');
    expect(mockAudio.attachMicrophone).not.toHaveBeenCalled();
    expect(
      mockTrackEvent.mock.calls.filter(
        ([name]) => name === 'learner_voice_follow_up_microphone_result',
      ),
    ).toHaveLength(0);
    await act(async () =>
      permission.resolve({
        getTracks: () => [{ stop: jest.fn() }],
      } as unknown as MediaStream),
    );
    expect(screen.getByTestId('microphone-pending')).toHaveTextContent('false');
    expect(mockAudio.setMuted).toHaveBeenLastCalledWith(false);
    expect(
      mockTrackEvent.mock.calls.filter(
        ([name]) => name === 'learner_voice_follow_up_microphone_result',
      ),
    ).toHaveLength(1);
  });

  it.each(['goAway', 'close'])(
    'gates active microphone capture during resumable %s without new adoption events',
    async reason => {
      render(<Harness />);
      fireEvent.click(screen.getByRole('button', { name: 'microphone' }));
      await waitFor(() => expect(mockSockets).toHaveLength(1));
      act(() => mockSockets[0].open());
      await makeReady();
      const { onInputFrame } = mockActivateAudio.mock.calls[0][0];
      const speech = new Int16Array(640).fill(1500).buffer;
      act(() => {
        onInputFrame(speech);
        mockSockets[0].message(
          serverEvent({ resumptionHandle: 'safe-handle', resumable: true }),
        );
        if (reason === 'goAway')
          mockSockets[0].message(serverEvent({ goAway: true }));
        else mockSockets[0].serverClose();
      });
      expect(mockSockets).toHaveLength(2);
      expect(mockAudio.setMuted).toHaveBeenLastCalledWith(true);
      expect(screen.getByTestId('microphone-pending')).toHaveTextContent(
        'true',
      );
      expect(screen.getByTestId('input-active')).toHaveTextContent('false');
      act(() => mockSockets[1].open());
      act(() => onInputFrame(speech));
      expect(mockSockets[1].send).toHaveBeenCalledTimes(1);
      expect(screen.getByTestId('input-active')).toHaveTextContent('false');
      await makeReady(mockSockets[1]);
      expect(mockAudio.setMuted).toHaveBeenLastCalledWith(false);
      expect(screen.getByTestId('microphone-pending')).toHaveTextContent(
        'false',
      );
      act(() => onInputFrame(speech));
      expect(mockSockets[1].send).toHaveBeenCalledTimes(2);
      expect(screen.getByTestId('input-active')).toHaveTextContent('true');
      expect(
        mockTrackEvent.mock.calls.filter(
          ([name]) => name === 'learner_voice_follow_up_microphone_result',
        ),
      ).toHaveLength(1);
    },
  );

  it('tracks actual input activity with a short release and resets it on microphone-off', async () => {
    render(<Harness />);
    fireEvent.click(screen.getByRole('button', { name: 'microphone' }));
    await waitFor(() => expect(mockSockets).toHaveLength(1));
    act(() => mockSockets[0].open());
    await makeReady();
    const { onInputFrame } = mockActivateAudio.mock.calls[0][0];
    const speech = new Int16Array(640).fill(1500).buffer;
    const silence = new ArrayBuffer(1280);
    act(() => onInputFrame(speech));
    expect(screen.getByTestId('input-active')).toHaveTextContent('true');
    act(() => onInputFrame(silence));
    expect(screen.getByTestId('input-active')).toHaveTextContent('true');
    act(() => {
      for (let i = 0; i < 6; i++) onInputFrame(silence);
    });
    expect(screen.getByTestId('input-active')).toHaveTextContent('false');
    act(() => onInputFrame(speech));
    fireEvent.click(screen.getByRole('button', { name: 'mute' }));
    expect(screen.getByTestId('input-active')).toHaveTextContent('false');
    act(() => onInputFrame(speech));
    expect(screen.getByTestId('input-active')).toHaveTextContent('false');
  });

  it.each([false, true])(
    'renews active voice without reacquiring audio (preview=%s)',
    async previewMode => {
      jest.useFakeTimers();
      const watermark = createDeferred<void>();
      mockCreateSession.mockResolvedValueOnce(
        sessionResponse(Date.now() + 1000),
      );
      render(<Harness previewMode={previewMode} />);
      fireEvent.click(screen.getByRole('button', { name: 'microphone' }));
      await waitFor(() => expect(mockSockets).toHaveLength(1));
      act(() => mockSockets[0].open());
      await makeReady();
      const oldInput = mockActivateAudio.mock.calls[0][0].onInputFrame;
      const staleMessage = mockSockets[0].onmessage;
      mockAudio.interruptPlayback.mockReturnValueOnce(watermark.promise);
      mockCreateSession.mockResolvedValueOnce({
        ...sessionResponse(),
        session_bid: 'session-2',
      });
      await act(async () => jest.advanceTimersByTime(1001));
      expect(mockSockets[0].close).toHaveBeenCalled();
      expect(mockCreateSession).toHaveBeenCalledTimes(1);
      expect(mockAudio.stop).not.toHaveBeenCalled();
      expect(mockAudio.setCallbacks).not.toHaveBeenCalled();
      expect(mockAudio.setMuted).toHaveBeenLastCalledWith(true);
      expect(screen.getByTestId('microphone-pending')).toHaveTextContent(
        'true',
      );
      await act(async () => watermark.resolve());
      expect(mockCreateSession).toHaveBeenCalledTimes(2);
      expect(mockRequestMicrophone).toHaveBeenCalledTimes(1);
      expect(mockActivateAudio).toHaveBeenCalledTimes(1);
      expect(mockAudio.setCallbacks).toHaveBeenCalledTimes(1);
      expect(mockAudio.setMuted).toHaveBeenLastCalledWith(true);
      act(() =>
        mockAudio.setCallbacks.mock.calls[0][0].onInputFrame(
          new Int16Array(640).fill(1500).buffer,
        ),
      );
      expect(screen.getByTestId('input-active')).toHaveTextContent('false');
      expect(screen.getByTestId('microphone-pending')).toHaveTextContent(
        'true',
      );
      act(() => mockSockets[1].open());
      await makeReady(mockSockets[1]);
      expect(mockAudio.setMuted).toHaveBeenLastCalledWith(false);
      expect(screen.getByTestId('microphone-pending')).toHaveTextContent(
        'false',
      );
      expect(screen.getByTestId('muted')).toHaveTextContent('false');
      const before = mockSockets[1].send.mock.calls.length;
      act(() => {
        oldInput(new ArrayBuffer(1280));
        staleMessage?.(new MessageEvent('message', { data: '{}' }));
      });
      expect(mockSockets[1].send).toHaveBeenCalledTimes(before);
      act(() =>
        mockAudio.setCallbacks.mock.calls[0][0].onInputFrame(
          new ArrayBuffer(1280),
        ),
      );
      expect(mockSockets[1].send).toHaveBeenCalledTimes(before + 1);
      expect(mockReleaseExclusive).not.toHaveBeenCalled();
      if (previewMode) expect(mockTrackEvent).not.toHaveBeenCalled();
      else {
        const common = {
          shifu_bid: 'course-1',
          outline_bid: 'lesson-1',
          learning_mode: 'read',
          surface: 'read_content',
        };
        expect(
          mockTrackEvent.mock.calls.filter(
            ([name]) => name === 'learner_voice_follow_up_attempt',
          ),
        ).toHaveLength(1);
        expect(mockTrackEvent).toHaveBeenCalledWith(
          'learner_voice_follow_up_renewal_attempt',
          { ...common, connection_reason: 'expiry' },
        );
        expect(mockTrackEvent).toHaveBeenCalledWith(
          'learner_voice_follow_up_renewal_result',
          {
            connection_reason: 'expiry',
            ...common,
            outcome: 'success',
            error_code: 'none',
          },
        );
        expect(
          mockTrackEvent.mock.calls.filter(
            ([name]) => name === 'learner_voice_follow_up_microphone_result',
          ),
        ).toHaveLength(1);
        expect(
          mockTrackEvent.mock.calls.filter(
            ([name]) => name === 'learner_voice_follow_up_session_end',
          ),
        ).toHaveLength(1);
      }
    },
  );

  it.each(['pause', 'mute', 'unmount'] as const)(
    'honors %s while automatic renewal is waiting for the old playback flush',
    async action => {
      jest.useFakeTimers();
      const watermark = createDeferred<void>();
      mockCreateSession.mockResolvedValueOnce(
        sessionResponse(Date.now() + 1000),
      );
      const { unmount } = render(<Harness />);
      fireEvent.click(screen.getByRole('button', { name: 'microphone' }));
      await waitFor(() => expect(mockSockets).toHaveLength(1));
      act(() => mockSockets[0].open());
      await makeReady();
      mockAudio.interruptPlayback.mockReturnValueOnce(watermark.promise);
      mockCreateSession.mockResolvedValueOnce({
        ...sessionResponse(),
        session_bid: 'session-2',
      });
      await act(async () => jest.advanceTimersByTime(1001));
      if (action === 'unmount') unmount();
      else fireEvent.click(screen.getByRole('button', { name: action }));
      await act(async () => watermark.resolve());
      expect(mockRequestMicrophone).toHaveBeenCalledTimes(1);
      if (action === 'unmount') {
        expect(mockAudio.stop).toHaveBeenCalled();
        expect(mockCreateSession).toHaveBeenCalledTimes(1);
        expect(mockTrackEvent).toHaveBeenCalledWith(
          'learner_voice_follow_up_renewal_result',
          {
            connection_reason: 'expiry',
            shifu_bid: 'course-1',
            outline_bid: 'lesson-1',
            learning_mode: 'read',
            surface: 'read_content',
            outcome: 'cancelled',
            error_code: 'none',
          },
        );
      } else {
        expect(mockAudio.stopMicrophone).toHaveBeenCalled();
        act(() => mockSockets[1].open());
        await makeReady(mockSockets[1]);
        expect(screen.getByTestId('paused')).toHaveTextContent('true');
        expect(screen.getByTestId('muted')).toHaveTextContent('true');
        const before = mockSockets[1].send.mock.calls.length;
        act(() =>
          mockAudio.setCallbacks.mock.calls[0][0].onInputFrame(
            new ArrayBuffer(1280),
          ),
        );
        expect(mockSockets[1].send).toHaveBeenCalledTimes(before);
      }
    },
  );

  it('renews through controlled ownership admission rather than bypassing its receipt', async () => {
    jest.useFakeTimers();
    mockControlledAdmission();
    mockCreateSession.mockImplementationOnce((_shifu, _outline, request) =>
      Promise.resolve({
        ...sessionResponse(Date.now() + 1000),
        request_bid: request.request_bid,
        admission_revision: 'revision-1',
        rotation_enabled: true,
        operation_status: 'issued',
      }),
    );
    render(<Harness />);
    fireEvent.click(screen.getByRole('button', { name: 'microphone' }));
    await waitFor(() => expect(mockSockets).toHaveLength(1));
    act(() => mockSockets[0].open());
    await makeReady();
    await act(async () => jest.advanceTimersByTime(1001));
    expect(mockOperationStatus).toHaveBeenCalledTimes(1);
    expect(mockCreateSession.mock.calls[1][2]).toEqual(
      expect.objectContaining({
        replace_session_bid: 'session-1',
        expected_admission_revision: 'revision-1',
      }),
    );
    expect(mockCreateSession).toHaveBeenCalledTimes(2);
    expect(mockRequestMicrophone).toHaveBeenCalledTimes(1);
    expect(mockActivateAudio).toHaveBeenCalledTimes(1);
  });

  it('ends a failed automatic renewal without repeated attempts or microphone reacquisition', async () => {
    jest.useFakeTimers();
    mockTrackEvent.mockImplementation(() => {
      throw new Error('analytics unavailable');
    });
    mockCreateSession.mockResolvedValueOnce(sessionResponse(Date.now() + 1000));
    render(<Harness />);
    fireEvent.click(screen.getByRole('button', { name: 'microphone' }));
    await waitFor(() => expect(mockSockets).toHaveLength(1));
    act(() => mockSockets[0].open());
    await makeReady();
    mockCreateSession.mockRejectedValueOnce(
      new Error('private provider failure'),
    );
    await act(async () => jest.advanceTimersByTime(1001));
    expect(mockCreateSession).toHaveBeenCalledTimes(2);
    expect(mockAudio.stop).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId('state')).toHaveTextContent('ended');
    expect(screen.getByTestId('muted')).toHaveTextContent('true');
    expect(mockTrackEvent).toHaveBeenCalledWith(
      'learner_voice_follow_up_renewal_result',
      {
        connection_reason: 'expiry',
        shifu_bid: 'course-1',
        outline_bid: 'lesson-1',
        learning_mode: 'read',
        surface: 'read_content',
        outcome: 'failed',
        error_code: 'session_create_failed',
      },
    );
    await act(async () => jest.advanceTimersByTime(60_000));
    expect(mockCreateSession).toHaveBeenCalledTimes(2);
    expect(mockRequestMicrophone).toHaveBeenCalledTimes(1);
  });

  it('pauses microphone and output immediately while retaining the socket and heartbeat', async () => {
    jest.useFakeTimers();
    render(<Harness />);
    await startAndOpen();
    await makeReady();
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'microphone' })),
    );
    expect(screen.getByTestId('muted')).toHaveTextContent('false');
    const eventCount = mockTrackEvent.mock.calls.length;

    fireEvent.click(screen.getByRole('button', { name: 'pause' }));
    expect(mockAudio.stopMicrophone).toHaveBeenCalled();
    expect(mockAudio.pauseOutput).toHaveBeenCalledTimes(1);
    expect(mockReleaseExclusive).toHaveBeenCalledTimes(1);
    expect(mockSockets[0].send).toHaveBeenCalledWith(
      JSON.stringify({ realtimeInput: { audioStreamEnd: true } }),
    );
    expect(screen.getByTestId('paused')).toHaveTextContent('true');
    expect(screen.getByTestId('muted')).toHaveTextContent('true');
    expect(screen.getByTestId('open')).toHaveTextContent('false');
    fireEvent.click(screen.getByRole('button', { name: 'pause' }));
    await act(async () => jest.advanceTimersByTime(15_000));

    expect(mockHeartbeatSession).toHaveBeenCalledWith('session-1');
    expect(mockSockets).toHaveLength(1);
    expect(mockSockets[0].close).not.toHaveBeenCalled();
    expect(mockAudio.stop).not.toHaveBeenCalled();
    expect(mockEndSession).not.toHaveBeenCalled();
    expect(mockFinalizeSession).not.toHaveBeenCalled();
    expect(mockTrackEvent.mock.calls.slice(eventCount)).toEqual([
      [
        'learner_voice_follow_up_pause',
        {
          shifu_bid: 'course-1',
          outline_bid: 'lesson-1',
          learning_mode: 'read',
          surface: 'read_content',
          reason: 'panel_closed',
        },
      ],
    ]);
  });

  it('does not emit a resume without a connected pause when setup finishes while paused', async () => {
    render(<Harness />);
    await startAndOpen();
    fireEvent.click(screen.getByRole('button', { name: 'pause' }));
    expect(screen.getByTestId('paused')).toHaveTextContent('true');
    expect(mockTrackEvent).not.toHaveBeenCalledWith(
      'learner_voice_follow_up_pause',
      expect.anything(),
    );
    await makeReady();
    expect(screen.getByTestId('paused')).toHaveTextContent('true');
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'text' })),
    );
    expect(mockAudio.resumeOutput).toHaveBeenCalledTimes(1);
    expect(mockSockets[0].send).toHaveBeenCalledWith(
      JSON.stringify({ realtimeInput: { text: 'Typed question' } }),
    );
    expect(
      mockTrackEvent.mock.calls.filter(
        ([name]) =>
          name === 'learner_voice_follow_up_pause' ||
          name === 'learner_voice_follow_up_resume',
      ),
    ).toEqual([]);
    for (const name of [
      'learner_voice_follow_up_attempt',
      'learner_voice_follow_up_result',
      'learner_voice_follow_up_text_submit',
    ]) {
      expect(
        mockTrackEvent.mock.calls.filter(([event]) => event === name),
      ).toHaveLength(1);
    }
    expect(mockCreateSession).toHaveBeenCalledTimes(1);
    expect(mockRequestMicrophone).not.toHaveBeenCalled();
    act(() => mockSockets[0].message(serverEvent({ turnComplete: true })));
    fireEvent.click(screen.getByRole('button', { name: 'pause' }));
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'microphone' })),
    );
    expect(
      mockTrackEvent.mock.calls.filter(
        ([name]) =>
          name === 'learner_voice_follow_up_pause' ||
          name === 'learner_voice_follow_up_resume',
      ),
    ).toEqual([
      [
        'learner_voice_follow_up_pause',
        {
          shifu_bid: 'course-1',
          outline_bid: 'lesson-1',
          learning_mode: 'read',
          surface: 'read_content',
          reason: 'panel_closed',
        },
      ],
      [
        'learner_voice_follow_up_resume',
        {
          shifu_bid: 'course-1',
          outline_bid: 'lesson-1',
          learning_mode: 'read',
          surface: 'read_content',
        },
      ],
    ]);
  });

  it.each(['text', 'microphone'] as const)(
    'resumes on explicit %s with native playback activation and validated admission',
    async action => {
      const validation = createDeferred<object>();
      const resumedAudio = createDeferred<void>();
      render(<Harness />);
      await startAndOpen();
      await makeReady();
      fireEvent.click(screen.getByRole('button', { name: 'pause' }));
      mockHeartbeatSession.mockReturnValueOnce(validation.promise);
      mockAudio.resumeOutput.mockReturnValueOnce(resumedAudio.promise);
      const eventCount = mockTrackEvent.mock.calls.length;
      const oldSendCount = mockSockets[0].send.mock.calls.length;

      fireEvent.click(screen.getByRole('button', { name: action }));
      expect(mockAudio.resumeOutput).toHaveBeenCalledTimes(1);
      expect(mockHeartbeatSession).toHaveBeenCalledTimes(1);
      expect(mockRequestExclusive).toHaveBeenCalledTimes(2);
      expect(mockCreateSession).toHaveBeenCalledTimes(1);
      expect(mockActivateAudio).toHaveBeenCalledTimes(1);
      expect(mockSockets[0].send).toHaveBeenCalledTimes(oldSendCount);
      expect(mockAudio.attachMicrophone).not.toHaveBeenCalled();
      expect(mockRequestMicrophone).toHaveBeenCalledTimes(
        action === 'microphone' ? 1 : 0,
      );

      await act(async () => resumedAudio.resolve());
      expect(mockSockets[0].send).toHaveBeenCalledTimes(oldSendCount);
      expect(mockAudio.attachMicrophone).not.toHaveBeenCalled();
      await act(async () => validation.resolve({}));
      expect(screen.getByTestId('paused')).toHaveTextContent('false');
      if (action === 'text') {
        expect(mockSockets[0].send).toHaveBeenCalledWith(
          JSON.stringify({ realtimeInput: { text: 'Typed question' } }),
        );
        expect(screen.getByTestId('muted')).toHaveTextContent('true');
      } else {
        expect(mockAudio.attachMicrophone).toHaveBeenCalledTimes(1);
        expect(screen.getByTestId('muted')).toHaveTextContent('false');
      }
      expect(mockTrackEvent.mock.calls.slice(eventCount)).toContainEqual([
        'learner_voice_follow_up_resume',
        {
          shifu_bid: 'course-1',
          outline_bid: 'lesson-1',
          learning_mode: 'read',
          surface: 'read_content',
        },
      ]);
      for (const eventName of [
        'learner_voice_follow_up_attempt',
        'learner_voice_follow_up_result',
        'learner_voice_follow_up_session_end',
      ]) {
        expect(
          mockTrackEvent.mock.calls
            .slice(eventCount)
            .filter(([name]) => name === eventName),
        ).toEqual([]);
      }
    },
  );

  it.each(['microphone', 'text'] as const)(
    'does not retain the discarded reply speaking state when resuming with %s',
    async action => {
      render(<Harness />);
      await startAndOpen();
      await makeReady();
      act(() =>
        mockSockets[0].message(
          serverEvent({
            inputTranscripts: ['Previous question'],
            outputTranscripts: ['Previous answer'],
            audioChunks: [new ArrayBuffer(4)],
          }),
        ),
      );
      expect(screen.getByTestId('state')).toHaveTextContent('speaking');
      await act(async () =>
        fireEvent.click(screen.getByRole('button', { name: 'pause' })),
      );
      act(() => mockSockets[0].message(serverEvent({ turnComplete: true })));
      expect(mockAudio.finishOutput).toHaveBeenCalledWith(1);
      await act(async () =>
        fireEvent.click(screen.getByRole('button', { name: action })),
      );
      // flush_and_clear discarded the queue. A later worklet finish emits a
      // drained callback even though this turn no longer owns audible output.
      act(() => mockActivateAudio.mock.calls[0][0].onPlaybackComplete(1));
      if (action === 'text') {
        expect(mockTrackEvent).toHaveBeenCalledWith(
          'learner_voice_follow_up_text_submit',
          {
            shifu_bid: 'course-1',
            outline_bid: 'lesson-1',
            learning_mode: 'read',
            surface: 'read_content',
            submission_method: 'keyboard',
            interrupted: false,
          },
        );
      } else {
        expect(screen.getByTestId('muted')).toHaveTextContent('false');
      }
      expect(screen.getByTestId('state')).toHaveTextContent('listening');
      expect(mockAudio.enqueueOutput).toHaveBeenCalledTimes(1);
    },
  );

  it('never replays a paused reply after resume and preserves its played watermark', async () => {
    jest.useFakeTimers();
    render(<Harness />);
    await startAndOpen();
    await makeReady();
    const callbacks = mockActivateAudio.mock.calls[0][0] as {
      onPlaybackProgress: (turnIndex: number, playedBytes: number) => void;
    };
    act(() => {
      mockSockets[0].message(
        serverEvent({
          inputTranscripts: ['Question'],
          outputTranscripts: ['Heard.'],
          audioChunks: [new ArrayBuffer(4)],
        }),
      );
      callbacks.onPlaybackProgress(1, 4);
    });
    fireEvent.click(screen.getByRole('button', { name: 'pause' }));
    act(() =>
      mockSockets[0].message(
        serverEvent({
          outputTranscripts: ['Unheard while paused.'],
          audioChunks: [new ArrayBuffer(4)],
        }),
      ),
    );
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'start' })),
    );
    act(() =>
      mockSockets[0].message(
        serverEvent({
          outputTranscripts: ['Unheard after resume.'],
          audioChunks: [new ArrayBuffer(4)],
          turnComplete: true,
        }),
      ),
    );
    expect(mockAudio.enqueueOutput).toHaveBeenCalledTimes(1);
    await act(async () => jest.advanceTimersByTime(501));
    expect(mockCommitTurn).toHaveBeenCalledWith(
      'session-1',
      expect.objectContaining({
        turn_index: 1,
        user_transcript: 'Question',
        played_answer_transcript: 'Heard.',
        interrupted: true,
      }),
    );
    fireEvent.click(screen.getByRole('button', { name: 'text' }));
    act(() =>
      mockSockets[0].message(
        serverEvent({
          outputTranscripts: ['New answer.'],
          audioChunks: [new ArrayBuffer(4)],
        }),
      ),
    );
    expect(mockAudio.enqueueOutput).toHaveBeenCalledTimes(2);
    expect(mockAudio.enqueueOutput).toHaveBeenLastCalledWith(
      expect.any(ArrayBuffer),
      2,
    );
  });

  it('cancels an unsent draft on pause without sending or replaying it at resume', async () => {
    const onTextResult = jest.fn();
    render(<Harness onTextResult={onTextResult} />);
    fireEvent.click(screen.getByRole('button', { name: 'text' }));
    await waitFor(() => expect(mockSockets).toHaveLength(1));
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'pause' })),
    );
    expect(onTextResult).toHaveBeenCalledWith(false);
    act(() => mockSockets[0].open());
    await makeReady();
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'start' })),
    );
    expect(mockSockets[0].send).not.toHaveBeenCalledWith(
      JSON.stringify({ realtimeInput: { text: 'Typed question' } }),
    );
    expect(screen.getByTestId('text-pending')).toHaveTextContent('false');
    expect(mockRequestMicrophone).not.toHaveBeenCalled();
  });

  it('stops a late microphone stream after pause without implicitly re-enabling it', async () => {
    const capture = createDeferred<MediaStream>();
    const stop = jest.fn();
    mockRequestMicrophone.mockReturnValueOnce(capture.promise);
    render(<Harness />);
    await startAndOpen();
    await makeReady();
    fireEvent.click(screen.getByRole('button', { name: 'microphone' }));
    const signal = mockRequestMicrophone.mock.calls[0][0] as AbortSignal;
    fireEvent.click(screen.getByRole('button', { name: 'pause' }));
    expect(signal.aborted).toBe(true);
    await act(async () =>
      capture.resolve({
        getTracks: () => [{ stop }],
      } as unknown as MediaStream),
    );
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'text' })),
    );
    expect(stop).toHaveBeenCalled();
    expect(mockAudio.attachMicrophone).not.toHaveBeenCalled();
    expect(mockRequestMicrophone).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId('muted')).toHaveTextContent('true');
    expect(mockTrackEvent).toHaveBeenCalledWith(
      'learner_voice_follow_up_microphone_result',
      {
        shifu_bid: 'course-1',
        outline_bid: 'lesson-1',
        learning_mode: 'read',
        surface: 'read_content',
        enabled: true,
        outcome: 'cancelled',
        error_code: 'none',
      },
    );
  });

  it('cancels a pending resume when audio ownership is replaced without later sending its draft', async () => {
    const validation = createDeferred<object>();
    const onTextResult = jest.fn();
    render(<Harness onTextResult={onTextResult} />);
    await startAndOpen();
    await makeReady();
    fireEvent.click(screen.getByRole('button', { name: 'pause' }));
    mockHeartbeatSession.mockReturnValueOnce(validation.promise);
    fireEvent.click(screen.getByRole('button', { name: 'text' }));
    await act(async () => mockRequestExclusive.mock.calls[1][0]());
    expect(onTextResult).toHaveBeenCalledWith(false);
    await act(async () => validation.resolve({}));
    expect(screen.getByTestId('paused')).toHaveTextContent('true');
    expect(screen.getByTestId('muted')).toHaveTextContent('true');
    expect(mockSockets[0].send).not.toHaveBeenCalledWith(
      JSON.stringify({ realtimeInput: { text: 'Typed question' } }),
    );
    expect(mockTrackEvent).not.toHaveBeenCalledWith(
      'learner_voice_follow_up_resume',
      expect.anything(),
    );
    expect(mockTrackEvent).toHaveBeenCalledWith(
      'learner_voice_follow_up_pause',
      {
        shifu_bid: 'course-1',
        outline_bid: 'lesson-1',
        learning_mode: 'read',
        surface: 'read_content',
        reason: 'audio_replaced',
      },
    );
    expect(mockAudio.pauseOutput).toHaveBeenCalledTimes(2);
    expect(mockEndSession).not.toHaveBeenCalled();
  });

  it('unlocks deliberate input once a paused typed interruption handoff has settled', async () => {
    render(<Harness />);
    await startAndOpen();
    await makeReady();
    fireEvent.click(screen.getByRole('button', { name: 'text' }));
    act(() =>
      mockSockets[0].message(
        serverEvent({
          outputTranscripts: ['First answer'],
          audioChunks: [new ArrayBuffer(4)],
        }),
      ),
    );
    fireEvent.click(screen.getByRole('button', { name: 'interrupt-text' }));
    fireEvent.click(screen.getByRole('button', { name: 'pause' }));
    act(() => {
      mockSockets[0].message(
        serverEvent({ interrupted: true, turnComplete: true }),
      );
      mockSockets[0].message(
        serverEvent({
          outputTranscripts: ['Discarded answer'],
          audioChunks: [new ArrayBuffer(4)],
          turnComplete: true,
        }),
      );
    });
    expect(screen.getByTestId('text-pending')).toHaveTextContent('false');
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'text' })),
    );
    expect(mockAudio.resumeOutput).toHaveBeenCalledTimes(1);
    expect(
      mockSockets[0].send.mock.calls.filter(
        ([payload]) =>
          payload ===
          JSON.stringify({ realtimeInput: { text: 'Typed question' } }),
      ),
    ).toHaveLength(2);
  });

  it('waits for the final pause watermark before committing an already terminal reply', async () => {
    jest.useFakeTimers();
    const pausedAudio = createDeferred<void>();
    render(<Harness />);
    await startAndOpen();
    await makeReady();
    const callbacks = mockActivateAudio.mock.calls[0][0] as {
      onPlaybackProgress: (turnIndex: number, playedBytes: number) => void;
    };
    act(() => {
      mockSockets[0].message(
        serverEvent({
          inputTranscripts: ['Question'],
          outputTranscripts: ['First.'],
          audioChunks: [new ArrayBuffer(4)],
        }),
      );
      callbacks.onPlaybackProgress(1, 4);
      mockSockets[0].message(
        serverEvent({
          outputTranscripts: ['Second.'],
          audioChunks: [new ArrayBuffer(4)],
          turnComplete: true,
        }),
      );
      jest.advanceTimersByTime(450);
    });
    mockAudio.pauseOutput.mockReturnValueOnce(pausedAudio.promise);
    fireEvent.click(screen.getByRole('button', { name: 'pause' }));
    await act(async () => jest.advanceTimersByTime(50));
    expect(mockCommitTurn).not.toHaveBeenCalled();
    await act(async () => {
      callbacks.onPlaybackProgress(1, 8);
      pausedAudio.resolve();
    });
    expect(mockCommitTurn).toHaveBeenCalledWith(
      'session-1',
      expect.objectContaining({
        played_answer_transcript: 'First.Second.',
        interrupted: true,
      }),
    );
  });

  it('pauses on temporary backgrounding and does not resume on visibility alone', async () => {
    const visibility = jest.spyOn(document, 'hidden', 'get');
    try {
      render(<Harness />);
      await startAndOpen();
      await makeReady();
      act(() => {
        visibility.mockReturnValue(true);
        document.dispatchEvent(new Event('visibilitychange'));
        document.dispatchEvent(new Event('visibilitychange'));
      });
      expect(screen.getByTestId('paused')).toHaveTextContent('true');
      act(() => {
        visibility.mockReturnValue(false);
        document.dispatchEvent(new Event('visibilitychange'));
      });
      expect(screen.getByTestId('paused')).toHaveTextContent('true');
      expect(mockAudio.resumeOutput).not.toHaveBeenCalled();
      expect(mockSockets[0].close).not.toHaveBeenCalled();
      expect(mockEndSession).not.toHaveBeenCalled();
      expect(
        mockTrackEvent.mock.calls.filter(
          ([name]) => name === 'learner_voice_follow_up_pause',
        ),
      ).toEqual([
        [
          'learner_voice_follow_up_pause',
          {
            shifu_bid: 'course-1',
            outline_bid: 'lesson-1',
            learning_mode: 'read',
            surface: 'read_content',
            reason: 'page_hidden',
          },
        ],
      ]);
    } finally {
      visibility.mockRestore();
    }
  });

  it.each(['end', 'close', 'pagehide', 'scope', 'unmount'] as const)(
    'fully releases a paused session on %s',
    async action => {
      const { rerender, unmount } = render(<Harness />);
      await startAndOpen();
      await makeReady();
      fireEvent.click(screen.getByRole('button', { name: 'pause' }));
      await act(async () => {
        if (action === 'pagehide') window.dispatchEvent(new Event('pagehide'));
        else if (action === 'scope')
          rerender(<Harness outlineBid='lesson-2' />);
        else if (action === 'unmount') unmount();
        else fireEvent.click(screen.getByRole('button', { name: action }));
      });
      expect(mockSockets[0].close).toHaveBeenCalledTimes(1);
      expect(mockAudio.stop).toHaveBeenCalledTimes(1);
      if (action === 'pagehide' || action === 'unmount') {
        expect(mockFinalizeSession).toHaveBeenCalledTimes(1);
        expect(mockEndSession).not.toHaveBeenCalled();
      } else {
        expect(mockEndSession).toHaveBeenCalledTimes(1);
      }
      expect(
        mockTrackEvent.mock.calls.filter(
          ([name]) => name === 'learner_voice_follow_up_session_end',
        ),
      ).toEqual([
        [
          'learner_voice_follow_up_session_end',
          {
            shifu_bid: 'course-1',
            outline_bid: 'lesson-1',
            learning_mode: 'read',
            surface: 'read_content',
            duration_ms: expect.any(Number),
            had_exchange: false,
            end_reason:
              action === 'pagehide'
                ? 'page_hidden'
                : action === 'scope' || action === 'unmount'
                  ? 'lesson_changed'
                  : `user_${action}`,
          },
        ],
      ]);
    },
  );

  it('lazily renews once after expiry only when old played history has finalized', async () => {
    jest.useFakeTimers();
    const stopAudio = createDeferred<void>();
    const expiresAt = Date.now() + 10_000;
    mockCreateSession.mockResolvedValueOnce(sessionResponse(expiresAt));
    render(<Harness />);
    fireEvent.click(screen.getByRole('button', { name: 'text' }));
    await waitFor(() => expect(mockSockets).toHaveLength(1));
    act(() => mockSockets[0].open());
    await makeReady();
    const callbacks = mockActivateAudio.mock.calls[0][0] as {
      onPlaybackProgress: (turnIndex: number, playedBytes: number) => void;
    };
    act(() => {
      mockSockets[0].message(
        serverEvent({
          outputTranscripts: ['Heard answer'],
          audioChunks: [new ArrayBuffer(4)],
        }),
      );
      callbacks.onPlaybackProgress(1, 4);
    });
    mockAudio.stop.mockReturnValueOnce(stopAudio.promise);
    await act(async () => jest.advanceTimersByTime(10_001));
    expect(screen.getByTestId('state')).toHaveTextContent('ended');
    expect(screen.getByTestId('warning')).toHaveTextContent('false');
    expect(screen.getByTestId('error')).toBeEmptyDOMElement();
    expect(screen.getByTestId('transcripts')).toHaveTextContent('Heard answer');
    expect(mockCreateSession).toHaveBeenCalledTimes(1);
    mockCreateSession.mockResolvedValueOnce({
      ...sessionResponse(),
      session_bid: 'session-2',
    });

    fireEvent.click(screen.getByRole('button', { name: 'interrupt-text' }));
    fireEvent.click(screen.getByRole('button', { name: 'interrupt-text' }));
    expect(mockActivateAudio).toHaveBeenCalledTimes(2);
    expect(mockRequestMicrophone).not.toHaveBeenCalled();
    expect(mockCreateSession).toHaveBeenCalledTimes(1);
    await act(async () => stopAudio.resolve());
    expect(mockCommitTurn).toHaveBeenCalledWith(
      'session-1',
      expect.objectContaining({
        user_transcript: 'Typed question',
        played_answer_transcript: 'Heard answer',
      }),
    );
    expect(mockEndSession).toHaveBeenCalledWith('session-1', 'timeout');
    expect(mockCreateSession).toHaveBeenCalledTimes(2);
    expect(mockEndSession.mock.invocationCallOrder[0]).toBeLessThan(
      mockCreateSession.mock.invocationCallOrder[1],
    );
    expect(mockReleaseExclusive).not.toHaveBeenCalled();
    act(() => mockSockets[1].open());
    await makeReady(mockSockets[1]);
    expect(
      mockSockets[1].send.mock.calls.filter(
        ([payload]) =>
          payload ===
          JSON.stringify({ realtimeInput: { text: 'Next question' } }),
      ),
    ).toHaveLength(1);
    expect(mockSockets[1].send).not.toHaveBeenCalledWith(
      JSON.stringify({ realtimeInput: { text: 'Typed question' } }),
    );
    expect(
      mockTrackEvent.mock.calls.filter(
        ([name]) => name === 'learner_voice_follow_up_attempt',
      ),
    ).toHaveLength(2);
    expect(
      mockTrackEvent.mock.calls.filter(
        ([name]) => name === 'learner_voice_follow_up_session_end',
      ),
    ).toHaveLength(1);
  });

  it('allows a later explicit renewal after the old binding end request failed', async () => {
    jest.useFakeTimers();
    mockCreateSession.mockResolvedValueOnce(
      sessionResponse(Date.now() + 1_000),
    );
    mockEndSession.mockRejectedValueOnce(
      new Error('private end transport error'),
    );
    render(<Harness />);
    await startAndOpen();
    await makeReady();
    await act(async () => jest.advanceTimersByTime(1_001));
    expect(mockEndSession).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId('error')).toBeEmptyDOMElement();
    mockCreateSession.mockResolvedValueOnce({
      ...sessionResponse(),
      session_bid: 'session-2',
    });
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'text' })),
    );
    expect(mockCreateSession).toHaveBeenCalledTimes(2);
    expect(mockSockets).toHaveLength(2);
    act(() => mockSockets[1].open());
    await makeReady(mockSockets[1]);
    expect(mockSockets[1].send).toHaveBeenCalledWith(
      JSON.stringify({ realtimeInput: { text: 'Typed question' } }),
    );
  });

  it('bounds retained-history retries and mints only after an explicit successful retry', async () => {
    jest.useFakeTimers();
    const onTextResult = jest.fn();
    mockCreateSession.mockResolvedValueOnce(
      sessionResponse(Date.now() + 1_000),
    );
    mockCommitTurn.mockReturnValue(new Promise(() => {}));
    mockFinalizeSession.mockReturnValue(new Promise(() => {}));
    render(<Harness onTextResult={onTextResult} />);
    await startAndOpen();
    await makeReady();
    act(() => {
      mockSockets[0].message(
        serverEvent({
          inputTranscripts: ['Previous question'],
          outputTranscripts: ['Previous answer'],
          audioChunks: [new ArrayBuffer(4)],
        }),
      );
      mockActivateAudio.mock.calls[0][0].onPlaybackProgress(1, 4);
    });
    await act(async () => jest.advanceTimersByTime(1_001));
    // The first closing budget expires independently of any new interaction.
    for (let elapsed = 0; elapsed < 25_000; elapsed += 1_000)
      await act(async () => jest.advanceTimersByTime(1_000));
    expect(mockCreateSession).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId('error')).toBeEmptyDOMElement();
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'text' })),
    );
    expect(mockCreateSession).toHaveBeenCalledTimes(1);
    for (let elapsed = 0; elapsed < 25_000; elapsed += 1_000)
      await act(async () => jest.advanceTimersByTime(1_000));
    expect(screen.getByTestId('state')).toHaveTextContent('ended');
    expect(onTextResult).toHaveBeenCalledWith(false);
    expect(mockCreateSession).toHaveBeenCalledTimes(1);
    expect(mockRequestMicrophone).not.toHaveBeenCalled();
    expect(mockSockets).toHaveLength(1);
    expect(JSON.stringify(mockTrackEvent.mock.calls)).not.toContain(
      'Typed question',
    );
    expect(JSON.stringify(mockTrackEvent.mock.calls)).not.toContain(
      'auth_tokens',
    );
    mockFinalizeSession.mockResolvedValue({});
    mockCreateSession.mockResolvedValueOnce({
      ...sessionResponse(),
      session_bid: 'session-2',
    });
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'text' })),
    );
    expect(mockCreateSession).toHaveBeenCalledTimes(2);
    expect(mockFinalizeSession).toHaveBeenLastCalledWith(
      'session-1',
      [
        expect.objectContaining({
          user_transcript: 'Previous question',
          played_answer_transcript: 'Previous answer',
        }),
      ],
      'timeout',
    );
    act(() => mockSockets[1].open());
    await makeReady(mockSockets[1]);
    expect(
      mockSockets[1].send.mock.calls.filter(
        ([payload]) =>
          payload ===
          JSON.stringify({ realtimeInput: { text: 'Typed question' } }),
      ),
    ).toHaveLength(1);
  });

  it('does not start a second closing budget when renewal was requested before finalization failed', async () => {
    jest.useFakeTimers();
    const onTextResult = jest.fn();
    mockCreateSession.mockResolvedValueOnce(
      sessionResponse(Date.now() + 1_000),
    );
    mockCommitTurn.mockReturnValue(new Promise(() => {}));
    mockFinalizeSession.mockReturnValue(new Promise(() => {}));
    render(<Harness onTextResult={onTextResult} />);
    await startAndOpen();
    await makeReady();
    act(() => {
      mockSockets[0].message(
        serverEvent({
          inputTranscripts: ['Previous question'],
          outputTranscripts: ['Previous answer'],
          audioChunks: [new ArrayBuffer(4)],
        }),
      );
      mockActivateAudio.mock.calls[0][0].onPlaybackProgress(1, 4);
    });
    await act(async () => jest.advanceTimersByTime(1_001));
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'text' })),
    );
    expect(screen.getByTestId('state')).toHaveTextContent('connecting');
    expect(mockCreateSession).toHaveBeenCalledTimes(1);
    for (let elapsed = 0; elapsed < 25_000; elapsed += 1_000)
      await act(async () => jest.advanceTimersByTime(1_000));

    expect(screen.getByTestId('state')).toHaveTextContent('ended');
    expect(onTextResult).toHaveBeenCalledWith(false);
    expect(mockCreateSession).toHaveBeenCalledTimes(1);
    expect(mockSockets).toHaveLength(1);
    const finalizationRequests = mockFinalizeSession.mock.calls.length;
    await act(async () => jest.advanceTimersByTime(1_000));
    expect(mockFinalizeSession).toHaveBeenCalledTimes(finalizationRequests);

    mockFinalizeSession.mockResolvedValue({});
    mockCreateSession.mockResolvedValueOnce({
      ...sessionResponse(),
      session_bid: 'session-2',
    });
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'text' })),
    );
    expect(mockFinalizeSession).toHaveBeenCalledTimes(finalizationRequests + 1);
    expect(mockCreateSession).toHaveBeenCalledTimes(2);
    act(() => mockSockets[1].open());
    await makeReady(mockSockets[1]);
    expect(
      mockSockets[1].send.mock.calls.filter(
        ([payload]) =>
          payload ===
          JSON.stringify({ realtimeInput: { text: 'Typed question' } }),
      ),
    ).toHaveLength(1);
  });

  it('retires an expired paused credential on the next click even if its background timer was frozen', async () => {
    jest.useFakeTimers();
    const expiresAt = Date.now() + 1_000;
    mockCreateSession.mockResolvedValueOnce(sessionResponse(expiresAt));
    render(<Harness />);
    await startAndOpen();
    await makeReady();
    fireEvent.click(screen.getByRole('button', { name: 'pause' }));
    jest.spyOn(performance, 'now').mockReturnValue(performance.now() + 1001);
    mockCreateSession.mockResolvedValueOnce({
      ...sessionResponse(),
      session_bid: 'session-2',
    });
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'microphone' })),
    );
    expect(mockAudio.resumeOutput).not.toHaveBeenCalled();
    expect(mockAudio.stop).toHaveBeenCalledTimes(1);
    expect(mockCreateSession).toHaveBeenCalledTimes(2);
    expect(mockRequestMicrophone).toHaveBeenCalledTimes(1);
    expect(mockSockets[0].close).toHaveBeenCalledTimes(1);
    expect(mockEndSession).toHaveBeenCalledWith('session-1', 'timeout');
    expect(mockTrackEvent).not.toHaveBeenCalledWith(
      'learner_voice_follow_up_resume',
      expect.anything(),
    );
  });

  it.each(
    ['checking', 'warming', 'unavailable'].flatMap(readiness =>
      ['text', 'microphone'].map(action => ({ readiness, action })),
    ),
  )(
    'retires a frozen expired session before rejecting $action while $readiness',
    async ({ readiness, action }) => {
      jest.useFakeTimers();
      const expiresAt = Date.now() + 1_000;
      mockCreateSession.mockResolvedValueOnce(sessionResponse(expiresAt));
      const onTextResult = jest.fn();
      const { rerender } = render(<Harness onTextResult={onTextResult} />);
      await startAndOpen();
      await makeReady();
      fireEvent.click(screen.getByRole('button', { name: 'pause' }));
      jest.spyOn(performance, 'now').mockReturnValue(performance.now() + 1001);
      mockReadiness = readiness;
      rerender(<Harness onTextResult={onTextResult} />);
      mockTrackEvent.mockClear();

      await act(async () =>
        fireEvent.click(screen.getByRole('button', { name: action })),
      );
      expect(screen.getByTestId('state')).toHaveTextContent('ended');
      expect(screen.getByTestId('open')).toHaveTextContent('true');
      expect(mockAudio.stop).toHaveBeenCalledTimes(1);
      expect(mockAudio.resumeOutput).not.toHaveBeenCalled();
      expect(mockSockets[0].close).toHaveBeenCalledTimes(1);
      expect(mockEndSession).toHaveBeenCalledWith('session-1', 'timeout');
      expect(mockRequestMicrophone).not.toHaveBeenCalled();
      expect(mockCreateSession).toHaveBeenCalledTimes(1);
      if (action === 'text') expect(onTextResult).toHaveBeenCalledWith(false);
      expect(mockTrackEvent.mock.calls.map(([name]) => name)).toEqual([
        'learner_voice_follow_up_session_end',
      ]);
      await act(async () => jest.advanceTimersByTime(3000));
      expect(mockEndSession).toHaveBeenCalledTimes(1);
      expect(mockCreateSession).toHaveBeenCalledTimes(1);

      mockReadiness = 'ready';
      rerender(<Harness onTextResult={onTextResult} />);
      expect(mockCreateSession).toHaveBeenCalledTimes(1);
      await act(async () =>
        fireEvent.click(screen.getByRole('button', { name: 'text' })),
      );
      expect(mockCreateSession).toHaveBeenCalledTimes(2);
    },
  );

  it('does not resume or start another connection from duplicate input while validation is pending', async () => {
    const validation = createDeferred<object>();
    render(<Harness />);
    await startAndOpen();
    await makeReady();
    fireEvent.click(screen.getByRole('button', { name: 'pause' }));
    expect(mockAudio.setAuthorizationDeadline).not.toHaveBeenCalledWith(0);
    mockHeartbeatSession.mockReturnValueOnce(validation.promise);
    fireEvent.click(screen.getByRole('button', { name: 'text' }));
    fireEvent.click(screen.getByRole('button', { name: 'text' }));
    fireEvent.click(screen.getByRole('button', { name: 'microphone' }));
    expect(mockAudio.resumeOutput).toHaveBeenCalledTimes(1);
    expect(mockHeartbeatSession).toHaveBeenCalledTimes(1);
    expect(mockRequestMicrophone).not.toHaveBeenCalled();
    await act(async () => validation.resolve({}));
    expect(
      mockSockets[0].send.mock.calls.filter(
        ([payload]) =>
          payload ===
          JSON.stringify({ realtimeInput: { text: 'Typed question' } }),
      ),
    ).toHaveLength(1);
    expect(
      mockTrackEvent.mock.calls.filter(
        ([name]) => name === 'learner_voice_follow_up_resume',
      ),
    ).toHaveLength(1);
    expect(
      mockTrackEvent.mock.calls.filter(
        ([name]) => name === 'learner_voice_follow_up_text_submit',
      ),
    ).toHaveLength(1);
    expect(mockCreateSession).toHaveBeenCalledTimes(1);
  });

  it('ignores stale resume validation failure after a second pause', async () => {
    const validation = createDeferred<object>();
    const onTextResult = jest.fn();
    render(<Harness onTextResult={onTextResult} />);
    await startAndOpen();
    await makeReady();
    fireEvent.click(screen.getByRole('button', { name: 'pause' }));
    mockHeartbeatSession.mockReturnValueOnce(validation.promise);
    fireEvent.click(screen.getByRole('button', { name: 'text' }));
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'pause' })),
    );
    await act(async () =>
      validation.reject(new Error('private network error')),
    );
    expect(onTextResult).toHaveBeenCalledWith(false);
    expect(screen.getByTestId('paused')).toHaveTextContent('true');
    expect(screen.getByTestId('error')).toBeEmptyDOMElement();
    expect(mockAudio.stop).not.toHaveBeenCalled();
    expect(mockEndSession).not.toHaveBeenCalled();
    expect(mockTrackEvent).not.toHaveBeenCalledWith(
      'learner_voice_follow_up_resume',
      expect.anything(),
    );
  });

  it('tolerates transient background heartbeat failure and revalidates on deliberate resume', async () => {
    jest.useFakeTimers();
    render(<Harness />);
    await startAndOpen();
    await makeReady();
    fireEvent.click(screen.getByRole('button', { name: 'pause' }));
    mockHeartbeatSession.mockRejectedValueOnce({ status: 503 });
    await act(async () => jest.advanceTimersByTime(15_000));
    expect(screen.getByTestId('paused')).toHaveTextContent('true');
    expect(screen.getByTestId('error')).toBeEmptyDOMElement();
    expect(mockEndSession).not.toHaveBeenCalled();
    expect(mockSockets[0].close).not.toHaveBeenCalled();
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'text' })),
    );
    expect(mockHeartbeatSession).toHaveBeenCalledTimes(2);
    expect(mockAudio.resumeOutput).toHaveBeenCalledTimes(1);
    expect(mockCreateSession).toHaveBeenCalledTimes(1);
    expect(mockSockets[0].send).toHaveBeenCalledWith(
      JSON.stringify({ realtimeInput: { text: 'Typed question' } }),
    );
  });

  it.each([{ code: 1001, status: 200 }, { status: 403 }])(
    'does not hide heartbeat authentication rejection while paused (%j)',
    async error => {
      jest.useFakeTimers();
      render(<Harness />);
      await startAndOpen();
      await makeReady();
      fireEvent.click(screen.getByRole('button', { name: 'pause' }));
      mockHeartbeatSession.mockRejectedValueOnce(error);
      await act(async () => jest.advanceTimersByTime(15_000));
      expect(screen.getByTestId('state')).toHaveTextContent('ended');
      expect(screen.getByTestId('paused')).toHaveTextContent('false');
      expect(screen.getByTestId('error')).toHaveTextContent('server_error');
      expect(mockAudio.stop).toHaveBeenCalledTimes(1);
      expect(mockSockets[0].close).toHaveBeenCalledTimes(1);
      expect(mockTrackEvent).not.toHaveBeenCalledWith(
        'learner_voice_follow_up_resume',
        expect.anything(),
      );
    },
  );

  it('bounds resume validation failure and returns the pending draft without reconnecting', async () => {
    jest.useFakeTimers();
    const onTextResult = jest.fn();
    render(<Harness onTextResult={onTextResult} />);
    await startAndOpen();
    await makeReady();
    fireEvent.click(screen.getByRole('button', { name: 'pause' }));
    mockHeartbeatSession.mockReturnValueOnce(new Promise(() => {}));
    fireEvent.click(screen.getByRole('button', { name: 'text' }));
    await act(async () => jest.advanceTimersByTime(5_000));
    expect(screen.getByTestId('state')).toHaveTextContent('ended');
    expect(onTextResult).toHaveBeenCalledWith(false);
    expect(mockCreateSession).toHaveBeenCalledTimes(1);
    expect(mockRequestMicrophone).not.toHaveBeenCalled();
    expect(mockSockets[0].send).not.toHaveBeenCalledWith(
      JSON.stringify({ realtimeInput: { text: 'Typed question' } }),
    );
    expect(mockTrackEvent).not.toHaveBeenCalledWith(
      'learner_voice_follow_up_resume',
      expect.anything(),
    );
    expect(JSON.stringify(mockTrackEvent.mock.calls)).not.toContain(
      'Typed question',
    );
  });

  it.each([false, true])(
    'excludes preview pause and resume analytics (tracking throws=%s)',
    async throwing => {
      if (throwing)
        mockTrackEvent.mockImplementation(() => {
          throw new Error('private tracking error');
        });
      render(<Harness previewMode />);
      await startAndOpen();
      await makeReady();
      fireEvent.click(screen.getByRole('button', { name: 'pause' }));
      await act(async () =>
        fireEvent.click(screen.getByRole('button', { name: 'text' })),
      );
      expect(mockTrackEvent).not.toHaveBeenCalled();
      expect(mockSockets[0].send).toHaveBeenCalledWith(
        JSON.stringify({ realtimeInput: { text: 'Typed question' } }),
      );
    },
  );

  it('keeps pause and resume operational when learner analytics fail', async () => {
    mockTrackEvent.mockImplementation(() => {
      throw new Error('private tracking error');
    });
    render(<Harness />);
    await startAndOpen();
    await makeReady();
    fireEvent.click(screen.getByRole('button', { name: 'pause' }));
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'text' })),
    );
    expect(screen.getByTestId('paused')).toHaveTextContent('false');
    expect(screen.getByTestId('error')).toBeEmptyDOMElement();
    expect(mockSockets[0].send).toHaveBeenCalledWith(
      JSON.stringify({ realtimeInput: { text: 'Typed question' } }),
    );
    expect(
      mockTrackEvent.mock.calls.filter(
        ([name]) =>
          name === 'learner_voice_follow_up_pause' ||
          name === 'learner_voice_follow_up_resume',
      ),
    ).toEqual([
      [
        'learner_voice_follow_up_pause',
        {
          shifu_bid: 'course-1',
          outline_bid: 'lesson-1',
          learning_mode: 'read',
          surface: 'read_content',
          reason: 'panel_closed',
        },
      ],
      [
        'learner_voice_follow_up_resume',
        {
          shifu_bid: 'course-1',
          outline_bid: 'lesson-1',
          learning_mode: 'read',
          surface: 'read_content',
        },
      ],
    ]);
  });

  it('ignores idle and classroom pause or resume operations without analytics', async () => {
    render(<Harness sessionScope='classroom' />);
    fireEvent.click(screen.getByRole('button', { name: 'pause' }));
    fireEvent.click(screen.getByRole('button', { name: 'text' }));
    fireEvent.click(screen.getByRole('button', { name: 'microphone' }));
    expect(mockAudio.pauseOutput).not.toHaveBeenCalled();
    expect(mockAudio.resumeOutput).not.toHaveBeenCalled();
    expect(mockCreateSession).not.toHaveBeenCalled();
    expect(mockTrackEvent).not.toHaveBeenCalled();
  });

  it('starts only on deliberate input and sends typed questions without microphone access', async () => {
    render(<Harness />);
    expect(mockCreateSession).not.toHaveBeenCalled();
    expect(mockTrackEvent).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'text' }));
    expect(mockActivateAudio).toHaveBeenCalledTimes(1);
    expect(mockRequestMicrophone).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'text' }));
    await waitFor(() => expect(mockSockets).toHaveLength(1));
    act(() => mockSockets[0].open());
    await makeReady();
    expect(mockSockets[0].send).toHaveBeenCalledWith(
      JSON.stringify({ realtimeInput: { text: 'Typed question' } }),
    );
    expect(
      mockTrackEvent.mock.calls.filter(
        ([name]) => name === 'learner_voice_follow_up_text_submit',
      ),
    ).toEqual([
      [
        'learner_voice_follow_up_text_submit',
        {
          shifu_bid: 'course-1',
          outline_bid: 'lesson-1',
          learning_mode: 'read',
          surface: 'read_content',
          submission_method: 'keyboard',
          interrupted: false,
        },
      ],
    ]);
    expect(screen.getByTestId('muted')).toHaveTextContent('true');
    expect(screen.getByTestId('transcripts')).toHaveTextContent(
      'Typed question',
    );
  });

  it.each([false, true])(
    'does not unlock a pending question on old completion (interrupted=%s)',
    async interrupted => {
      render(<Harness />);
      await startAndOpen();
      await makeReady();
      fireEvent.click(screen.getByRole('button', { name: 'text' }));
      act(() =>
        mockSockets[0].message(
          serverEvent({ audioChunks: [new ArrayBuffer(4)] }),
        ),
      );
      fireEvent.click(screen.getByRole('button', { name: 'interrupt-text' }));
      act(() =>
        mockSockets[0].message(
          serverEvent({
            interrupted,
            turnComplete: true,
            audioChunks: [new ArrayBuffer(4)],
          }),
        ),
      );
      expect(screen.getByTestId('text-pending')).toHaveTextContent('true');
      fireEvent.click(screen.getByRole('button', { name: 'text' }));
      const submissions = () =>
        mockTrackEvent.mock.calls.filter(
          ([name]) => name === 'learner_voice_follow_up_text_submit',
        );
      expect(submissions()).toHaveLength(2);
      act(() =>
        mockSockets[0].message(
          serverEvent({ audioChunks: [new ArrayBuffer(4)] }),
        ),
      );
      expect(screen.getByTestId('text-pending')).toHaveTextContent('false');
      fireEvent.click(screen.getByRole('button', { name: 'text' }));
      expect(submissions()).toHaveLength(3);
    },
  );

  it('interrupts typed answers, drops late playback, and saves each question once', async () => {
    jest.useFakeTimers();
    const onTurnCommitted = jest.fn();
    render(<Harness onTurnCommitted={onTurnCommitted} />);
    await startAndOpen();
    await makeReady();
    fireEvent.click(screen.getByRole('button', { name: 'text' }));
    act(() =>
      mockSockets[0].message(
        serverEvent({
          outputTranscripts: ['Heard'],
          audioChunks: [new ArrayBuffer(4)],
        }),
      ),
    );
    act(() => mockActivateAudio.mock.calls[0][0].onPlaybackProgress(1, 4));
    fireEvent.click(screen.getByRole('button', { name: 'interrupt-text' }));
    expect(mockAudio.interruptPlayback).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole('button', { name: 'interrupt-text' }));
    const sentText = mockSockets[0].send.mock.calls.filter(([message]) =>
      String(message).includes('realtimeInput'),
    );
    expect(sentText).toHaveLength(2);
    act(() =>
      mockSockets[0].message(
        serverEvent({
          outputTranscripts: ['Heard then unheard'],
          audioChunks: [new ArrayBuffer(4)],
        }),
      ),
    );
    expect(mockAudio.enqueueOutput).toHaveBeenCalledTimes(1);
    act(() => mockSockets[0].message(serverEvent({ interrupted: true })));
    act(() => mockSockets[0].message(serverEvent({ turnComplete: true })));
    act(() =>
      mockSockets[0].message(
        serverEvent({
          outputTranscripts: ['Next answer'],
          audioChunks: [new ArrayBuffer(4)],
          turnComplete: true,
        }),
      ),
    );
    act(() => mockActivateAudio.mock.calls[0][0].onPlaybackComplete(2));
    await act(async () => {
      jest.advanceTimersByTime(501);
    });
    expect(mockCommitTurn).toHaveBeenCalledTimes(2);
    expect(mockCommitTurn).toHaveBeenNthCalledWith(
      1,
      'session-1',
      expect.objectContaining({
        turn_index: 1,
        user_transcript: 'Typed question',
        played_answer_transcript: 'Heard',
        interrupted: true,
      }),
    );
    expect(mockCommitTurn).toHaveBeenNthCalledWith(
      2,
      'session-1',
      expect.objectContaining({
        turn_index: 2,
        user_transcript: 'Next question',
        played_answer_transcript: 'Next answer',
      }),
    );
    expect(mockTrackEvent).toHaveBeenCalledWith(
      'learner_voice_follow_up_text_submit',
      {
        shifu_bid: 'course-1',
        outline_bid: 'lesson-1',
        learning_mode: 'read',
        surface: 'read_content',
        submission_method: 'button',
        interrupted: true,
      },
    );
    expect(JSON.stringify(mockTrackEvent.mock.calls)).not.toMatch(
      /Typed question|Heard|Next answer|ephemeral/,
    );
  });

  it('keeps keyboard and playback working after optional microphone denial', async () => {
    mockRequestMicrophone.mockRejectedValue(
      new DOMException('Denied', 'NotAllowedError'),
    );
    render(<Harness />);
    fireEvent.click(screen.getByRole('button', { name: 'microphone' }));
    expect(mockRequestMicrophone).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(mockSockets).toHaveLength(1));
    act(() => mockSockets[0].open());
    await makeReady();
    expect(screen.getByTestId('microphone-error')).toHaveTextContent(
      'microphone_denied',
    );
    expect(screen.getByTestId('error')).toBeEmptyDOMElement();
    fireEvent.click(screen.getByRole('button', { name: 'text' }));
    expect(mockSockets[0].send).toHaveBeenCalledWith(
      JSON.stringify({ realtimeInput: { text: 'Typed question' } }),
    );
    expect(mockTrackEvent).toHaveBeenCalledWith(
      'learner_voice_follow_up_microphone_result',
      {
        shifu_bid: 'course-1',
        outline_bid: 'lesson-1',
        learning_mode: 'read',
        surface: 'read_content',
        enabled: true,
        outcome: 'failed',
        error_code: 'microphone_denied',
      },
    );
  });

  it('cancels a pending permission on editing and releases its late stream exactly once', async () => {
    const permission = createDeferred<MediaStream>();
    const stop = jest.fn();
    mockRequestMicrophone.mockReturnValue(permission.promise);
    render(<Harness />);
    fireEvent.click(screen.getByRole('button', { name: 'microphone' }));
    fireEvent.click(screen.getByRole('button', { name: 'microphone' }));
    expect(mockRequestMicrophone).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole('button', { name: 'edit' }));
    await act(async () =>
      permission.resolve({
        getTracks: () => [{ stop }],
      } as unknown as MediaStream),
    );
    expect(stop).toHaveBeenCalledTimes(1);
    expect(mockAudio.attachMicrophone).not.toHaveBeenCalled();
    expect(
      mockTrackEvent.mock.calls.filter(
        ([name]) => name === 'learner_voice_follow_up_microphone_result',
      ),
    ).toEqual([
      [
        'learner_voice_follow_up_microphone_result',
        {
          shifu_bid: 'course-1',
          outline_bid: 'lesson-1',
          learning_mode: 'read',
          surface: 'read_content',
          enabled: true,
          outcome: 'cancelled',
          error_code: 'none',
        },
      ],
    ]);
  });

  it.each([false, true])(
    'new input tracking is fail-open (reject=%s)',
    async rejected => {
      mockTrackEvent.mockImplementation(() => {
        if (rejected) return Promise.reject(new Error('analytics blocked'));
        throw new Error('analytics blocked');
      });
      render(<Harness />);
      fireEvent.click(screen.getByRole('button', { name: 'text' }));
      await waitFor(() => expect(mockSockets).toHaveLength(1));
      act(() => mockSockets[0].open());
      await makeReady();
      expect(mockSockets[0].send).toHaveBeenCalledWith(
        JSON.stringify({ realtimeInput: { text: 'Typed question' } }),
      );
      act(() => mockSockets[0].message(serverEvent({ turnComplete: true })));
      fireEvent.click(screen.getByRole('button', { name: 'microphone' }));
      await waitFor(() =>
        expect(mockAudio.attachMicrophone).toHaveBeenCalledTimes(1),
      );
    },
  );

  beforeAll(() => {
    Object.defineProperty(global, 'WebSocket', {
      configurable: true,
      value: MockWebSocket,
    });
  });

  beforeEach(() => {
    mockOwner.mockResolvedValue({
      operation_status: 'missing',
      admission_revision: null,
      rotation_enabled: false,
    });
    mockReadiness = 'ready';
    jest.useRealTimers();
    jest.clearAllMocks();
    mockTrackEvent.mockReset();
    mockParseServerMessage.mockReset();
    mockSockets.length = 0;
    mockActivateAudio.mockReset().mockResolvedValue(mockAudio);
    mockRequestMicrophone
      .mockReset()
      .mockResolvedValue({ getTracks: () => [{ stop: jest.fn() }] });
    mockCreateSession.mockReset().mockResolvedValue(sessionResponse());
    mockOperationStatus.mockReset().mockRejectedValue({ status: 404 });
    mockHeartbeatSession.mockReset().mockResolvedValue({});
    mockCommitTurn.mockReset().mockResolvedValue({});
    mockFinalizeSession.mockReset().mockResolvedValue({});
    mockAudio.pauseOutput.mockReset().mockResolvedValue(undefined);
    mockAudio.resumeOutput.mockReset().mockResolvedValue(undefined);
    mockAudio.stop.mockReset().mockResolvedValue(undefined);
    mockAudio.interruptPlayback.mockReset().mockResolvedValue(undefined);
    mockEndSession.mockReset().mockResolvedValue({});
    mockNeedsGptRestart.mockReset();
    mockNeedsGptRestart.mockImplementation((text: string) =>
      jest.requireActual('./gpt-live-connection').needsGptRestart(text),
    );
    mockResolveWebSocketUrl.mockReturnValue(
      'wss://generativelanguage.googleapis.com/constrained?access_token=ephemeral',
    );
    mockEncodeAudio.mockImplementation(
      (frame: ArrayBuffer) => `encoded-audio-${frame.byteLength}`,
    );
    mockParseServerMessage.mockReturnValue(null);
  });

  const setupGptPeer = (rotation = false, expiresInMs = 900_000) => {
    const speaker = { kind: 'audio', enabled: true };
    const disconnect = jest.fn();
    mockAudio.connectPeer.mockReturnValue(disconnect);
    const channel = {
      readyState: 'open',
      send: jest.fn(),
      onmessage: (_event: { data: string }) => {},
    };
    const peer = {
      getReceivers: () => [{ track: speaker }],
      createDataChannel: () => channel,
      createOffer: jest
        .fn()
        .mockResolvedValue({ type: 'offer', sdp: 'v=0 offer' }),
      setLocalDescription: jest.fn(),
      iceGatheringState: 'complete',
      localDescription: { sdp: 'v=0 offer' },
      setRemoteDescription: jest.fn(),
      close: jest.fn(),
    };
    globalThis.RTCPeerConnection = jest.fn(
      () => peer,
    ) as unknown as typeof RTCPeerConnection;
    const event = (
      type: string,
      delta = '',
      start_ms = 0,
      end_ms = start_ms + 10,
      client_event_id?: string,
    ) =>
      channel.onmessage({
        data: JSON.stringify({
          type,
          delta,
          start_ms,
          end_ms,
          client_event_id,
        }),
      });
    mockCreateSession
      .mockResolvedValueOnce({ operation_status: 'offer_required' })
      .mockImplementationOnce(async (_course, _outline, payload) => ({
        session_bid: 'gpt-session',
        rotation_enabled: rotation,
        admission_revision: 'revision',
        ownership_timeout_ms: 10000,
        request_bid: payload.request_bid,
        webrtc_answer: 'v=0 answer',
        initial_question_accepted: payload.initial_question ? true : undefined,
        expires_in_ms: expiresInMs,
        heartbeat_interval_ms: 3000,
        operation_status: 'issued',
      }));
    const playback = (active: boolean) =>
      mockAudio.connectPeer.mock.calls.find(
        ([connected]) => connected === peer,
      )?.[1]?.(active);
    return { channel, peer, event, disconnect, speaker, playback };
  };

  it('renews a rotated Gemini session without waiting for the previous finalization', async () => {
    jest.useFakeTimers();
    mockOwner.mockResolvedValue({
      operation_status: 'issued',
      admission_revision: 'revision-1',
      rotation_enabled: true,
    });
    mockOperationStatus.mockImplementation(
      async (_shifu, _outline, requestBid) => ({
        request_bid: requestBid,
        operation_status: 'issued',
        rotation_enabled: true,
        session_bid: 'session-1',
        admission_revision: 'revision-1',
        ownership_current: true,
      }),
    );
    const turn = createDeferred<object>();
    mockCommitTurn.mockReturnValue(turn.promise);
    mockCreateSession.mockImplementationOnce(
      async (_course, _outline, payload) => ({
        ...sessionResponse(Date.now() + 1_000),
        session_bid: 'session-1',
        request_bid: payload.request_bid,
        admission_revision: 'revision-1',
        rotation_enabled: true,
        ownership_timeout_ms: 10_000,
        operation_status: 'issued',
      }),
    );
    render(<Harness />);
    fireEvent.click(screen.getByRole('button', { name: 'microphone' }));
    await waitFor(() => expect(mockSockets).toHaveLength(1));
    act(() => mockSockets[0].open());
    await makeReady();
    act(() => {
      mockSockets[0].message(
        serverEvent({
          inputTranscripts: ['Question?'],
          outputTranscripts: ['Answer.'],
          audioChunks: [new ArrayBuffer(4)],
          turnComplete: true,
        }),
      );
      mockActivateAudio.mock.calls[0][0].onPlaybackProgress(1, 4);
    });
    const created = mockCreateSession.mock.calls.length;
    let saved = false;
    void turn.promise.then(() => {
      saved = true;
    });
    await act(async () => jest.advanceTimersByTimeAsync(1_500));
    expect(saved).toBe(false);
    expect(mockCreateSession.mock.calls.length).toBeGreaterThan(created);
    expect(screen.getByTestId('error')).toBeEmptyDOMElement();
  });

  describe('GPT restart', () => {
    const original = globalThis.RTCPeerConnection;
    const question =
      'First 🌏 ' + 'What does this loop do? '.repeat(210) + 'Last';
    const globals = {
      TextEncoder: globalThis.TextEncoder,
      TextDecoder: globalThis.TextDecoder,
    };
    beforeEach(() => {
      Object.assign(globalThis, { TextEncoder, TextDecoder });
      jest.useFakeTimers();
    });
    afterEach(() => {
      globalThis.RTCPeerConnection = original;
      Object.assign(globalThis, globals);
      jest.useRealTimers();
      Object.defineProperty(document, 'hidden', {
        configurable: true,
        value: false,
      });
    });

    it('waits for this page to save the GPT exchange before automatic renewal', async () => {
      const turn = createDeferred<object>();
      mockCommitTurn.mockReturnValue(turn.promise);
      mockOwner.mockResolvedValue({
        operation_status: 'issued',
        admission_revision: 'revision',
        rotation_enabled: true,
      });
      mockOperationStatus.mockImplementation(
        async (_shifu, _outline, requestBid) => ({
          request_bid: requestBid,
          operation_status: 'issued',
          rotation_enabled: true,
          session_bid: 'gpt-session',
          admission_revision: 'revision',
          ownership_current: true,
        }),
      );
      const { event } = setupGptPeer(true, 1_000);
      render(<Harness />);
      await act(async () =>
        fireEvent.click(screen.getByRole('button', { name: 'microphone' })),
      );
      await act(async () => event('session.started'));
      expect(screen.getByTestId('state')).toHaveTextContent('listening');
      expect(screen.getByTestId('muted')).toHaveTextContent('false');
      act(() => {
        event('session.input_transcript.delta', 'Question?', 20, 80);
        event('session.output_transcript.delta', 'Answer.', 100, 200);
      });
      const created = mockCreateSession.mock.calls.length;
      await act(async () => jest.advanceTimersByTimeAsync(1_500));
      expect(mockCommitTurn).toHaveBeenCalledWith(
        'gpt-session',
        expect.objectContaining({
          user_transcript: 'Question?',
          played_answer_transcript: 'Answer.',
        }),
      );
      expect(mockCreateSession).toHaveBeenCalledTimes(created);

      await act(async () => turn.resolve({}));
      expect(mockCreateSession.mock.calls.length).toBeGreaterThan(created);
    });

    it('clears a tokenizer load failure after the next GPT question is accepted', async () => {
      const { channel, event } = setupGptPeer();
      mockNeedsGptRestart.mockRejectedValueOnce(
        new Error('tokenizer chunk failed'),
      );
      render(<Harness question={'Explain the loop. '.repeat(40)} />);
      await act(async () =>
        fireEvent.click(screen.getByRole('button', { name: 'microphone' })),
      );
      act(() => event('session.started'));
      await act(async () =>
        fireEvent.click(screen.getByRole('button', { name: 'text' })),
      );
      expect(screen.getByTestId('state')).toHaveTextContent('listening');
      expect(screen.getByTestId('error')).toHaveTextContent(
        'session_create_failed',
      );

      await act(async () =>
        fireEvent.click(screen.getByRole('button', { name: 'interrupt-text' })),
      );
      expect(channel.send).toHaveBeenCalledWith(
        expect.stringContaining('Next question'),
      );
      expect(screen.getByTestId('error')).toBeEmptyDOMElement();
      expect(screen.getByTestId('state')).toHaveTextContent('listening');
    });

    it('continues startup when pause cancels only the unsent draft during tokenizer load', async () => {
      const gate = createDeferred<boolean>();
      mockNeedsGptRestart.mockReturnValueOnce(gate.promise);
      setupGptPeer();
      render(<Harness question={'Explain the loop. '.repeat(40)} />);
      fireEvent.click(screen.getByRole('button', { name: 'text' }));
      await act(async () => {});
      expect(mockCreateSession).toHaveBeenCalledTimes(1);
      Object.defineProperty(document, 'hidden', {
        configurable: true,
        get: () => true,
      });
      act(() => document.dispatchEvent(new Event('visibilitychange')));
      await act(async () => gate.resolve(false));
      expect(mockCreateSession).toHaveBeenCalledTimes(2);
      expect(mockCreateSession.mock.calls[1][2]).not.toHaveProperty(
        'initial_question',
      );
      expect(screen.getByTestId('error')).toBeEmptyDOMElement();
      expect(screen.getByTestId('state')).not.toHaveTextContent('ended');
    });

    it('aborts startup when pause cancels a question the new GPT session must carry', async () => {
      const gate = createDeferred<boolean>();
      mockNeedsGptRestart.mockReturnValueOnce(gate.promise);
      setupGptPeer();
      render(<Harness question={'Explain the loop. '.repeat(40)} />);
      fireEvent.click(screen.getByRole('button', { name: 'text' }));
      await act(async () => {});
      Object.defineProperty(document, 'hidden', {
        configurable: true,
        get: () => true,
      });
      act(() => document.dispatchEvent(new Event('visibilitychange')));
      await act(async () => gate.resolve(true));
      expect(mockCreateSession).toHaveBeenCalledTimes(1);
      expect(screen.getByTestId('state')).toHaveTextContent('ended');
      expect(screen.getByTestId('error')).toHaveTextContent(
        'session_create_failed',
      );
    });

    it.each(['typed', 'spoken'])(
      'saves a complete short %s exchange after a gap between captions',
      async input => {
        const { event } = setupGptPeer();
        render(<Harness />);
        fireEvent.click(
          screen.getByRole('button', {
            name: input === 'typed' ? 'text' : 'microphone',
          }),
        );
        await act(async () => {});
        act(() => event('session.started'));
        if (input === 'spoken') {
          act(() => event('session.input_transcript.delta', 'Spoken?', 20));
        }
        act(() => event('session.output_transcript.delta', 'First.', 100));
        await act(async () => jest.advanceTimersByTimeAsync(2100));
        expect(mockCommitTurn).not.toHaveBeenCalled();
        expect(screen.getByTestId('state')).toHaveTextContent('listening');

        act(() => event('session.output_transcript.delta', ' Last.', 2500));
        await act(async () => jest.advanceTimersByTimeAsync(2100));
        expect(screen.getByTestId('transcripts')).toHaveTextContent(
          'First. Last.',
        );
        await act(async () =>
          fireEvent.click(screen.getByRole('button', { name: 'end' })),
        );
        expect(mockCommitTurn).toHaveBeenCalledTimes(1);
        expect(mockCommitTurn).toHaveBeenCalledWith(
          'gpt-session',
          expect.objectContaining({
            turn_index: 1,
            user_transcript: input === 'typed' ? 'Typed question' : 'Spoken?',
            played_answer_transcript: 'First. Last.',
            interrupted: false,
          }),
        );
      },
    );

    it('takes the GPT speaking indicator and interruption from playback, not elapsed caption time', async () => {
      const { event, playback } = setupGptPeer();
      render(<Harness />);
      await act(async () =>
        fireEvent.click(screen.getByRole('button', { name: 'text' })),
      );
      act(() => {
        event('session.started');
        event('session.output_transcript.delta', 'First caption.', 100);
      });
      expect(screen.getByTestId('state')).toHaveTextContent('listening');
      act(() => playback(true));
      await act(async () => jest.advanceTimersByTimeAsync(2100));
      expect(screen.getByTestId('state')).toHaveTextContent('speaking');
      expect(mockCommitTurn).not.toHaveBeenCalled();

      act(() => playback(false));
      expect(screen.getByTestId('state')).toHaveTextContent('listening');
      act(() => {
        playback(true);
        event('session.output_transcript.delta', ' Another caption.', 2700);
      });
      await act(async () =>
        fireEvent.click(screen.getByRole('button', { name: 'interrupt-text' })),
      );
      expect(
        mockTrackEvent.mock.calls.filter(
          ([name]) => name === 'learner_voice_follow_up_text_submit',
        ),
      ).toEqual([
        [
          'learner_voice_follow_up_text_submit',
          {
            shifu_bid: 'course-1',
            outline_bid: 'lesson-1',
            learning_mode: 'read',
            surface: 'read_content',
            submission_method: 'keyboard',
            interrupted: false,
          },
        ],
        [
          'learner_voice_follow_up_text_submit',
          {
            shifu_bid: 'course-1',
            outline_bid: 'lesson-1',
            learning_mode: 'read',
            surface: 'read_content',
            submission_method: 'button',
            interrupted: true,
          },
        ],
      ]);
      expect(mockCommitTurn).toHaveBeenCalledWith(
        'gpt-session',
        expect.objectContaining({
          played_answer_transcript: 'First caption. Another caption.',
          interrupted: true,
        }),
      );
    });

    it('mutes interrupted WebRTC output until the new typed answer arrives', async () => {
      const { channel, event, playback } = setupGptPeer();
      render(<Harness />);
      await act(async () =>
        fireEvent.click(screen.getByRole('button', { name: 'text' })),
      );
      act(() => {
        event('session.started');
        playback(true);
        event('session.output_transcript.delta', 'First answer.', 100);
      });

      await act(async () =>
        fireEvent.click(screen.getByRole('button', { name: 'interrupt-text' })),
      );
      expect(mockAudio.setPeerOutputMuted.mock.calls).toEqual([[true]]);

      const command = JSON.parse(channel.send.mock.calls.at(-1)![0]);
      act(() => {
        event('session.commentary.appended', '', 300, 300, command.event_id);
        event('session.output_transcript.delta', 'Old answer tail.', 250);
      });
      expect(mockAudio.setPeerOutputMuted.mock.calls).toEqual([[true]]);

      act(() => event('session.output_transcript.delta', 'New answer.', 400));
      expect(mockAudio.setPeerOutputMuted.mock.calls).toEqual([
        [true],
        [false],
      ]);
      expect(screen.getByTestId('transcripts')).toHaveTextContent(
        'New answer.',
      );
    });

    it('separates a spoken interruption from late captions for the original question', async () => {
      const { event } = setupGptPeer();
      render(<Harness />);
      await act(async () =>
        fireEvent.click(screen.getByRole('button', { name: 'microphone' })),
      );
      act(() => {
        event('session.started');
        event('session.input_transcript.delta', 'Why does it stop', 500, 900);
        event('session.output_transcript.delta', 'The loop ends.', 3000, 4000);
        event('session.input_transcript.delta', ' at zero?', 900, 1100);
      });
      expect(mockCommitTurn).not.toHaveBeenCalled();

      await act(async () =>
        event(
          'session.input_transcript.delta',
          'What if it is empty?',
          3500,
          4200,
        ),
      );
      expect(mockCommitTurn).toHaveBeenCalledTimes(1);
      expect(mockCommitTurn).toHaveBeenCalledWith(
        'gpt-session',
        expect.objectContaining({
          turn_index: 1,
          user_transcript: 'Why does it stop at zero?',
          played_answer_transcript: 'The loop ends.',
          interrupted: true,
        }),
      );

      act(() => {
        event('session.input_transcript.delta', ' stale input', 1100, 1200);
        event('session.output_transcript.delta', ' stale output', 3800, 4000);
        event('session.output_transcript.delta', ' Count to zero.', 4000, 4250);
        event(
          'session.output_transcript.delta',
          'It skips the loop.',
          4250,
          4900,
        );
      });
      await act(async () => jest.advanceTimersByTimeAsync(2100));
      await act(async () =>
        fireEvent.click(screen.getByRole('button', { name: 'end' })),
      );
      expect(mockCommitTurn).toHaveBeenCalledTimes(2);
      expect(mockCommitTurn).toHaveBeenLastCalledWith(
        'gpt-session',
        expect.objectContaining({
          turn_index: 2,
          user_transcript: 'What if it is empty?',
          played_answer_transcript: 'It skips the loop.',
          interrupted: false,
        }),
      );
    });

    it('keeps a later fragment of the same spoken question with that question', async () => {
      const { event } = setupGptPeer();
      render(<Harness />);
      await act(async () =>
        fireEvent.click(screen.getByRole('button', { name: 'microphone' })),
      );
      act(() => {
        event('session.started');
        event('session.input_transcript.delta', 'What if', 0, 500);
        event('session.output_transcript.delta', 'It returns', 400, 1100);
        event(
          'session.input_transcript.delta',
          ' the list is empty?',
          500,
          1000,
        );
      });
      expect(mockCommitTurn).not.toHaveBeenCalled();
      expect(screen.getByTestId('transcripts')).toHaveTextContent(
        'What if the list is empty?',
      );
      act(() =>
        event(
          'session.output_transcript.delta',
          ' an empty result.',
          1100,
          1800,
        ),
      );
      await act(async () =>
        fireEvent.click(screen.getByRole('button', { name: 'end' })),
      );
      expect(mockCommitTurn).toHaveBeenCalledTimes(1);
      expect(mockCommitTurn).toHaveBeenCalledWith(
        'gpt-session',
        expect.objectContaining({
          turn_index: 1,
          user_transcript: 'What if the list is empty?',
          played_answer_transcript: 'It returns an empty result.',
        }),
      );
    });

    it('waits for the matching typed interruption before accepting new answer captions', async () => {
      const { event, channel } = setupGptPeer();
      render(<Harness />);
      await act(async () =>
        fireEvent.click(screen.getByRole('button', { name: 'text' })),
      );
      act(() => {
        event('session.started');
        event('session.output_transcript.delta', 'The loop ends.', 1000, 1100);
      });
      await act(async () =>
        fireEvent.click(screen.getByRole('button', { name: 'interrupt-text' })),
      );
      const first = JSON.parse(channel.send.mock.calls[0][0]);
      const next = JSON.parse(channel.send.mock.calls[1][0]);
      act(() => {
        event('session.commentary.appended', '', 1200, 1200, first.event_id);
        event(
          'session.output_transcript.delta',
          'Old answer in transit.',
          1300,
          1400,
        );
      });
      expect(screen.getByTestId('text-pending')).toHaveTextContent('true');
      act(() => {
        event('session.commentary.appended', '', 1500, 1500, next.event_id);
        event(
          'session.output_transcript.delta',
          'Late old caption.',
          1400,
          1500,
        );
        event(
          'session.output_transcript.delta',
          'Answer to the next question.',
          1700,
          1800,
        );
      });
      await act(async () => jest.advanceTimersByTimeAsync(2100));
      await act(async () =>
        fireEvent.click(screen.getByRole('button', { name: 'end' })),
      );
      expect(mockCommitTurn).toHaveBeenCalledTimes(2);
      expect(mockCommitTurn).toHaveBeenLastCalledWith(
        'gpt-session',
        expect.objectContaining({
          turn_index: 2,
          user_transcript: 'Next question',
          played_answer_transcript: 'Answer to the next question.',
        }),
      );
    });

    it('starts with the entire question once and waits for session start to clear the draft', async () => {
      const { channel, event } = setupGptPeer();
      const result = jest.fn();
      render(
        <Harness
          question={question}
          onTextResult={result}
        />,
      );
      fireEvent.click(screen.getByRole('button', { name: 'text' }));
      await act(async () => {});
      expect(mockCreateSession.mock.calls[1][2].initial_question).toBe(
        question,
      );
      expect(result).not.toHaveBeenCalled();
      await act(async () => event('session.started'));
      await act(async () => event('session.started'));
      expect(result).toHaveBeenCalledTimes(1);
      expect(result).toHaveBeenCalledWith(true);
      expect(channel.send).not.toHaveBeenCalled();
      expect(mockRequestMicrophone).not.toHaveBeenCalled();
      expect(
        mockTrackEvent.mock.calls.filter(
          ([name]) => name === 'learner_voice_follow_up_text_submit',
        ),
      ).toEqual([
        [
          'learner_voice_follow_up_text_submit',
          {
            shifu_bid: 'course-1',
            outline_bid: 'lesson-1',
            learning_mode: 'read',
            surface: 'read_content',
            submission_method: 'keyboard',
            interrupted: false,
          },
        ],
      ]);
      expect(JSON.stringify(mockTrackEvent.mock.calls)).not.toContain(
        'What does',
      );
    });

    it.each(['end', 'pause', 'interrupt-text', 'speech'])(
      'keeps the explanation together across silence up to %s',
      async boundary => {
        const { channel, event } = setupGptPeer();
        const saved = jest.fn();
        render(
          <Harness
            question={question}
            onTurnCommitted={saved}
          />,
        );
        fireEvent.click(screen.getByRole('button', { name: 'text' }));
        await act(async () => {});
        act(() => event('session.started'));
        act(() => event('session.output_transcript.delta', 'First.', 100));
        await act(async () => jest.advanceTimersByTimeAsync(15000));
        expect(mockCommitTurn).not.toHaveBeenCalled();
        expect(screen.getByTestId('state')).toHaveTextContent('listening');
        act(() => event('session.output_transcript.delta', ' Last.', 4000));
        await act(async () => jest.advanceTimersByTimeAsync(2100));
        expect(mockCommitTurn).not.toHaveBeenCalled();
        expect(screen.getByTestId('transcripts')).toHaveTextContent(
          'First. Last.',
        );
        if (boundary === 'speech') {
          fireEvent.click(screen.getByRole('button', { name: 'microphone' }));
          await act(async () => {});
          act(() =>
            event('session.input_transcript.delta', 'New question', 5100),
          );
        } else fireEvent.click(screen.getByRole('button', { name: boundary }));
        await act(async () => {});
        expect(mockCommitTurn).toHaveBeenCalledTimes(1);
        expect(mockCommitTurn).toHaveBeenCalledWith(
          'gpt-session',
          expect.objectContaining({
            turn_index: 1,
            user_transcript: question,
            played_answer_transcript: 'First. Last.',
            interrupted: false,
          }),
        );
        expect(saved).toHaveBeenCalledTimes(1);
        if (boundary === 'interrupt-text' || boundary === 'speech') {
          if (boundary === 'interrupt-text') {
            const command = JSON.parse(channel.send.mock.calls[0][0]);
            act(() =>
              event(
                'session.commentary.appended',
                '',
                5500,
                5500,
                command.event_id,
              ),
            );
          }
          act(() =>
            event('session.output_transcript.delta', 'Second answer', 6000),
          );
          await act(async () =>
            fireEvent.click(screen.getByRole('button', { name: 'end' })),
          );
          expect(mockCommitTurn).toHaveBeenCalledWith(
            'gpt-session',
            expect.objectContaining({
              turn_index: 2,
              user_transcript:
                boundary === 'speech' ? 'New question' : 'Next question',
              played_answer_transcript: 'Second answer',
            }),
          );
        }
      },
    );

    it.each([true, false])(
      'retires the old peer and saves history before replacing it once (rotation %s)',
      async rotation => {
        mockOwner.mockResolvedValue({
          rotation_enabled: rotation,
          operation_status: 'missing',
          admission_revision: null,
        });
        const first = setupGptPeer(rotation);
        const result = jest.fn();
        render(
          <Harness
            question={question}
            onTextResult={result}
          />,
        );
        fireEvent.click(screen.getByRole('button', { name: 'interrupt-text' }));
        await act(async () => {});
        await act(async () => first.event('session.started'));
        act(() =>
          first.event('session.output_transcript.delta', 'Earlier answer', 10),
        );
        const previous = mockCreateSession.mock.calls[1][2];
        mockOwner.mockResolvedValue({
          rotation_enabled: rotation,
          operation_status: 'retired',
          admission_revision: 'revision',
        });
        mockOperationStatus.mockResolvedValue({
          operation_status: 'issued',
          request_bid: previous.request_bid,
          session_bid: 'gpt-session',
          admission_revision: 'revision',
          ownership_current: true,
        });
        const saved = createDeferred<object>();
        mockCommitTurn.mockReturnValueOnce(saved.promise);
        const second = setupGptPeer();
        mockCreateSession
          .mockReset()
          .mockImplementation(async (_a, _b, payload) => ({
            session_bid: 'successor',
            rotation_enabled: rotation,
            admission_revision: 'revision-2',
            ownership_timeout_ms: 10000,
            request_bid: payload.request_bid,
            webrtc_answer: 'v=0 answer',
            initial_question_accepted: true,
            expires_in_ms: 900000,
            heartbeat_interval_ms: 3000,
          }));
        result.mockClear();
        await act(async () =>
          fireEvent.click(screen.getByRole('button', { name: 'text' })),
        );
        expect(JSON.parse(first.channel.send.mock.calls.at(-1)[0]).type).toBe(
          'session.close',
        );
        expect(mockCommitTurn).toHaveBeenCalledWith(
          'gpt-session',
          expect.objectContaining({
            user_transcript: 'Next question',
            played_answer_transcript: 'Earlier answer',
          }),
        );
        expect(mockCreateSession).not.toHaveBeenCalled();
        await act(async () => saved.resolve({}));
        expect(mockCreateSession).not.toHaveBeenCalled();
        await act(async () => first.event('session.closed'));
        expect(mockEndSession).toHaveBeenCalled();
        expect(mockCreateSession).toHaveBeenCalledTimes(1);
        expect(mockCreateSession.mock.calls[0][2]).toMatchObject({
          initial_question: question,
          webrtc_offer: 'v=0 offer',
          ...(rotation
            ? { operation: 'takeover' }
            : { replace_session_bid: 'gpt-session' }),
          expected_admission_revision: 'revision',
        });
        expect(result).not.toHaveBeenCalled();
        await act(async () => second.event('session.started'));
        expect(result).toHaveBeenCalledWith(true);
        await act(async () => jest.advanceTimersByTimeAsync(6100));
        expect(
          mockTrackEvent.mock.calls.filter(
            ([name]) => name === 'learner_voice_follow_up_text_submit',
          ),
        ).toHaveLength(2);
        expect(second.channel.send).not.toHaveBeenCalled();
        expect(JSON.stringify(mockOperationStatus.mock.calls)).not.toContain(
          'What does',
        );
        expect(mockCreateSession).toHaveBeenCalledTimes(1);
        act(() => first.event('session.output_transcript.delta', 'stale', 20));
        act(() =>
          second.event('session.output_transcript.delta', 'Latest', 50),
        );
        await act(async () => jest.advanceTimersByTimeAsync(3000));
        await act(async () =>
          fireEvent.click(screen.getByRole('button', { name: 'end' })),
        );
        expect(mockCommitTurn).toHaveBeenCalledTimes(2);
        expect(mockCommitTurn).toHaveBeenLastCalledWith(
          'successor',
          expect.objectContaining({
            turn_index: 1,
            user_transcript: question,
            played_answer_transcript: 'Latest',
          }),
        );
        expect(mockRequestMicrophone).not.toHaveBeenCalled();
      },
    );

    it.each(['confirmed', 'failed'])(
      'waits for predecessor retirement on GPT restart when the retry is %s',
      async retry => {
        const first = setupGptPeer();
        const result = jest.fn();
        render(
          <Harness
            question={question}
            onTextResult={result}
          />,
        );
        await act(async () =>
          fireEvent.click(screen.getByRole('button', { name: 'start' })),
        );
        act(() => first.event('session.started'));
        const previous = mockCreateSession.mock.calls[1][2];
        mockOperationStatus.mockResolvedValue({
          operation_status: 'issued',
          request_bid: previous.request_bid,
          session_bid: 'gpt-session',
          admission_revision: 'revision',
          ownership_current: true,
        });
        const retirement = createDeferred<object>();
        mockEndSession
          .mockRejectedValueOnce(new Error('First retirement response lost'))
          .mockReturnValueOnce(retirement.promise);
        const second = setupGptPeer();
        mockCreateSession
          .mockReset()
          .mockImplementation(async (_a, _b, payload) => ({
            session_bid: 'successor',
            request_bid: payload.request_bid,
            webrtc_answer: 'v=0 answer',
            initial_question_accepted: true,
            expires_in_ms: 900000,
            heartbeat_interval_ms: 3000,
          }));

        await act(async () =>
          fireEvent.click(screen.getByRole('button', { name: 'text' })),
        );
        await act(async () => first.event('session.closed'));
        expect(mockCreateSession).not.toHaveBeenCalled();
        expect(mockEndSession.mock.calls).toEqual([
          ['gpt-session', 'replaced'],
          ['gpt-session', 'replaced'],
        ]);
        expect(mockCommitTurn).not.toHaveBeenCalled();

        if (retry === 'confirmed') {
          await act(async () => retirement.resolve({}));
          expect(mockCreateSession).toHaveBeenCalledTimes(1);
          await act(async () => second.event('session.started'));
          expect(result).toHaveBeenCalledWith(true);
        } else {
          await act(async () =>
            retirement.reject(new Error('Retirement unavailable')),
          );
          expect(mockCreateSession).not.toHaveBeenCalled();
          expect(result).toHaveBeenCalledWith(false);
        }
      },
    );

    it('cancels an unacknowledged seeded question when paused and ignores late events', async () => {
      const { channel, event } = setupGptPeer();
      const result = jest.fn();
      render(
        <Harness
          question={question}
          onTextResult={result}
        />,
      );
      fireEvent.click(screen.getByRole('button', { name: 'text' }));
      await act(async () => {});
      await act(async () =>
        fireEvent.click(screen.getByRole('button', { name: 'pause' })),
      );
      expect(result).toHaveBeenCalledWith(false);
      expect(channel.send).toHaveBeenCalledWith(
        expect.stringContaining('session.close'),
      );
      act(() => event('session.started'));
      act(() => event('session.output_transcript.delta', 'stale', 10));
      await act(async () => jest.advanceTimersByTimeAsync(21000));
      expect(result).toHaveBeenCalledTimes(1);
      expect(mockCommitTurn).not.toHaveBeenCalled();
    });

    it('keeps a token-small question over 500 bytes in the open session', async () => {
      const { event, channel } = setupGptPeer();
      const short = 'What happens next? '.repeat(40);
      render(<Harness question={short} />);
      fireEvent.click(screen.getByRole('button', { name: 'start' }));
      await act(async () => {});
      act(() => event('session.started'));
      await act(async () =>
        fireEvent.click(screen.getByRole('button', { name: 'text' })),
      );
      expect(mockCreateSession).toHaveBeenCalledTimes(2);
      expect(channel.send).toHaveBeenCalledTimes(1);
      expect(JSON.parse(channel.send.mock.calls[0][0])).toMatchObject({
        type: 'session.commentary.append',
        content: expect.stringContaining(short.trim()),
      });
    });

    it('returns a Chinese draft on missing startup without replay or a phantom saved turn', async () => {
      const { event } = setupGptPeer();
      const long =
        '第一段。' + '请详细解释循环中的变量。'.repeat(115) + '结尾？';
      const result = jest.fn();
      render(
        <Harness
          question={long}
          onTextResult={result}
        />,
      );
      fireEvent.click(screen.getByRole('button', { name: 'text' }));
      await act(async () => {});
      expect(mockCreateSession.mock.calls[1][2].initial_question).toBe(long);
      await act(async () => jest.advanceTimersByTimeAsync(21000));
      act(() => event('session.started'));
      act(() => event('session.output_transcript.delta', 'Late', 40));
      expect(result).toHaveBeenCalledWith(false);
      expect(result).toHaveBeenCalledTimes(1);
      expect(mockCreateSession).toHaveBeenCalledTimes(2);
      expect(mockCommitTurn).not.toHaveBeenCalled();
    });

    it('saves the interrupted prefix exactly once when pausing a restarted answer', async () => {
      const { event, playback } = setupGptPeer();
      render(<Harness question={question} />);
      fireEvent.click(screen.getByRole('button', { name: 'text' }));
      await act(async () => {});
      act(() => event('session.started'));
      act(() => {
        playback(true);
        event('session.output_transcript.delta', 'Partial', 20);
      });
      await act(async () =>
        fireEvent.click(screen.getByRole('button', { name: 'pause' })),
      );
      act(() => event('session.output_transcript.delta', 'discarded', 40));
      await act(async () =>
        fireEvent.click(screen.getByRole('button', { name: 'start' })),
      );
      act(() =>
        event('session.output_transcript.delta', 'still discarded', 70),
      );
      await act(async () => jest.advanceTimersByTimeAsync(2100));
      expect(mockCommitTurn).toHaveBeenCalledWith(
        'gpt-session',
        expect.objectContaining({
          user_transcript: question,
          played_answer_transcript: 'Partial',
          interrupted: true,
        }),
      );
      expect(mockCommitTurn).toHaveBeenCalledTimes(1);
      expect(mockAudio.setPeerOutputMuted).toHaveBeenCalledTimes(1);
      expect(mockAudio.setPeerOutputMuted).toHaveBeenCalledWith(true);
      expect(mockCreateSession).toHaveBeenCalledTimes(2);
    });

    it.each(['playing', 'quiet'])(
      'keeps uncaptioned GPT playback discarded across a pause while %s',
      async state => {
        const { event, playback } = setupGptPeer();
        render(<Harness />);
        await act(async () =>
          fireEvent.click(screen.getByRole('button', { name: 'microphone' })),
        );
        act(() => {
          event('session.started');
          playback(true);
          if (state === 'quiet') playback(false);
        });
        await act(async () =>
          fireEvent.click(screen.getByRole('button', { name: 'pause' })),
        );
        await act(async () =>
          fireEvent.click(screen.getByRole('button', { name: 'start' })),
        );

        act(() =>
          event('session.output_transcript.delta', 'Old audio.', 400, 500),
        );
        expect(screen.getByTestId('transcripts')).not.toHaveTextContent(
          'Old audio.',
        );
        expect(mockAudio.setPeerOutputMuted.mock.calls).toEqual([[true]]);
        act(() =>
          event('session.input_transcript.delta', 'New question?', 700, 800),
        );
        expect(mockAudio.setPeerOutputMuted.mock.calls).toEqual([[true]]);

        act(() =>
          event('session.output_transcript.delta', 'New answer.', 900, 1000),
        );
        expect(mockAudio.setPeerOutputMuted.mock.calls).toEqual([
          [true],
          [false],
        ]);
        await act(async () =>
          fireEvent.click(screen.getByRole('button', { name: 'end' })),
        );
        expect(mockCommitTurn).toHaveBeenCalledTimes(1);
        expect(mockCommitTurn).toHaveBeenCalledWith(
          'gpt-session',
          expect.objectContaining({
            user_transcript: 'New question?',
            played_answer_transcript: 'New answer.',
          }),
        );
      },
    );

    it('does not treat a generic WebRTC answer as confirmation of the initial question', async () => {
      const { channel, event } = setupGptPeer();
      mockCreateSession
        .mockReset()
        .mockResolvedValueOnce({ operation_status: 'offer_required' })
        .mockResolvedValueOnce({
          session_bid: 'unconfirmed',
          webrtc_answer: 'v=0 answer',
          expires_in_ms: 900000,
          heartbeat_interval_ms: 3000,
        });
      const result = jest.fn();
      render(
        <Harness
          question={question}
          onTextResult={result}
        />,
      );
      fireEvent.click(screen.getByRole('button', { name: 'text' }));
      await act(async () => {});
      await act(async () => event('session.started'));
      expect(result).toHaveBeenCalledWith(false);
      expect(channel.send).toHaveBeenCalledTimes(1);
      expect(channel.send).toHaveBeenCalledWith(
        expect.stringContaining('session.close'),
      );
      expect(mockCommitTurn).not.toHaveBeenCalled();
      expect(screen.getByTestId('state')).toHaveTextContent('ended');
    });
  });

  it('negotiates GPT once and saves typed and spoken turns without using a Gemini socket', async () => {
    jest.useFakeTimers();
    const original = globalThis.RTCPeerConnection;
    const { channel, peer, event, disconnect } = setupGptPeer();
    try {
      render(<Harness />);
      fireEvent.click(screen.getByRole('button', { name: 'text' }));
      await act(async () => {});
      expect(mockRequestMicrophone).not.toHaveBeenCalled();
      expect(mockSockets).toHaveLength(0);
      expect(mockCreateSession).toHaveBeenCalledTimes(2);
      expect(mockCreateSession.mock.calls[1][2]).toEqual({
        ...mockCreateSession.mock.calls[0][2],
        webrtc_offer: 'v=0 offer',
      });
      expect(peer.setRemoteDescription).toHaveBeenCalledWith({
        type: 'answer',
        sdp: 'v=0 answer',
      });
      expect(channel.send).not.toHaveBeenCalled();
      act(() => event('session.started'));
      expect(JSON.parse(channel.send.mock.calls[0][0])).toMatchObject({
        type: 'session.commentary.append',
        content: expect.stringContaining('Typed question'),
      });
      act(() => {
        event('session.output_transcript.delta', ' again', 20);
        event('session.output_transcript.delta', 'Again', 10);
      });
      expect(screen.getByTestId('text-pending')).toHaveTextContent('false');
      await act(async () => {
        jest.advanceTimersByTime(1900);
      });
      expect(mockCommitTurn).not.toHaveBeenCalled();
      fireEvent.click(screen.getByRole('button', { name: 'microphone' }));
      await act(async () => {});
      expect(mockAudio.attachMicrophone).toHaveBeenCalledTimes(1);
      await act(async () => {
        event('session.input_transcript.delta', 'Why?', 100);
        event('session.output_transcript.delta', 'Because', 120);
      });
      expect(mockCommitTurn).toHaveBeenCalledWith(
        'gpt-session',
        expect.objectContaining({
          turn_index: 1,
          user_transcript: 'Typed question',
          played_answer_transcript: 'Again again',
        }),
      );
      await act(async () => {
        jest.advanceTimersByTime(1900);
        fireEvent.click(screen.getByRole('button', { name: 'pause' }));
      });
      expect(mockCommitTurn).toHaveBeenCalledWith(
        'gpt-session',
        expect.objectContaining({
          turn_index: 2,
          user_transcript: 'Why?',
          played_answer_transcript: 'Because',
        }),
      );
      act(() => event('session.output_transcript.delta', 'discarded', 200));
      expect(screen.getByTestId('transcripts')).not.toHaveTextContent(
        'discarded',
      );
      fireEvent.click(screen.getByRole('button', { name: 'end' }));
      await act(async () => event('session.closed'));
      expect(disconnect).toHaveBeenCalledTimes(1);
      expect(peer.close).toHaveBeenCalled();
      expect(
        mockTrackEvent.mock.calls.filter(
          ([name]) => name === 'learner_voice_follow_up_attempt',
        ),
      ).toHaveLength(1);
      expect(
        mockTrackEvent.mock.calls.filter(
          ([name]) => name === 'learner_voice_follow_up_result',
        ),
      ).toHaveLength(1);
      expect(JSON.stringify(mockTrackEvent.mock.calls)).not.toMatch(
        /v=0|gpt-session|Typed question|Because/,
      );
    } finally {
      globalThis.RTCPeerConnection = original;
      jest.useRealTimers();
    }
  });

  it('activates audio and discovers ownership in the real click stack before minting', async () => {
    render(<Harness />);

    fireEvent.click(screen.getByRole('button', { name: 'start' }));

    expect(mockActivateAudio).toHaveBeenCalledTimes(1);
    expect(mockOwner).toHaveBeenCalledTimes(1);
    await act(async () => {});
    expect(mockCreateSession).toHaveBeenCalledWith('course-1', 'lesson-1', {
      anchor_element_bid: 'element-1',
      preview_mode: false,
      learning_mode: 'read',
      surface: 'read_content',
      operation: 'create',
      request_bid: expect.any(String),
    });
    expect(mockRequestExclusive).toHaveBeenCalledTimes(1);
    expect(mockTrackEvent).toHaveBeenCalledWith(
      'learner_voice_follow_up_attempt',
      {
        connection_reason: 'user_start',
        shifu_bid: 'course-1',
        outline_bid: 'lesson-1',
        learning_mode: 'read',
        surface: 'read_content',
      },
    );
    await waitFor(() => expect(mockSockets).toHaveLength(1));
    expect(mockResolveWebSocketUrl).toHaveBeenCalledWith(
      sessionResponse().websocket_url,
      'auth_tokens/browser-only',
    );
    expect(mockSockets[0].url).toContain('generativelanguage.googleapis.com');
    expect(mockSockets[0].binaryType).toBe('arraybuffer');
  });

  it('accepts binary setup and interruption in order without timing out or duplicating success', async () => {
    jest.useFakeTimers();
    render(<Harness />);
    await startAndOpen();

    let setupFrame!: ArrayBuffer;
    act(() => {
      setupFrame = mockSockets[0].binaryMessage(
        serverEvent({ setupComplete: true }),
      );
    });
    expect(mockParseServerMessage).toHaveBeenCalledWith(setupFrame);
    expect(screen.getByTestId('state')).toHaveTextContent('listening');

    const pcm = new Uint8Array([1, 2, 3, 4]).buffer;
    act(() => {
      mockSockets[0].binaryMessage(
        serverEvent({ audioChunks: [pcm], outputTranscripts: ['Answer'] }),
      );
      mockSockets[0].binaryMessage(serverEvent({ interrupted: true }));
    });
    expect(mockAudio.enqueueOutput).toHaveBeenCalledWith(pcm, 1);
    expect(mockAudio.clearPlayback).toHaveBeenCalledTimes(1);
    expect(mockAudio.enqueueOutput.mock.invocationCallOrder[0]).toBeLessThan(
      mockAudio.clearPlayback.mock.invocationCallOrder[0],
    );
    act(() => jest.advanceTimersByTime(20_000));
    expect(screen.getByTestId('state')).toHaveTextContent('listening');
    expect(mockSockets[0].close).not.toHaveBeenCalled();
    expect(
      mockTrackEvent.mock.calls.filter(
        ([name]) => name === 'learner_voice_follow_up_result',
      ),
    ).toEqual([
      [
        'learner_voice_follow_up_result',
        {
          connection_reason: 'user_start',
          shifu_bid: 'course-1',
          outline_bid: 'lesson-1',
          learning_mode: 'read',
          surface: 'read_content',
          outcome: 'success',
          error_code: 'none',
        },
      ],
    ]);
  });

  it('sends setup first, then history, and reports success only when audio is ready', async () => {
    const pendingAudio = createDeferred<typeof mockAudio>();
    mockActivateAudio.mockReturnValueOnce(pendingAudio.promise);
    render(<Harness />);
    await startAndOpen();

    expect(JSON.parse(mockSockets[0].send.mock.calls[0][0])).toEqual(
      sessionResponse().setup,
    );
    act(() => mockSockets[0].message(serverEvent({ setupComplete: true })));
    expect(JSON.parse(mockSockets[0].send.mock.calls[1][0])).toEqual(
      sessionResponse().history,
    );
    expect(screen.getByTestId('state')).toHaveTextContent('connecting');
    expect(mockTrackEvent).not.toHaveBeenCalledWith(
      'learner_voice_follow_up_result',
      expect.anything(),
    );

    await act(async () => {
      pendingAudio.resolve(mockAudio);
      await pendingAudio.promise;
    });

    expect(screen.getByTestId('state')).toHaveTextContent('listening');
    expect(mockTrackEvent).toHaveBeenCalledWith(
      'learner_voice_follow_up_result',
      expect.objectContaining({ outcome: 'success', error_code: 'none' }),
    );
  });

  it('rejects invalid local starts without creating an attempt', () => {
    render(<Harness />);
    fireEvent.click(screen.getByRole('button', { name: 'start-invalid' }));

    expect(mockActivateAudio).not.toHaveBeenCalled();
    expect(mockCreateSession).not.toHaveBeenCalled();
    expect(mockTrackEvent).not.toHaveBeenCalled();
  });

  it('times out stalled audio activation even after Gemini setup completes', async () => {
    jest.useFakeTimers();
    const pendingAudio = createDeferred<typeof mockAudio>();
    mockActivateAudio.mockReturnValueOnce(pendingAudio.promise);
    render(<Harness />);
    await startAndOpen();
    act(() => mockSockets[0].message(serverEvent({ setupComplete: true })));
    expect(screen.getByTestId('state')).toHaveTextContent('connecting');

    await act(async () => jest.advanceTimersByTime(20_000));

    expect(screen.getByTestId('state')).toHaveTextContent('ended');
    expect((mockActivateAudio.mock.calls[0][1] as AbortSignal).aborted).toBe(
      true,
    );
    expect(screen.getByTestId('error')).toHaveTextContent('network_error');
    expect(mockSockets[0].close).toHaveBeenCalled();
    expect(mockEndSession).toHaveBeenCalledWith(
      'session-1',
      'connection_error',
    );
    expect(mockReleaseExclusive).toHaveBeenCalled();
    expect(mockTrackEvent).toHaveBeenCalledWith(
      'learner_voice_follow_up_result',
      {
        connection_reason: 'user_start',
        shifu_bid: 'course-1',
        outline_bid: 'lesson-1',
        learning_mode: 'read',
        surface: 'read_content',
        outcome: 'failed',
        error_code: 'network_error',
      },
    );
    const events = [...mockTrackEvent.mock.calls];
    await act(async () => {
      pendingAudio.resolve(mockAudio);
      await pendingAudio.promise;
    });
    expect(mockAudio.stop).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId('state')).toHaveTextContent('ended');
    expect(mockTrackEvent.mock.calls).toEqual(events);
  });

  it.each(['audio', 'gemini'] as const)(
    'clears the connection timeout only after both sides are ready (%s first)',
    async first => {
      jest.useFakeTimers();
      const pendingAudio = createDeferred<typeof mockAudio>();
      mockActivateAudio.mockReturnValueOnce(pendingAudio.promise);
      render(<Harness />);
      await startAndOpen();
      const activate = async () => {
        pendingAudio.resolve(mockAudio);
        await pendingAudio.promise;
      };
      await act(async () => {
        if (first === 'audio') await activate();
        else mockSockets[0].message(serverEvent({ setupComplete: true }));
      });
      expect(screen.getByTestId('state')).toHaveTextContent('connecting');
      act(() => jest.advanceTimersByTime(19_000));
      await act(async () => {
        if (first === 'gemini') await activate();
        else mockSockets[0].message(serverEvent({ setupComplete: true }));
      });
      act(() => jest.advanceTimersByTime(20_000));
      expect(screen.getByTestId('state')).toHaveTextContent('listening');
      expect(mockSockets[0].close).not.toHaveBeenCalled();
      expect(
        mockTrackEvent.mock.calls.filter(
          ([name]) => name === 'learner_voice_follow_up_result',
        ),
      ).toEqual([
        [
          'learner_voice_follow_up_result',
          {
            connection_reason: 'user_start',
            shifu_bid: 'course-1',
            outline_bid: 'lesson-1',
            learning_mode: 'read',
            surface: 'read_content',
            outcome: 'success',
            error_code: 'none',
          },
        ],
      ]);
    },
  );

  it('encodes bounded microphone frames only after setup completes', async () => {
    render(<Harness />);
    await startAndOpen();
    const callbacks = mockActivateAudio.mock.calls[0][0] as {
      onInputFrame: (frame: ArrayBuffer) => void;
    };

    act(() => callbacks.onInputFrame(new ArrayBuffer(1280)));
    expect(mockEncodeAudio).not.toHaveBeenCalled();
    await makeReady();
    fireEvent.click(screen.getByRole('button', { name: 'microphone' }));
    await waitFor(() =>
      expect(mockAudio.attachMicrophone).toHaveBeenCalledTimes(1),
    );
    mockSockets[0].send.mockClear();

    act(() => callbacks.onInputFrame(new ArrayBuffer(1280)));
    expect(mockSockets[0].send).toHaveBeenCalledWith('encoded-audio-1280');

    mockSockets[0].send.mockClear();
    act(() => callbacks.onInputFrame(new ArrayBuffer(8193)));
    expect(mockSockets[0].send).not.toHaveBeenCalled();

    mockSockets[0].bufferedAmount = 7000;
    act(() => callbacks.onInputFrame(new ArrayBuffer(1280)));
    expect(mockSockets[0].send).not.toHaveBeenCalled();
  });

  it('renders transcripts, schedules audio, and clears playback on interruption', async () => {
    render(<Harness />);
    await startAndOpen();
    await makeReady();
    const audio = new ArrayBuffer(4);

    act(() =>
      mockSockets[0].message(
        serverEvent({
          inputTranscripts: ['Question'],
          outputTranscripts: ['Answer'],
          audioChunks: [audio],
        }),
      ),
    );

    expect(screen.getByTestId('transcripts')).toHaveTextContent('Question');
    expect(screen.getByTestId('transcripts')).toHaveTextContent('Answer');
    expect(mockAudio.enqueueOutput).toHaveBeenCalledWith(audio, 1);
    expect(screen.getByTestId('state')).toHaveTextContent('speaking');

    act(() => mockSockets[0].message(serverEvent({ interrupted: true })));
    expect(mockAudio.clearPlayback).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId('state')).toHaveTextContent('listening');
  });

  it('silently retires the issued credential without warning or automatic renewal', async () => {
    jest.useFakeTimers();
    const issuedAt = Date.now();
    mockCreateSession.mockResolvedValueOnce(sessionResponse(issuedAt + 60_000));
    render(<Harness />);
    await startAndOpen();
    act(() => jest.advanceTimersByTime(10_000));
    await makeReady();

    act(() => jest.advanceTimersByTime(issuedAt + 29_999 - Date.now()));
    expect(screen.getByTestId('warning')).toHaveTextContent('false');

    act(() => jest.advanceTimersByTime(1));
    expect(screen.getByTestId('warning')).toHaveTextContent('false');

    await act(async () => jest.advanceTimersByTime(30_001));
    expect(screen.getByTestId('state')).toHaveTextContent('ended');
    expect(screen.getByTestId('warning')).toHaveTextContent('false');
    expect(screen.getByTestId('error')).toBeEmptyDOMElement();
    expect(screen.getByTestId('open')).toHaveTextContent('true');
    expect(mockCreateSession).toHaveBeenCalledTimes(1);
    expect(mockAudio.stop).toHaveBeenCalledTimes(1);
  });

  it('commits final client transcripts and usage through authenticated HTTP', async () => {
    const onTurnCommitted = jest.fn();
    render(<Harness onTurnCommitted={onTurnCommitted} />);
    await startAndOpen();
    await makeReady();
    const callbacks = mockActivateAudio.mock.calls[0][0] as {
      onPlaybackComplete: (turnIndex: number) => void;
    };

    act(() =>
      mockSockets[0].message(
        serverEvent({
          inputTranscripts: ['Question'],
          outputTranscripts: ['Answer'],
          audioChunks: [new ArrayBuffer(12)],
          usageMetadata: { totalTokenCount: 7 },
          turnComplete: true,
        }),
      ),
    );
    act(() => callbacks.onPlaybackComplete(1));

    await waitFor(
      () =>
        expect(mockCommitTurn).toHaveBeenCalledWith('session-1', {
          turn_index: 1,
          user_transcript: 'Question',
          played_answer_transcript: 'Answer',
          interrupted: false,
          usage_metadata: { totalTokenCount: 7 },
          latency_ms: expect.any(Number),
        }),
      { timeout: 1500 },
    );
    expect(onTurnCommitted).toHaveBeenCalledWith(
      expect.objectContaining({
        outlineBid: 'lesson-1',
        anchorElementBid: 'element-1',
        turnIndex: 1,
        userTranscript: 'Question',
        assistantTranscript: 'Answer',
      }),
    );
  });

  it.each([true, false])(
    'keeps the original lesson on a delayed commit (started before navigation: %s)',
    async startedBeforeNavigation => {
      jest.useFakeTimers();
      const pendingCommit = createDeferred<object>();
      mockCommitTurn.mockReturnValueOnce(pendingCommit.promise);
      const onTurnCommitted = jest.fn();
      const { rerender } = render(
        <Harness onTurnCommitted={onTurnCommitted} />,
      );
      await startAndOpen();
      await makeReady();
      act(() =>
        mockSockets[0].message(
          serverEvent({
            inputTranscripts: ['Question from the old lesson'],
            turnComplete: true,
          }),
        ),
      );
      if (startedBeforeNavigation) {
        act(() => jest.advanceTimersByTime(500));
        expect(mockCommitTurn).toHaveBeenCalledTimes(1);
      }

      rerender(
        <Harness
          outlineBid='lesson-2'
          onTurnCommitted={onTurnCommitted}
        />,
      );
      await waitFor(() => expect(mockCommitTurn).toHaveBeenCalledTimes(1));
      expect(onTurnCommitted).not.toHaveBeenCalled();

      await act(async () => pendingCommit.resolve({}));

      expect(onTurnCommitted).toHaveBeenCalledWith(
        expect.objectContaining({
          outlineBid: 'lesson-1',
          anchorElementBid: 'element-1',
          turnIndex: 1,
          userTranscript: 'Question from the old lesson',
          assistantTranscript: '',
        }),
      );
    },
  );

  it.each([true, false])(
    'commits confirmed speech before ending the session (turnComplete=%s)',
    async turnComplete => {
      const onTurnCommitted = jest.fn();
      render(<Harness onTurnCommitted={onTurnCommitted} />);
      await startAndOpen();
      await makeReady();
      const callbacks = mockActivateAudio.mock.calls[0][0] as {
        onPlaybackComplete: (turnIndex: number) => void;
      };

      act(() =>
        mockSockets[0].message(
          serverEvent({
            inputTranscripts: ['Question before close'],
            outputTranscripts: ['Answer before close'],
            audioChunks: [new ArrayBuffer(4)],
            turnComplete,
          }),
        ),
      );
      act(() => callbacks.onPlaybackComplete(1));
      fireEvent.click(screen.getByRole('button', { name: 'end' }));

      await waitFor(() =>
        expect(mockCommitTurn).toHaveBeenCalledWith(
          'session-1',
          expect.objectContaining({
            user_transcript: 'Question before close',
            played_answer_transcript: 'Answer before close',
          }),
        ),
      );
      expect(onTurnCommitted).toHaveBeenCalledWith(
        expect.objectContaining({
          outlineBid: 'lesson-1',
          anchorElementBid: 'element-1',
          turnIndex: 1,
          userTranscript: 'Question before close',
          assistantTranscript: 'Answer before close',
        }),
      );
      await waitFor(() =>
        expect(mockEndSession).toHaveBeenCalledWith(
          'session-1',
          'ended_by_user',
        ),
      );
      expect(mockCommitTurn.mock.invocationCallOrder[0]).toBeLessThan(
        mockEndSession.mock.invocationCallOrder[0],
      );
    },
  );

  it.each([true, false])(
    'starts the final batch in the pagehide call stack (turnComplete=%s)',
    async turnComplete => {
      render(<Harness />);
      await startAndOpen();
      await makeReady();
      act(() =>
        mockSockets[0].message(
          serverEvent({
            inputTranscripts: ['Question before leaving'],
          }),
        ),
      );
      act(() =>
        mockSockets[0].message(
          serverEvent({
            outputTranscripts: ['Partial answer before leaving'],
            audioChunks: [new ArrayBuffer(4)],
            turnComplete,
          }),
        ),
      );
      expect(screen.getByTestId('transcripts')).toHaveTextContent(
        'Question before leaving',
      );

      act(() => window.dispatchEvent(new Event('pagehide')));

      expect(mockFinalizeSession).toHaveBeenCalledWith(
        'session-1',
        [
          expect.objectContaining({
            user_transcript: 'Question before leaving',
          }),
        ],
        'page_hidden',
      );
      expect(mockAudio.stop).toHaveBeenCalled();
      expect(mockEndSession).not.toHaveBeenCalled();
    },
  );

  it.each([true, false])(
    'flushes the last playback watermark before saving (turnComplete=%s)',
    async turnComplete => {
      const stoppedAudio = createDeferred<void>();
      mockAudio.stop.mockReturnValueOnce(stoppedAudio.promise);
      render(<Harness />);
      await startAndOpen();
      await makeReady();
      const callbacks = mockActivateAudio.mock.calls[0][0] as {
        onPlaybackProgress: (turnIndex: number, playedBytes: number) => void;
      };
      act(() =>
        mockSockets[0].message(
          serverEvent({
            inputTranscripts: ['Question'],
            outputTranscripts: ['Actually heard answer'],
            audioChunks: [new ArrayBuffer(4)],
            turnComplete,
          }),
        ),
      );
      fireEvent.click(screen.getByRole('button', { name: 'end' }));
      expect(mockCommitTurn).not.toHaveBeenCalled();
      expect(mockReleaseExclusive).not.toHaveBeenCalled();
      expect(mockTrackEvent).not.toHaveBeenCalledWith(
        'learner_voice_follow_up_session_end',
        expect.anything(),
      );
      act(() => callbacks.onPlaybackProgress(1, 4));
      await act(async () => stoppedAudio.resolve());

      expect(mockCommitTurn).toHaveBeenCalledWith(
        'session-1',
        expect.objectContaining({
          user_transcript: 'Question',
          played_answer_transcript: 'Actually heard answer',
        }),
      );
      expect(mockReleaseExclusive).toHaveBeenCalled();
      expect(mockTrackEvent).toHaveBeenCalledWith(
        'learner_voice_follow_up_session_end',
        expect.objectContaining({ had_exchange: true, end_reason: 'user_end' }),
      );
    },
  );

  it('initiates all unacknowledged turns before the document is discarded', async () => {
    jest.useFakeTimers();
    const firstCommit = createDeferred<object>();
    mockCommitTurn.mockReturnValueOnce(firstCommit.promise);
    const { unmount } = render(<Harness />);
    await startAndOpen();
    await makeReady();
    for (const question of ['First question', 'Second question']) {
      act(() =>
        mockSockets[0].message(
          serverEvent({ inputTranscripts: [question], turnComplete: true }),
        ),
      );
      act(() => jest.advanceTimersByTime(500));
    }
    expect(mockCommitTurn).toHaveBeenCalledTimes(1);
    act(() => window.dispatchEvent(new Event('pagehide')));
    expect(mockFinalizeSession).toHaveBeenCalledWith(
      'session-1',
      [
        expect.objectContaining({
          turn_index: 1,
          user_transcript: 'First question',
        }),
        expect.objectContaining({
          turn_index: 2,
          user_transcript: 'Second question',
        }),
      ],
      'page_hidden',
    );
    unmount();
    expect(mockFinalizeSession).toHaveBeenCalledTimes(1);
    await act(async () => firstCommit.resolve({}));
    expect(mockCommitTurn).toHaveBeenCalledTimes(1);
  });

  it.each(['retry', 'pagehide'])(
    'owns history recovery after transport teardown (%s)',
    async recoveryPath => {
      jest.useFakeTimers();
      mockCommitTurn
        .mockReturnValueOnce(new Promise(() => {}))
        .mockImplementationOnce(() =>
          recoveryPath === 'retry'
            ? Promise.reject(new Error('temporary history failure'))
            : new Promise(() => {}),
        );
      mockFinalizeSession
        .mockRejectedValueOnce(new Error('temporary finalizer failure'))
        .mockRejectedValueOnce(new Error('temporary finalizer failure'))
        .mockRejectedValueOnce(new Error('temporary finalizer failure'));
      const onTurnCommitted = jest.fn();
      const { unmount } = render(<Harness onTurnCommitted={onTurnCommitted} />);
      await startAndOpen();
      await makeReady();
      for (const question of ['First question', 'Second question']) {
        act(() =>
          mockSockets[0].message(
            serverEvent({ inputTranscripts: [question], turnComplete: true }),
          ),
        );
        await act(async () => jest.advanceTimersByTimeAsync(500));
      }
      expect(mockCommitTurn).toHaveBeenCalledTimes(1);
      await act(async () =>
        fireEvent.click(screen.getByRole('button', { name: 'end' })),
      );
      expect(screen.getByTestId('state')).toHaveTextContent('ended');
      expect(mockAudio.stop).toHaveBeenCalled();
      expect(mockSockets[0].close).toHaveBeenCalledTimes(1);
      const heartbeats = mockHeartbeatSession.mock.calls.length;
      await act(async () => jest.advanceTimersByTimeAsync(7000));
      expect(mockFinalizeSession).toHaveBeenCalledTimes(3);
      expect(onTurnCommitted).not.toHaveBeenCalled();

      if (recoveryPath === 'pagehide') {
        act(() => window.dispatchEvent(new Event('pagehide')));
        expect(mockFinalizeSession).toHaveBeenCalledTimes(4);
        await act(async () => jest.advanceTimersByTimeAsync(10_000));
        expect(mockEndSession).not.toHaveBeenCalled();
      } else {
        await act(async () => jest.advanceTimersByTimeAsync(1000));
        expect(
          mockCommitTurn.mock.calls.map(([, report]) => report.turn_index),
        ).toEqual([1, 1, 1, 2]);
        expect(mockEndSession).toHaveBeenCalledTimes(1);
      }
      expect(
        onTurnCommitted.mock.calls.map(([saved]) => saved.turnIndex),
      ).toEqual([1, 2]);
      expect(mockHeartbeatSession).toHaveBeenCalledTimes(heartbeats);
      expect(
        mockTrackEvent.mock.calls.filter(
          ([name]) => name === 'learner_voice_follow_up_session_end',
        ),
      ).toHaveLength(1);
      unmount();
    },
  );

  it('publishes only the played answer checkpoint after interruption', async () => {
    const onTurnCommitted = jest.fn();
    render(<Harness onTurnCommitted={onTurnCommitted} />);
    await startAndOpen();
    await makeReady();
    const callbacks = mockActivateAudio.mock.calls[0][0] as {
      onPlaybackProgress: (turnIndex: number, playedBytes: number) => void;
      onPlaybackComplete: (turnIndex: number) => void;
    };

    act(() =>
      mockSockets[0].message(
        serverEvent({
          inputTranscripts: ['Please explain'],
          outputTranscripts: ['Played portion'],
          audioChunks: [new ArrayBuffer(4)],
        }),
      ),
    );
    act(() => callbacks.onPlaybackProgress(1, 4));
    act(() =>
      mockSockets[0].message(
        serverEvent({
          outputTranscripts: ['Played portion and unheard continuation'],
          audioChunks: [new ArrayBuffer(4)],
        }),
      ),
    );
    act(() => mockSockets[0].message(serverEvent({ interrupted: true })));
    expect(mockAudio.clearPlayback).toHaveBeenCalled();
    expect(mockAudio.finishOutput).not.toHaveBeenCalled();
    // A stale completion already in the MessagePort queue must not advance
    // the interrupted turn beyond the actual consumed-byte checkpoint.
    act(() => callbacks.onPlaybackComplete(1));

    await waitFor(
      () =>
        expect(mockCommitTurn).toHaveBeenCalledWith(
          'session-1',
          expect.objectContaining({
            user_transcript: 'Please explain',
            played_answer_transcript: 'Played portion',
            interrupted: true,
          }),
        ),
      { timeout: 1_500 },
    );
    expect(onTurnCommitted).toHaveBeenCalledWith(
      expect.objectContaining({
        outlineBid: 'lesson-1',
        anchorElementBid: 'element-1',
        turnIndex: 1,
        userTranscript: 'Please explain',
        assistantTranscript: 'Played portion',
      }),
    );
  });

  it('rechecks the reconciliation deadline when a timer fires before the wall clock reaches it', async () => {
    jest.useFakeTimers();
    render(<Harness />);
    await startAndOpen();
    await makeReady();
    act(() =>
      mockSockets[0].message(
        serverEvent({
          inputTranscripts: ['Question'],
          outputTranscripts: ['Answer'],
        }),
      ),
    );
    act(() => mockSockets[0].message(serverEvent({ interrupted: true })));
    const clock = jest.spyOn(Date, 'now').mockReturnValue(Date.now() + 499);
    act(() => jest.advanceTimersByTime(500));
    clock.mockRestore();
    expect(mockCommitTurn).not.toHaveBeenCalled();
    await act(async () => jest.advanceTimersByTime(1));
    expect(mockCommitTurn).toHaveBeenCalledWith(
      'session-1',
      expect.objectContaining({
        user_transcript: 'Question',
        interrupted: true,
      }),
    );
    expect(mockCommitTurn).toHaveBeenCalledTimes(1);
  });

  it('submits consecutive history only after earlier playback has settled', async () => {
    jest.useFakeTimers();
    let nextIndex = 1;
    mockCommitTurn.mockImplementation(async (_session, report) => {
      if (report.turn_index !== nextIndex) {
        throw new Error('Nonconsecutive history report');
      }
      nextIndex += 1;
      return {};
    });
    const onTurnCommitted = jest.fn();
    render(<Harness onTurnCommitted={onTurnCommitted} />);
    await startAndOpen();
    await makeReady();
    const callbacks = mockActivateAudio.mock.calls[0][0] as {
      onPlaybackComplete: (turnIndex: number) => void;
    };
    act(() =>
      mockSockets[0].message(
        serverEvent({
          inputTranscripts: ['First question'],
          outputTranscripts: ['First answer'],
          audioChunks: [new ArrayBuffer(8)],
          turnComplete: true,
        }),
      ),
    );
    await act(async () => jest.advanceTimersByTime(600));
    act(() =>
      mockSockets[0].message(
        serverEvent({
          inputTranscripts: ['Second question'],
          outputTranscripts: ['Second answer'],
          turnComplete: true,
        }),
      ),
    );
    await act(async () => jest.advanceTimersByTime(500));
    expect(mockCommitTurn).not.toHaveBeenCalled();
    expect(mockAudio.stop).not.toHaveBeenCalled();

    await act(async () => callbacks.onPlaybackComplete(1));
    expect(
      mockCommitTurn.mock.calls.map(([, turn]) => turn.turn_index),
    ).toEqual([1, 2]);
    expect(onTurnCommitted.mock.calls.map(([turn]) => turn.turnIndex)).toEqual([
      1, 2,
    ]);
    expect(screen.getByTestId('state')).not.toHaveTextContent('ended');
    expect(mockTrackEvent.mock.calls.map(([name]) => name)).toEqual([
      'learner_voice_follow_up_attempt',
      'learner_voice_follow_up_result',
    ]);
  });

  it('keeps a failed history commit in the retry-only voice UI', async () => {
    mockCommitTurn.mockRejectedValueOnce(new Error('storage unavailable'));
    render(<Harness />);
    await startAndOpen();
    await makeReady();
    const callbacks = mockActivateAudio.mock.calls[0][0] as {
      onPlaybackComplete: (turnIndex: number) => void;
    };
    act(() =>
      mockSockets[0].message(
        serverEvent({
          inputTranscripts: ['Question'],
          outputTranscripts: ['Answer'],
          audioChunks: [new ArrayBuffer(4)],
          turnComplete: true,
        }),
      ),
    );
    act(() => callbacks.onPlaybackComplete(1));

    await waitFor(
      () => expect(screen.getByTestId('state')).toHaveTextContent('ended'),
      { timeout: 1500 },
    );
    expect(screen.getByTestId('error')).toHaveTextContent('server_error');
    expect(screen.getByTestId('retryable')).toHaveTextContent('false');
  });

  it('stops on transcript backpressure without losing the newest completed turn', async () => {
    jest.useFakeTimers();
    const firstCommit = createDeferred<object>();
    mockCommitTurn.mockReturnValueOnce(firstCommit.promise);
    const onTurnCommitted = jest.fn();
    render(<Harness onTurnCommitted={onTurnCommitted} />);
    await startAndOpen();
    await makeReady();
    const callbacks = mockActivateAudio.mock.calls[0][0];
    for (const turnIndex of [1, 2, 3]) {
      await act(async () => {
        mockSockets[0].message(
          serverEvent({
            inputTranscripts: [`Question ${turnIndex} ${'x'.repeat(25_000)}`],
            outputTranscripts: [`Answer ${turnIndex}`],
            audioChunks: [new ArrayBuffer(4)],
            turnComplete: true,
          }),
        );
        callbacks.onPlaybackComplete(turnIndex);
        jest.advanceTimersByTime(500);
      });
    }
    expect(screen.getByTestId('state')).toHaveTextContent('ended');
    expect(screen.getByTestId('error')).toHaveTextContent('server_error');
    expect(mockAudio.stop).toHaveBeenCalledTimes(1);
    expect(mockCommitTurn).toHaveBeenCalledTimes(1);
    await act(async () => firstCommit.resolve({}));
    expect(
      mockCommitTurn.mock.calls.map(([, report]) => report.turn_index),
    ).toEqual([1, 2, 3]);
    expect(
      onTurnCommitted.mock.calls.map(([report]) => report.turnIndex),
    ).toEqual([1, 2, 3]);
    expect(mockFinalizeSession).not.toHaveBeenCalled();
    expect(mockEndSession).toHaveBeenCalledWith(
      'session-1',
      'connection_error',
    );
  });

  it('ends the input stream when muted without opening a text fallback', async () => {
    render(<Harness />);
    await startAndOpen();
    await makeReady();
    fireEvent.click(screen.getByRole('button', { name: 'microphone' }));
    await waitFor(() =>
      expect(mockAudio.attachMicrophone).toHaveBeenCalledTimes(1),
    );
    mockSockets[0].send.mockClear();

    fireEvent.click(screen.getByRole('button', { name: 'mute' }));

    expect(mockAudio.stopMicrophone).toHaveBeenCalledTimes(1);
    expect(mockSockets[0].send).toHaveBeenCalledWith(
      JSON.stringify({ realtimeInput: { audioStreamEnd: true } }),
    );
    expect(screen.getByTestId('muted')).toHaveTextContent('true');
  });

  it('resumes GoAway on a second Google socket with the same constrained token', async () => {
    jest.useFakeTimers();
    render(<Harness />);
    await startAndOpen();
    await makeReady();
    act(() =>
      mockSockets[0].message(
        serverEvent({ resumptionHandle: 'resume-handle', resumable: true }),
      ),
    );
    act(() => mockSockets[0].message(serverEvent({ goAway: true })));

    expect(mockSockets).toHaveLength(2);
    expect(mockSockets[1].binaryType).toBe('arraybuffer');
    expect(mockResolveWebSocketUrl).toHaveBeenLastCalledWith(
      sessionResponse().websocket_url,
      'auth_tokens/browser-only',
    );
    act(() => mockSockets[1].open());
    const resumedSetup = JSON.parse(mockSockets[1].send.mock.calls[0][0]);
    expect(resumedSetup.setup.sessionResumption).toEqual({
      handle: 'resume-handle',
    });
    expect(resumedSetup.setup).not.toHaveProperty('historyConfig');
    act(() =>
      mockSockets[1].binaryMessage(serverEvent({ setupComplete: true })),
    );
    expect(mockSockets[1].send).toHaveBeenCalledTimes(1);
    act(() => jest.advanceTimersByTime(20_000));
    expect(screen.getByTestId('state')).toHaveTextContent('listening');
    expect(mockSockets[1].close).not.toHaveBeenCalled();
  });

  it('resumes one unexpected close after a typed answer without restarting the session', async () => {
    jest.useFakeTimers();
    render(<Harness />);
    await startAndOpen();
    await makeReady();
    fireEvent.click(screen.getByRole('button', { name: 'text' }));
    await act(async () => {
      mockSockets[0].message(
        serverEvent({
          outputTranscripts: ['First answer'],
          audioChunks: [new ArrayBuffer(4)],
          turnComplete: true,
        }),
      );
      mockActivateAudio.mock.calls[0][0].onPlaybackComplete(1);
      jest.advanceTimersByTime(500);
    });
    act(() =>
      mockSockets[0].message(
        serverEvent({ resumptionHandle: 'safe-handle', resumable: true }),
      ),
    );
    const staleMessage = mockSockets[0].onmessage!;
    act(() => mockSockets[0].fail());
    expect(mockAudio.stop).not.toHaveBeenCalled();
    act(() => mockSockets[0].serverClose());
    expect(screen.getByTestId('state')).toHaveTextContent('reconnecting');
    expect(mockSockets).toHaveLength(2);
    expect(mockCreateSession).toHaveBeenCalledTimes(1);
    expect(mockActivateAudio).toHaveBeenCalledTimes(1);
    expect(mockRequestMicrophone).not.toHaveBeenCalled();
    const parsedMessages = mockParseServerMessage.mock.calls.length;
    act(() => staleMessage(new MessageEvent('message', { data: '{}' })));
    expect(mockParseServerMessage).toHaveBeenCalledTimes(parsedMessages);
    act(() => mockSockets[1].open());
    expect(JSON.parse(mockSockets[1].send.mock.calls[0][0]).setup).toEqual(
      expect.objectContaining({ sessionResumption: { handle: 'safe-handle' } }),
    );
    await makeReady(mockSockets[1]);
    fireEvent.click(screen.getByRole('button', { name: 'interrupt-text' }));
    await act(async () => {
      mockSockets[1].message(
        serverEvent({
          outputTranscripts: ['Second answer'],
          audioChunks: [new ArrayBuffer(4)],
          turnComplete: true,
        }),
      );
      mockActivateAudio.mock.calls[0][0].onPlaybackComplete(2);
      jest.advanceTimersByTime(500);
    });
    expect(
      mockCommitTurn.mock.calls.map(([, turn]) => turn.turn_index),
    ).toEqual([1, 2]);
    act(() => mockSockets[1].serverClose());
    expect(mockSockets).toHaveLength(2);
    expect(screen.getByTestId('state')).toHaveTextContent('ended');
    await act(async () => {});
    for (const event of ['attempt', 'result', 'session_end']) {
      expect(
        mockTrackEvent.mock.calls.filter(
          ([name]) => name === `learner_voice_follow_up_${event}`,
        ),
      ).toHaveLength(1);
    }
  });

  it.each([1000, 1002, 1007, 1008, 1009])(
    'does not resume terminal or policy close code %s',
    async code => {
      render(<Harness />);
      await startAndOpen();
      await makeReady();
      act(() =>
        mockSockets[0].message(
          serverEvent({ resumptionHandle: 'safe-handle', resumable: true }),
        ),
      );
      act(() => mockSockets[0].serverClose(code));
      expect(mockSockets).toHaveLength(1);
      expect(screen.getByTestId('state')).toHaveTextContent('ended');
    },
  );

  it('keeps the original expiry and manual microphone state while resuming', async () => {
    jest.useFakeTimers();
    const issuedAt = Date.now();
    mockCreateSession.mockResolvedValueOnce(sessionResponse(issuedAt + 60_000));
    render(<Harness />);
    await startAndOpen();
    await makeReady();
    fireEvent.click(screen.getByRole('button', { name: 'microphone' }));
    await act(async () => {});
    expect(screen.getByTestId('muted')).toHaveTextContent('false');
    act(() =>
      mockSockets[0].message(
        serverEvent({ resumptionHandle: 'safe-handle', resumable: true }),
      ),
    );
    await act(async () => jest.advanceTimersByTime(10_000));
    act(() => mockSockets[0].serverClose());
    act(() =>
      mockActivateAudio.mock.calls[0][0].onInputFrame(new ArrayBuffer(1280)),
    );
    expect(mockSockets[1].send).not.toHaveBeenCalled();
    act(() => mockSockets[1].open());
    await makeReady(mockSockets[1]);
    expect(screen.getByTestId('muted')).toHaveTextContent('false');
    expect(mockRequestMicrophone).toHaveBeenCalledTimes(1);
    act(() =>
      mockActivateAudio.mock.calls[0][0].onInputFrame(new ArrayBuffer(1280)),
    );
    expect(mockEncodeAudio).toHaveBeenCalledTimes(1);
    await act(async () =>
      jest.advanceTimersByTime(issuedAt + 30_000 - Date.now()),
    );
    expect(screen.getByTestId('warning')).toHaveTextContent('false');
    mockCreateSession.mockResolvedValueOnce({
      ...sessionResponse(),
      session_bid: 'session-2',
    });
    await act(async () =>
      jest.advanceTimersByTime(issuedAt + 60_001 - Date.now()),
    );
    expect(mockSockets).toHaveLength(3);
    expect(mockCreateSession).toHaveBeenCalledTimes(2);
    expect(screen.getByTestId('state')).toHaveTextContent('connecting');
    expect(screen.getByTestId('muted')).toHaveTextContent('false');
    expect(mockRequestMicrophone).toHaveBeenCalledTimes(1);
  });

  it.each(['invalidated', 'awaiting_response'])(
    'does not resume a stale handle while %s',
    async scenario => {
      render(<Harness />);
      await startAndOpen();
      await makeReady();
      act(() =>
        mockSockets[0].message(
          serverEvent({ resumptionHandle: 'old-handle', resumable: true }),
        ),
      );
      if (scenario === 'invalidated') {
        act(() => mockSockets[0].message(serverEvent({ resumable: false })));
      } else {
        fireEvent.click(screen.getByRole('button', { name: 'text' }));
      }
      act(() => mockSockets[0].serverClose());
      expect(mockSockets).toHaveLength(1);
      expect(screen.getByTestId('state')).toHaveTextContent('ended');
    },
  );

  it.each(['network', 'unavailable', 'stalled'])(
    'keeps the conversation through one transient heartbeat failure: %s',
    async failure => {
      jest.useFakeTimers();
      mockHeartbeatSession.mockImplementationOnce(() =>
        failure === 'stalled'
          ? new Promise(() => {})
          : Promise.reject(
              failure === 'unavailable'
                ? Object.assign(new Error('Unavailable'), {
                    status: 503,
                    code: 503,
                  })
                : new TypeError('Network unavailable'),
            ),
      );
      render(<Harness />);
      await startAndOpen();
      await makeReady();
      await act(async () => jest.advanceTimersByTime(15_000));
      if (failure === 'stalled') {
        await act(async () => jest.advanceTimersByTime(5_000));
      }
      expect(screen.getByTestId('state')).toHaveTextContent('listening');
      expect(mockAudio.stop).not.toHaveBeenCalled();
      await act(async () => jest.advanceTimersByTime(1_000));
      expect(mockHeartbeatSession).toHaveBeenCalledTimes(2);
      expect(screen.getByTestId('state')).toHaveTextContent('listening');
      await act(async () => jest.advanceTimersByTime(15_000));
      expect(mockHeartbeatSession).toHaveBeenCalledTimes(3);
      expect(mockCreateSession).toHaveBeenCalledTimes(1);
      expect(mockTrackEvent.mock.calls.map(([name]) => name)).toEqual([
        'learner_voice_follow_up_attempt',
        'learner_voice_follow_up_result',
      ]);
      fireEvent.click(screen.getByRole('button', { name: 'end' }));
      await act(async () => jest.advanceTimersByTime(30_000));
      expect(mockHeartbeatSession).toHaveBeenCalledTimes(3);
    },
  );

  it('ends before the lease expires when both heartbeat requests stall', async () => {
    jest.useFakeTimers();
    mockCreateSession.mockResolvedValueOnce({
      ...sessionResponse(),
      heartbeat_interval_ms: 30_000,
    });
    mockHeartbeatSession.mockImplementation(() => new Promise(() => {}));
    render(<Harness />);
    await startAndOpen();
    await makeReady();
    await act(async () => jest.advanceTimersByTime(30_000));
    await act(async () => jest.advanceTimersByTime(5_000));
    await act(async () => jest.advanceTimersByTime(1_000));
    await act(async () => jest.advanceTimersByTime(5_000));
    expect(mockHeartbeatSession).toHaveBeenCalledTimes(2);
    expect(screen.getByTestId('state')).toHaveTextContent('ended');
    expect(mockAudio.stop).toHaveBeenCalledTimes(1);
    expect(mockTrackEvent).toHaveBeenCalledWith(
      'learner_voice_follow_up_session_end',
      expect.objectContaining({ duration_ms: 41_000 }),
    );
  });

  it('cancels a scheduled heartbeat retry when the panel closes', async () => {
    jest.useFakeTimers();
    mockHeartbeatSession.mockRejectedValueOnce(
      new TypeError('Network unavailable'),
    );
    render(<Harness />);
    await startAndOpen();
    await makeReady();
    await act(async () => jest.advanceTimersByTime(15_000));
    fireEvent.click(screen.getByRole('button', { name: 'close' }));
    await act(async () => jest.advanceTimersByTime(30_000));
    expect(mockHeartbeatSession).toHaveBeenCalledTimes(1);
    expect(mockAudio.stop).toHaveBeenCalledTimes(1);
  });

  it('does not spend the lease retry budget waiting for a slow successful heartbeat response', async () => {
    jest.useFakeTimers();
    const response = createDeferred<object>();
    mockCreateSession.mockResolvedValueOnce({
      ...sessionResponse(),
      heartbeat_interval_ms: 30_000,
    });
    mockHeartbeatSession
      .mockReturnValueOnce(response.promise)
      .mockImplementation(() => new Promise(() => {}));
    render(<Harness />);
    await startAndOpen();
    await makeReady();
    await act(async () => jest.advanceTimersByTime(30_000));
    await act(async () => jest.advanceTimersByTime(4_500));
    await act(async () => response.resolve({}));
    await act(async () => jest.advanceTimersByTime(25_500));
    expect(mockHeartbeatSession).toHaveBeenCalledTimes(2);
    await act(async () => jest.advanceTimersByTime(5_000));
    await act(async () => jest.advanceTimersByTime(1_000));
    await act(async () => jest.advanceTimersByTime(5_000));
    expect(mockHeartbeatSession).toHaveBeenCalledTimes(3);
    expect(screen.getByTestId('state')).toHaveTextContent('ended');
    expect(mockTrackEvent).toHaveBeenCalledWith(
      'learner_voice_follow_up_session_end',
      expect.objectContaining({ duration_ms: 71_000 }),
    );
  });

  it.each([
    { code: 1001, status: 200 },
    { code: 1004, status: 200 },
    { code: 1005, status: 200 },
    { code: 4000, status: 200 },
    { status: 403 },
  ])('stops immediately on a rejected heartbeat: %j', async failure => {
    jest.useFakeTimers();
    mockHeartbeatSession.mockRejectedValueOnce(failure);
    render(<Harness />);
    await startAndOpen();
    await makeReady();
    await act(async () => jest.advanceTimersByTime(15_000));
    expect(screen.getByTestId('state')).toHaveTextContent('ended');
    await act(async () => jest.advanceTimersByTime(5_000));
    expect(mockHeartbeatSession).toHaveBeenCalledTimes(1);
  });

  it('preserves the connection failure when sending again during credential cooldown', async () => {
    render(<Harness />);
    await startAndOpen();
    await makeReady();
    act(() => mockSockets[0].serverClose());
    expect(screen.getByTestId('error')).toHaveTextContent('network_error');
    const eventCount = mockTrackEvent.mock.calls.length;
    fireEvent.click(screen.getByRole('button', { name: 'text' }));
    expect(screen.getByTestId('error')).toHaveTextContent('network_error');
    expect(mockCreateSession).toHaveBeenCalledTimes(1);
    expect(mockTrackEvent).toHaveBeenCalledTimes(eventCount);
  });

  it('sends a question queued during GoAway only after resumed setup is ready', async () => {
    render(<Harness />);
    await startAndOpen();
    await makeReady();
    act(() =>
      mockSockets[0].message(
        serverEvent({
          resumptionHandle: 'resume-handle',
          resumable: true,
          goAway: true,
        }),
      ),
    );
    fireEvent.click(screen.getByRole('button', { name: 'text' }));
    expect(mockSockets[1].send).not.toHaveBeenCalled();
    act(() => mockSockets[1].open());
    expect(mockSockets[1].send).toHaveBeenCalledTimes(1);
    await act(async () =>
      mockSockets[1].message(serverEvent({ setupComplete: true })),
    );
    expect(mockSockets[1].send).toHaveBeenLastCalledWith(
      JSON.stringify({ realtimeInput: { text: 'Typed question' } }),
    );
    expect(mockRequestMicrophone).not.toHaveBeenCalled();
    expect(
      mockTrackEvent.mock.calls.filter(
        ([name]) => name === 'learner_voice_follow_up_attempt',
      ),
    ).toHaveLength(1);
    expect(
      mockTrackEvent.mock.calls.filter(
        ([name]) => name === 'learner_voice_follow_up_text_submit',
      ),
    ).toHaveLength(1);
  });

  it('tracks each explicit microphone operation once and drops capture after editing', async () => {
    render(<Harness />);
    await startAndOpen();
    await makeReady();
    fireEvent.click(screen.getByRole('button', { name: 'microphone' }));
    fireEvent.click(screen.getByRole('button', { name: 'microphone' }));
    await waitFor(() =>
      expect(mockAudio.attachMicrophone).toHaveBeenCalledTimes(1),
    );
    fireEvent.click(screen.getByRole('button', { name: 'mute' }));
    expect(
      mockTrackEvent.mock.calls.filter(
        ([name]) => name === 'learner_voice_follow_up_microphone_result',
      ),
    ).toEqual([
      [
        'learner_voice_follow_up_microphone_result',
        {
          shifu_bid: 'course-1',
          outline_bid: 'lesson-1',
          learning_mode: 'read',
          surface: 'read_content',
          enabled: true,
          outcome: 'success',
          error_code: 'none',
        },
      ],
      [
        'learner_voice_follow_up_microphone_result',
        {
          shifu_bid: 'course-1',
          outline_bid: 'lesson-1',
          learning_mode: 'read',
          surface: 'read_content',
          enabled: false,
          outcome: 'success',
          error_code: 'none',
        },
      ],
    ]);
    mockSockets[0].send.mockClear();
    fireEvent.click(screen.getByRole('button', { name: 'edit' }));
    act(() =>
      mockActivateAudio.mock.calls[0][0].onInputFrame(new ArrayBuffer(1280)),
    );
    expect(mockSockets[0].send).not.toHaveBeenCalled();
  });

  it('still times out a resumed socket that never acknowledges setup', async () => {
    jest.useFakeTimers();
    render(<Harness />);
    await startAndOpen();
    await makeReady();
    act(() =>
      mockSockets[0].message(
        serverEvent({
          resumptionHandle: 'resume-handle',
          resumable: true,
          goAway: true,
        }),
      ),
    );
    act(() => mockSockets[1].open());
    await act(async () => jest.advanceTimersByTime(20_000));
    expect(screen.getByTestId('state')).toHaveTextContent('ended');
    expect(mockSockets[1].close).toHaveBeenCalled();
    expect(
      mockTrackEvent.mock.calls.filter(
        ([name]) => name === 'learner_voice_follow_up_result',
      ),
    ).toHaveLength(1);
    expect(mockTrackEvent).toHaveBeenCalledWith(
      'learner_voice_follow_up_session_end',
      {
        shifu_bid: 'course-1',
        outline_bid: 'lesson-1',
        learning_mode: 'read',
        surface: 'read_content',
        duration_ms: 20_000,
        had_exchange: false,
        end_reason: 'connection_error',
      },
    );
  });

  it('fails the attempt if the replacement socket closes before setup', async () => {
    render(<Harness />);
    await startAndOpen();
    await makeReady();
    act(() =>
      mockSockets[0].message(
        serverEvent({ resumptionHandle: 'resume-handle', resumable: true }),
      ),
    );
    act(() => mockSockets[0].message(serverEvent({ goAway: true })));
    act(() => mockSockets[1].serverClose());

    expect(screen.getByTestId('state')).toHaveTextContent('ended');
    expect(screen.getByTestId('error')).toHaveTextContent('network_error');
    expect(screen.getByTestId('retryable')).toHaveTextContent('false');
  });

  it('stops the microphone when provisioning stalls and safely retires a late credential', async () => {
    jest.useFakeTimers();
    const deferredSession =
      createDeferred<ReturnType<typeof sessionResponse>>();
    mockCreateSession.mockReturnValueOnce(deferredSession.promise);
    const expiresAt = Date.now() + 60_000;
    render(<Harness />);
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'start' }));
    });
    expect(mockActivateAudio).toHaveBeenCalledTimes(1);
    expect(mockAudio.stop).not.toHaveBeenCalled();

    await act(async () => jest.advanceTimersByTime(20_000));
    expect(screen.getByTestId('state')).toHaveTextContent('ended');
    expect(screen.getByTestId('error')).toHaveTextContent('network_error');
    expect(screen.getByTestId('retryable')).toHaveTextContent('true');
    expect(mockAudio.stop).toHaveBeenCalledTimes(1);
    expect(mockReleaseExclusive).toHaveBeenCalled();
    expect(mockSockets).toHaveLength(0);
    expect(mockTrackEvent).toHaveBeenCalledWith(
      'learner_voice_follow_up_result',
      {
        connection_reason: 'user_start',
        shifu_bid: 'course-1',
        outline_bid: 'lesson-1',
        learning_mode: 'read',
        surface: 'read_content',
        outcome: 'failed',
        error_code: 'network_error',
      },
    );
    const eventCount = mockTrackEvent.mock.calls.length;
    expect(mockCreateSession).toHaveBeenCalledTimes(1);

    await act(async () => deferredSession.resolve(sessionResponse(expiresAt)));
    expect(mockSockets).toHaveLength(0);
    expect(mockEndSession).toHaveBeenCalledWith(
      'session-1',
      'client_disconnected',
    );
    expect(screen.getByTestId('retry-at')).toHaveTextContent(
      String(expiresAt + 1),
    );
    expect(mockTrackEvent).toHaveBeenCalledTimes(eventCount);
    expect(JSON.stringify(mockTrackEvent.mock.calls)).not.toContain(
      'auth_tokens',
    );
    act(() => jest.advanceTimersByTime(expiresAt + 1 - Date.now()));
    expect(screen.getByTestId('retryable')).toHaveTextContent('true');
  });

  it('clears the provisioning timeout on close and stops audio that activates late', async () => {
    jest.useFakeTimers();
    const deferredAudio = createDeferred<typeof mockAudio>();
    mockActivateAudio.mockReturnValueOnce(deferredAudio.promise);
    mockCreateSession.mockReturnValueOnce(new Promise(() => {}));
    render(<Harness />);
    fireEvent.click(screen.getByRole('button', { name: 'start' }));
    fireEvent.click(screen.getByRole('button', { name: 'close' }));
    const eventCount = mockTrackEvent.mock.calls.length;
    await act(async () => {
      deferredAudio.resolve(mockAudio);
      jest.advanceTimersByTime(20_000);
    });
    expect(screen.getByTestId('state')).toHaveTextContent('ended');
    expect(screen.getByTestId('open')).toHaveTextContent('false');
    expect(mockAudio.stop).toHaveBeenCalledTimes(1);
    expect(mockTrackEvent).toHaveBeenCalledTimes(eventCount);
    expect(mockSockets).toHaveLength(0);
  });

  it('defers retry until the credential reservation expires after setup stalls', async () => {
    jest.useFakeTimers();
    const expiresAt = Date.now() + 60_000;
    mockCreateSession.mockResolvedValueOnce(sessionResponse(expiresAt));
    render(<Harness />);
    await startAndOpen();

    act(() => {
      jest.advanceTimersByTime(20_000);
    });

    expect(screen.getByTestId('state')).toHaveTextContent('ended');
    expect(screen.getByTestId('error')).toHaveTextContent('network_error');
    expect(screen.getByTestId('retryable')).toHaveTextContent('false');
    expect(screen.getByTestId('retry-at')).toHaveTextContent(
      String(expiresAt + 1),
    );
    const eventCount = mockTrackEvent.mock.calls.length;
    fireEvent.click(screen.getByRole('button', { name: 'retry' }));
    fireEvent.click(screen.getByRole('button', { name: 'start' }));
    expect(mockCreateSession).toHaveBeenCalledTimes(1);
    expect(mockActivateAudio).toHaveBeenCalledTimes(1);
    expect(mockTrackEvent).toHaveBeenCalledTimes(eventCount);
    await act(async () => {
      await Promise.resolve();
    });
    expect(mockAudio.stop).toHaveBeenCalled();
    expect(mockEndSession).toHaveBeenCalledWith(
      'session-1',
      'connection_error',
    );
    act(() => jest.advanceTimersByTime(expiresAt + 1 - Date.now()));
    expect(screen.getByTestId('retryable')).toHaveTextContent('true');
    expect(mockCreateSession).toHaveBeenCalledTimes(1);
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'retry' })),
    );
    expect(mockCreateSession).toHaveBeenCalledTimes(2);
  });

  it('surfaces microphone denial and allows an explicit retry', async () => {
    mockCreateSession.mockRejectedValueOnce(new Error('no credential issued'));
    mockActivateAudio.mockRejectedValueOnce(
      new DOMException('denied', 'NotAllowedError'),
    );
    render(<Harness />);
    fireEvent.click(screen.getByRole('button', { name: 'start' }));

    await waitFor(() =>
      expect(screen.getByTestId('error')).toHaveTextContent(
        'microphone_denied',
      ),
    );
    fireEvent.click(screen.getByRole('button', { name: 'retry' }));
    await waitFor(() => expect(mockActivateAudio).toHaveBeenCalledTimes(2));
    expect(
      mockTrackEvent.mock.calls.filter(
        ([eventName]) => eventName === 'learner_voice_follow_up_attempt',
      ),
    ).toHaveLength(2);
  });

  it('classifies capacity rejection and backs off explicit retries without another microphone request', async () => {
    jest.useFakeTimers();
    const rejectedAt = Date.now();
    mockCreateSession.mockRejectedValueOnce(
      Object.assign(new Error('private server message'), { code: 4018 }),
    );
    render(<Harness />);
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'start' }));
    });

    expect(screen.getByTestId('error')).toHaveTextContent('capacity_exceeded');
    expect(screen.getByTestId('retryable')).toHaveTextContent('false');
    expect(screen.getByTestId('retry-at')).toHaveTextContent(
      String(rejectedAt + 30_000),
    );
    expect(mockTrackEvent).toHaveBeenCalledWith(
      'learner_voice_follow_up_result',
      {
        connection_reason: 'user_start',
        shifu_bid: 'course-1',
        outline_bid: 'lesson-1',
        learning_mode: 'read',
        surface: 'read_content',
        outcome: 'failed',
        error_code: 'capacity_exceeded',
      },
    );
    expect(mockAudio.stop).toHaveBeenCalled();
    const eventCount = mockTrackEvent.mock.calls.length;
    fireEvent.click(screen.getByRole('button', { name: 'retry' }));
    fireEvent.click(screen.getByRole('button', { name: 'start' }));
    expect(mockCreateSession).toHaveBeenCalledTimes(1);
    expect(mockActivateAudio).toHaveBeenCalledTimes(1);
    expect(mockTrackEvent).toHaveBeenCalledTimes(eventCount);
    expect(JSON.stringify(mockTrackEvent.mock.calls)).not.toContain(
      'private server message',
    );
    act(() => jest.advanceTimersByTime(30_000));
    expect(screen.getByTestId('retryable')).toHaveTextContent('true');
    expect(mockCreateSession).toHaveBeenCalledTimes(1);
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'retry' }));
    });
    expect(mockCreateSession).toHaveBeenCalledTimes(2);
    expect(mockActivateAudio).toHaveBeenCalledTimes(2);
  });

  it.each([2001, '4018', undefined])(
    'does not infer capacity from raw error text or an unknown code %s',
    async code => {
      mockCreateSession.mockRejectedValueOnce(
        Object.assign(new Error('live_follow_up_capacity private error'), {
          code,
        }),
      );
      render(<Harness />);
      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: 'start' }));
      });
      expect(screen.getByTestId('error')).toHaveTextContent(
        'session_create_failed',
      );
      expect(screen.getByTestId('retryable')).toHaveTextContent('true');
      expect(JSON.stringify(mockTrackEvent.mock.calls)).not.toContain(
        'private error',
      );
    },
  );

  it('releases audio and ends the direct control-plane session on lesson changes', async () => {
    const { rerender } = render(<Harness learningMode='read' />);
    await startAndOpen();
    await makeReady();

    rerender(
      <Harness
        learningMode='listen'
        sessionScope='listen'
      />,
    );

    await waitFor(() => expect(mockAudio.stop).toHaveBeenCalled());
    expect(mockEndSession).toHaveBeenCalledWith('session-1', 'lesson_changed');
    expect(mockReleaseExclusive).toHaveBeenCalled();
    expect(screen.getByTestId('state')).toHaveTextContent('ended');
    expect(screen.getByTestId('end-reason')).toHaveTextContent(
      'lesson_changed',
    );
  });

  it.each([
    { outlineBid: 'lesson-2' },
    { shifuBid: 'course-2' },
    { learningMode: 'listen' as const },
    { previewMode: true },
    { sessionScope: 'classroom' as const },
  ])(
    'clears a failed attempt and its retry target after %j',
    async destination => {
      mockCreateSession.mockRejectedValueOnce(
        new Error('no credential issued'),
      );
      mockActivateAudio.mockRejectedValueOnce(
        new DOMException('denied', 'NotAllowedError'),
      );
      const { rerender } = render(<Harness />);
      fireEvent.click(screen.getByRole('button', { name: 'start' }));
      await waitFor(() =>
        expect(screen.getByTestId('error')).toHaveTextContent(
          'microphone_denied',
        ),
      );
      expect(screen.getByTestId('open')).toHaveTextContent('true');
      expect(screen.getByTestId('retryable')).toHaveTextContent('true');
      const events = [...mockTrackEvent.mock.calls];

      rerender(
        <Harness
          {...destination}
          anchorElementBid='element-2'
        />,
      );

      expect(screen.getByTestId('open')).toHaveTextContent('false');
      expect(screen.getByTestId('error')).toBeEmptyDOMElement();
      expect(screen.getByTestId('transcripts')).toHaveTextContent('[]');
      expect(screen.getByTestId('retryable')).toHaveTextContent('false');
      expect(screen.getByTestId('retry-at')).toHaveTextContent('null');
      fireEvent.click(screen.getByRole('button', { name: 'retry' }));
      expect(mockActivateAudio).toHaveBeenCalledTimes(1);
      expect(mockCreateSession).toHaveBeenCalledTimes(1);
      expect(mockTrackEvent.mock.calls).toEqual(events);
    },
  );

  it('clears capacity details when retry starts', async () => {
    mockCreateSession.mockRejectedValueOnce(
      new LiveFollowUpControlError('capacity_exceeded', 0, [
        'user_credentials',
      ]),
    );
    render(<Harness />);
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'text' })),
    );
    expect(screen.getByTestId('diagnostic')).toHaveTextContent(
      'user_credentials',
    );
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: 'retry' })),
    );
    expect(screen.getByTestId('diagnostic')).not.toHaveTextContent(
      'capacityScopes',
    );
    expect(screen.getByTestId('error')).not.toHaveTextContent(
      'capacity_exceeded',
    );
  });

  it('keeps the close code after error and reports only one terminal outcome', async () => {
    jest.useFakeTimers();
    render(<Harness />);
    await startAndOpen();
    act(() => mockSockets[0].fail());
    expect(screen.getByTestId('error')).toBeEmptyDOMElement();
    act(() => mockSockets[0].serverClose(1008));
    expect(screen.getByTestId('error')).toHaveTextContent('websocket_failed');
    expect(screen.getByTestId('diagnostic')).toHaveTextContent(
      '"websocketCloseCode":1008',
    );
    const events = [...mockTrackEvent.mock.calls];
    expect(
      events.filter(([name]) => name === 'learner_voice_follow_up_result'),
    ).toHaveLength(1);
    await act(async () => jest.advanceTimersByTime(250));
    expect(mockTrackEvent.mock.calls).toEqual(events);
  });

  it('bounds missing close events even after repeated error events', async () => {
    jest.useFakeTimers();
    render(<Harness />);
    await startAndOpen();
    act(() => mockSockets[0].fail());
    await act(async () => jest.advanceTimersByTime(200));
    act(() => mockSockets[0].fail());
    expect(screen.getByTestId('error')).toBeEmptyDOMElement();
    await act(async () => jest.advanceTimersByTime(50));
    expect(screen.getByTestId('error')).toHaveTextContent('websocket_failed');
    expect(screen.getByTestId('diagnostic')).not.toHaveTextContent(
      'websocketCloseCode',
    );
    expect(mockSockets[0].onclose).toBeNull();
  });

  it('cancels a pending error fallback on navigation', async () => {
    jest.useFakeTimers();
    const { rerender } = render(<Harness />);
    await startAndOpen();
    act(() => mockSockets[0].fail());
    rerender(
      <Harness
        outlineBid='lesson-2'
        anchorElementBid='element-2'
      />,
    );
    await act(async () => jest.advanceTimersByTime(250));
    expect(screen.getByTestId('error')).toBeEmptyDOMElement();
    expect(screen.getByTestId('diagnostic')).toBeEmptyDOMElement();
  });

  it('clears failed conversation state on navigation without bypassing credential admission', async () => {
    jest.useFakeTimers();
    const expiresAt = Date.now() + 15 * 60_000;
    mockCreateSession.mockResolvedValueOnce(sessionResponse(expiresAt));
    const { rerender } = render(<Harness />);
    await startAndOpen();
    await makeReady();
    act(() => {
      mockSockets[0].message(
        serverEvent({
          inputTranscripts: ['Private question'],
          outputTranscripts: ['Private answer'],
          audioChunks: [new ArrayBuffer(4)],
        }),
      );
    });
    fireEvent.click(screen.getByRole('button', { name: 'mute' }));
    await act(async () => {
      mockSockets[0].fail();
      jest.advanceTimersByTime(250);
    });
    expect(screen.getByTestId('transcripts')).toHaveTextContent(
      'Private question',
    );
    expect(screen.getByTestId('error')).toHaveTextContent('websocket_failed');

    rerender(
      <Harness
        outlineBid='lesson-2'
        anchorElementBid='element-2'
      />,
    );

    expect(screen.getByTestId('open')).toHaveTextContent('false');
    expect(screen.getByTestId('error')).toBeEmptyDOMElement();
    expect(screen.getByTestId('transcripts')).toHaveTextContent('[]');
    expect(screen.getByTestId('muted')).toHaveTextContent('true');
    expect(screen.getByTestId('retryable')).toHaveTextContent('false');
    expect(screen.getByTestId('retry-at')).toHaveTextContent('null');
    const events = [...mockTrackEvent.mock.calls];
    fireEvent.click(screen.getByRole('button', { name: 'start' }));
    expect(screen.getByTestId('error')).toBeEmptyDOMElement();
    expect(screen.getByTestId('transcripts')).toHaveTextContent('[]');
    expect(screen.getByTestId('retry-at')).toHaveTextContent(
      String(expiresAt + 1),
    );
    expect(mockActivateAudio).toHaveBeenCalledTimes(1);
    expect(mockCreateSession).toHaveBeenCalledTimes(1);
    expect(mockTrackEvent.mock.calls).toEqual(events);

    act(() => jest.advanceTimersByTime(expiresAt + 1 - Date.now()));
    mockCreateSession.mockResolvedValueOnce(sessionResponse());
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'retry' }));
    });
    expect(mockCreateSession).toHaveBeenNthCalledWith(
      2,
      'course-1',
      'lesson-2',
      {
        anchor_element_bid: 'element-2',
        preview_mode: false,
        learning_mode: 'read',
        surface: 'read_content',
        operation: 'create',
        request_bid: expect.any(String),
      },
    );
    expect(mockTrackEvent).toHaveBeenLastCalledWith(
      'learner_voice_follow_up_attempt',
      {
        connection_reason: 'user_start',
        shifu_bid: 'course-1',
        outline_bid: 'lesson-2',
        learning_mode: 'read',
        surface: 'read_content',
      },
    );
    expect(
      mockTrackEvent.mock.calls.filter(
        ([name]) => name === 'learner_voice_follow_up_session_end',
      ),
    ).toHaveLength(1);
  });

  it('does not revive a failed retry timer after navigating away', async () => {
    jest.useFakeTimers();
    mockCreateSession.mockRejectedValueOnce(
      Object.assign(new Error('capacity'), { code: 4018 }),
    );
    const { rerender } = render(<Harness />);
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'start' }));
    });
    expect(screen.getByTestId('error')).toHaveTextContent('capacity_exceeded');
    rerender(<Harness outlineBid='lesson-2' />);
    act(() => jest.advanceTimersByTime(30_000));
    expect(screen.getByTestId('open')).toHaveTextContent('false');
    expect(screen.getByTestId('retryable')).toHaveTextContent('false');
    fireEvent.click(screen.getByRole('button', { name: 'retry' }));
    expect(mockCreateSession).toHaveBeenCalledTimes(1);
    expect(mockActivateAudio).toHaveBeenCalledTimes(1);
  });

  it.each([{ previewMode: true }, { sessionScope: 'classroom' as const }])(
    'does not emit learner analytics for excluded scope %j',
    async options => {
      render(<Harness {...options} />);
      if ('sessionScope' in options && options.sessionScope === 'classroom') {
        fireEvent.click(screen.getByRole('button', { name: 'start' }));
        expect(mockCreateSession).not.toHaveBeenCalled();
        expect(mockTrackEvent).not.toHaveBeenCalled();
        return;
      }
      await startAndOpen();
      await makeReady();
      fireEvent.click(screen.getByRole('button', { name: 'end' }));

      expect(mockTrackEvent).not.toHaveBeenCalled();
      await waitFor(() =>
        expect(mockEndSession).toHaveBeenCalledWith(
          'session-1',
          'ended_by_user',
        ),
      );
    },
  );

  it.each([
    {
      shifuBid: 'course-2',
      outlineBid: 'lesson-2',
      learningMode: 'listen' as const,
    },
    { previewMode: true },
    { sessionScope: 'classroom' as const },
  ])(
    'keeps connected analytics bound to the originating attempt after %j',
    async destination => {
      jest.useFakeTimers();
      const { rerender, unmount } = render(<Harness />);
      await startAndOpen();
      await makeReady();
      act(() => jest.advanceTimersByTime(1250));

      rerender(<Harness {...destination} />);
      expect(screen.getByTestId('end-reason')).toHaveTextContent(
        'lesson_changed',
      );
      await waitFor(() =>
        expect(mockTrackEvent).toHaveBeenCalledWith(
          'learner_voice_follow_up_session_end',
          {
            shifu_bid: 'course-1',
            outline_bid: 'lesson-1',
            learning_mode: 'read',
            surface: 'read_content',
            duration_ms: 1250,
            had_exchange: false,
            end_reason: 'lesson_changed',
          },
        ),
      );
      unmount();
      expect(
        mockTrackEvent.mock.calls.filter(
          ([name]) => name === 'learner_voice_follow_up_session_end',
        ),
      ).toHaveLength(1);
    },
  );

  it('attributes cancellation before connection to the original learner attempt', async () => {
    const { rerender } = render(<Harness />);
    await startAndOpen();
    rerender(
      <Harness
        shifuBid='course-2'
        outlineBid='lesson-2'
        learningMode='listen'
        previewMode
      />,
    );

    expect(mockTrackEvent).toHaveBeenCalledWith(
      'learner_voice_follow_up_result',
      {
        connection_reason: 'user_start',
        shifu_bid: 'course-1',
        outline_bid: 'lesson-1',
        learning_mode: 'read',
        surface: 'read_content',
        outcome: 'cancelled',
        error_code: 'none',
      },
    );
    expect(
      mockTrackEvent.mock.calls.filter(
        ([name]) => name === 'learner_voice_follow_up_result',
      ),
    ).toHaveLength(1);
    expect(mockTrackEvent).not.toHaveBeenCalledWith(
      'learner_voice_follow_up_session_end',
      expect.anything(),
    );
  });

  it('does not turn a preview attempt into learner analytics after navigation', async () => {
    const { rerender } = render(<Harness previewMode />);
    await startAndOpen();
    await makeReady();
    rerender(<Harness />);
    await waitFor(() => expect(mockEndSession).toHaveBeenCalled());
    expect(mockTrackEvent).not.toHaveBeenCalled();
  });

  it.each(['end', 'close', 'pagehide'] as const)(
    'counts a completed exchange before a pending HTTP acknowledgement on %s',
    async action => {
      jest.useFakeTimers();
      const pendingCommit = createDeferred<object>();
      mockCommitTurn.mockReturnValueOnce(pendingCommit.promise);
      const { unmount } = render(<Harness />);
      await startAndOpen();
      await makeReady();
      const callbacks = mockActivateAudio.mock.calls[0][0] as {
        onPlaybackComplete: (turnIndex: number) => void;
      };
      act(() =>
        mockSockets[0].message(
          serverEvent({
            inputTranscripts: ['Private question'],
            outputTranscripts: ['Private answer'],
            audioChunks: [new ArrayBuffer(4)],
            turnComplete: true,
          }),
        ),
      );
      act(() => callbacks.onPlaybackComplete(1));
      act(() => jest.advanceTimersByTime(500));
      expect(mockCommitTurn).toHaveBeenCalledTimes(1);
      if (action === 'pagehide') {
        act(() => window.dispatchEvent(new Event('pagehide')));
      } else {
        fireEvent.click(screen.getByRole('button', { name: action }));
      }
      await waitFor(() =>
        expect(mockTrackEvent).toHaveBeenCalledWith(
          'learner_voice_follow_up_session_end',
          {
            shifu_bid: 'course-1',
            outline_bid: 'lesson-1',
            learning_mode: 'read',
            surface: 'read_content',
            duration_ms: 500,
            had_exchange: true,
            end_reason:
              action === 'pagehide' ? 'page_hidden' : `user_${action}`,
          },
        ),
      );
      unmount();
      await act(async () => pendingCommit.resolve({}));
      expect(
        mockTrackEvent.mock.calls.filter(
          ([name]) => name === 'learner_voice_follow_up_session_end',
        ),
      ).toHaveLength(1);
      expect(JSON.stringify(mockTrackEvent.mock.calls)).not.toContain(
        'Private',
      );
    },
  );

  it.each([false, true])(
    'does not count a usage-only or unheard turn as an exchange (has input: %s)',
    async hasInput => {
      const onTurnCommitted = jest.fn();
      render(<Harness onTurnCommitted={onTurnCommitted} />);
      await startAndOpen();
      await makeReady();
      act(() =>
        mockSockets[0].message(
          serverEvent({
            inputTranscripts: hasInput ? ['Question'] : [],
            outputTranscripts: hasInput ? ['Unheard answer'] : [],
            audioChunks: hasInput ? [new ArrayBuffer(4)] : [],
            usageMetadata: { totalTokenCount: 5 },
            turnComplete: true,
          }),
        ),
      );
      fireEvent.click(screen.getByRole('button', { name: 'end' }));
      await waitFor(() =>
        expect(mockTrackEvent).toHaveBeenCalledWith(
          'learner_voice_follow_up_session_end',
          expect.objectContaining({ had_exchange: false }),
        ),
      );
      await waitFor(() => expect(mockEndSession).toHaveBeenCalled());
      if (hasInput) {
        expect(onTurnCommitted).toHaveBeenCalledWith(
          expect.objectContaining({
            userTranscript: 'Question',
            assistantTranscript: '',
          }),
        );
      } else {
        expect(onTurnCommitted).not.toHaveBeenCalled();
      }
    },
  );

  it.each(['sync', 'async'])(
    'keeps conversation and cleanup working when analytics fail %s',
    async failure => {
      mockTrackEvent.mockImplementation(() => {
        if (failure === 'sync') {
          throw new Error('tracking unavailable');
        }
        return Promise.reject(new Error('tracking unavailable'));
      });
      render(<Harness />);
      await startAndOpen();
      await makeReady();
      fireEvent.click(screen.getByRole('button', { name: 'end' }));
      await waitFor(() =>
        expect(mockEndSession).toHaveBeenCalledWith(
          'session-1',
          'ended_by_user',
        ),
      );
      expect(mockAudio.stop).toHaveBeenCalled();
      expect(mockReleaseExclusive).toHaveBeenCalled();
      expect(screen.getByTestId('state')).toHaveTextContent('ended');
    },
  );

  it('fails closed when Gemini rejects the constrained setup', async () => {
    render(<Harness />);
    await startAndOpen();
    act(() => mockSockets[0].message(serverEvent({ upstreamError: true })));

    expect(screen.getByTestId('state')).toHaveTextContent('ended');
    expect(screen.getByTestId('error')).toHaveTextContent('server_error');
    expect(screen.getByTestId('retryable')).toHaveTextContent('false');
  });

  it('stops stale audio that resolves after the dialog closes', async () => {
    const pendingAudio = createDeferred<typeof mockAudio>();
    mockActivateAudio.mockReturnValueOnce(pendingAudio.promise);
    render(<Harness />);
    fireEvent.click(screen.getByRole('button', { name: 'start' }));
    fireEvent.click(screen.getByRole('button', { name: 'close' }));

    await act(async () => {
      pendingAudio.resolve(mockAudio);
      await pendingAudio.promise;
    });

    expect(mockAudio.stop).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId('state')).toHaveTextContent('ended');
  });

  it('releases a server session that resolves after the attempt was closed', async () => {
    const pendingSession = createDeferred<ReturnType<typeof sessionResponse>>();
    mockCreateSession.mockReturnValueOnce(pendingSession.promise);
    render(<Harness />);
    fireEvent.click(screen.getByRole('button', { name: 'start' }));
    await act(async () => {});
    expect(mockCreateSession).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole('button', { name: 'close' }));

    await act(async () => {
      pendingSession.resolve(sessionResponse());
      await pendingSession.promise;
    });

    expect(mockSockets).toHaveLength(0);
    expect(mockEndSession).toHaveBeenCalledWith(
      'session-1',
      'client_disconnected',
    );
  });
});
