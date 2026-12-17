import { expect, test } from '@playwright/test';
import { compile } from 'sass';
import sharp from 'sharp';

const css = compile(
  'src/components/live-follow-up/LiveVoiceFollowUpControls.module.scss',
).css;

for (const width of [390, 1200]) {
  test(`voice ring stays centered and clear of the end button at ${width}px`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height: 800 });
    await page.setContent(`
      <style>
        button { --primary: #0f63ee; border: 0; padding: 0; background: none; }
        * { box-sizing: border-box; }
        main.composer { width: 260px; border-color: white; box-shadow: none; }
      </style>
      <main class="composer">
        <textarea class="draft" rows="1"></textarea>
        <button class="action voiceActive"></button>
      </main>
    `);
    await page.addStyleTag({ content: css });

    const frame = page.getByRole('main');
    const button = page.getByRole('button');
    const bounds = (await frame.boundingBox())!;
    const box = (await button.boundingBox())!;
    const centerX = box.x - bounds.x + box.width / 2;
    const centerY = box.y - bounds.y + box.height / 2;

    const measure = (level: number, silence: number) =>
      button.evaluate(
        (element, values) => {
          element.style.setProperty('--voice-level', String(values.level));
          element.style.setProperty('--voice-silence', String(values.silence));
          const style = getComputedStyle(element, '::after');
          const scale = new DOMMatrix(style.transform).a;
          const diameter =
            (element.getBoundingClientRect().width -
              2 * parseFloat(style.left)) *
            scale;
          return { diameter, opacity: Number(style.opacity) };
        },
        { level, silence },
      );

    const quietSpeech = await measure(0.05, 0);
    const loudSpeech = await measure(1, 0);
    const rest = await measure(0, 1);
    const inhale = await measure(0.32, 1);
    const disc = await button.evaluate(element => {
      const style = getComputedStyle(element, '::before');
      return element.getBoundingClientRect().width - 2 * parseFloat(style.left);
    });
    expect(box.width).toBe(32);
    expect(bounds.height).toBe(34);
    expect(disc).toBe(20);
    expect(rest.diameter).toBeCloseTo(28.16);
    expect(loudSpeech.diameter).toBeCloseTo(32);
    expect(rest.diameter).toBeCloseTo(quietSpeech.diameter);
    expect(inhale.diameter - rest.diameter).toBeGreaterThan(1.5);
    expect(inhale.diameter).toBeLessThan(loudSpeech.diameter);
    expect(inhale.opacity).toBeLessThan(loudSpeech.opacity);

    for (const [level, silence] of [
      [0, 0],
      [0.15, 0],
      [0.5, 0],
      [1, 0],
      [0, 1],
      [0.16, 1],
      [0.32, 1],
    ]) {
      await measure(level, silence);
      // Fractional insets can be symmetric in CSS but snap off-center at paint.
      const image = sharp(await frame.screenshot());
      // Even at minimum size, leave two fully clear pixels beside the button.
      const gap = await image
        .clone()
        .extract({
          left: centerX + disc / 2,
          top: centerY,
          width: 2,
          height: 1,
        })
        .raw()
        .toBuffer();
      expect(Math.min(...gap), `gap at level ${level}`).toBeGreaterThan(250);
      const { info } = await image
        .trim({ threshold: 15 })
        .toBuffer({ resolveWithObject: true });
      expect(info.width).toBeGreaterThan(disc);
      expect(info.height).toBeGreaterThan(disc);
      expect(info.height).toBeLessThan(bounds.height);
      expect(
        -info.trimOffsetLeft! + info.width / 2,
        `x at level ${level}`,
      ).toBe(centerX);
      expect(
        -info.trimOffsetTop! + info.height / 2,
        `y at level ${level}`,
      ).toBe(centerY);
    }
  });
}
