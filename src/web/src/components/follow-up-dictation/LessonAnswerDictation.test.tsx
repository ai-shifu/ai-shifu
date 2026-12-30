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

beforeEach(() => {
  mockTrackEvent.mockReset();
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
        finishCapture: async () => {},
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
  expect(screen.queryByRole('button', { name: sendName })).toBeNull();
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
  'reports a single failed transcription and only hides course dictation for configuration errors (%i)',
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
      fireEvent.click(screen.getByRole('button', { name: stopName })),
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
        { mode: 'read', action: 'stop', outcome: 'failed' },
      ],
    ]);
  },
);

it('tracks one cancellation when Stop returns no speech', async () => {
  jest.mocked(transcribeFollowUp).mockResolvedValue({ text: '' });
  render(<EditableAnswer />);
  await startSpeech();
  await act(async () =>
    fireEvent.click(screen.getByRole('button', { name: stopName })),
  );
  expect(screen.getByRole('textbox')).toHaveValue('private draft');
  expect(mockTrackEvent.mock.calls).toEqual([
    ['learner_answer_dictation_attempt', { mode: 'read' }],
    [
      'learner_answer_dictation_result',
      { mode: 'read', action: 'stop', outcome: 'cancelled' },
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
  'discards a pending transcript after replacement of the input or attachments',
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
      fireEvent.click(screen.getByRole('button', { name: stopName })),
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
        { mode: 'read', action: 'stop', outcome: 'cancelled' },
      ],
    ]);
  },
);
