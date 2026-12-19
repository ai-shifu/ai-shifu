import {
  SpeakerMessages,
  type SpeakerMessage,
  type SpeakerRole,
} from './gpt-speaker-messages';
import {
  fitsGptLiveTurnReport,
  type LiveSpeakerReply,
  type LiveTurnCommit,
} from './live-follow-up-turn-report';

export type GptCaption = {
  start_ms: number;
  end_ms: number;
  delta: string;
  type: 'session.input_transcript.delta' | 'session.output_transcript.delta';
  event_id?: string;
};

export type GptTranscriptMessage = Pick<
  SpeakerMessage,
  'messageId' | 'role' | 'turnIndex' | 'text' | 'final'
>;

type TimedCaption = GptCaption & { receivedAt: number };
type Playback = {
  from: number;
  onset: number;
  to: number;
  message: SpeakerMessage;
  previousAudibleEnd?: number;
};
type MutedInput = {
  from: number;
  until?: number;
  reply?: SpeakerMessage;
  heardAnswer: boolean;
  audibleMs: number;
  lastAudibleAt: number;
};

type Exchange = {
  user: SpeakerMessage;
  replies: SpeakerMessage[];
  interrupted: boolean;
};

// A gap between samples is unknown time. Only continuously measured quiet
// can corroborate the lack of new captions.
const MAX_SAMPLE_GAP_MS = 120;
// Terminal punctuation corroborates measured speech ending. An unfinished
// phrase keeps a longer pause budget; neither punctuation nor delivery timing
// can close a message without an uninterrupted microphone measurement.
const LEARNER_QUIET_MS = 1200;
const LEARNER_SENTENCE_QUIET_MS = 480;
const TERMINAL_PUNCTUATION = /(?:[?!。！？؟।]|(?<!\.)\.)\s*$/u;
const TEACHER_QUIET_MS = 720;
const CAPTION_GRACE_MS = 320;
const CAPTION_REORDER_MS = 120;
const CAPTION_LEAD_MS = 600;
const CAPTION_QUIET_BRIDGE_MS = 220;
const QUEUED_AUDIO_GAP_MS = 220;
const PRE_MUTE_CAPTION_GRACE_MS = 1000;
const MUTED_REPLY_AUDIO_MS = 720;
const DECODED_EDGE_SLACK_MS = 80;
const INPUT_ONSET_SLACK_MS = 160;

export class QuietSignal {
  private last?: number;
  private since?: number;

  observe(at: number, active: boolean | undefined) {
    if (active !== false) this.since = undefined;
    else if (
      this.since === undefined ||
      this.last === undefined ||
      at - this.last > MAX_SAMPLE_GAP_MS
    ) {
      this.since = at;
    }
    this.last = at;
  }

  duration(at: number) {
    return this.since === undefined ||
      this.last === undefined ||
      at - this.last > MAX_SAMPLE_GAP_MS
      ? 0
      : at - this.since;
  }

  get quietSince() {
    return this.since;
  }
}

export class GptTranscript {
  private readonly messages = new SpeakerMessages();
  private readonly exchanges: Exchange[] = [];
  private readonly shown = new Map<string, string>();
  private readonly events = new Set<string>();
  private readonly learnerQuiet = new QuietSignal();
  private readonly teacherQuiet = new QuietSignal();
  private readonly lastCaption = { user: -Infinity, assistant: -Infinity };
  private readonly pending: TimedCaption[] = [];
  private readonly playback: Playback[] = [];
  private playing?: Playback;
  private previousAudible?: Playback;
  private mutedInput?: MutedInput;
  private lag?: number;
  private lastAlignedLag?: number;
  private lastOutputStart = -Infinity;
  private lastInputStart = -Infinity;
  private discardInputBefore = -Infinity;
  private discardInputThroughMute = -Infinity;
  private discardOutputBefore = -Infinity;
  private discardOutputMediaThrough = -Infinity;
  private nextIndex = 1;
  private lastVisibleStudent = 0;
  private hadExchange = false;
  private reportLimitReached = false;

