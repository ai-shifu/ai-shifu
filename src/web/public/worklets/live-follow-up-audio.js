/* global AudioWorkletProcessor, registerProcessor, sampleRate, currentTime */

const INPUT_SAMPLE_RATE = 16000;
const OUTPUT_SAMPLE_RATE = 24000;
const INPUT_FRAME_SAMPLES = 640;

class StreamingLinearResampler {
  constructor(sourceRate, targetRate) {
    this.step = sourceRate / targetRate;
    this.buffer = [];
    this.position = 0;
  }

  push(input) {
    for (let index = 0; index < input.length; index += 1) {
      this.buffer.push(input[index]);
    }

    const output = [];
    while (this.position + 1 < this.buffer.length) {
      const leftIndex = Math.floor(this.position);
      const fraction = this.position - leftIndex;
      const left = this.buffer[leftIndex];
      const right = this.buffer[leftIndex + 1];
      output.push(left + (right - left) * fraction);
      this.position += this.step;
    }

    // Keep one source sample so interpolation and the fractional cursor remain
    // continuous across the browser's 128-sample render quanta.
    const consumed = Math.min(
      Math.floor(this.position),
      Math.max(0, this.buffer.length - 1),
    );
    if (consumed > 0) {
      this.buffer.splice(0, consumed);
      this.position -= consumed;
    }
    return output;
  }

  reset() {
    this.buffer = [];
    this.position = 0;
  }
}

class LiveFollowUpCaptureProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.muted = false;
    this.authorizedUntil = Infinity;
    this.pending = [];
    this.resampler = new StreamingLinearResampler(
      sampleRate,
      INPUT_SAMPLE_RATE,
    );
    this.port.onmessage = event => {
      if (event.data?.type === 'authorization') {
        this.authorizedUntil = Number.isFinite(event.data.deadline)
          ? event.data.deadline
          : 0;
      }
      if (event.data?.type === 'finish_capture') {
        this.muted = true;
        if (this.pending.length) this.emitFrame(this.pending.splice(0));
        this.port.postMessage({ type: 'capture_finished' });
      }
      if (event.data?.type === 'muted') {
        const muted = Boolean(event.data.muted);
        if (muted && !this.muted) {
          this.pending = [];
          this.resampler.reset();
        }
        this.muted = muted;
      }
    };
  }

  process(inputs) {
    const input = inputs[0]?.[0];
    if (
      !input ||
      this.muted ||
      (this.authorizedUntil !== Infinity && currentTime >= this.authorizedUntil)
    ) {
      this.pending = [];
      this.resampler.reset();
      return true;
    }

    this.pending.push(...this.resampler.push(input));
    while (this.pending.length >= INPUT_FRAME_SAMPLES) {
      this.emitFrame(this.pending.splice(0, INPUT_FRAME_SAMPLES));
    }
    return true;
  }

  emitFrame(frame) {
    const pcm = new Int16Array(frame.length);
    for (let index = 0; index < frame.length; index += 1) {
      const value = Math.max(-1, Math.min(1, frame[index]));
      pcm[index] = value < 0 ? value * 0x8000 : value * 0x7fff;
    }
    this.port.postMessage(pcm.buffer, [pcm.buffer]);
  }
}

class LiveFollowUpPlaybackProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.authorizedUntil = Infinity;
    this.samples = [];
    this.turnIndexes = [];
    this.readOffset = 0;
    this.position = 0;
    this.step = OUTPUT_SAMPLE_RATE / sampleRate;
    this.playedBytesByTurn = new Map();
    this.queuedSamplesByTurn = new Map();
    this.latestBatchByTurn = new Map();
    this.dirtyProgressTurns = new Set();
    this.finishedTurns = new Set();
    this.progressSamplesSincePost = 0;
    this.port.onmessage = event => {
      if (event.data?.type === 'authorization') {
        this.authorizedUntil = Number.isFinite(event.data.deadline)
          ? event.data.deadline
          : 0;
        return;
      }
      if (event.data?.type === 'flush_and_clear') {
        this.flushPlaybackProgress();
        this.samples = [];
        this.turnIndexes = [];
        this.readOffset = 0;
        this.position = 0;
        this.playedBytesByTurn.clear();
        this.queuedSamplesByTurn.clear();
        this.latestBatchByTurn.clear();
        this.finishedTurns.clear();
        this.progressSamplesSincePost = 0;
        if (Number.isInteger(event.data.requestId)) {
          this.port.postMessage({
            type: 'flush_complete',
            requestId: event.data.requestId,
          });
        }
        return;
      }
      if (event.data?.type === 'clear') {
        this.flushPlaybackProgress();
        this.samples = [];
        this.turnIndexes = [];
        this.readOffset = 0;
        this.position = 0;
        this.playedBytesByTurn.clear();
        this.queuedSamplesByTurn.clear();
        this.latestBatchByTurn.clear();
        this.finishedTurns.clear();
        this.progressSamplesSincePost = 0;
        return;
      }
      if (event.data?.type === 'finish') {
        const turnIndex = Number.isInteger(event.data.turnIndex)
          ? event.data.turnIndex
          : -1;
        if (turnIndex < 0) {
          return;
        }
        this.finishedTurns.add(turnIndex);
        this.completeTurnIfDrained(turnIndex);
        return;
      }
      if (event.data?.type !== 'audio') {
        return;
      }
      const pcm = new Int16Array(event.data.buffer);
      const turnIndex = Number.isInteger(event.data.turnIndex)
        ? event.data.turnIndex
        : -1;
      if (turnIndex >= 0) {
        const queuedSamples = this.queuedSamplesByTurn.get(turnIndex) || 0;
        this.queuedSamplesByTurn.set(turnIndex, queuedSamples + pcm.length);
        if (Number.isInteger(event.data.batch)) {
          const previous = this.latestBatchByTurn.get(turnIndex);
          if (previous === undefined || event.data.batch > previous) {
            this.latestBatchByTurn.set(turnIndex, event.data.batch);
          }
        }
      }
      for (let index = 0; index < pcm.length; index += 1) {
        this.samples.push(pcm[index] / 0x8000);
        this.turnIndexes.push(turnIndex);
      }
    };
  }

  reportConsumedSamples(consumed) {
    if (consumed <= 0) {
      return;
    }

    const consumedSamplesByTurn = new Map();
    for (let index = 0; index < consumed; index += 1) {
      const turnIndex = this.turnIndexes[this.readOffset + index];
      if (turnIndex < 0) {
        continue;
      }
      const consumedSamples = consumedSamplesByTurn.get(turnIndex) || 0;
      consumedSamplesByTurn.set(turnIndex, consumedSamples + 1);
    }

    consumedSamplesByTurn.forEach((consumedSamples, turnIndex) => {
      const nextBytes =
        (this.playedBytesByTurn.get(turnIndex) || 0) + consumedSamples * 2;
      this.playedBytesByTurn.set(turnIndex, nextBytes);
      const queuedSamples =
        (this.queuedSamplesByTurn.get(turnIndex) || 0) - consumedSamples;
      if (queuedSamples > 0) {
        this.queuedSamplesByTurn.set(turnIndex, queuedSamples);
      } else {
        this.queuedSamplesByTurn.delete(turnIndex);
      }
      this.dirtyProgressTurns.add(turnIndex);
    });

    this.progressSamplesSincePost += consumed;
    if (this.progressSamplesSincePost < 960) {
      return;
    }

    this.flushPlaybackProgress();
  }

  flushPlaybackProgress() {
    if (this.dirtyProgressTurns.size === 0) {
      this.progressSamplesSincePost = 0;
      return;
    }

    this.dirtyProgressTurns.forEach(turnIndex => {
      this.port.postMessage({
        type: 'playback_progress',
        turnIndex,
        playedBytes: this.playedBytesByTurn.get(turnIndex) || 0,
      });
    });
    this.dirtyProgressTurns.clear();
    this.progressSamplesSincePost = 0;
  }

  completeTurnIfDrained(turnIndex) {
    if (
      !this.finishedTurns.has(turnIndex) ||
      (this.queuedSamplesByTurn.get(turnIndex) || 0) > 0
    ) {
      return;
    }
    this.flushPlaybackProgress();
    this.port.postMessage({
      type: 'playback_complete',
      turnIndex,
    });
    this.finishedTurns.delete(turnIndex);
    this.playedBytesByTurn.delete(turnIndex);
    this.queuedSamplesByTurn.delete(turnIndex);
  }

  discardUnauthorizedPlayback() {
    const discardedTurns = [];
    const seen = new Set();
    for (
      let index = this.readOffset;
      index < this.turnIndexes.length;
      index += 1
    ) {
      const turnIndex = this.turnIndexes[index];
      if (turnIndex < 0 || seen.has(turnIndex)) {
        continue;
      }
      seen.add(turnIndex);
      discardedTurns.push({
        turnIndex,
        batch: this.latestBatchByTurn.get(turnIndex),
      });
    }
    // Clear still reports samples already played. The page must also learn
    // that the remainder is gone, or a renewed deadline leaves playback pending.
    // The batch is the audio this discard removed, so a newer chunk of the
    // same turn can stay queued after the deadline is renewed.
    this.port.onmessage({ data: { type: 'clear' } });
    discardedTurns.forEach(({ turnIndex, batch }) => {
      const message = { type: 'playback_discarded', turnIndex };
      if (batch !== undefined) message.batch = batch;
      this.port.postMessage(message);
    });
  }

  compactPlaybackQueue() {
    if (
      this.readOffset < OUTPUT_SAMPLE_RATE ||
      this.readOffset * 2 < this.samples.length
    ) {
      return;
    }
    this.samples = this.samples.slice(this.readOffset);
    this.turnIndexes = this.turnIndexes.slice(this.readOffset);
    this.readOffset = 0;
  }

  process(_inputs, outputs) {
    const output = outputs[0]?.[0];
    if (!output) {
      return true;
    }

    output.fill(0);
    if (
      this.authorizedUntil !== Infinity &&
      currentTime >= this.authorizedUntil
    ) {
      this.discardUnauthorizedPlayback();
      return true;
    }
    const logicalLength = this.samples.length - this.readOffset;
    for (let index = 0; index < output.length; index += 1) {
      if (this.position >= logicalLength) {
        break;
      }
      const leftIndex = Math.floor(this.position);
      const fraction = this.position - leftIndex;
      const left = this.samples[this.readOffset + leftIndex];
      const right =
        this.samples[
          this.readOffset + Math.min(leftIndex + 1, logicalLength - 1)
        ];
      output[index] = left + (right - left) * fraction;
      this.position += this.step;
    }

    const consumed = Math.min(Math.floor(this.position), logicalLength);
    if (consumed > 0) {
      const consumedTurnIndexes = new Set(
        this.turnIndexes
          .slice(this.readOffset, this.readOffset + consumed)
          .filter(turnIndex => turnIndex >= 0),
      );
      this.reportConsumedSamples(consumed);
      this.readOffset += consumed;
      this.position -= consumed;
      consumedTurnIndexes.forEach(turnIndex => {
        // MessagePort ordering guarantees the final progress update reaches
        // the browser before completion for this turn.
        this.completeTurnIfDrained(turnIndex);
      });
      this.compactPlaybackQueue();
    }
    return true;
  }
}

registerProcessor('live-follow-up-capture', LiveFollowUpCaptureProcessor);
registerProcessor('live-follow-up-playback', LiveFollowUpPlaybackProcessor);
