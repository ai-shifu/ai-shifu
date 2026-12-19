import { useEffect, useCallback, useState } from 'react';
import { createRoot } from 'react-dom/client';
import i18n from 'i18next';
import { initReactI18next } from 'react-i18next';
import chat from '../../i18n/en-US/modules/chat.json';
import { useLiveReadinessAnalytics } from '@/components/live-follow-up/use-live-readiness-analytics';
import { identifyUmamiUser } from '@/lib/tracking';
import {
  LiveVoiceFollowUpInput,
  LiveVoiceFollowUpControls,
} from '@/components/live-follow-up/LiveVoiceFollowUpControls';
import {
  useLiveVoiceFollowUp,
  type LiveVoiceFollowUpHistoryTurn,
} from '@/components/live-follow-up/use-live-voice-follow-up';
import {
  finalizeLiveAskTurn,
  upsertLiveAskTranscript,
  type LiveAskTranscriptUpdate,
} from '@/app/c/[[...id]]/components/chat/live-follow-up-ask-history';
import {
  normalizeAskMessageList,
  type AskMessage,
} from '@/app/c/[[...id]]/components/chat/ask-state';

void i18n.use(initReactI18next).init({
  lng: 'en-US',
  resources: { 'en-US': { translation: { module: { chat } } } },
});

// Observe the actual browser tracks and speaker output independently of the
// controller's state and the ring's own (mixed microphone + teacher) meter.
const tracks: MediaStreamTrack[] = [];
const capture = navigator.mediaDevices.getUserMedia.bind(
  navigator.mediaDevices,
);
navigator.mediaDevices.getUserMedia = async constraints => {
  if (window.waitForVoiceMicrophonePermission)
    await window.waitForVoiceMicrophonePermission();
  const stream = await capture(constraints);
  tracks.push(...stream.getAudioTracks());
  return stream;
};

let speaker: AnalyserNode;
GainNode.prototype.connect = new Proxy(GainNode.prototype.connect, {
  apply(connect, gain: GainNode, args) {
    const result = Reflect.apply(connect, gain, args);
    if (args[0] === gain.context.destination) {
      // Mirror the destination mix. Connecting a silent capture sink must
      // not replace the meter for the speaker, which can itself start muted.
      if (speaker?.context !== gain.context)
        speaker = gain.context.createAnalyser();
      Reflect.apply(connect, gain, [speaker]);
    }
    return result;
  },
});

const samples = new Float32Array(1024);
function readAudio() {
  samples.fill(0);
  if (speaker?.context.state === 'running')
    speaker.getFloatTimeDomainData(samples);
  return {
    tracks: tracks.map(({ enabled, readyState }) => ({ enabled, readyState })),
    context: speaker?.context.state,
    time: speaker?.context.currentTime ?? 0,
    rms: Math.sqrt(samples.reduce((sum, x) => sum + x * x, 0) / samples.length),
  };
}

async function suspendAudio(rejectNextResume = false) {
  const context = speaker?.context;
  if (!(context instanceof AudioContext))
    throw new Error('Missing composer audio context');
  await context.suspend();
  if (rejectNextResume) {
    const resume = context.resume;
    context.resume = async () => {
      context.resume = resume;
      throw new DOMException('Playback blocked', 'NotAllowedError');
    };
  }
}

type TrackedEvent = { name: string; data: Record<string, unknown> };
declare global {
  interface Window {
    voiceEvents: TrackedEvent[];
    readVoiceAudio: typeof readAudio;
    suspendVoiceAudio: typeof suspendAudio;
    waitForVoiceMicrophonePermission?: () => Promise<void>;
    savedVoiceHistory?: AskMessage[];
    voicePreview?: boolean;
    voiceClassroom?: boolean;
  }
}
window.readVoiceAudio = readAudio;
window.suspendVoiceAudio = suspendAudio;

// Observe the production analytics boundary. Every delivery fails so that
// audio, controls and saved history also exercise the fail-open path.
window.voiceEvents = [];
Object.assign(window, {
  umami: {
    identify() {},
    track(build: (payload: object) => TrackedEvent) {
      const { name, data } = build({});
      window.voiceEvents.push({ name, data });
      throw new Error('Simulated analytics outage');
    },
  },
});
identifyUmamiUser({ user_id: 'voice-test' });

function Composer() {
  const [draft, setDraft] = useState('');
  const [history, setHistory] = useState<AskMessage[]>(() =>
    normalizeAskMessageList(window.savedVoiceHistory),
  );
  const commit = useCallback(
    (turn: LiveVoiceFollowUpHistoryTurn) =>
      setHistory(previous => finalizeLiveAskTurn(previous, turn)),
    [],
  );
  const transcript = useCallback(
    (update: LiveAskTranscriptUpdate) =>
      setHistory(previous => upsertLiveAskTranscript(previous, update)),
    [],
  );
  const controller = useLiveVoiceFollowUp({
    onTurnCommitted: commit,
    onTurnFinalized: commit,
    onTranscript: transcript,
    liveProvider: location.search === '?openai' ? 'openai' : 'google',
    shifuBid: 'course',
    outlineBid: 'lesson',
    previewMode: !!window.voicePreview,
    learningMode: 'read',
    sessionScope: window.voiceClassroom ? 'classroom' : 'read',
  });
  useLiveReadinessAnalytics({
    enabled: true,
    previewMode: !!window.voicePreview,
    shifuBid: 'course',
    outlineBid: 'lesson',
    anchorElementBid: 'anchor',
    surface: 'read_content',
    liveProvider: controller.liveProvider,
    state: controller.state === 'ended' ? controller.readiness : 'ready',
  });
  const { prepare } = controller;
  useEffect(() => prepare(), [prepare]);
  return (
    <>
      <LiveVoiceFollowUpInput
        controller={controller}
        target={{ anchorElementBid: 'anchor', surface: 'read_content' }}
        value={draft}
        onChange={event => setDraft(event.target.value)}
        onSend={method => {
          void controller
            .sendText(
              { anchorElementBid: 'anchor', surface: 'read_content' },
              draft,
              method,
            )
            .then(sent => {
              if (sent) setDraft(current => (draft === current ? '' : current));
            });
        }}
        mobile={false}
      />
      <LiveVoiceFollowUpControls
        controller={controller}
        target={{ anchorElementBid: 'anchor', surface: 'read_content' }}
      />
      <ol>
        {history.map(message => (
          <li key={message.element_bid}>{message.content}</li>
        ))}
      </ol>
    </>
  );
}

createRoot(document.getElementById('root')!).render(<Composer />);