  constructor(
    private readonly show: (message: GptTranscriptMessage) => void,
    private readonly save: (turn: LiveTurnCommit) => void,
    private readonly onReportLimit?: () => void,
  ) {}

  get exchanged() {
    return this.hadExchange;
  }

  get hasStudent() {
    return this.exchanges.length > 0;
  }

  // Only the unsaved suffix travels with a replacement. After the writer
  // drains, the server reads the saved prefix from the same lesson history.
  visibleMessages(): Array<{ role: SpeakerRole; text: string }> {
    return this.exchanges.flatMap(({ user, replies }) =>
      [user, ...replies]
        .filter(message => this.shown.has(message.messageId))
        .map(({ role, text }) => ({ role, text })),
    );
  }

  // A valid caption is also a fallback when it precedes the local onset.
  caption(event: GptCaption, receivedAt = event.end_ms) {
    if (
      this.reportLimitReached ||
      (event.type !== 'session.input_transcript.delta' &&
        event.type !== 'session.output_transcript.delta') ||
      !Number.isFinite(event.start_ms) ||
      !Number.isFinite(event.end_ms) ||
      event.start_ms < 0 ||
      event.end_ms < event.start_ms ||
      typeof event.delta !== 'string' ||
      !event.delta ||
      (event.event_id && this.events.has(event.event_id))
    )
      return;
    if (event.event_id) this.events.add(event.event_id);

    if (event.type === 'session.output_transcript.delta') {
      if (
        this.lag !== undefined &&
        this.playbackTime(event.start_ms) < this.discardOutputBefore
      )
        return;
      if (
        event.end_ms <= this.discardOutputMediaThrough ||
        event.start_ms < this.lastOutputStart
      )
        return;
      this.lastCaption.assistant = Math.max(
        this.lastCaption.assistant,
        receivedAt,
      );
      this.pending.push({ ...event, receivedAt });
      this.publishPlayback(receivedAt);
      return;
    }
    const midpoint = (event.start_ms + event.end_ms) / 2;
    if (
      midpoint < this.discardInputBefore ||
      event.end_ms < this.discardInputThroughMute ||
      event.start_ms < this.lastInputStart
    )
      return;
    const mute = this.mutedInput;
    if (mute) {
      if (midpoint <= mute.from) {
        if (receivedAt - mute.from > PRE_MUTE_CAPTION_GRACE_MS) return;
      } else {
        if (mute.until === undefined || event.end_ms < mute.until) return;
        this.resumeLearnerFromMute();
      }
    }
    const active = this.messages.active.user;
    if (active && midpoint < active.start - INPUT_ONSET_SLACK_MS) return;
    const student = active ?? this.startLearner(event.start_ms);
    this.lastCaption.user = Math.max(this.lastCaption.user, receivedAt);
    this.lastInputStart = event.start_ms;
    if (!this.append(student, event.delta)) return;
    this.render();
    return active ? undefined : event.start_ms;
  }

  onMuteChanged(muted: boolean, at: number) {
    const previous = this.mutedInput;
    const wasMuted = previous !== undefined && previous.until === undefined;
    if (muted === wasMuted) return;

    this.learnerQuiet.observe(at, undefined);
    if (muted) {
      if (previous?.until !== undefined)
        this.discardInputThroughMute = previous.until;
      this.mutedInput = {
        from: at,
        heardAnswer: previous?.heardAnswer ?? false,
        audibleMs: 0,
        lastAudibleAt: at,
      };
    } else if (previous) {
      previous.until = at;
    }
  }

