import { GptTranscript, QuietSignal } from './gpt-transcript';

function meter(context: AudioContext, stream: MediaStream, windowSize = 1024) {
  const source = context.createMediaStreamSource(stream);
  const analyser = context.createAnalyser();
  analyser.fftSize = windowSize;
  source.connect(analyser);
  const samples = new Float32Array(analyser.fftSize);
  return {
    source,
    windowMs: (1000 * analyser.fftSize) / context.sampleRate,
    read: () => {
      analyser.getFloatTimeDomainData(samples);
      let sum = 0;
      for (const sample of samples) sum += sample * sample;
      return Math.sqrt(sum / samples.length);
    },
  };
}

type PeerCallbacks = {
  onAudibleReply?: (requestId: string) => void;
  onTypedReceipt?: (requestId: string) => void;
  onTypedError?: (requestId: string) => void;
  onMicrophoneEnded?: () => void;
  onSpokenQuestion?: () => void;
};

const OUTPUT_THRESHOLD = 0.004;
const DRAIN_QUIET_MS = 220;
const FRESH_ONSET_QUIET_MS = 65;
const MIC_RELEASE_QUIET_MS = 120;
const CAPTION_ONSET_SLACK_MS = 25;
const FRESH_INPUT_CAPTION_MS = 160;
const AUDIO_RESUME_TIMEOUT_MS = 5_000;

/** One offer, one media connection, one server clock. Never replays media. */
export class GptPeer {
  private readonly context = new AudioContext();
  private readonly speaker = this.context.createGain();
  private readonly decoder = new Audio();
  private readonly rtc = new RTCPeerConnection();
  private readonly channel = this.rtc.createDataChannel('oai-events');
  private sender?: RTCRtpSender;
  private silentInput?: { source: ConstantSourceNode; track: MediaStreamTrack };
  private mic?: MediaStreamTrack;
  private copiedMicrophoneFrom?: GptPeer;
  private closedWhileSpeaking = false;
  private microphoneGeneration = 0;
  private learner?: ReturnType<typeof meter>;
  private teacher?: ReturnType<typeof meter>;
  private remote?: MediaStreamTrack;
  private frame = 0;
  private finishGathering?: () => void;
  private startedAt?: number;
  private activated = false;
  private paused = false;
  private heldMicEnabled?: boolean;
  private heldAt?: number;
  private closed = false;
  private failedOnce = false;

  private speaking = false;
  private blocked = false;
  private blockedByLearner = false;
  private heldLearner = false;
  private learnerMeterReadyAt = -Infinity;
  private readonly learnerQuiet = new QuietSignal();
  private readonly outputQuiet = new QuietSignal();
  private blockedThrough = -Infinity;
  private lastIncoming = -Infinity;
  private level = 0;
  private audible = false;
  private audibleSince = Infinity;
  private pendingReply?: string;
  private readonly typed = new Map<
    string,
    'startup' | 'pending' | 'accepted' | 'rejected'
  >();

