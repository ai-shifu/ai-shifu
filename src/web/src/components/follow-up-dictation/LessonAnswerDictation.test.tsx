import { useRef } from 'react';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { transcribeFollowUp } from '@/api/learning';
import { LiveVoiceAskAudio } from '@/components/live-ask/live-voice-ask-audio';
import { DictationAvailability } from './dictation-availability';
import { LessonAnswerDictation } from './LessonAnswerDictation';

const mockTrackEvent = jest.fn();
jest.mock('@/hooks/use-tracking', () => ({
  useTracking: () => ({ trackEvent: mockTrackEvent }),
}));
jest.mock('@/api/learning', () => ({ transcribeFollowUp: jest.fn() }));
jest.mock('@/store/use-user-store', () => {
  const guest = { userInfo: undefined };
  return {
    useUserStore: Object.assign(
      (select: (state: typeof guest) => unknown) => select(guest),
      { getState: () => guest },
    ),
  };
});
jest.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

const micName = 'module.chat.dictationAnswerStart';
const stopName = 'module.chat.dictationStop';
const sendName = 'module.chat.liveVoiceSend';
const attachments: string[] = [];

function EditableAnswer({
  mode = 'read',
  preview = false,
  enabled = true,
  readonly = false,
  fieldKey = 'original',
  draftImages = attachments,
}: {
  mode?: 'read' | 'listen';
  preview?: boolean;
  enabled?: boolean;
  readonly?: boolean;
  fieldKey?: string;
  draftImages?: readonly string[];
}) {
  const root = useRef<HTMLDivElement>(null);
  return (
    <DictationAvailability enabled={enabled}>
      <div ref={root}>
        <div
          className={
            mode === 'listen' ? 'slide-player__interaction-body' : undefined
          }
        >
          <div className='custom-variable-container'>
            <div data-slot='input-group'>
              <textarea
                key={fieldKey}
                data-slot='input-group-control'
                defaultValue='private draft'
                readOnly={readonly}
              />
            </div>
          </div>
        </div>
        <LessonAnswerDictation
          root={root}
          mode={mode}
          target={{
            shifuBid: 'private-course',
            outlineBid: 'private-lesson',
            elementBid: 'private-element',
            preview,
          }}
          uploading={false}
          attachments={draftImages}
        />
      </div>
    </DictationAvailability>
  );
}

const mediaStream = {
  getTracks: () => [],
  getAudioTracks: () => [],
} as unknown as MediaStream;

let frame: (pcm: ArrayBuffer) => void;
const finishCapture = jest.fn();

beforeEach(() => {
  mockTrackEvent.mockReset();
  finishCapture.mockReset().mockResolvedValue(undefined);
  jest.mocked(transcribeFollowUp).mockReset();
  jest
    .spyOn(LiveVoiceAskAudio, 'requestMicrophone')
    .mockResolvedValue(mediaStream);
  jest
    .spyOn(LiveVoiceAskAudio, 'activate')
    .mockImplementation(async callbacks => {
      frame = callbacks.onInputFrame;
      return {
        attachMicrophone: jest.fn(),
        stop: async () => {},
        finishCapture,
        setAuthorizationDeadline: jest.fn(),
      } as unknown as LiveVoiceAskAudio;
    });
});

afterEach(() => jest.restoreAllMocks());

async function startSpeech() {
  await act(async () => {
    const mic = screen.getByRole('button', { name: micName });
    fireEvent.click(mic);
    fireEvent.click(mic);
  });
  const pcm = new Int16Array(16000).fill(1500).buffer;
  act(() => frame(pcm));
}

it.each(['read', 'listen'] as const)(
  'tracks one guest activation before permission and one allowlisted %s result when tracking throws',
  async mode => {
    mockTrackEvent.mockImplementation(() => {
      throw new Error('Tracker offline');
    });
    jest
      .spyOn(LiveVoiceAskAudio, 'requestMicrophone')
      .mockImplementation(async () => {
        expect(mockTrackEvent.mock.calls).toEqual([
          ['learner_answer_dictation_attempt', { mode }],
        ]);
        return mediaStream;
      });
    jest
      .mocked(transcribeFollowUp)
      .mockResolvedValue({ text: 'private transcript' });
    render(<EditableAnswer mode={mode} />);
    const draft = screen.getByRole<HTMLTextAreaElement>('textbox');
    draft.setSelectionRange(draft.value.length, draft.value.length);
    await startSpeech();
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: stopName })),
    );
    expect(draft).toHaveValue('private draft private transcript');
    expect(transcribeFollowUp).toHaveBeenCalledTimes(1);
    expect(mockTrackEvent.mock.calls).toEqual([
      ['learner_answer_dictation_attempt', { mode }],
      [
        'learner_answer_dictation_result',
        { mode, action: 'stop', outcome: 'success' },
      ],
    ]);
  },
);

