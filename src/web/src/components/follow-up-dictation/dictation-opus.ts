const SAMPLE_RATE = 16000;
const SAMPLE_COUNT_BYTES = Uint32Array.BYTES_PER_ELEMENT;
const PACKET_SAMPLES = 640;
const PACKET_US = 40000;
const PACKET_BYTES = 50;
const ENCODER_DELAY = 104;
const MAX_QUEUED_PACKETS = 8;
const FLUSH_TIMEOUT_MS = 100;

const packetCount = (samples: number) =>
  Math.ceil((samples + ENCODER_DELAY) / PACKET_SAMPLES);

const packetOffset = (index: number) =>
  SAMPLE_COUNT_BYTES + index * PACKET_BYTES;

function compatible(config?: AudioDecoderConfig) {
  const head = config?.description;
  return (
    config?.codec === 'opus' &&
    config.sampleRate === SAMPLE_RATE &&
    config.numberOfChannels === 1 &&
    head instanceof ArrayBuffer &&
    head.byteLength >= 19 &&
    new DataView(head).getUint16(10, true) === ENCODER_DELAY
  );
}

export function createDictationOpusEncoder(maxSamples: number) {
  if (typeof AudioEncoder === 'undefined' || typeof AudioData === 'undefined')
    return;
  let encoder: AudioEncoder | undefined;
  let samples = 0;
  let packets = 0;
  let stopWaiting: (() => void) | undefined;
  const data = new Uint8Array(packetOffset(packetCount(maxSamples)));
  const close = () => {
    const active = encoder;
    encoder = undefined;
    stopWaiting?.();
    if (active && active.state !== 'closed') active.close();
  };

  try {
    encoder = new AudioEncoder({
      error: close,
      output(chunk, metadata) {
        if (!encoder) return;
        if (
          ((!packets || metadata?.decoderConfig) &&
            !compatible(metadata?.decoderConfig)) ||
          chunk.duration !== PACKET_US ||
          chunk.timestamp !== packets * PACKET_US ||
          chunk.byteLength !== PACKET_BYTES
        )
          return close();
        try {
          chunk.copyTo(data.subarray(packetOffset(packets)));
          packets++;
        } catch {
          close();
        }
      },
    });
    encoder.configure({
      codec: 'opus',
      sampleRate: SAMPLE_RATE,
      numberOfChannels: 1,
      bitrate: 10000,
      bitrateMode: 'constant',
      opus: { format: 'opus', frameDuration: PACKET_US },
    });
  } catch {
    close();
    return;
  }

  return {
    close,
    push(frame: ArrayBuffer) {
      if (!encoder) return;
      const frames = frame.byteLength / 2;
      const partialFrameAlreadySent = samples % PACKET_SAMPLES !== 0;
      const overloaded =
        encoder.encodeQueueSize >= MAX_QUEUED_PACKETS ||
        samples >= (packets + MAX_QUEUED_PACKETS) * PACKET_SAMPLES;
      if (frames > PACKET_SAMPLES || partialFrameAlreadySent || overloaded)
        return close();
      let input: AudioData | undefined;
      try {
        input = new AudioData({
          format: 's16',
          sampleRate: SAMPLE_RATE,
          numberOfChannels: 1,
          numberOfFrames: frames,
          timestamp: (samples * 1000000) / SAMPLE_RATE,
          data: frame,
        });
        encoder.encode(input);
        samples += frames;
      } catch {
        close();
      } finally {
        input?.close();
      }
    },
    async finish(): Promise<Blob | undefined> {
      let timeout: number | undefined;
      try {
        if (!encoder || samples < SAMPLE_RATE) return;
        const stopped = new Promise<void>(resolve => {
          stopWaiting = resolve;
        });
        timeout = window.setTimeout(close, FLUSH_TIMEOUT_MS);
        await Promise.race([encoder.flush(), stopped]);
        if (!encoder || packets !== packetCount(samples)) return;
        new DataView(data.buffer).setUint32(0, samples, true);
        return new Blob([data.subarray(0, packetOffset(packets))], {
          type: 'audio/x-shifu-opus',
        });
      } catch {
        return;
      } finally {
        window.clearTimeout(timeout);
        close();
      }
    },
  };
}
