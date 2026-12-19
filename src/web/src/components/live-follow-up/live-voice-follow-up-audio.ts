const LIVE_FOLLOW_UP_AUDIO_WORKLET_PATH = '/worklets/live-follow-up-audio.js';

export type LiveVoiceAudioCallbacks = {
  onInputFrame: (frame: ArrayBuffer) => void;
  onPlaybackProgress: (turnIndex: number, playedBytes: number) => void;
  onPlaybackComplete: (turnIndex: number) => void;
  onPlaybackDiscarded?: (turnIndex: number, batch?: number) => void;
};

type AudioContextConstructor = new (
  options?: AudioContextOptions,
) => AudioContext;

type PlaybackProgressMessage = {
  type?: unknown;
  turnIndex?: unknown;
  playedBytes?: unknown;
  batch?: unknown;
  requestId?: unknown;
};

const PLAYBACK_FLUSH_TIMEOUT_MS = 100;
const OUTPUT_PAUSE_TIMEOUT_MS = 1_000;
const OUTPUT_RESUME_TIMEOUT_MS = 5_000;
const OUTPUT_CLOSE_TIMEOUT_MS = 1_000;

const waitForAudioState = async (
  operation: Promise<unknown>,
  timeoutMs: number,
) => {
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    await Promise.race([
      operation,
      new Promise<never>((_, reject) => {
        timer = setTimeout(
          () => reject(new LiveVoiceAudioUnavailableError()),
          timeoutMs,
        );
      }),
    ]);
  } finally {
    clearTimeout(timer);
  }
};

export class LiveVoiceAudioUnavailableError extends Error {
  constructor(message = 'Live voice audio is unavailable') {
    super(message);
    this.name = 'LiveVoiceAudioUnavailableError';
  }
}

const resolveAudioContextConstructor = (): AudioContextConstructor | null => {
  if (typeof window === 'undefined') {
    return null;
  }

  const browserWindow = window as typeof window & {
    webkitAudioContext?: AudioContextConstructor;
  };
  return window.AudioContext || browserWindow.webkitAudioContext || null;
};

/**
 * Owns playback and optional microphone capture. Playback activation and
 * requestMicrophone must be called in the real user-activation stack.
 */
export class LiveVoiceFollowUpAudio {
  private nextFlushRequestId = 1;
  private readonly flushResolvers = new Map<number, () => void>();
  private stopPromise: Promise<void> | null = null;
  private stream: MediaStream | null = null;
  private source: MediaStreamAudioSourceNode | null = null;
  private capture: AudioWorkletNode | null = null;
  private voiceMeter?: AnalyserNode;
  private readonly meterSamples = new Float32Array(2048);
  private meterUnavailable = false;
  private silentGain: GainNode | null = null;
  private outputPaused = false;
  private outputGeneration = 0;
  private pausePromise: Promise<void> | null = null;
  private resumePromise: Promise<void> | null = null;
  private authorizationDeadline: number | null = null;

  private constructor(
    private readonly context: AudioContext,
    private readonly playback: AudioWorkletNode,
    private readonly outputGain: GainNode,
    private callbacks: LiveVoiceAudioCallbacks,
  ) {}

  static requestMicrophone(signal: AbortSignal): Promise<MediaStream> {
    const aborted = () =>
      new DOMException('Microphone cancelled', 'AbortError');
    if (signal.aborted) return Promise.reject(aborted());
    if (!navigator.mediaDevices?.getUserMedia) {
      return Promise.reject(new LiveVoiceAudioUnavailableError());
    }
    // Initiate permission before returning, not after audio worklet setup.
    const pending = navigator.mediaDevices.getUserMedia({
      audio: {
        autoGainControl: true,
        channelCount: 1,
        echoCancellation: true,
        noiseSuppression: true,
        sampleRate: { ideal: 16000 },
      },
      video: false,
    });
    return new Promise((resolve, reject) => {
      const cancel = () => reject(aborted());
      signal.addEventListener('abort', cancel, { once: true });
      void pending.then(
        stream => {
          signal.removeEventListener('abort', cancel);
          if (signal.aborted) {
            stream.getTracks().forEach(track => track.stop());
            reject(aborted());
          } else {
            resolve(stream);
          }
        },
        error => {
          signal.removeEventListener('abort', cancel);
          reject(error);
        },
      );
    });
  }

