import { useRef, useState } from 'react';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { transcribeInput } from '@/api/learning';
import { LiveVoiceAskAudio } from '@/components/live-ask/live-voice-ask-audio';
import { DictationAvailability } from './dictation-availability';
import { textareaSelection } from './textarea-selection';
import { DictationInputAction } from './DictationInputAction';

const mockTrackEvent = jest.fn();
jest.mock('@/hooks/use-tracking', () => ({
  useTracking: () => ({ trackEvent: mockTrackEvent }),
}));
jest.mock('@/api/learning', () => ({ transcribeInput: jest.fn() }));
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
const originalRevision = Symbol('original');

function EditableAnswer({
  mode = 'read',
  preview = false,
  enabled = true,
  readonly = false,
  fieldKey = 'original',
  draftRevision = originalRevision,
  disabled = false,
  insertText,
  initialValue = 'private draft',
}: {
  mode?: 'read' | 'listen';
  preview?: boolean;
  enabled?: boolean;
  readonly?: boolean;
  fieldKey?: string;
  draftRevision?: symbol;
  disabled?: boolean;
  insertText?: (replacement: string) => boolean;
  initialValue?: string;
}) {
  const field = useRef<HTMLTextAreaElement>(null);
  const [value, setValue] = useState(initialValue);
  const insert = (text: string) => {
    const { selectionStart, selectionEnd } = field.current!;
    setValue(value.slice(0, selectionStart) + text + value.slice(selectionEnd));
    return true;
  };
  return (
    <DictationAvailability enabled={enabled}>
      <div key={fieldKey}>
        <textarea
          ref={field}
          value={value}
          readOnly={readonly}
          onChange={event => setValue(event.target.value)}
        />
        {!readonly && (
          <DictationInputAction
            {...textareaSelection(field)}
            mode={mode}
            target={{
              shifuBid: 'private-course',
              outlineBid: 'private-lesson',
              elementBid: 'private-element',
              preview,
            }}
            value={value}
            insertText={insertText ?? insert}
            disabled={disabled}
            draftRevision={draftRevision}
          />
        )}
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
  jest.mocked(transcribeInput).mockReset();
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

async function startSpeech(amplitude = 1500) {
  await act(async () => {
    const mic = screen.getByRole('button', { name: micName });
    fireEvent.click(mic);
    fireEvent.click(mic);
  });
  expect(screen.queryByRole('button', { name: sendName })).toBeNull();
  const pcm = new Int16Array(16000).fill(amplitude).buffer;
  act(() => frame(pcm));
}

it('edits the renderer selection even when the action has no nearby textarea', async () => {
  const insertText = jest.fn(() => true);
  render(
    <DictationAvailability enabled>
      <DictationInputAction
        mode='read'
        target={{
          shifuBid: 'course',
          outlineBid: 'lesson',
          elementBid: 'answer',
          preview: false,
        }}
        value={'A\r\nold wording'}
        disabled={false}
        getSelection={() => ({ start: 2, end: 5 })}
        insertText={insertText}
      />
    </DictationAvailability>,
  );
  jest.mocked(transcribeInput).mockResolvedValue({ text: 'new' });
  await act(async () =>
    fireEvent.click(screen.getByRole('button', { name: micName })),
  );
  expect(LiveVoiceAskAudio.requestMicrophone).toHaveBeenCalledTimes(1);
  act(() => frame(new Int16Array(16000).fill(1500).buffer));
  await act(async () =>
    fireEvent.click(screen.getByRole('button', { name: stopName })),
  );
  expect(insertText).toHaveBeenCalledTimes(1);
  expect(insertText).toHaveBeenCalledWith('new');
});

it('keeps recording on rerender and stops on a new draft revision without a DOM event', async () => {
  const { rerender } = render(<EditableAnswer />);
  const field = screen.getByRole<HTMLTextAreaElement>('textbox');
  field.setSelectionRange(0, 7);
  await startSpeech();
  rerender(<EditableAnswer />);
  expect(screen.getByRole('button', { name: stopName })).toBeEnabled();
  field.setSelectionRange(8, 13);
  rerender(<EditableAnswer draftRevision={Symbol('new choice')} />);
  expect(screen.queryByRole('button', { name: stopName })).toBeNull();
  expect(field).toHaveValue('private draft');
  expect([field.selectionStart, field.selectionEnd]).toEqual([8, 13]);
  expect(transcribeInput).not.toHaveBeenCalled();
});

// Adjacent PCM16 samples on either side of the dictation threshold (0.003).
it.each([
  [98, 0],
  [99, 1],
])('uses raw audio for dictation at amplitude %i', async (amplitude, calls) => {
  jest.mocked(transcribeInput).mockResolvedValue({ text: 'spoken' });
  render(<EditableAnswer />);
  const draft = screen.getByRole<HTMLTextAreaElement>('textbox');
  draft.select();
  await startSpeech(amplitude);
  await act(async () =>
    fireEvent.click(screen.getByRole('button', { name: stopName })),
  );
  expect(transcribeInput).toHaveBeenCalledTimes(calls);
  expect(draft).toHaveValue(calls ? 'spoken' : 'private draft');
});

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
      .mocked(transcribeInput)
      .mockResolvedValue({ text: 'private transcript' });
    render(<EditableAnswer mode={mode} />);
    const draft = screen.getByRole<HTMLTextAreaElement>('textbox');
    draft.setSelectionRange(draft.value.length, draft.value.length);
    await startSpeech();
    await act(async () =>
      fireEvent.click(screen.getByRole('button', { name: stopName })),
    );
    expect(draft).toHaveValue('private draft private transcript');
    expect(transcribeInput).toHaveBeenCalledTimes(1);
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
  jest.mocked(transcribeInput).mockResolvedValue({ text: 'preview edit' });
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
  expect(transcribeInput).not.toHaveBeenCalled();
  expect(mockTrackEvent.mock.calls).toEqual([
    ['learner_answer_dictation_attempt', { mode: 'listen' }],
    [
      'learner_answer_dictation_result',
      { mode: 'listen', action: 'none', outcome: 'failed' },
    ],
  ]);
});