  /** Returns true on a new question onset, independent of any caption or gain. */
  observeLearner(at: number, speaking: boolean | undefined) {
    if (
      this.reportLimitReached ||
      (this.mutedInput && this.mutedInput.until === undefined)
    )
      return false;
    if (speaking) this.resumeLearnerFromMute();
    this.learnerQuiet.observe(at, speaking);
    const active = this.messages.active.user;
    if (speaking && !active) {
      this.startLearner(at);
      return true;
    }
    const quietMs =
      active?.text && TERMINAL_PUNCTUATION.test(active.text)
        ? LEARNER_SENTENCE_QUIET_MS
        : LEARNER_QUIET_MS;
    if (
      active &&
      this.learnerQuiet.duration(at) >= quietMs &&
      at - this.lastCaption.user >= CAPTION_GRACE_MS
    ) {
      this.discardInputBefore = Math.max(
        this.discardInputBefore,
        at - INPUT_ONSET_SLACK_MS,
      );
      this.finish('user');
    }
    return false;
  }

  observeTeacher(
    at: number,
    incoming: boolean | undefined,
    audible: boolean,
    windowMs: number,
  ) {
    if (this.reportLimitReached) return;
    const quietSince = this.teacherQuiet.quietSince;
    const wasMeasurablyQuiet = this.teacherQuiet.duration(at) > 0;
    this.teacherQuiet.observe(at, incoming);
    if (audible && incoming === true && this.hasStudent) {
      if (!this.playing || at - this.playing.to > MAX_SAMPLE_GAP_MS) {
        const exchange = this.exchanges.at(-1)!;
        const old = this.messages.active.assistant;
        const message = this.messages.start(
          'assistant',
          exchange.user.turnIndex,
          at - windowMs / 2,
        );
        if (!old) exchange.replies.push(message);
        const previous = this.previousAudible;
        this.playing = {
          from: at - windowMs,
          onset: at - windowMs / 2,
          to: at,
          message,
          // A caption may include a breath between two audible bursts.
          // Only continuous, measured quiet can connect those bursts.
          previousAudibleEnd:
            previous?.message === message &&
            quietSince !== undefined &&
            wasMeasurablyQuiet &&
            quietSince - previous.to <= MAX_SAMPLE_GAP_MS
              ? previous.to
              : undefined,
        };
        this.playback.push(this.playing);
      } else {
        this.playing.to = at;
      }
      this.previousAudible = this.playing;
      this.recordMutedReply(this.playing.message, at, windowMs);
    } else {
      this.playing = undefined;
      if (incoming !== false) this.previousAudible = undefined;
    }
    if (this.pending.length) this.publishPlayback(at);
    if (
      this.messages.active.assistant &&
      this.teacherQuiet.duration(at) >= TEACHER_QUIET_MS &&
      at - this.lastCaption.assistant >= CAPTION_GRACE_MS
    ) {
      this.finish('assistant');
    }
  }

  discardLearnerBefore(at: number) {
    this.discardInputBefore = Math.max(this.discardInputBefore, at);
  }

  playbackTime(media: number) {
    return media + (this.lag ?? 0);
  }

  queuedOutputThrough(at: number) {
    const firstSpan = this.playback[0];
    const estimate =
      firstSpan &&
      this.pending.find(
        caption =>
          caption.receivedAt <= at && this.fitsOnset(firstSpan, caption),
      );
    const lag =
      this.lag ??
      (estimate
        ? Math.max(0, firstSpan.onset - estimate.start_ms)
        : this.lastAlignedLag) ??
      0;
    let through = at;
    // Only queued text available at the cut can describe the old answer.
    // The estimated timeline must remain connected to its decoded output.
    for (const caption of this.pending) {
      if (
        caption.receivedAt <= at &&
        caption.start_ms + lag <= through + QUEUED_AUDIO_GAP_MS
      ) {
        through = Math.max(through, caption.end_ms + lag);
      }
    }
    return through;
  }

  interrupt() {
    this.playing = undefined;
    this.previousAudible = undefined;
    const reply = this.messages.active.assistant;
    const exchange = reply
      ? this.exchanges.find(({ user }) => user.turnIndex === reply.turnIndex)
      : this.exchanges.at(-1);
    if (exchange) exchange.interrupted = true;
  }

