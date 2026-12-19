import type { LiveVoiceFollowUpController } from '@/components/live-follow-up/use-live-voice-follow-up';
import { mockLiveVoiceController } from '@/components/live-follow-up/live-voice-follow-up.test-support';
import { liveVoiceBlocksDictation } from './live-voice-follow-up-mode';

const listening = (
  overrides: Partial<LiveVoiceFollowUpController> = {},
): LiveVoiceFollowUpController => ({
  ...mockLiveVoiceController({
    open: true,
    state: 'listening',
    microphoneMode: 'off',
  }),
  ...overrides,
});

describe('liveVoiceBlocksDictation', () => {
  it('hides dictation until reconnection and teacher playback both finish', () => {
    expect(liveVoiceBlocksDictation(listening())).toBe(false);
    expect(
      liveVoiceBlocksDictation(listening({ teacherPlaybackPending: true })),
    ).toBe(true);
    expect(
      liveVoiceBlocksDictation(listening({ reconnectPending: true })),
    ).toBe(true);
    expect(
      liveVoiceBlocksDictation(
        listening({
          reconnectPending: false,
          teacherPlaybackPending: false,
        }),
      ),
    ).toBe(false);
  });

  it('still hides dictation while voice input, setup, or speech is active', () => {
    expect(
      liveVoiceBlocksDictation(listening({ microphoneMode: 'muted' })),
    ).toBe(true);
    expect(
      liveVoiceBlocksDictation(listening({ microphoneMode: 'live' })),
    ).toBe(true);
    expect(liveVoiceBlocksDictation(listening({ state: 'speaking' }))).toBe(
      true,
    );
    expect(liveVoiceBlocksDictation(listening({ state: 'reconnecting' }))).toBe(
      true,
    );
    expect(liveVoiceBlocksDictation(listening({ state: 'connecting' }))).toBe(
      true,
    );
    expect(liveVoiceBlocksDictation(undefined)).toBe(false);
  });
});