  static activate(
    callbacks: LiveVoiceAudioCallbacks,
    signal?: AbortSignal,
  ): Promise<LiveVoiceFollowUpAudio> {
    const aborted = () =>
      new DOMException('Live audio activation was cancelled', 'AbortError');
    if (signal?.aborted) {
      return Promise.reject(aborted());
    }
    const AudioContextClass = resolveAudioContextConstructor();
    if (!AudioContextClass) {
      return Promise.reject(new LiveVoiceAudioUnavailableError());
    }

    const context = new AudioContextClass({ latencyHint: 'interactive' });
    let resumePromise: Promise<void> | undefined;
    let workletPromise: Promise<void> | undefined;
    let released = false;
    const releasePendingAudio = () => {
      if (released) return;
      released = true;
      void resumePromise?.catch(() => {});
      void workletPromise?.catch(() => {});
      void context.close().catch(() => {});
    };
    try {
      // Resume before the first await, including keyboard-only sessions.
      resumePromise = context.resume();
      workletPromise = context.audioWorklet.addModule(
        LIVE_FOLLOW_UP_AUDIO_WORKLET_PATH,
      );
    } catch (error) {
      releasePendingAudio();
      return Promise.reject(error);
    }
    let cancelActivation!: () => void;
    const cancelled = new Promise<never>((_, reject) => {
      cancelActivation = () => {
        releasePendingAudio();
        reject(aborted());
      };
    });
    signal?.addEventListener('abort', cancelActivation, { once: true });

    return Promise.race([
      Promise.all([resumePromise, workletPromise]),
      cancelled,
    ])
      .then(() => {
        if (signal?.aborted) throw aborted();
        const playback = new AudioWorkletNode(
          context,
          'live-follow-up-playback',
          { channelCount: 1, numberOfInputs: 0, numberOfOutputs: 1 },
        );
        const outputGain = context.createGain();
        const audio = new LiveVoiceFollowUpAudio(
          context,
          playback,
          outputGain,
          callbacks,
        );
        playback.port.onmessage = event => {
          audio.handlePlaybackMessage(event.data, audio.callbacks);
        };

        playback.connect(outputGain);
        outputGain.connect(context.destination);

        return audio;
      })
      .catch(error => {
        releasePendingAudio();
        throw error;
      })
      .finally(() => {
        signal?.removeEventListener('abort', cancelActivation);
      });
  }

  setMuted(muted: boolean) {
    // Silence the local source (including its analyser branch) without
    // disconnecting the teacher's playback or reacquiring the device.
    this.stream?.getTracks().forEach(track => {
      track.enabled = !muted;
    });
    this.capture?.port.postMessage({ type: 'muted', muted });
  }

  setAuthorizationDeadline(deadline: number) {
    this.authorizationDeadline = deadline;
    // AudioWorklet keeps enforcing silence even if the page thread is stalled.
    const remaining = Math.max(0, deadline - performance.now());
    const message = {
      type: 'authorization',
      deadline: this.context.currentTime + remaining / 1000,
    };
    this.playback.port.postMessage(message);
    this.capture?.port.postMessage(message);
  }

  /** Transfer an already activated graph only after the old playback flush. */
  setCallbacks(callbacks: LiveVoiceAudioCallbacks) {
    this.callbacks = callbacks;
  }

  attachMicrophone(stream: MediaStream) {
    if (
      this.stopPromise ||
      this.outputPaused ||
      this.context.state === 'closed'
    ) {
      stream.getTracks().forEach(track => track.stop());
      throw new LiveVoiceAudioUnavailableError();
    }
    this.stopMicrophone();
    this.stream = stream;
    try {
      this.source = this.context.createMediaStreamSource(stream);
      this.capture = new AudioWorkletNode(
        this.context,
        'live-follow-up-capture',
        {
          channelCount: 1,
          numberOfInputs: 1,
          numberOfOutputs: 1,
        },
      );
      this.silentGain = this.context.createGain();
      if (this.authorizationDeadline !== null)
        this.setAuthorizationDeadline(this.authorizationDeadline);
      this.silentGain.gain.value = 0;
      this.capture.port.onmessage = event => {
        if (event.data instanceof ArrayBuffer)
          this.callbacks.onInputFrame(event.data);
      };
      this.source.connect(this.capture);
      this.capture.connect(this.silentGain);
      this.silentGain.connect(this.context.destination);
    } catch (error) {
      this.stopMicrophone();
      throw error;
    }
  }

