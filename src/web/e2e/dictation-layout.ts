import {
  devices,
  expect,
  type Locator,
  type Page,
  type Route,
} from '@playwright/test';

const { viewport, userAgent, isMobile, hasTouch } = devices['Pixel 5'];
export const layouts = {
  desktop: { viewport: { width: 1280, height: 850 } },
  phone: { viewport, userAgent, isMobile, hasTouch },
};

type Composer = {
  draft: Locator;
  mic: Locator;
  stop: Locator;
};

export async function checkDictationLayout<T extends Composer>(
  page: Page,
  open: (transcribe: (route: Route) => Promise<void>) => Promise<T>,
) {
  // Hold the actual startup and upload boundaries so even short-lived states
  // can be measured without racing the browser's audio scheduling.
  let allowStart!: () => void;
  const ready = new Promise<void>(resolve => {
    allowStart = resolve;
  });
  await page.exposeFunction('waitForMicrophone', () => ready);
  let respond!: () => void;
  const pending = new Promise<void>(resolve => {
    respond = resolve;
  });
  const transcript = 'A new line\nAnother line';
  const composer = await open(async route => {
    await pending;
    await route.fulfill({ json: { code: 0, data: { text: transcript } } });
  });
  const { draft, mic, stop } = composer;
  const cancel = page.getByRole('button', { name: 'Cancel dictation' });
  const controls = cancel.locator('..');
  const edges = () =>
    Promise.all([cancel.boundingBox(), controls.boundingBox()]);
  await expect(mic).toBeVisible();
  await mic.scrollIntoViewIfNeeded();
  await page.evaluate(() => document.fonts.ready);
  // A transient jump can disappear before a settled-state assertion. Track
  // every rendered frame until the transcript is allowed to grow the draft.
  const layout = await draft.evaluateHandle(field => {
    const group =
      field.closest('[data-slot="input-group"]') ?? field.parentElement!;
    const row = group.parentElement!.parentElement!;
    const box = (node: Element) => {
      const { x, y, width, height } = node.getBoundingClientRect();
      return { x, y, width, height };
    };
    const measure = () => {
      const style = getComputedStyle(group);
      return {
        ...box(group),
        row: box(row),
        padding: style.padding,
        border: style.borderWidth,
      };
    };
    const baseline = JSON.stringify(measure());
    let shifted: ReturnType<typeof measure> | undefined;
    const watch = () => {
      const current = measure();
      if (JSON.stringify(current) !== baseline) {
        shifted = current;
        return;
      }
      frame = requestAnimationFrame(watch);
    };
    let frame = requestAnimationFrame(watch);
    return {
      measure,
      finish() {
        cancelAnimationFrame(frame);
        return shifted;
      },
    };
  });
  const measure = () => layout.evaluate(view => view.measure());
  const line = await measure();
  expect(line.width).toBeGreaterThan(200);
  await mic.click();
  await expect(
    page.getByRole('status').filter({ hasText: 'Preparing microphone' }),
  ).toBeAttached();
  expect(await measure()).toEqual(line);
  await expect(page.getByText(/transcription provider receives/)).toHaveCount(
    0,
  );
  const preparing = await edges();
  allowStart();
  await expect(stop).toBeEnabled();
  expect(await measure()).toEqual(line);
  expect(await edges()).toEqual(preparing);
  await expect(controls.getByRole('button')).toHaveCount(2);
  const left = (await cancel.boundingBox())!;
  const right = (await stop.boundingBox())!;
  const waveform = controls.locator('[data-audio-waveform]');
  await expect(waveform).toBeVisible();
  const wave = (await waveform.boundingBox())!;
  expect(left.y + left.height / 2).toBe(line.y + line.height / 2);
  expect(right.y).toBe(left.y);
  expect(wave.width).toBeGreaterThanOrEqual(right.x - left.x - left.width - 12);
  await cancel.press('Escape');
  await expect(mic).toBeFocused();
  expect(await measure()).toEqual(line);

  await draft.fill('First line');
  expect(await measure()).toEqual(line);
  await mic.click();
  await expect(stop).toBeEnabled();
  expect(await measure()).toEqual(line);
  const meter = waveform.locator('path');
  const initial = await meter.getAttribute('d');
  await expect.poll(() => meter.getAttribute('d')).not.toBe(initial);
  // Supply at least the minimum 250 ms of synthetic speech.
  await page.waitForTimeout(300);
  await stop.click();
  await expect(
    page.getByRole('status').filter({ hasText: 'Transcribing' }),
  ).toBeAttached();
  await expect(waveform).toHaveCount(0);
  expect(await measure()).toEqual(line);
  expect(await edges()).toEqual(preparing);
  const shifted = await layout.evaluate(view => view.finish());
  expect(shifted).toBeUndefined();
  respond();
  await expect(draft).toHaveValue('First line ' + transcript);
  await expect
    .poll(async () => (await measure()).height)
    .toBeGreaterThan(line.height);
  const multiline = await measure();
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await draft.evaluate((field: HTMLTextAreaElement) =>
    field.setSelectionRange(1, 7, 'backward'),
  );
  await mic.click();
  await expect(stop).toBeEnabled();
  expect(await measure()).toEqual(line);
  // The reduced-motion path uses equal-height bars regardless of input.
  await expect(meter).toHaveAttribute('d', /^(M\d+ 14v4 ?)+$/);
  await cancel.click();
  await expect(draft).toHaveValue('First line ' + transcript);
  expect(await measure()).toEqual(multiline);
  await expect
    .poll(() =>
      draft.evaluate((field: HTMLTextAreaElement) => [
        field.selectionStart,
        field.selectionEnd,
        field.selectionDirection,
      ]),
    )
    .toEqual([1, 7, 'backward']);
  await layout.dispose();
  return composer;
}