function readRecording(blob: Blob) {
  return new Promise<ArrayBuffer>((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(reader.error);
    reader.onload = () => resolve(reader.result as ArrayBuffer);
    reader.readAsArrayBuffer(blob);
  });
}

it('uploads every frame in order, including the partial frame drained by Stop', async () => {
  jest.mocked(transcribeFollowUp).mockResolvedValue({ text: 'edited' });
  render(<EditableAnswer />);
  await act(async () =>
    fireEvent.click(screen.getByRole('button', { name: micName })),
  );
  const expected = new Int16Array(16000 * 22 + 37);
  for (let i = 0; i < expected.length; i++) expected[i] = i;
  const full = expected.length - 37;
  for (let i = 0; i < full; i += 640) {
    frame(expected.slice(i, i + 640).buffer);
  }
  expect(transcribeFollowUp).not.toHaveBeenCalled();
  await act(async () => {
    fireEvent.click(screen.getByRole('button', { name: stopName }));
    frame(expected.slice(full).buffer);
  });
  expect(transcribeFollowUp).toHaveBeenCalledTimes(1);
  const pcm = jest.mocked(transcribeFollowUp).mock.calls[0][1];
  expect(pcm).toMatchObject({ size: expected.byteLength, type: 'audio/pcm' });
  const data = await readRecording(pcm);
  expect(new Int16Array(data).every((v, i) => v === expected[i])).toBe(true);
});

it('delivers the full two minutes even when the worklet cannot drain more samples', async () => {
  jest.mocked(transcribeFollowUp).mockResolvedValue({ text: 'complete' });
  finishCapture.mockRejectedValue(new Error('worklet disconnected'));
  render(<EditableAnswer />);
  const draft = screen.getByRole<HTMLTextAreaElement>('textbox');
  draft.select();
  await startSpeech();
  await act(async () => {
    const pcm = new Int16Array(640).fill(1300).buffer;
    for (let i = 0; i < 3000; i++) frame(pcm);
  });
  expect(transcribeFollowUp).toHaveBeenCalledTimes(1);
  expect(jest.mocked(transcribeFollowUp).mock.calls[0][1].size).toBe(3840000);
  expect(draft).toHaveValue('complete');
});

it('omits preview events and still returns the transcript for editing', async () => {
  jest.mocked(transcribeFollowUp).mockResolvedValue({ text: 'preview edit' });
  render(<EditableAnswer preview />);
  const draft = screen.getByRole<HTMLTextAreaElement>('textbox');
  draft.select();
  await startSpeech();
  await act(async () =>
    fireEvent.click(screen.getByRole('button', { name: stopName })),
  );
  expect(draft).toHaveValue('preview edit');
  expect(mockTrackEvent).not.toHaveBeenCalled();
});

it('tracks one failure when permission is denied and leaves the draft unchanged', async () => {
  jest
    .mocked(LiveVoiceAskAudio.requestMicrophone)
    .mockRejectedValue(
      new DOMException('private permission error', 'NotAllowedError'),
    );
  render(<EditableAnswer mode='listen' />);
  await act(async () =>
    fireEvent.click(screen.getByRole('button', { name: micName })),
  );
  expect(screen.getByRole('textbox')).toHaveValue('private draft');
  expect(transcribeFollowUp).not.toHaveBeenCalled();
  expect(mockTrackEvent.mock.calls).toEqual([
    ['learner_answer_dictation_attempt', { mode: 'listen' }],
    [
      'learner_answer_dictation_result',
      { mode: 'listen', action: 'none', outcome: 'failed' },
    ],
  ]);
});

it.each([4025, 4026, 4024, 1000])(
  'reports a single failed Send and only hides course dictation for configuration errors (%i)',
  async code => {
    const onUnavailable = jest.fn();
    jest
      .mocked(transcribeFollowUp)
      .mockRejectedValue(Object.assign(new Error('private detail'), { code }));
    render(
      <DictationAvailability
        enabled
        onUnavailable={onUnavailable}
      >
        <EditableAnswer />
      </DictationAvailability>,
    );
    await startSpeech();
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: sendName })),
    );
    expect(onUnavailable).toHaveBeenCalledTimes(
      code === 4025 || code === 4026 ? 1 : 0,
    );
    expect(transcribeFollowUp).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('textbox')).toHaveValue('private draft');
    expect(mockTrackEvent.mock.calls).toEqual([
      ['learner_answer_dictation_attempt', { mode: 'read' }],
      [
        'learner_answer_dictation_result',
        { mode: 'read', action: 'send', outcome: 'failed' },
      ],
    ]);
  },
);