  /** Close old speech only when the incoming stream has drained independently of gain. */
  interruptedAudioDrained(at: number) {
    this.finish('assistant');
    // Last-frame RMS straddles the start of audio. The spans still further
    // constrain which caption intervals can become visible.
    this.discardOutputBefore = Math.max(
      this.discardOutputBefore,
      at - DECODED_EDGE_SLACK_MS,
    );
    for (let i = this.pending.length - 1; i >= 0; i--) {
      const caption = this.pending[i];
      if (
        caption.receivedAt < this.discardOutputBefore ||
        (this.lag !== undefined &&
          this.playbackTime(caption.start_ms) < this.discardOutputBefore)
      ) {
        this.pending.splice(i, 1);
      }
    }
  }

  canSubmitTyped(question: string): boolean {
    if (this.reportLimitReached || !question.trim()) return false;
    const hasNoiseReservation = this.exchanges.at(-1)?.user.text.trim() === '';
    const turnIndex = this.nextIndex - Number(hasNoiseReservation);
    // SpeakerMessages emits a 32-character hex ID. Use that width before
    // allocating the real ID so preflight leaves the transcript untouched.
    return fitsGptLiveTurnReport(
      turnIndex,
      { messageId: '0'.repeat(32), text: question },
      [],
    );
  }

  typed(question: string, at: number) {
    if (!this.canSubmitTyped(question)) return;
    this.finish('user');
    this.finish('assistant');
    this.discardInputBefore = at;
    this.pending.length = 0;
    this.playback.length = 0;
    const student = this.startLearner(at);
    this.append(student, question);
    this.finish('user');
  }

  flush(at?: number) {
    this.finish('user');
    this.finish('assistant');
    this.render(true);
    this.pending.length = 0;
    this.playback.length = 0;
    this.mutedInput = undefined;
    if (at !== undefined) {
      this.discardInputBefore = at;
      this.discardOutputBefore = at;
      this.learnerQuiet.observe(at, undefined);
      this.teacherQuiet.observe(at, undefined);
    }
  }

  private resumeLearnerFromMute() {
    const mute = this.mutedInput;
    if (mute?.until === undefined) return;
    // A fragment may start before this local time and still contain the
    // opening word after unmute. Keep it if the interval reaches the boundary.
    this.discardInputThroughMute = mute.until;
    this.mutedInput = undefined;
    // The first new speech supplies the onset. A deliberate mute through
    // sustained teacher audio supplies evidence that it is a new question.
    if (mute.heardAnswer) this.finish('user');
  }

  private recordMutedReply(
    message: SpeakerMessage,
    at: number,
    windowMs: number,
  ) {
    const mute = this.mutedInput;
    if (
      !mute ||
      mute.until !== undefined ||
      mute.heardAnswer ||
      message.turnIndex !== this.messages.active.user?.turnIndex
    )
      return;

    // Each observation ends at "at". The gap stops at the window's start,
    // and only the part after the previous window adds to the heard duration.
    const from = Math.max(mute.lastAudibleAt, at - windowMs);
    if (
      mute.reply !== message ||
      from - mute.lastAudibleAt > MAX_SAMPLE_GAP_MS
    ) {
      mute.reply = message;
      mute.audibleMs = 0;
    }
    mute.audibleMs += Math.max(0, at - from);
    mute.lastAudibleAt = at;
    mute.heardAnswer = mute.audibleMs >= MUTED_REPLY_AUDIO_MS;
  }

  private startLearner(at: number) {
    // An untranscribed noise event never owns an exchange or a storage index.
    const previous = this.exchanges.at(-1);
    if (previous?.user.final && !previous.user.text.trim()) {
      if (
        this.messages.active.assistant?.turnIndex === previous.user.turnIndex
      ) {
        this.finish('assistant');
      }
      this.exchanges.pop();
      this.nextIndex--;
    }
    const user = this.messages.start('user', this.nextIndex++, at);
    this.exchanges.push({ user, replies: [], interrupted: false });
    return user;
  }

  private append(message: SpeakerMessage, delta: string) {
    const exchange = this.exchanges.find(
      ({ user }) => user.turnIndex === message.turnIndex,
    );
    if (!exchange) return false;

    const next = { ...message, text: message.text + delta };
    const learner = message.role === 'user' ? next : exchange.user;
    const replies = exchange.replies.map(reply =>
      reply === message ? next : reply,
    );
    if (!this.checkReport(learner, replies)) return false;

    this.messages.append(message, delta);
    return true;
  }