  constructor(
    private readonly transcript: GptTranscript,
    private readonly onReady: () => void,
    private readonly onFailure: () => void,
    private readonly callbacks: PeerCallbacks = {},
  ) {
    this.speaker.gain.value = 0;
    this.speaker.connect(this.context.destination);
    this.decoder.muted = true;
    this.rtc.ontrack = ({ track }) => {
      if (this.closed || track.kind !== 'audio') return;
      track.onended = this.failed;
      this.remote = track;
      const stream = new MediaStream([track]);
      // Chromium starts its RTC decoder when a media element consumes the
      // stream. Web Audio is the only audible route, including on resume.
      this.decoder.srcObject = stream;
      void this.decoder.play().catch(this.failed);
      // Span several decoded packets before declaring a break in incoming audio.
      this.teacher = meter(this.context, stream, 4096);
      this.teacher.source.connect(this.speaker);
    };
    this.rtc.onconnectionstatechange = () => {
      const state = this.rtc.connectionState;
      if (state === 'failed' || state === 'closed') this.failed();
    };
    this.channel.onerror = this.channel.onclose = this.failed;
    this.channel.onmessage = ({ data }) => {
      if (this.closed) return;
      let event;
      try {
        event = JSON.parse(data);
      } catch {
        return this.failed();
      }
      if (!event) return;
      if (event.type === 'session.closed') return this.failed();
      if (event.type === 'error') {
        const requestId = event.error?.client_event_id;
        if (typeof requestId !== 'string') return this.failed();
        if (this.typed.get(requestId) === 'pending') {
          this.typed.set(requestId, 'rejected');
          if (this.pendingReply === requestId) this.pendingReply = undefined;
          this.callbacks.onTypedError?.(requestId);
        }
        return;
      }
      if (event.type === 'session.thinking.appended') {
        const requestId = event.client_event_id;
        if (this.typed.get(requestId) === 'pending') {
          this.typed.set(requestId, 'accepted');
          this.callbacks.onTypedReceipt?.(requestId);
        }
        return;
      }
      if (event.type === 'session.started' && this.startedAt === undefined) {
        this.startedAt = performance.now();
        this.onReady();
        return;
      }
      if (
        this.startedAt === undefined ||
        this.paused ||
        (this.heldLearner && event.type === 'session.input_transcript.delta')
      )
        return;
      const local = this.elapsed();
      const startsAt = this.transcript.caption(event, local);
      if (startsAt === undefined) return;
      // A caption can precede the local microphone meter. It only interrupts
      // when its interval belongs to an onset during the current playback.
      if (
        this.audible &&
        startsAt >= this.audibleSince - CAPTION_ONSET_SLACK_MS &&
        local - event.end_ms <= FRESH_INPUT_CAPTION_MS &&
        startsAt <= local + CAPTION_ONSET_SLACK_MS
      ) {
        this.silence(true, local);
      }
      this.spokenQuestion();
    };
  }

  private failed = () => {
    if (this.closed || this.failedOnce) return;
    this.failedOnce = true;
    this.onFailure();
  };

  private elapsed() {
    return this.startedAt === undefined
      ? 0
      : performance.now() - this.startedAt;
  }

  get readLevel() {
    return this.level;
  }

  get hasMicrophone() {
    return this.mic?.readyState === 'live';
  }

  get muted() {
    return (this.heldMicEnabled ?? this.mic?.enabled) === false;
  }

  get audibleNow() {
    return this.audible;
  }

  private spokenQuestion() {
    this.pendingReply = undefined;
    this.callbacks.onSpokenQuestion?.();
  }

  private silence(blockedByLearner: boolean, at: number) {
    this.speaker.gain.value = 0;
    this.blocked = true;
    this.blockedByLearner = blockedByLearner;
    this.audible = false;
    this.blockedThrough = Math.max(
      this.blockedThrough,
      this.transcript.queuedOutputThrough(at),
    );
    this.transcript.interrupt();
  }