it('tracks one cancellation when Send returns no speech', async () => {
  jest.mocked(transcribeFollowUp).mockResolvedValue({ text: '' });
  render(<EditableAnswer />);
  await startSpeech();
  await act(async () =>
    fireEvent.click(screen.getByRole('button', { name: sendName })),
  );
  expect(screen.getByRole('textbox')).toHaveValue('private draft');
  expect(mockTrackEvent.mock.calls).toEqual([
    ['learner_answer_dictation_attempt', { mode: 'read' }],
    [
      'learner_answer_dictation_result',
      { mode: 'read', action: 'send', outcome: 'cancelled' },
    ],
  ]);
});

it.each([{ enabled: false }, { readonly: true }])(
  'offers no activation or tracking on an ineligible field %j',
  props => {
    render(<EditableAnswer {...props} />);
    expect(screen.queryByRole('button', { name: micName })).toBeNull();
    expect(mockTrackEvent).not.toHaveBeenCalled();
    expect(LiveVoiceAskAudio.requestMicrophone).not.toHaveBeenCalled();
  },
);

it.each([
  { fieldKey: 'replacement' },
  { draftImages: ['/private-new-image.png'] },
])(
  'discards a pending Send after replacement of the input or attachments',
  async props => {
    let signal: AbortSignal | undefined;
    let finish!: (result: { text: string }) => void;
    jest
      .mocked(transcribeFollowUp)
      .mockImplementation((_target, _pcm, uploadSignal) => {
        signal = uploadSignal;
        return new Promise(resolve => {
          finish = resolve;
        });
      });
    const { rerender } = render(<EditableAnswer />);
    await startSpeech();
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: sendName })),
    );
    expect(signal?.aborted).toBe(false);
    rerender(<EditableAnswer {...props} />);
    await act(async () => finish({ text: 'private late result' }));
    expect(signal?.aborted).toBe(true);
    expect(screen.getByRole('textbox')).toHaveValue('private draft');
    expect(mockTrackEvent.mock.calls).toEqual([
      ['learner_answer_dictation_attempt', { mode: 'read' }],
      [
        'learner_answer_dictation_result',
        { mode: 'read', action: 'send', outcome: 'cancelled' },
      ],
    ]);
  },
);