  private checkReport(learner: SpeakerMessage, replies: LiveSpeakerReply[]) {
    if (this.reportLimitReached) return false;
    if (
      fitsGptLiveTurnReport(
        learner.turnIndex,
        learner,
        replies.filter(reply => reply.text.trim()),
      )
    )
      return true;

    // Leave the visible prefix intact so normal shutdown can save it.
    this.reportLimitReached = true;
    this.onReportLimit?.();
    return false;
  }

  private finish(role: SpeakerRole) {
    const message = this.messages.active[role];
    if (!message) return;
    this.messages.finish(role, message.messageId);
    if (role === 'assistant') {
      this.playing = undefined;
      this.previousAudible = undefined;
      for (let i = this.playback.length - 1; i >= 0; i--) {
        const span = this.playback[i];
        if (span.message !== message) continue;
        // Remember retired media even when none of its captions arrived in
        // time to establish an offset. A delayed fragment in that interval
        // cannot be the first caption used to align the next reply.
        this.discardOutputMediaThrough = Math.max(
          this.discardOutputMediaThrough,
          span.to -
            (this.lag ?? this.lastAlignedLag ?? 0) -
            DECODED_EDGE_SLACK_MS,
        );
        if (this.lag !== undefined) {
          this.discardOutputBefore = Math.max(
            this.discardOutputBefore,
            span.to,
          );
        }
        this.playback.splice(i, 1);
      }
      // A queued fragment can trail playback or belong to a new message.
      // Only prune text whose interval is already behind the published prefix.
      while (
        this.pending[0] &&
        (this.pending[0].start_ms < this.lastOutputStart ||
          this.pending[0].end_ms <= this.discardOutputMediaThrough)
      ) {
        this.pending.shift();
      }
      // A later reply can see a different network/jitter-buffer delay. Its
      // first unpublished word can establish a new playback alignment.
      this.lag = undefined;
    }
    this.render();
  }

  private publishPlayback(at: number) {
    this.pending.sort((a, b) => a.start_ms - b.start_ms);
    if (this.lag === undefined) this.alignPlayback(at);
    if (this.lag === undefined) return;

    let changed = false;
    while (this.pending.length) {
      const caption = this.pending[0];
      const from = this.playbackTime(caption.start_ms);
      const to = this.playbackTime(caption.end_ms);
      if (
        from < this.discardOutputBefore ||
        caption.start_ms < this.lastOutputStart ||
        // An unseen interval well behind recent playback cannot be revived.
        (this.playback[0] && to < this.playback[0].from)
      ) {
        this.pending.shift();
        continue;
      }
      const message = this.playedCaption(from, to);
      if (!message) {
        // Skip intervals with no playable coverage once the audio moves past
        // their end, so they cannot block later words from the same reply.
        if ((this.playback.at(-1)?.to ?? -Infinity) > to) {
          this.pending.shift();
          continue;
        }
        break;
      }
      this.pending.shift();
      if (message.final) continue;
      if (!this.append(message, caption.delta)) break;
      this.lastOutputStart = caption.start_ms;
      changed = true;
    }
    if (changed) this.render();
  }

  private playedCaption(from: number, to: number) {
    let start: 'audible' | 'leading' | undefined;
    let heardMs = 0;
    for (const span of this.playback) {
      const previousEnd = span.previousAudibleEnd;
      if (
        previousEnd === undefined ||
        span.from - previousEnd > CAPTION_QUIET_BRIDGE_MS
      ) {
        start = undefined;
        heardMs = 0;
      }
      if (from === to) {
        if (span.from <= from && from <= span.to) return span.message;
        continue;
      }
      if (span.from >= to || span.to <= from) continue;

      // A phrase can lead the next audible burst after measured quiet. In
      // that case at least half of the phrase must be backed by playback.
      if (span.from <= from) start = 'audible';
      else if (
        !start &&
        previousEnd !== undefined &&
        from >= previousEnd &&
        span.from - from <= DECODED_EDGE_SLACK_MS
      )
        start = 'leading';
      if (!start) continue;

      if (start === 'leading') {
        // Clip to the caption and count overlapping RMS windows only once.
        const left = Math.max(from, span.from, previousEnd ?? from);
        heardMs += Math.max(0, Math.min(to, span.to) - left);
      }
      if (span.to >= to && (start === 'audible' || heardMs * 2 >= to - from))
        return span.message;
    }
  }

