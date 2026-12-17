import { useEffect } from 'react';
import { createRoot } from 'react-dom/client';
import i18n from 'i18next';
import { initReactI18next } from 'react-i18next';
import chat from '../../i18n/en-US/modules/chat.json';
import { LiveVoiceFollowUpInput } from '@/components/live-follow-up/LiveVoiceFollowUpControls';
import { useLiveVoiceFollowUp } from '@/components/live-follow-up/use-live-voice-follow-up';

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
  const stream = await capture(constraints);
  tracks.push(...stream.getAudioTracks());
  return stream;
};

let speaker: AnalyserNode;
GainNode.prototype.connect = new Proxy(GainNode.prototype.connect, {
  apply(connect, gain: GainNode, args) {
    const result = Reflect.apply(connect, gain, args);
    if (args[0] === gain.context.destination && gain.gain.value > 0) {
      speaker = gain.context.createAnalyser();
      Reflect.apply(connect, gain, [speaker]);
    }
    return result;
  },
});

const samples = new Float32Array(1024);
function readAudio() {
  speaker.getFloatTimeDomainData(samples);
  return {
    tracks: tracks.map(({ enabled, readyState }) => ({ enabled, readyState })),
    context: speaker.context.state,
    time: speaker.context.currentTime,
    rms: Math.sqrt(samples.reduce((sum, x) => sum + x * x, 0) / samples.length),
  };
}

declare global {
  interface Window {
    readVoiceAudio: typeof readAudio;
  }
}
window.readVoiceAudio = readAudio;

function Composer() {
  const controller = useLiveVoiceFollowUp({
    shifuBid: 'course',
    outlineBid: 'lesson',
    previewMode: false,
    learningMode: 'read',
    sessionScope: 'read',
  });
  const { prepare } = controller;
  useEffect(() => prepare(), [prepare]);
  return (
    <LiveVoiceFollowUpInput
      controller={controller}
      target={{ anchorElementBid: 'anchor', surface: 'read_content' }}
      value=''
      onChange={() => {}}
      onSend={() => {}}
      mobile={false}
    />
  );
}

createRoot(document.getElementById('root')!).render(<Composer />);