  /** A single unconnected output measures the mix without routing mic audio to speakers. */
  readVoiceLevel(): number {
    if (
      !this.source ||
      this.meterUnavailable ||
      this.outputPaused ||
      this.context.state !== 'running' ||
      (this.authorizationDeadline !== null &&
        performance.now() >= this.authorizationDeadline)
    )
      return 0;
    try {
      if (!this.voiceMeter) {
        const meter = this.context.createAnalyser();
        meter.fftSize = this.meterSamples.length;
        this.source.connect(meter);
        this.outputGain.connect(meter);
        this.voiceMeter = meter;
      }
      this.voiceMeter.getFloatTimeDomainData(this.meterSamples);
      let energy = 0;
      for (const sample of this.meterSamples) energy += sample * sample;
      const rms = Math.sqrt(energy / this.meterSamples.length);
      // Ignore background noise and cap loud peaks at the ring's outer edge.
      return Math.min(1, Math.max(0, (rms - 0.015) / 0.15));
    } catch {
      // Optional visual feedback must never interrupt capture or playback.
      this.meterUnavailable = true;
      return 0;
    }
  }

  /** Drain dictation's last partial frame before releasing its audio graph. */
  async finishCapture(): Promise<void> {
    const port = this.capture?.port;
    if (!port) throw new LiveVoiceAudioUnavailableError();
    const finished = new Promise<void>(resolve => {
      port.addEventListener('message', event => {
        if (event.data?.type === 'capture_finished') resolve();
      });
      port.postMessage({ type: 'finish_capture' });
    });
    await waitForAudioState(finished, 1000);
  }

  stopMicrophone() {
    this.stream?.getTracks().forEach(track => track.stop());
    this.source?.disconnect();
    if (this.voiceMeter) {
      try {
        this.outputGain.disconnect(this.voiceMeter);
      } catch {
        // An already disconnected meter must not block track cleanup.
      }
      this.voiceMeter = undefined;
      this.meterSamples.fill(0);
    }
    if (this.capture) {
      this.capture.port.onmessage = null;
      this.capture.disconnect();
    }
    this.silentGain?.disconnect();
    this.stream = null;
    this.source = null;
    this.capture = null;
    this.silentGain = null;
  }

  interruptPlayback() {
    return this.flushAndClearPlayback();
  }

  pauseOutput(): Promise<void> {
    this.stopMicrophone();
    if (this.stopPromise) return this.stopPromise;
    if (this.outputPaused && this.pausePromise && !this.resumePromise)
      return this.pausePromise;
    this.outputPaused = true;
    const generation = ++this.outputGeneration;
    // Silence immediately, before waiting for the worklet's played watermark.
    this.outputGain.gain.value = 0;
    this.resumePromise = null;
    this.pausePromise = this.flushAndClearPlayback().then(async () => {
      if (
        generation !== this.outputGeneration ||
        !this.outputPaused ||
        this.stopPromise ||
        this.context.state === 'closed'
      )
        return;
      try {
        await waitForAudioState(
          this.context.suspend(),
          OUTPUT_PAUSE_TIMEOUT_MS,
        );
      } catch {
        // Output remains muted and capture released even if the browser cannot
        // finish suspending an AudioContext while the document is hidden.
      }
    });
    return this.pausePromise;
  }

  resumeOutput(): Promise<void> {
    if (this.stopPromise || this.context.state === 'closed') {
      return Promise.reject(new LiveVoiceAudioUnavailableError());
    }
    if (this.resumePromise) return this.resumePromise;
    const generation = ++this.outputGeneration;
    const paused = this.pausePromise;
    let resumed: Promise<void>;
    try {
      // This native call must occur before returning to the click handler.
      resumed = this.context.resume();
    } catch (error) {
      return Promise.reject(error);
    }
    const pending = waitForAudioState(
      Promise.all([resumed, paused]),
      OUTPUT_RESUME_TIMEOUT_MS,
    ).then(() => {
      if (generation !== this.outputGeneration || this.stopPromise) {
        throw new DOMException('Live audio resume was cancelled', 'AbortError');
      }
      this.outputPaused = false;
      this.pausePromise = null;
      this.outputGain.gain.value = 1;
    });
    this.resumePromise = pending;
    void pending
      .finally(() => {
        if (this.resumePromise === pending) this.resumePromise = null;
      })
      .catch(() => {});
    return pending;
  }