  private sample = () => {
    if (this.closed || this.paused || !this.activated) return;
    this.frame = requestAnimationFrame(this.sample);
    const running = this.context.state === 'running';
    const input =
      running && this.mic?.enabled && !this.mic.muted
        ? this.learner?.read()
        : undefined;
    const output =
      running && this.remote && !this.remote.muted
        ? this.teacher?.read()
        : undefined;
    const local = this.elapsed();
    if (this.startedAt === undefined) return;

    // Keep separate clocks for mic activity, decoded teacher audio before
    // gain, and audio that actually reaches the speaker.
    const speaking =
      input === undefined || local < this.learnerMeterReadyAt
        ? undefined
        : input > (this.speaking ? 0.015 : 0.025);
    if (speaking !== undefined) this.speaking = speaking;
    const incoming =
      output === undefined ? undefined : output > OUTPUT_THRESHOLD;
    if (incoming) this.lastIncoming = local;
    const wasAudible = this.audible;
    this.learnerQuiet.observe(local, speaking);
    if (
      this.heldLearner &&
      this.learnerQuiet.duration(local) >= MIC_RELEASE_QUIET_MS
    ) {
      this.heldLearner = false;
      this.transcript.discardLearnerBefore(this.learnerQuiet.quietSince!);
    }
    const newQuestion = this.transcript.observeLearner(
      local,
      this.heldLearner ? undefined : speaking,
    );
    if (newQuestion) {
      if (wasAudible || incoming) this.silence(true, local);
      this.spokenQuestion();
    }

    // A decoded gap plus the queued old caption coverage bounds the audio
    // that can belong to an interrupted answer. A clear new onset can resume
    // faster than the idle drain timeout. RTP supplies no response ID, so an
    // onset outside that coverage can still be ambiguous.
    const quietBefore = this.outputQuiet.duration(local);
    this.outputQuiet.observe(local, incoming);
    const teacherWindow = this.teacher?.windowMs ?? 0;
    const freshOnset = incoming === true && quietBefore >= FRESH_ONSET_QUIET_MS;
    if (
      this.blocked &&
      (!this.blockedByLearner || speaking !== true) &&
      ((freshOnset && local - teacherWindow / 2 >= this.blockedThrough) ||
        (local >= this.blockedThrough &&
          this.outputQuiet.duration(local) >= DRAIN_QUIET_MS))
    ) {
      this.blocked = false;
      this.blockedThrough = -Infinity;
      this.transcript.interruptedAudioDrained(local);
    }
    const plays = !this.blocked && this.transcript.hasStudent;
    this.speaker.gain.value = plays ? 1 : 0;
    this.audible = plays && incoming === true;
    if (this.audible && !wasAudible)
      this.audibleSince = local - teacherWindow / 2;
    this.transcript.observeTeacher(
      local,
      incoming,
      this.audible,
      teacherWindow,
    );

    // A receipt describes context injection. Only a fresh audible onset
    // after the old decoded output drained supplies reply evidence.
    if (this.audible && !wasAudible && this.pendingReply) {
      const requestId = this.pendingReply;
      this.pendingReply = undefined;
      this.callbacks.onAudibleReply?.(requestId);
    }
    this.level = Math.min(
      1,
      Math.max(input ?? 0, this.audible ? (output ?? 0) : 0) * 5,
    );
  };

  private silentInputTrack() {
    if (!this.silentInput) {
      // GPT Live needs an active input timeline even when the learner types.
      // Generate silence independently of microphone capture and playback.
      const destination = this.context.createMediaStreamDestination();
      destination.channelCount = 1;
      const source = this.context.createConstantSource();
      source.offset.value = 0;
      source.connect(destination);
      source.start();
      this.silentInput = {
        source,
        track: destination.stream.getAudioTracks()[0],
      };
    }
    return this.silentInput.track;
  }

  private async attachMicrophone(
    track: MediaStreamTrack,
    stream: MediaStream,
    generation: number,
  ) {
    let learner: ReturnType<typeof meter> | undefined;
    try {
      if (
        this.closed ||
        generation !== this.microphoneGeneration ||
        track.readyState !== 'live'
      ) {
        throw new DOMException('Microphone unavailable', 'NotFoundError');
      }
      track.enabled = false;
      learner = meter(this.context, stream);
      if (this.sender) await this.sender.replaceTrack(track);
      else {
        this.sender = this.rtc.addTransceiver(track, {
          direction: 'sendrecv',
        }).sender;
      }
      if (this.closed || generation !== this.microphoneGeneration) {
        throw new Error('Microphone capture interrupted');
      }
      this.mic?.stop();
      this.learner?.source.disconnect();
      this.learner = learner;
      this.mic = track;
      track.onended = () => {
        if (this.mic !== track || this.closed) return;
        this.releaseMicrophone();
        this.callbacks.onMicrophoneEnded?.();
      };
    } catch (error) {
      learner?.source.disconnect();
      stream.getTracks().forEach(t => t.stop());
      throw error;
    }
  }

  async resumeAudio() {
    if (this.closed) return false;
    let timeout: ReturnType<typeof setTimeout> | undefined;
    try {
      if (this.context.state !== 'running') {
        // A browser interruption can leave resume pending indefinitely.
        await Promise.race([
          this.context.resume(),
          new Promise<void>(resolve => {
            timeout = setTimeout(resolve, AUDIO_RESUME_TIMEOUT_MS);
          }),
        ]);
      }
      return !this.closed && this.context.state === 'running';
    } catch {
      return false;
    } finally {
      clearTimeout(timeout);
    }
  }