  private alignPlayback(at: number) {
    const span = this.playback[0];
    if (!span) return;
    // Hold the first alignment briefly. A caption can arrive before an
    // earlier caption, and a stale preamble can be too early for this audio.
    const first = this.pending.find(caption => this.fitsOnset(span, caption));
    if (
      first &&
      (first.receivedAt <= span.onset ||
        at - first.receivedAt >= CAPTION_REORDER_MS)
    ) {
      this.lag = Math.max(0, span.onset - first.start_ms);
      this.lastAlignedLag = this.lag;
    }
  }

  private fitsOnset(span: Playback, caption: TimedCaption) {
    return (
      caption.start_ms <= span.to &&
      span.from - caption.receivedAt <=
        Math.max(CAPTION_LEAD_MS, caption.receivedAt - caption.start_ms)
    );
  }

  private render(ending = false) {
    for (const exchange of this.exchanges) {
      const { user, replies } = exchange;
      if (!user.text.trim()) continue;
      this.publish(user);
      this.lastVisibleStudent = Math.max(
        this.lastVisibleStudent,
        user.turnIndex,
      );
      for (const reply of [...replies]) {
        if (!reply.text.trim()) continue;
        if (
          !this.shown.has(reply.messageId) &&
          reply.turnIndex < this.lastVisibleStudent
        ) {
          // The browser has already shown the next learner message. Keep the
          // earlier reply only if it had a visible position before that.
          if (exchange.interrupted) continue;
          const displayed = this.exchanges.find(
            ({ user }) => user.turnIndex === this.lastVisibleStudent,
          )!;
          if (
            !this.checkReport(displayed.user, [...displayed.replies, reply])
          ) {
            continue;
          }
          replies.splice(replies.indexOf(reply), 1);
          reply.turnIndex = displayed.user.turnIndex;
          displayed.replies.push(reply);
        }
        this.publish(reply);
      }
    }
    while (this.exchanges.length > (ending ? 0 : 1)) {
      const current = this.exchanges[0];
      const { user, replies, interrupted } = current;
      if (!ending && !this.exchanges[1].user.text.trim()) break;
      if (!user.final || replies.some(reply => !reply.final)) break;
      const answer = replies.filter(reply => this.shown.has(reply.messageId));
      this.exchanges.shift();
      [user, ...replies].forEach(message =>
        this.shown.delete(message.messageId),
      );
      if (!user.text.trim()) {
        // A trailing noise-only onset flushed by pause never reached storage.
        if (user.turnIndex === this.nextIndex - 1) this.nextIndex--;
        continue;
      }
      if (answer.length) this.hadExchange = true;
      const joined = answer.map(reply => reply.text).join(' ');
      this.save({
        messageId: user.messageId,
        turnIndex: user.turnIndex,
        userTranscript: user.text,
        replies: answer.map(({ messageId, text }) => ({ messageId, text })),
        fullAnswerTranscript: joined,
        playedAnswerTranscript: joined,
        interrupted,
        latencyMs: answer.length
          ? Math.max(0, Math.round(answer[0].start - user.start))
          : 0,
        usageMetadata: null,
      });
    }
  }

  private publish(message: SpeakerMessage) {
    const { messageId, turnIndex, text, role, final } = message;
    const signature = `${final}:${text}`;
    if (this.shown.get(messageId) === signature) return;
    this.shown.set(messageId, signature);
    this.show({ messageId, turnIndex, text, role, final });
  }
}