  enqueueOutput(buffer: ArrayBuffer, turnIndex: number, batch?: number) {
    if (
      this.outputPaused ||
      this.context.state === 'closed' ||
      buffer.byteLength === 0
    ) {
      return;
    }
    const message: {
      type: 'audio';
      buffer: ArrayBuffer;
      turnIndex: number;
      batch?: number;
    } = { type: 'audio', buffer, turnIndex };
    if (Number.isInteger(batch)) message.batch = batch;
    this.playback.port.postMessage(message, [buffer]);
  }

  finishOutput(turnIndex: number) {
    if (this.context.state === 'closed') {
      return;
    }
    this.playback.port.postMessage({ type: 'finish', turnIndex });
  }

  clearPlayback() {
    this.playback.port.postMessage({ type: 'clear' });
  }

  private handlePlaybackMessage(
    message: unknown,
    callbacks: LiveVoiceAudioCallbacks,
  ) {
    const data = message as PlaybackProgressMessage;
    if (
      data?.type === 'playback_progress' &&
      Number.isInteger(data.turnIndex) &&
      typeof data.playedBytes === 'number' &&
      Number.isFinite(data.playedBytes)
    ) {
      callbacks.onPlaybackProgress(
        Number(data.turnIndex),
        Math.max(0, Math.round(data.playedBytes)),
      );
      return;
    }
    if (
      data?.type === 'playback_complete' &&
      Number.isInteger(data.turnIndex)
    ) {
      callbacks.onPlaybackComplete(Number(data.turnIndex));
      return;
    }
    if (
      data?.type === 'playback_discarded' &&
      Number.isInteger(data.turnIndex)
    ) {
      if (Number.isInteger(data.batch)) {
        callbacks.onPlaybackDiscarded?.(
          Number(data.turnIndex),
          Number(data.batch),
        );
      } else {
        callbacks.onPlaybackDiscarded?.(Number(data.turnIndex));
      }
      return;
    }
    if (data?.type === 'flush_complete' && Number.isInteger(data.requestId)) {
      this.resolvePlaybackFlush(Number(data.requestId));
    }
  }

  private resolvePlaybackFlush(requestId: number) {
    const resolve = this.flushResolvers.get(requestId);
    if (!resolve) {
      return;
    }
    this.flushResolvers.delete(requestId);
    resolve();
  }

  private flushAndClearPlayback(): Promise<void> {
    if (this.context.state === 'closed') {
      return Promise.resolve();
    }
    const requestId = this.nextFlushRequestId;
    this.nextFlushRequestId += 1;
    return new Promise(resolve => {
      const timeoutId = window.setTimeout(() => {
        this.resolvePlaybackFlush(requestId);
      }, PLAYBACK_FLUSH_TIMEOUT_MS);
      this.flushResolvers.set(requestId, () => {
        window.clearTimeout(timeoutId);
        resolve();
      });
      try {
        this.playback.port.postMessage({
          type: 'flush_and_clear',
          requestId,
        });
      } catch {
        this.resolvePlaybackFlush(requestId);
      }
    });
  }

  stop(): Promise<void> {
    if (!this.stopPromise) {
      this.stopPromise = this.stopInternal();
    }
    return this.stopPromise;
  }

  private async stopInternal() {
    // Stop capture immediately, while keeping the playback port alive long
    // enough to flush its final consumed-byte checkpoint.
    this.stopMicrophone();
    this.outputGeneration += 1;
    this.outputPaused = true;
    this.outputGain.gain.value = 0;
    await this.flushAndClearPlayback();
    this.playback.port.onmessage = null;
    this.playback.disconnect();
    this.outputGain.disconnect();
    this.flushResolvers.forEach(resolve => resolve());
    this.flushResolvers.clear();
    // Tracks and graph are already detached. A browser-stalled native close
    // must not prevent final history persistence or the next explicit input.
    try {
      await waitForAudioState(this.context.close(), OUTPUT_CLOSE_TIMEOUT_MS);
    } catch {}
  }
}