describe('optional course Opus uploads', () => {
  const codecs = {
    AudioEncoder: window.AudioEncoder,
    AudioData: window.AudioData,
  };

  beforeEach(() => {
    jest.mocked(transcribeFollowUp).mockResolvedValue({ text: 'done' });
  });

  afterEach(() => {
    Object.assign(window, codecs);
    jest.useRealTimers();
  });

  function installEncoder() {
    let output: EncodedAudioChunkOutputCallback;
    let samples = 0;
    let packets = 0;
    const frameClose = jest.fn();
    // Chromium OpusHead with 104 samples of encoder delay.
    const header = new Uint8Array([
      79, 112, 117, 115, 72, 101, 97, 100, 1, 1, 104, 0, 128, 62, 0, 0, 0, 0, 0,
    ]);
    const decoderConfig = {
      codec: 'opus',
      sampleRate: 16000,
      numberOfChannels: 1,
      description: header.buffer,
    };
    const packetFormat = { duration: 40000, byteLength: 50 };
    const packet = () => {
      const index = packets++;
      output(
        {
          ...packetFormat,
          type: 'key',
          timestamp: index * 40000,
          copyTo: target => (target as Uint8Array).fill(index, 0, 50),
        },
        index ? {} : { decoderConfig },
      );
    };
    const encoder = {
      configure: jest.fn(),
      close: jest.fn(),
      encodeQueueSize: 0,
      encode: jest.fn((data: AudioData) => {
        samples += data.numberOfFrames;
        if (samples % 640 === 0) packet();
      }),
      flush: jest.fn(async () => {
        while (packets * 640 < samples + 104) packet();
      }),
    };
    Object.assign(window, {
      AudioData: jest.fn(init => ({ ...init, close: frameClose })),
      AudioEncoder: jest.fn((init: AudioEncoderInit) => {
        output = init.output;
        return encoder;
      }),
    });
    return { encoder, frameClose, header, packetFormat };
  }

  const click = (name: string) =>
    act(async () => {
      fireEvent.click(screen.getByRole('button', { name }));
    });

  async function record(count = 25) {
    render(
      <DictationAvailability
        enabled
        opus
      >
        <EditableAnswer />
      </DictationAvailability>,
    );
    screen.getByRole<HTMLTextAreaElement>('textbox').select();
    await click(micName);
    for (let i = 0; i < count; i++)
      frame(new Int16Array(640).fill(1200).buffer);
    expect(transcribeFollowUp).not.toHaveBeenCalled();
  }

  it.each([
    [536, 26],
    [537, 27],
  ])(
    'includes the final %i samples and encoder delay in a single upload',
    async (tail, packets) => {
      const { encoder, frameClose } = installEncoder();
      await record();
      expect(encoder.configure).toHaveBeenCalledWith(
        expect.objectContaining({
          codec: 'opus',
          bitrate: 10000,
          bitrateMode: 'constant',
          numberOfChannels: 1,
          sampleRate: 16000,
          opus: expect.objectContaining({ frameDuration: 40000 }),
        }),
      );
      expect(encoder.encode).toHaveBeenCalledTimes(25);
      finishCapture.mockImplementationOnce(async () =>
        frame(new Int16Array(tail).fill(1500).buffer),
      );
      await click(stopName);
      expect(frameClose).toHaveBeenCalledTimes(26);
      expect(encoder.close).toHaveBeenCalledTimes(1);
      expect(transcribeFollowUp).toHaveBeenCalledTimes(1);
      const file = jest.mocked(transcribeFollowUp).mock.calls[0][1];
      expect(file).toMatchObject({
        type: 'audio/x-shifu-opus',
        size: 4 + packets * 50,
      });
      const bytes = await readRecording(file);
      expect(new DataView(bytes).getUint32(0, true)).toBe(16000 + tail);
      expect(
        new Uint8Array(bytes, 4).every((v, i) => v === Math.floor(i / 50)),
      ).toBe(true);
      expect(screen.getByRole('textbox')).toHaveValue('done');
    },
  );

  it('keeps PCM when the course has no Opus capability', async () => {
    installEncoder();
    render(<EditableAnswer />);
    await startSpeech();
    await click(stopName);
    expect(window.AudioEncoder).not.toHaveBeenCalled();
    expect(jest.mocked(transcribeFollowUp).mock.calls[0][1].type).toBe(
      'audio/pcm',
    );
  });

  it.each([
    'unavailable',
    'short',
    'overloaded',
    'wrong delay',
    'wrong packet size',
    'encode failure',
    'incomplete',
    'stalled',
  ])('falls back to the original PCM for %s encoding', async reason => {
    jest.useFakeTimers();
    const { encoder, header, packetFormat, frameClose } = installEncoder();
    if (reason === 'unavailable')
      Object.assign(window, { AudioEncoder: undefined });
    if (reason === 'overloaded') encoder.encodeQueueSize = 100;
    if (reason === 'wrong delay') header[10] = 0;
    if (reason === 'wrong packet size') packetFormat.byteLength = 49;
    if (reason === 'encode failure')
      encoder.encode.mockImplementationOnce(() => {
        throw Error('encode');
      });
    if (reason === 'incomplete') encoder.flush.mockResolvedValueOnce(undefined);
    if (reason === 'stalled')
      encoder.flush.mockImplementationOnce(() => new Promise(() => {}));
    const count = reason === 'short' ? 24 : 25;
    await record(count);
    await click(stopName);
    await act(async () => jest.advanceTimersByTimeAsync(250));
    expect(transcribeFollowUp).toHaveBeenCalledTimes(1);
    const file = jest.mocked(transcribeFollowUp).mock.calls[0][1];
    expect(file).toMatchObject({ type: 'audio/pcm', size: count * 1280 });
    expect(
      new Int16Array(await readRecording(file)).every(
        sample => sample === 1200,
      ),
    ).toBe(true);
    expect(screen.getByRole('textbox')).toHaveValue('done');
    if (reason === 'encode failure')
      expect(frameClose).toHaveBeenCalledTimes(1);
    if (reason !== 'unavailable')
      expect(encoder.close).toHaveBeenCalledTimes(1);
  });

  it('closes and discards a pending Opus flush when cancelled', async () => {
    jest.useFakeTimers();
    const { encoder } = installEncoder();
    encoder.flush.mockImplementationOnce(() => new Promise(() => {}));
    await record();
    await click(sendName);
    expect(encoder.flush).toHaveBeenCalledTimes(1);
    await click('module.chat.dictationCancel');
    expect(encoder.close).toHaveBeenCalledTimes(1);
    expect(transcribeFollowUp).not.toHaveBeenCalled();
  });

  it('never retries a failed Opus upload with PCM', async () => {
    installEncoder();
    jest.mocked(transcribeFollowUp).mockRejectedValue(new Error('unavailable'));
    await record();
    await click(sendName);
    expect(transcribeFollowUp).toHaveBeenCalledTimes(1);
    expect(jest.mocked(transcribeFollowUp).mock.calls[0][1].type).toBe(
      'audio/x-shifu-opus',
    );
    expect(screen.getByRole('textbox')).toHaveValue('private draft');
  });
});
