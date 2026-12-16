import type {
  GeminiLiveTranscriptUpdate,
  GeminiLiveTurnCommit,
} from './gemini-live-turn-accumulator';
import type { LiveVoiceFollowUpAudio } from './live-voice-follow-up-audio';

type Callbacks = {
  ready: () => void;
  failed: () => void;
  active: () => boolean;
  update: (update: GeminiLiveTranscriptUpdate) => void;
  settled: () => void;
};

type Fragment = { delta: string; start_ms: number; end_ms: number };

// Live sends timed fragments, with neither item IDs nor turn-complete events.
// For a seeded question, quiet only stops the streaming indicator.
const ANSWER_QUIET_MS = 1800;
const commentary = (text: string) =>
  'The learner typed the following question. Answer it aloud now. ' +
  JSON.stringify({ learner_question: text });

export async function needsGptRestart(text: string) {
  const content = commentary(text);
  if (new Blob([content]).size <= 500) return false;
  // Load the vocabulary only for GPT questions that might exceed one event.
  const { countTokens } = await import('gpt-tokenizer/encoding/o200k_base');
  const options = { disallowedSpecial: new Set<string>() };
  if (countTokens(content, options) <= 480) return false;
  if (countTokens(text, options) > 7750)
    throw new RangeError('Live input too large');
  return true;
}

export class GptLiveConnection {
  private readonly peer = new RTCPeerConnection();
  private readonly channel = this.peer.createDataChannel('oai-events');
  private readonly disconnect: () => void;
  private closed = false;
  private resolveClose?: () => void;
  readonly disconnected = new Promise<void>(resolve => {
    this.resolveClose = resolve;
  });
  private started = false;
  private turnIndex = 1;
  private questionId = 0;
  private startedAt = Date.now();
  private seeded = false;
  private quiet = false;
  private lastCaptionAt = 0;
  private question = '';
  private input: Fragment[] = [];
  private output: Fragment[] = [];
  private readonly commits: GeminiLiveTurnCommit[] = [];
  private timer?: number;
  private paused = false;
  private waitForLearner = false;
  private cancelIce?: () => void;

  constructor(
    audio: LiveVoiceFollowUpAudio,
    private readonly callbacks: Callbacks,
  ) {
    this.disconnect = audio.connectPeer(this.peer);
    this.channel.onmessage = event => {
      try {
        this.receive(JSON.parse(event.data));
      } catch {
        if (!this.closed) callbacks.failed();
      }
    };
    this.channel.onclose = this.channel.onerror = () => {
      if (!this.closed) callbacks.failed();
    };
    this.peer.onconnectionstatechange = () => {
      if (!this.closed && this.peer.connectionState === 'failed')
        callbacks.failed();
    };
  }

  async offer() {
    await this.peer.setLocalDescription(await this.peer.createOffer());
    if (this.peer.iceGatheringState !== 'complete') {
      await new Promise<void>((resolve, reject) => {
        this.cancelIce = () =>
          reject(new DOMException('Cancelled', 'AbortError'));
        this.peer.onicegatheringstatechange = () => {
          if (this.peer.iceGatheringState === 'complete') resolve();
        };
        if (this.closed) this.cancelIce();
      });
    }
    return this.peer.localDescription!.sdp;
  }

  accept(sdp: string) {
    return this.peer.setRemoteDescription({ type: 'answer', sdp });
  }

