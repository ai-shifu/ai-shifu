import { expect, test, type Locator, type Page } from '@playwright/test';

export async function startOpusRecording(
  page: Page,
  mic: Locator,
  stop: Locator,
) {
  const compatible = await page.evaluate(async () => {
    if (!window.AudioEncoder || !window.AudioData) return false;
    const support = await AudioEncoder.isConfigSupported({
      codec: 'opus',
      sampleRate: 16000,
      numberOfChannels: 1,
      bitrate: 10000,
      bitrateMode: 'constant',
      opus: { format: 'opus', frameDuration: 40000 },
    }).catch(() => undefined);
    if (
      !support?.supported ||
      support.config?.opus?.frameDuration !== 40000 ||
      support.config?.bitrateMode !== 'constant'
    )
      return false;
    const progress = { packets: 0 };
    Object.assign(window, { dictationEncoding: progress });
    window.AudioEncoder = class extends AudioEncoder {
      constructor(init: AudioEncoderInit) {
        super({
          error: init.error,
          output: (packet, meta) => {
            progress.packets++;
            init.output(packet, meta);
          },
        });
      }
    };
    return true;
  });
  test.skip(!compatible, 'Requires 40 ms constant-bitrate Opus packets.');
  await mic.click();
  await expect(stop).toBeEnabled();
  await page.waitForFunction(
    () => Reflect.get(window, 'dictationEncoding').packets >= 30,
  );
}

export function expectOpusUpload(uploads: Buffer[]) {
  expect(uploads).toHaveLength(1);
  const [body] = uploads;
  const header = 'Content-Type: audio/x-shifu-opus\r\n\r\n';
  const offset = body.indexOf(header);
  expect(offset).toBeGreaterThan(0);
  const start = offset + header.length;
  const boundary = body.subarray(0, body.indexOf('\r\n'));
  const size = body.lastIndexOf(boundary) - 2 - start;
  const samples = body.readUInt32LE(start);
  expect(samples).toBeGreaterThanOrEqual(16000);
  expect(size).toBe(4 + 50 * Math.ceil((samples + 104) / 640));
}