it.each([4026, 9999])(
  'reports a single failed transcription and only hides dictation for configuration errors (%i)',
  async code => {
    const onUnavailable = jest.fn();
    jest
      .mocked(transcribeInput)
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
    expect(onUnavailable).toHaveBeenCalledTimes(code === 4026 ? 1 : 0);
    expect(transcribeInput).toHaveBeenCalledTimes(1);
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
  jest.mocked(transcribeInput).mockResolvedValue({ text: '' });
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
  { disabled: true },
  { draftRevision: Symbol('changed draft') },
])(
  'discards a pending transcript when the field or draft changes %p',
  async props => {
    let signal: AbortSignal | undefined;
    let finish!: (result: { text: string }) => void;
    jest
      .mocked(transcribeInput)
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

it('uses the original editing action and treats a rejected insertion as cancellation', async () => {
  const original = jest.fn(() => false);
  const next = jest.fn(() => true);
  jest.mocked(transcribeInput).mockResolvedValue({ text: 'spoken' });
  const { rerender } = render(<EditableAnswer insertText={original} />);
  const field = screen.getByRole<HTMLTextAreaElement>('textbox');
  field.setSelectionRange(7, 8);
  const input = jest.fn();
  field.addEventListener('input', input);
  await startSpeech();
  rerender(<EditableAnswer insertText={next} />);
  await act(async () =>
    fireEvent.click(screen.getByRole('button', { name: stopName })),
  );
  expect(original).toHaveBeenCalledWith(' spoken ');
  expect(next).not.toHaveBeenCalled();
  expect(input).not.toHaveBeenCalled();
  expect(field).toHaveValue('private draft');
  expect(mockTrackEvent.mock.calls).toEqual([
    ['learner_answer_dictation_attempt', { mode: 'read' }],
    [
      'learner_answer_dictation_result',
      { mode: 'read', action: 'stop', outcome: 'cancelled' },
    ],
  ]);
});

it.each([
  ['привет', 'мир', 'привет мир'],
  ['γεια', 'σου', 'γεια σου'],
  ['नमस्ते', 'दुनिया', 'नमस्ते दुनिया'],
  ['שלום', 'עולם', 'שלום עולם'],
  ['hello', 'world', 'hello world'],
  ['你好', '世界', '你好世界'],
  ['A', '吉野家', 'A吉野家'],
  ['A', '𠮷野家', 'A𠮷野家'],
  ['こんにちは', '世界', 'こんにちは世界'],
  ['สวัสดี', 'ครับ', 'สวัสดีครับ'],
])('joins dictated %s with %s as %s', async (draft, transcript, expected) => {
  jest.mocked(transcribeInput).mockResolvedValue({ text: transcript });
  render(<EditableAnswer initialValue={draft} />);
  const field = screen.getByRole<HTMLTextAreaElement>('textbox');
  field.setSelectionRange(field.value.length, field.value.length);
  await startSpeech();
  await act(async () =>
    fireEvent.click(screen.getByRole('button', { name: stopName })),
  );
  expect(field).toHaveValue(expected);
});

it('stops recording immediately on a new typed edit', async () => {
  render(<EditableAnswer />);
  await startSpeech();
  const field = screen.getByRole('textbox');
  fireEvent.change(field, { target: { value: 'New draft' } });
  expect(screen.getByRole('button', { name: micName })).toBeEnabled();
  expect(field).toHaveValue('New draft');
  expect(transcribeInput).not.toHaveBeenCalled();
  expect(mockTrackEvent).toHaveBeenLastCalledWith(
    'learner_answer_dictation_result',
    { mode: 'read', action: 'none', outcome: 'cancelled' },
  );
});
