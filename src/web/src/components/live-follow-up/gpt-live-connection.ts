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
  playback: (active: boolean) => void;
};

type Fragment = { delta: string; start_ms: number; end_ms: number };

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
  private pendingCommentaryId?: string;
  private startedAt = Date.now();
  private seeded = false;
  private playing = false;
  private playedInExchange = false;
  private lastCaptionAt = 0;
  private question = '';
  private input: Fragment[] = [];
  private output: Fragment[] = [];
  private heldOutput: Fragment[] = [];
  private inputFromMs = -Infinity;
  private outputFromMs = -Infinity;
  private readonly commits: GeminiLiveTurnCommit[] = [];
  private closeTimer?: number;
  private paused = false;
  private discardedOutput?: 'waiting_for_input' | 'waiting_for_answer';
  private cancelIce?: () => void;

  constructor(
    private readonly audio: LiveVoiceFollowUpAudio,
    private readonly callbacks: Callbacks,
  ) {
    this.disconnect = audio.connectPeer(this.peer, active => {
      if (this.closed || this.paused || !callbacks.active()) return;
      this.playing = active;
      if (active) this.playedInExchange = true;
      if (!this.started) return;
      callbacks.playback(active);
      if (this.output.length) {
        callbacks.update({
          turnIndex: this.turnIndex,
          role: 'assistant',
          text: this.text(this.output),
          final: !active,
        });
      }
    });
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
        window.clearTimeout(this.closeTimer);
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
      if (this.playing) this.callbacks.playback(true);
      return;
    }
    if (!this.started || this.paused || !this.callbacks.active()) return;
    if (event.type === 'session.commentary.appended') {
      if (
        this.pendingCommentaryId &&
        event.client_event_id === this.pendingCommentaryId &&
        Number.isFinite(event.end_ms)
      ) {
        this.pendingCommentaryId = undefined;
        this.outputFromMs = Math.max(this.outputFromMs, event.end_ms);
        if (this.discardedOutput) this.discardedOutput = 'waiting_for_answer';
        // Learner speech can start before this acknowledgement ends.
        this.releaseHeldOutput();
      }
      return;
    }
    const user = event.type === 'session.input_transcript.delta';
    if (
      !event.delta ||
      !Number.isFinite(event.start_ms) ||
      !Number.isFinite(event.end_ms) ||
      (!user &&
        (this.pendingCommentaryId ||
          event.type !== 'session.output_transcript.delta'))
    )
      return;
    if (event.start_ms < (user ? this.inputFromMs : this.outputFromMs)) return;
    if (this.discardedOutput) {
      if (user) {
        this.discardedOutput = 'waiting_for_answer';
        this.outputFromMs = Math.max(this.outputFromMs, event.end_ms);
        // The answer can arrive before its learner caption. Release only the
        // fragments that start at or after that caption.
        this.releaseHeldOutput();
      } else if (this.discardedOutput === 'waiting_for_input') {
        this.heldOutput.push({
          delta: event.delta,
          start_ms: event.start_ms,
          end_ms: event.end_ms,
        });
        return;
      } else {
        this.discardedOutput = undefined;
        this.audio.setPeerOutputMuted(false);
      }
    }
    // Speech can start before the tutor stops. A fragment that meets or
    // overlaps the previous learner fragment is the same question.
    if (
      user &&
      (this.seeded ||
        (this.output.length &&
          event.start_ms >= this.output[0].start_ms &&
          this.input.every(fragment => fragment.end_ms < event.start_ms)))
    ) {
      const previousAnswerEnd = this.output.reduce(
        (end, fragment) => Math.max(end, fragment.end_ms),
        event.start_ms,
      );
      this.inputFromMs = event.start_ms;
      // A late continuation may start exactly where the old caption ended.
      // Exclude output that began during the speech opening the new exchange.
      this.outputFromMs = Math.max(
        this.outputFromMs,
        previousAnswerEnd,
        event.end_ms,
      );
      this.finish(
        event.start_ms < previousAnswerEnd ||
          (this.seeded && (this.playing || !this.output.length)),
      );
      this.callbacks.settled();
    }
    const fragments = user ? this.input : this.output;
    fragments.push(event);
    fragments.sort((a, b) => a.start_ms - b.start_ms);
    if (!user) this.lastCaptionAt = Date.now();
    this.callbacks.update({
      turnIndex: this.turnIndex,
      role: user ? 'user' : 'assistant',
      text: this.text(fragments),
      final: !user && !this.playing,
    });
  }

  private text(fragments: Fragment[]) {
    return fragments.map(fragment => fragment.delta).join('');
  }

  private releaseHeldOutput() {
    const held = this.heldOutput.splice(0);
    for (const fragment of held) {
      this.receive({
        type: 'session.output_transcript.delta',
        ...fragment,
      });
    }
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
    const id = 'question_' + ++this.questionId;
    if (!this.append('session.commentary.append', id, commentary(text)))
      return false;
    // The data channel can still deliver captions from the last exchange.
    // Match OpenAI's acknowledgement to this command and use its timeline.
    if (
      this.question ||
      this.input.length ||
      this.output.length ||
      this.playing ||
      this.playedInExchange ||
      this.discardedOutput
    )
      this.pendingCommentaryId = id;
    return true;
  }

  submitText(text: string, seeded = false) {
    this.heldOutput = [];
    const interruptedTurnIndex =
      this.output.length && this.playing ? this.turnIndex : null;
    if (this.input.length || this.output.length || this.question) {
      this.finish();
      this.callbacks.settled();
    }
    if (!seeded && this.playing) {
      // The PCM flush does not affect the peer's remote track. Keep its gain
      // closed until a caption passes the new question's acknowledgement gate.
      this.discardedOutput = 'waiting_for_input';
      this.audio.setPeerOutputMuted(true);
    }
    this.startedAt = Date.now();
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

  private finish(interrupted = this.playing || !this.output.length) {
    this.playedInExchange = false;
    const userTranscript = this.question || this.text(this.input);
    const answer = this.text(this.output);
    if (!userTranscript && !answer) return;
    this.commits.push({
      turnIndex: this.turnIndex++,
      userTranscript,
      playedAnswerTranscript: answer,
      fullAnswerTranscript: answer,
      interrupted,
      usageMetadata: null,
      latencyMs: Math.max(
        0,
        (this.output.length ? this.lastCaptionAt : Date.now()) - this.startedAt,
      ),
    });
    this.startedAt = Date.now();
    this.question = '';
    this.seeded = false;
    this.input = [];
    this.output = [];
  }

  pauseOutput() {
    this.paused = true;
    this.heldOutput = [];
    this.pendingCommentaryId = undefined;
    if (
      this.playedInExchange ||
      this.question ||
      this.input.length ||
      this.output.length ||
      this.discardedOutput
    ) {
      this.discardedOutput = 'waiting_for_input';
      this.inputFromMs = this.input.reduce(
        (end, fragment) => Math.max(end, fragment.end_ms),
        this.inputFromMs,
      );
      this.outputFromMs = this.output.reduce(
        (end, fragment) => Math.max(end, fragment.end_ms),
        this.outputFromMs,
      );
      // Reauthorizing the session and resuming its AudioContext must not make
      // discarded audio audible. Only a caption for new input opens the gain.
      this.audio.setPeerOutputMuted(true);
    }
    this.finish();
    this.playing = false;
  }

  resumeOutput() {
    this.paused = false;
  }

  popReady() {
    return this.commits.splice(0);
  }

  finishSession() {
    this.finish();
    return this.popReady();
  }

  close() {
    if (this.closed) return;
    this.closed = true;
    this.cancelIce?.();
    this.disconnect();
    if (this.channel.readyState === 'open') {
      try {
        this.channel.send(
          JSON.stringify({ type: 'session.close', event_id: 'close' }),
        );
        this.closeTimer = window.setTimeout(() => this.closePeer(), 3000);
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