  private receive(
    event: Fragment & { type: string; client_event_id?: string },
  ) {
    if (this.closed) {
      if (event.type === 'session.closed') {
        window.clearTimeout(this.timer);
        this.closePeer();
      }
      return;
    }
    if (event.type === 'error' || event.type === 'session.closed') {
      this.callbacks.failed();
      return;
    }
    if (event.type === 'session.started' && !this.started) {
      this.started = true;
      this.callbacks.ready();
      return;
    }
    if (
      !this.started ||
      this.paused ||
      !this.callbacks.active() ||
      !event.delta
    )
      return;
    const user = event.type === 'session.input_transcript.delta';
    if (!user && event.type !== 'session.output_transcript.delta') return;
    if (user) this.waitForLearner = false;
    if (this.waitForLearner) return;
    if (
      user &&
      (this.seeded ||
        (this.output.length &&
          event.start_ms >= this.output[this.output.length - 1].end_ms))
    ) {
      this.finish(this.seeded && !this.quiet);
      this.callbacks.settled();
    }
    const fragments = user ? this.input : this.output;
    fragments.push(event);
    fragments.sort((a, b) => a.start_ms - b.start_ms);
    this.callbacks.update({
      turnIndex: this.turnIndex,
      role: user ? 'user' : 'assistant',
      text: this.text(fragments),
      final: false,
    });
    if (this.output.length) {
      this.quiet = false;
      this.lastCaptionAt = Date.now();
      window.clearTimeout(this.timer);
      this.timer = window.setTimeout(() => {
        if (this.seeded) {
          this.quiet = true;
          this.callbacks.update({
            turnIndex: this.turnIndex,
            role: 'assistant',
            text: this.text(this.output),
            final: true,
          });
        } else this.finish(false);
        this.callbacks.settled();
      }, ANSWER_QUIET_MS);
    }
  }

  private text(fragments: Fragment[]) {
    return fragments.map(fragment => fragment.delta).join('');
  }

  private append(type: string, id: string, content: string) {
    if (
      this.channel.readyState !== 'open' ||
      this.closed ||
      this.paused ||
      !this.callbacks.active()
    )
      return false;
    try {
      this.channel.send(
        JSON.stringify({
          type,
          event_id: id,
          delegation_id: null,
          content,
        }),
      );
      return true;
    } catch {
      return false;
    }
  }

  sendText(text: string) {
    return this.append(
      'session.commentary.append',
      'question_' + ++this.questionId,
      commentary(text),
    );
  }

  submitText(text: string, seeded = false) {
    const interruptedTurnIndex =
      this.output.length && !this.quiet ? this.turnIndex : null;
    if (this.input.length || this.output.length || this.question) {
      this.finish(true);
      this.callbacks.settled();
    }
    this.startedAt = Date.now();
    this.waitForLearner = false;
    this.question = text;
    this.seeded = seeded;
    return {
      interruptedTurnIndex,
      update: {
        role: 'user' as const,
        turnIndex: this.turnIndex,
        text,
        final: true,
      },
    };
  }

  get textHandoffPending() {
    return false;
  }

  private finish(interrupted: boolean) {
    window.clearTimeout(this.timer);
    const userTranscript = this.question || this.text(this.input);
    const answer = this.text(this.output);
    if (!userTranscript && !answer) return;
    this.commits.push({
      turnIndex: this.turnIndex++,
      userTranscript,
      playedAnswerTranscript: answer,
      fullAnswerTranscript: answer,
      interrupted: interrupted && !this.quiet,
      usageMetadata: null,
      latencyMs: Math.max(
        0,
        (this.seeded && this.output.length ? this.lastCaptionAt : Date.now()) -
          this.startedAt,
      ),
    });
    this.startedAt = Date.now();
    this.question = '';
    this.seeded = false;
    this.quiet = false;
    this.input = [];
    this.output = [];
  }

  pauseOutput() {
    this.paused = true;
    if (this.seeded) this.waitForLearner = true;
    this.finish(true);
  }

  resumeOutput() {
    this.paused = false;
  }

  popReady() {
    return this.commits.splice(0);
  }

  finishSession() {
    this.finish(true);
    return this.popReady();
  }

  close() {
    if (this.closed) return;
    this.closed = true;
    window.clearTimeout(this.timer);
    this.cancelIce?.();
    this.disconnect();
    if (this.channel.readyState === 'open') {
      try {
        this.channel.send(
          JSON.stringify({ type: 'session.close', event_id: 'close' }),
        );
        this.timer = window.setTimeout(() => this.closePeer(), 3000);
        return;
      } catch {
        // A concurrently lost channel cannot acknowledge graceful close.
      }
    }
    this.closePeer();
  }

  private closePeer() {
    this.peer.close();
    this.resolveClose?.();
  }
}