  async capture() {
    if (this.hasMicrophone) return;
    const generation = this.microphoneGeneration;
    // Begin both while the user gesture is still active. The rejection handler
    // is attached immediately, even while the permission prompt is open.
    const ready = this.context.resume().then(
      () => true,
      () => false,
    );
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true },
    });
    const track = stream.getAudioTracks()[0];
    if (
      generation !== this.microphoneGeneration ||
      !track ||
      !(await ready) ||
      this.context.state !== 'running'
    ) {
      stream.getTracks().forEach(t => t.stop());
      throw new DOMException('Microphone unavailable', 'NotFoundError');
    }
    await this.attachMicrophone(track, stream, generation);
  }

  async copyMicrophone(source: GptPeer) {
    if (!source.mic || !source.hasMicrophone) return;
    const track = source.mic.clone();
    await this.attachMicrophone(
      track,
      new MediaStream([track]),
      this.microphoneGeneration,
    );
    this.copiedMicrophoneFrom = source;
  }

  async offer() {
    await this.context.resume();
    if (this.closed) throw new Error('Offer unavailable');
    this.sender ??= this.rtc.addTransceiver(this.silentInputTrack(), {
      direction: 'sendrecv',
    }).sender;
    await this.rtc.setLocalDescription(await this.rtc.createOffer());
    if (this.rtc.iceGatheringState !== 'complete') {
      await new Promise<void>(resolve => {
        this.finishGathering = resolve;
        this.rtc.onicegatheringstatechange = () => {
          if (this.rtc.iceGatheringState === 'complete') {
            this.rtc.onicegatheringstatechange = null;
            this.finishGathering = undefined;
            resolve();
          }
        };
      });
    }
    const sdp = this.rtc.localDescription?.sdp;
    if (!sdp || this.closed) throw new Error('Offer unavailable');
    return sdp;
  }

  answer(sdp: string) {
    return this.rtc.setRemoteDescription({ type: 'answer', sdp });
  }

  // A replacement can take longer than the old revision's authorization.
  // Keep the tracks and draft intact until that revision is verified again.
  holdForValidation() {
    if (this.closed || this.paused) return;
    this.paused = true;
    this.heldAt = this.elapsed();
    this.outputQuiet.observe(this.heldAt, undefined);
    this.heldMicEnabled = this.mic?.enabled;
    if (this.mic) this.mic.enabled = false;
    cancelAnimationFrame(this.frame);
    this.activated = false;
    this.speaker.gain.value = 0;
    this.level = 0;
    this.audible = false;
  }

  activate(micEnabled = true) {
    if (this.closed) return;
    this.paused = false;
    if (this.heldAt !== undefined) {
      const at = this.elapsed();
      this.transcript.observeTeacher(at, undefined, false, 0);
      this.transcript.observeLearner(at, undefined);
    }
    this.heldAt = undefined;
    this.heldMicEnabled = undefined;
    if (this.mic) {
      const unmuted = micEnabled && !this.mic.enabled;
      this.mic.enabled = micEnabled;
      if (unmuted) this.transcript.onMuteChanged(false, this.elapsed());
    }
    const predecessor = this.copiedMicrophoneFrom;
    this.copiedMicrophoneFrom = undefined;
    if (predecessor) {
      // The clone may be handed over mid-sentence. Continuing that breath
      // after a startup question is subject to the same hold as a typed Send.
      this.heldLearner =
        predecessor.speaking ||
        predecessor.heldLearner ||
        predecessor.closedWhileSpeaking;
    }
    if (this.activated) return;
    this.activated = true;
    this.sample();
  }

  toggle() {
    if (
      this.mic?.readyState !== 'live' ||
      this.closed ||
      this.paused ||
      this.startedAt === undefined
    )
      return;
    const muted = this.mic.enabled;
    this.mic.enabled = !muted;
    const at = this.elapsed();
    this.speaking = false;
    if (muted && this.heldLearner) {
      // A typed Send suppressed the rest of this breath. Deliberately
      // cutting capture also ends that hold, even without measured quiet.
      this.heldLearner = false;
      this.transcript.discardLearnerBefore(at);
    }
    this.learnerQuiet.observe(at, undefined);
    this.transcript.onMuteChanged(muted, at);
    return muted;
  }

  registerTyped(requestId: string, question: string) {
    if (this.typed.has(requestId)) return;
    if (this.closed || this.startedAt === undefined)
      throw new Error('Peer unavailable');
    this.typed.set(requestId, 'startup');
    this.pendingReply = requestId;
    this.transcript.typed(question, this.elapsed());
  }

  sendTyped(wire: string, requestId: string, question: string) {
    if (this.typed.has(requestId)) return false;
    if (
      this.closed ||
      this.paused ||
      this.startedAt === undefined ||
      this.channel.readyState !== 'open'
    ) {
      throw new Error('Send unavailable');
    }

    // The command may fail locally. Leave playback and the transcript alone
    // until the data channel has accepted it.
    this.channel.send(wire);
    const interrupted = this.audible;
    const local = this.elapsed();
    if (
      interrupted ||
      local - this.lastIncoming <= DRAIN_QUIET_MS ||
      this.blocked ||
      this.transcript.queuedOutputThrough(local) > local
    ) {
      this.silence(false, local);
    }
    this.heldLearner ||= this.speaking;
    // During setup, buffered mic audio can reach the analyser several
    // frames after Send. Ignore meter-only onsets for the release interval.
    // Already-active speech still needs measured quiet. Captions stay live.
    this.learnerMeterReadyAt = this.heldLearner
      ? local
      : local + MIC_RELEASE_QUIET_MS;
    this.learnerQuiet.observe(local, undefined);
    this.registerTyped(requestId, question);
    this.typed.set(requestId, 'pending');
    return interrupted;
  }

  private release() {
    cancelAnimationFrame(this.frame);
    this.activated = false;
    this.speaker.gain.value = 0;
    this.releaseMicrophone();
    this.level = 0;
    this.audible = false;
  }

  releaseMicrophone() {
    const mic = this.mic;
    this.mic = undefined;
    this.microphoneGeneration++;
    this.copiedMicrophoneFrom = undefined;
    if (mic) {
      mic.onended = null;
      mic.stop();
    }
    this.learner?.source.disconnect();
    this.learner = undefined;
    this.speaking = false;
    this.heldLearner = false;
    this.learnerQuiet.observe(this.elapsed(), undefined);
    if (!this.closed && this.sender) {
      // The peer can resume by typing without acquiring another microphone.
      return this.sender
        .replaceTrack(this.silentInputTrack())
        .catch(this.failed);
    }
  }

  pause() {
    if (this.closed) return;
    if (this.paused && this.heldAt === undefined) {
      // Explicit resume may have requested permission before getting hidden
      // again. Invalidate that capture even though playback is already paused.
      this.releaseMicrophone();
      return;
    }
    const at = this.elapsed();
    const queuedThrough = this.transcript.queuedOutputThrough(at);
    this.paused = true;
    this.blocked =
      this.blocked ||
      this.audible ||
      queuedThrough > at ||
      (this.heldAt ?? at) - this.lastIncoming <= DRAIN_QUIET_MS;
    this.blockedThrough = Math.max(this.blockedThrough, queuedThrough);
    this.blockedByLearner = false;
    this.outputQuiet.observe(at, undefined);
    this.heldAt = undefined;
    this.heldMicEnabled = undefined;
    this.release();
    this.transcript.flush(at);
  }

  close({ flush = true } = {}) {
    if (this.closed) return;
    this.closedWhileSpeaking = this.speaking || this.heldLearner;
    this.closed = true;
    this.finishGathering?.();
    this.release();
    if (this.channel.readyState === 'open') {
      try {
        this.channel.send(JSON.stringify({ type: 'session.close' }));
      } catch {
        /* Already disconnected. */
      }
    }
    this.channel.close();
    this.rtc.close();
    this.silentInput?.source.stop();
    this.silentInput?.source.disconnect();
    this.silentInput?.track.stop();
    this.decoder.srcObject = null;
    void this.context.close().catch(() => {});
    if (flush) this.transcript.flush();
  }
}
