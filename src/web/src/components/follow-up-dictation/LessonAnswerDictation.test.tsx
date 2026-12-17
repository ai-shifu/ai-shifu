import { useRef, useState } from 'react';
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import { useEnvStore } from '@/store/env-store';
import { LessonAnswerDictation } from './LessonAnswerDictation';

const mockTrack = jest.fn();
const mockTranscribe = jest.fn();
const mockPermission = jest.fn();
const mockStop = jest.fn();
const mockToast = jest.fn();
let mockFrame: (frame: ArrayBuffer) => void;
jest.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));
jest.mock('@/hooks/use-tracking', () => ({
  useTracking: () => ({ trackEvent: mockTrack }),
}));
jest.mock('@/hooks/use-toast', () => ({
  toast: (props: unknown) => mockToast(props),
}));
jest.mock('@/api/learning', () => ({
  transcribeFollowUp: (...args: unknown[]) => mockTranscribe(...args),
}));
jest.mock('@/components/live-follow-up/live-voice-follow-up-audio', () => ({
  LiveVoiceFollowUpAudio: {
    requestMicrophone: () => mockPermission(),
    activate: async ({ onInputFrame }: { onInputFrame: typeof mockFrame }) => {
      mockFrame = onInputFrame;
      return {
        stop: async () => {},
        finishCapture: async () => {},
        attachMicrophone: jest.fn(),
        setAuthorizationDeadline: jest.fn(),
      };
    },
  },
}));

const submit = jest.fn();
const target = {
  shifuBid: 'course',
  outlineBid: 'lesson',
  elementBid: 'nickname',
  preview: false,
};
const mic = 'module.chat.dictationAnswerStart';
const cancel = 'module.chat.dictationCancel';
const stop = 'module.chat.dictationStop';
const send = 'module.chat.liveVoiceSend';

// Match the renderer's controlled input, including the separate confirmation
// button when a text field accompanies a set of selected options.
function Field({
  listen = false,
  locked = false,
  preview = false,
  uploading = false,
} = {}) {
  const root = useRef<HTMLDivElement>(null);
  const [value, setValue] = useState('My name');
  const confirm = () =>
    submit({
      variableName: 'nickname',
      inputText: value,
      images: ['picture'],
      selectedValues: listen ? ['choice'] : [],
    });
  return (
    <div ref={root}>
      <div className={listen ? 'slide-player__interaction-body' : undefined}>
        <span className='custom-variable-container'>
          <span className={listen ? 'multi-select-input-row' : undefined}>
            <span data-slot='input-group'>
              <span>
                <button
                  type='button'
                  onClick={() => {
                    throw Error('upload clicked');
                  }}
                />
                <textarea
                  data-slot='input-group-control'
                  disabled={locked}
                  value={value}
                  onChange={e => setValue(e.target.value)}
                />
                {!listen && (
                  <button
                    data-size='icon-sm'
                    onClick={confirm}
                    disabled={!value}
                  />
                )}
              </span>
            </span>
            {listen && (
              <button
                className='multi-select-confirm-button'
                onClick={confirm}
              />
            )}
          </span>
        </span>
      </div>
      <LessonAnswerDictation
        root={root}
        mode={listen ? 'listen' : 'read'}
        target={{ ...target, preview }}
        uploading={uploading}
      />
    </div>
  );
}
const record = async () => {
  fireEvent.click(screen.getByLabelText(mic));
  await screen.findByLabelText(stop);
  mockFrame(new Int16Array(8000).fill(800).buffer);
};
beforeEach(() => {
  jest.clearAllMocks();
  useEnvStore.setState({ followUpDictationEnabled: true });
  mockTranscribe.mockResolvedValue({ text: 'River' });
  mockPermission.mockResolvedValue({
    getTracks: () => [{ stop: mockStop }],
    getAudioTracks: () => [],
  });
});
afterEach(() => useEnvStore.setState({ followUpDictationEnabled: false }));

