// Install before the production composer. Only the browser's microphone and
// remote provider are simulated. RTP, audio processing and data channels are real.
export function installVoicePeer() {
  const audio = new AudioContext();
  function tone(frequency: number, level: number) {
    const source = audio.createOscillator();
    source.frequency.value = frequency;
    const gain = audio.createGain();
    gain.gain.value = level;
    const sink = audio.createMediaStreamDestination();
    source.connect(gain).connect(sink);
    source.start();
    return { stream: sink.stream, gain: gain.gain };
  }
  let microphone: AudioParam;
  navigator.mediaDevices.getUserMedia = async () => {
    await audio.resume();
    const source = tone(220, microphoneLevel);
    microphone = source.gain;
    return source.stream;
  };

  const teacher = tone(440, 0);
  const input = audio.createAnalyser();
  const samples = new Float32Array(2048);
  let peer: RTCPeerConnection;
  let events: RTCDataChannel;
  let started = 0;
  const updates: Array<{ type: string; event_id: string; content: string }> =
    [];
  let microphoneLevel = 0.25;
  // Chromium starts decoding incoming RTP when a media element consumes it.
  // Keep the provider's copy silent so it cannot leak into the speaker meter.
  const receiver = new Audio();
  receiver.muted = true;
  window.voicePeer = {
    async answer(sdp) {
      // The simulated teacher must also run when the learner never opens a microphone.
      await audio.resume();
      const previous = peer;
      peer = new RTCPeerConnection({ iceServers: [] });
      teacher.gain.value = 0;
      peer.ontrack = ({ track }) => {
        const stream = new MediaStream([track]);
        receiver.srcObject = stream;
        void receiver.play();
        audio.createMediaStreamSource(stream).connect(input);
      };
      peer.ondatachannel = ({ channel }) => {
        events = channel;
        channel.onmessage = e => {
          const command = JSON.parse(e.data);
          if (command.type !== 'session.close') updates.push(command);
        };
        channel.onopen = () => {
          previous?.close();
          started = performance.now();
          channel.send(JSON.stringify({ type: 'session.started' }));
        };
      };

      await peer.setRemoteDescription({ type: 'offer', sdp });
      peer.addTrack(teacher.stream.getAudioTracks()[0], teacher.stream);
      await peer.setLocalDescription(await peer.createAnswer());
      if (peer.iceGatheringState !== 'complete') {
        await new Promise<void>(resolve => {
          peer.onicegatheringstatechange = () => {
            if (peer.iceGatheringState === 'complete') resolve();
          };
        });
      }
      return peer.localDescription!.sdp;
    },
    caption(role, delta, start_ms, end_ms) {
      events.send(
        JSON.stringify({
          type: 'session.' + role + '_transcript.delta',
          delta,
          start_ms,
          end_ms,
        }),
      );
    },
    elapsed: () => Math.round(performance.now() - started),
    emit(event) {
      events.send(JSON.stringify(event));
    },
    updates: () => updates,
    talk(on) {
      microphoneLevel = on ? 0.25 : 0;
      if (microphone) microphone.value = microphoneLevel;
    },
    speak(level) {
      teacher.gain.value = level;
    },
    disconnect() {
      events.close();
      peer.close();
    },
    async packetsReceived() {
      let packets = 0;
      (await peer.getStats()).forEach(report => {
        if (report.type === 'inbound-rtp' && report.kind === 'audio')
          packets += report.packetsReceived;
      });
      return packets;
    },
    observe() {
      input.getFloatTimeDomainData(samples);
      return {
        channel: events?.label,
        state: events?.readyState,
        received: Math.sqrt(
          samples.reduce((sum, x) => sum + x * x, 0) / samples.length,
        ),
      };
    },
  };
}

declare global {
  interface Window {
    voicePeer: {
      answer(offer: string): Promise<string>;
      caption(
        role: 'input' | 'output',
        delta: string,
        start: number,
        end: number,
      ): void;
      elapsed(): number;
      updates(): Array<{ type: string; event_id: string; content: string }>;
      emit(event: object): void;
      talk(on: boolean): void;
      speak(level: number): void;
      disconnect(): void;
      packetsReceived(): Promise<number>;
      observe(): {
        channel: string;
        state: RTCDataChannelState;
        received: number;
      };
    };
  }
}
