import path from 'node:path';

import { expect, type Page, test } from '@playwright/test';

// Dialog and AlertDialog share this stylesheet. Both center with left/top
// 50% and Tailwind's individual translate property. jsdom cannot sample
// those keyframes.
const motionStylesheetPath = path.resolve(
  __dirname,
  '../src/components/ui/ModalMotion.module.css',
);

const PANEL_DOCUMENT = `<!doctype html>
<html>
  <head><meta charset="utf-8"></head>
  <body>
    <div
      id="dialog-panel"
      role="dialog"
      aria-label="Dialog"
      class="panel"
      style="position:fixed;left:50%;top:50%;width:320px;height:200px;translate:-50% -50%;background:#fff"
    ></div>
    <div
      id="alert-dialog-panel"
      role="alertdialog"
      aria-label="Alert"
      class="panel"
      style="position:fixed;left:50%;top:50%;width:320px;height:200px;translate:-50% -50%;background:#fff"
    ></div>
  </body>
</html>`;

type KeyframeSample = {
  centerX: number;
  centerY: number;
  width: number;
  height: number;
  opacity: number;
};

type PanelTrace = {
  viewportCenterX: number;
  viewportCenterY: number;
  resting: KeyframeSample;
  open: KeyframeSample[];
  close: KeyframeSample[];
};

const CENTER_TOLERANCE_PX = 1;

const mountPanels = async (
  page: Page,
  reducedMotion: 'no-preference' | 'reduce',
) => {
  await page.emulateMedia({ reducedMotion });
  await page.setContent(PANEL_DOCUMENT);
  await page.addStyleTag({ path: motionStylesheetPath });
};

const tracePanel = (page: Page, role: 'dialog' | 'alertdialog') =>
  page.evaluate(async panelRole => {
    const panel = document.querySelector<HTMLElement>(`[role="${panelRole}"]`);
    if (!panel) {
      throw new Error(`Missing ${panelRole} panel`);
    }

    const measure = (): KeyframeSample => {
      const rect = panel.getBoundingClientRect();
      return {
        centerX: rect.left + rect.width / 2,
        centerY: rect.top + rect.height / 2,
        width: rect.width,
        height: rect.height,
        opacity: Number(getComputedStyle(panel).opacity),
      };
    };

    const seek = (animationName: string) => {
      panel.setAttribute(
        'data-state',
        animationName === 'panel-enter' ? 'open' : 'closed',
      );
      const appliedName = getComputedStyle(panel).animationName;
      if (appliedName !== animationName) {
        throw new Error(
          `Expected ${animationName} on ${panelRole}, got ${appliedName}`,
        );
      }
      const animation = panel
        .getAnimations()
        .find(
          (item): item is CSSAnimation =>
            item instanceof CSSAnimation &&
            item.animationName === animationName,
        );
      if (!animation?.effect) {
        throw new Error(`Missing ${animationName} animation on ${panelRole}`);
      }
      animation.pause();
      const duration = animation.effect.getComputedTiming().duration;
      if (typeof duration !== 'number' || duration <= 0) {
        throw new Error(
          `Unexpected ${animationName} duration: ${String(duration)}`,
        );
      }
      return [0, 0.25, 0.5, 0.75, 1].map(fraction => {
        animation.currentTime = duration * fraction;
        return measure();
      });
    };

    panel.removeAttribute('data-state');
    const resting = measure();
    const open = seek('panel-enter');
    const close = seek('panel-exit');

    return {
      viewportCenterX: window.innerWidth / 2,
      viewportCenterY: window.innerHeight / 2,
      resting,
      open,
      close,
    } satisfies PanelTrace;
  }, role);

const expectCentered = (sample: KeyframeSample, trace: PanelTrace) => {
  expect(Math.abs(sample.centerX - trace.viewportCenterX)).toBeLessThanOrEqual(
    CENTER_TOLERANCE_PX,
  );
  expect(Math.abs(sample.centerY - trace.viewportCenterY)).toBeLessThanOrEqual(
    CENTER_TOLERANCE_PX,
  );
  expect(Math.abs(sample.centerX - trace.resting.centerX)).toBeLessThanOrEqual(
    CENTER_TOLERANCE_PX,
  );
  expect(Math.abs(sample.centerY - trace.resting.centerY)).toBeLessThanOrEqual(
    CENTER_TOLERANCE_PX,
  );
};

const expectTransitionRan = (samples: KeyframeSample[], scales: boolean) => {
  expect(samples[0]?.opacity).toBeLessThan(0.05);
  expect(samples[samples.length - 1]?.opacity ?? 1).toBeGreaterThan(0.95);
  const widths = samples.map(sample => sample.width);
  const widthDelta = Math.max(...widths) - Math.min(...widths);
  if (scales) {
    expect(widthDelta).toBeGreaterThan(4);
    return;
  }
  expect(widthDelta).toBeLessThan(CENTER_TOLERANCE_PX);
};

const expectPanelsStayCentered = async (page: Page, scales: boolean) => {
  for (const role of ['dialog', 'alertdialog'] as const) {
    const trace = await tracePanel(page, role);
    expectCentered(trace.resting, trace);
    for (const sample of [...trace.open, ...trace.close]) {
      expectCentered(sample, trace);
    }
    expectTransitionRan(trace.open, scales);
    expect(trace.close[0]?.opacity).toBeGreaterThan(0.95);
    expect(trace.close[trace.close.length - 1]?.opacity).toBeLessThan(0.05);
    const closeWidths = trace.close.map(sample => sample.width);
    const closeWidthDelta = Math.max(...closeWidths) - Math.min(...closeWidths);
    if (scales) {
      expect(closeWidthDelta).toBeGreaterThan(4);
    } else {
      expect(closeWidthDelta).toBeLessThan(CENTER_TOLERANCE_PX);
    }
  }
};

test.use({ viewport: { width: 1280, height: 800 } });

test('dialog and alert dialog panels stay centered during open and close', async ({
  page,
}) => {
  await mountPanels(page, 'no-preference');
  await expectPanelsStayCentered(page, true);
});

test('dialog and alert dialog panels stay centered with reduced motion', async ({
  page,
}) => {
  await mountPanels(page, 'reduce');
  await expectPanelsStayCentered(page, false);
});