it('preserves the input, replaces the selection on Stop and leaves submission to the learner', async () => {
  render(<Field />);
  const field = screen.getByRole('textbox') as HTMLTextAreaElement;
  field.setSelectionRange(3, 7);
  await record();
  expect(screen.getByRole('status')).toHaveTextContent(
    'module.chat.dictationAnswerRecording',
  );
  expect(mockTrack.mock.calls).toEqual([
    ['learner_answer_dictation_attempt', { mode: 'read' }],
  ]);
  expect(mockTranscribe).not.toHaveBeenCalled();
  fireEvent.click(screen.getByLabelText(stop));
  await waitFor(() => expect(field).toHaveValue('My River'));
  expect(mockTranscribe).toHaveBeenCalledWith(
    { ...target, inputKind: 'interaction' },
    expect.any(Blob),
    expect.any(AbortSignal),
  );
  expect(submit).not.toHaveBeenCalled();
  expect(mockTrack.mock.calls).toEqual([
    ['learner_answer_dictation_attempt', { mode: 'read' }],
    [
      'learner_answer_dictation_result',
      { mode: 'read', action: 'stop', outcome: 'success' },
    ],
  ]);
});

it.each([true, false])(
  'uses the updated answer and existing controls exactly once (listen %s)',
  async listen => {
    mockTrack.mockRejectedValueOnce(new Error('offline'));
    render(<Field listen={listen} />);
    fireEvent.change(screen.getByRole('textbox'), { target: { value: '' } });
    await record();
    const arrow = screen.getByLabelText(send);
    fireEvent.click(arrow);
    fireEvent.click(arrow);
    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(submit).toHaveBeenCalledWith({
      variableName: 'nickname',
      inputText: 'River',
      images: ['picture'],
      selectedValues: listen ? ['choice'] : [],
    });
    expect(mockTranscribe).toHaveBeenCalledTimes(1);
    const mode = listen ? 'listen' : 'read';
    expect(mockTrack.mock.calls).toEqual([
      ['learner_answer_dictation_attempt', { mode }],
      [
        'learner_answer_dictation_result',
        { mode, action: 'send', outcome: 'success' },
      ],
    ]);
  },
);

it('keeps the draft on discard and rejects late delivery when the control disappears', async () => {
  const view = render(<Field />);
  await record();
  fireEvent.click(screen.getByLabelText(cancel));
  expect(screen.getByRole('textbox')).toHaveValue('My name');
  expect(mockTranscribe).not.toHaveBeenCalled();
  expect(mockStop).toHaveBeenCalled();
  expect(mockTrack).toHaveBeenLastCalledWith(
    'learner_answer_dictation_result',
    { mode: 'read', action: 'none', outcome: 'cancelled' },
  );
  let resolve!: (result: { text: string }) => void;
  mockTranscribe.mockImplementationOnce(
    () =>
      new Promise(done => {
        resolve = done;
      }),
  );
  await record();
  fireEvent.click(screen.getByLabelText(send));
  await waitFor(() => expect(mockTranscribe).toHaveBeenCalledTimes(1));
  expect(screen.getByRole('status')).toHaveTextContent(
    'module.chat.dictationAnswerPending',
  );
  view.unmount();
  await act(async () => resolve({ text: 'late' }));
  expect(submit).not.toHaveBeenCalled();
  expect(mockTrack).toHaveBeenLastCalledWith(
    'learner_answer_dictation_result',
    { mode: 'read', action: 'send', outcome: 'cancelled' },
  );
});

it('hides unavailable and readonly microphones and excludes preview and uploading attempts', async () => {
  useEnvStore.setState({ followUpDictationEnabled: false });
  const view = render(<Field />);
  expect(screen.queryByLabelText(mic)).toBeNull();
  view.rerender(<Field locked />);
  act(() => useEnvStore.setState({ followUpDictationEnabled: true }));
  expect(screen.queryByLabelText(mic)).toBeNull();
  view.rerender(<Field uploading />);
  expect(await screen.findByLabelText(mic)).toBeDisabled();
  expect(mockPermission).not.toHaveBeenCalled();
  view.rerender(<Field preview />);
  await record();
  fireEvent.click(screen.getByLabelText(cancel));
  expect(mockTrack).not.toHaveBeenCalled();
});

it('keeps typing available when an answer cannot be transcribed', async () => {
  mockTranscribe.mockRejectedValueOnce(new Error('private'));
  render(<Field />);
  await record();
  fireEvent.click(screen.getByLabelText(send));
  await screen.findByLabelText(mic);
  expect(mockToast).toHaveBeenCalledWith({
    variant: 'destructive',
    title: 'module.chat.dictationAnswerFailed',
  });
  expect(screen.getByRole('textbox')).toHaveValue('My name');
  expect(submit).not.toHaveBeenCalled();
  expect(mockTrack).toHaveBeenLastCalledWith(
    'learner_answer_dictation_result',
    { mode: 'read', action: 'send', outcome: 'failed' },
  );
});
