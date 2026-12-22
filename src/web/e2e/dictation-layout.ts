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

export async function checkDictationLayout(
  page: Page,
  open: (transcribe: (route: Route) => Promise<void>) => Promise<Composer>,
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
  const { draft, mic, stop } = await open(async route => {
    await pending;
    await route.fulfill({ json: { code: 0, data: { text: transcript } } });
  });
  const cancel = page.getByRole('button', { name: 'Cancel dictation' });
  const group = page.locator('[data-slot="input-group"]:has(textarea:enabled)');
  const measure = () =>
    group.evaluate(element => {
      const style = getComputedStyle(element);
      const box = (node: Element) => {
        const { x, y, width, height } = node.getBoundingClientRect();
        return { x, y, width, height };
      };
      // Include the surrounding lesson row to catch added in-flow notices.
      return {
        ...box(element),
        row: box(element.parentElement!.parentElement!),
        padding: style.padding,
        border: style.borderWidth,
      };
    });
  const controls = cancel.locator('..');
  const send = controls.getByRole('button', { name: 'Send', exact: true });
  const edges = () => Promise.all([cancel.boundingBox(), send.boundingBox()]);
  await expect(mic).toBeVisible();
  await mic.scrollIntoViewIfNeeded();
  await page.evaluate(() => document.fonts.ready);
  const line = await measure();
  expect(line.width).toBeGreaterThan(200);
  await mic.click();
  await expect(
    page.getByRole('status').filter({ hasText: 'Preparing microphone' }),
  ).toBeAttached();
  expect(await measure()).toEqual(line);
  const preparing = await edges();
  allowStart();
  await expect(stop).toBeEnabled();
  expect(await measure()).toEqual(line);
  expect(await edges()).toEqual(preparing);
  await expect(controls.getByRole('button')).toHaveCount(3);
  const left = (await cancel.boundingBox())!;
  const right = (await stop.boundingBox())!;
  const wave = (await controls.locator(':scope > svg').boundingBox())!;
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
  const meter = controls.locator(':scope > svg > path');
  const initial = await meter.getAttribute('d');
  await expect.poll(() => meter.getAttribute('d')).not.toBe(initial);
  // Supply at least the minimum 250 ms of synthetic speech.
  await page.waitForTimeout(300);
  await stop.click();
  await expect(
    page.getByRole('status').filter({ hasText: 'Transcribing' }),
  ).toBeAttached();
  expect(await measure()).toEqual(line);
  expect(await edges()).toEqual(preparing);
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
}
