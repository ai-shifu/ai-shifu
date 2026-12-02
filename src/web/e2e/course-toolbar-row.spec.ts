import fs from 'node:fs';
import path from 'node:path';

import { expect, type Page, test } from '@playwright/test';
import postcss from 'postcss';
import tailwindcss from '@tailwindcss/postcss';
import { twMerge } from 'tailwind-merge';

const LOCALES = JSON.parse(
  fs.readFileSync(path.resolve(__dirname, '../../i18n/locales.json'), 'utf8'),
) as {
  locales: Record<string, { rtl?: boolean }>;
};

const VIEW_CASES = [
  { viewport: 320, locale: 'fr-FR' },
  { viewport: 320, locale: 'en-US' },
  { viewport: 320, locale: 'ar-SA' },
  { viewport: 320, locale: 'ur-PK' },
  { viewport: 320, locale: 'th-TH' },
  { viewport: 320, locale: 'de-DE' },
  { viewport: 320, locale: 'es-ES' },
  { viewport: 320, locale: 'zh-CN' },
  { viewport: 390, locale: 'fr-FR' },
  { viewport: 390, locale: 'ar-SA' },
  { viewport: 460, locale: 'en-US' },
  { viewport: 460, locale: 'ar-SA' },
  { viewport: 640, locale: 'en-US' },
  { viewport: 1280, locale: 'en-US' },
] as const;

type CourseLabels = {
  title: string;
  active: string;
  archive: string;
  create: string;
};

type ToolbarMarkup = {
  columnClassName: string;
  pageColumnClassName: string;
  containerClassName: string;
  toolbarClassName: string;
  outerActionsClassName: string;
  innerActionsClassName: string;
  listClassName: string;
  triggerClassName: string;
  buttonClassName: string;
  compactQuery: string;
  foldedRailClassName: string;
  expandedRailClassName: string;
};

type ControlBox = {
  left: number;
  right: number;
  center: number;
  width: number;
  overflow: number;
  textLeft: number;
  textRight: number;
  textWidth: number;
  clipLeft: number;
  clipRight: number;
};

type ToolbarMetrics = {
  dir: string;
  containerWidth: number;
  toolbarOverflow: number;
  active: ControlBox;
  archive: ControlBox;
  create: ControlBox;
  tabsLeft: number;
  tabsRight: number;
  activeText: string;
  archiveText: string;
  createText: string;
};

let productionCss = '';

const readJsonLabel = (filePath: string, key: string) => {
  const value = JSON.parse(fs.readFileSync(filePath, 'utf8'))[key];
  if (typeof value !== 'string' || value.trim().length === 0) {
    throw new Error(`Missing course label ${key} in ${filePath}`);
  }
  return value;
};

const readCourseLabels = (locale: string): CourseLabels => {
  const localeDir = path.resolve(__dirname, '../../i18n', locale);
  return {
    title: readJsonLabel(path.join(localeDir, 'common/core.json'), 'shifu'),
    active: readJsonLabel(
      path.join(localeDir, 'modules/shifu-setting.json'),
      'activeCourses',
    ),
    archive: readJsonLabel(
      path.join(localeDir, 'modules/shifu-setting.json'),
      'archivedCourses',
    ),
    create: readJsonLabel(
      path.join(localeDir, 'common/core.json'),
      'createBlankShifu',
    ),
  };
};

const quoted = (source: string, pattern: RegExp, label: string) => {
  const value = source.match(pattern)?.[1];
  if (!value) {
    throw new Error(`Course toolbar markup is missing ${label}`);
  }
  return value;
};

const readCourseToolbarMarkup = (): ToolbarMarkup => {
  const pageSource = fs.readFileSync(
    path.resolve(__dirname, '../src/app/admin/page.tsx'),
    'utf8',
  );
  const layoutSource = fs.readFileSync(
    path.resolve(__dirname, '../src/app/admin/layout.tsx'),
    'utf8',
  );
  const buttonSource = fs.readFileSync(
    path.resolve(__dirname, '../src/components/ui/Button.tsx'),
    'utf8',
  );
  const tabsSource = fs.readFileSync(
    path.resolve(__dirname, '../src/components/ui/Tabs.tsx'),
    'utf8',
  );

  const wrappedToolbar = pageSource.match(
    /<div className='([^']*@container[^']*)'>\s*<div className='([^']+)'>\s*<Tabs\b/,
  );
  const directToolbar = pageSource.match(/<div className='([^']+)'>\s*<Tabs\b/);
  const actionClasses = pageSource.match(
    /<div className='([^']+)'>\s*<div className='([^']+)'>\s*<Button\b/,
  );
  const buttonTag = pageSource.match(
    /<Button\b([\s\S]*?)>\s*\{t\('common\.core\.createBlankShifu'\)\}/,
  );
  const buttonExtra = buttonTag?.[1].match(/className='([^']*)'/)?.[1] ?? '';
  const buttonBase = quoted(buttonSource, /cva\(\s*'([^']+)'/, 'button base');
  const buttonVariant = quoted(
    buttonSource,
    /variant:\s*\{[\s\S]*?default:\s*'([^']+)'/,
    'button variant',
  );
  const buttonSize = quoted(buttonSource, /sm:\s*'([^']+)'/, 'button size');
  const tabsListBase = quoted(
    tabsSource,
    /TabsPrimitive\.List[\s\S]*?cn\(\s*'([^']+)'/,
    'tabs list base',
  );
  const tabsTriggerBase = quoted(
    tabsSource,
    /TabsPrimitive\.Trigger[\s\S]*?cn\(\s*'([^']+)'/,
    'tabs trigger base',
  );

  if (
    !directToolbar ||
    !actionClasses ||
    !buttonTag ||
    !layoutSource.includes("'w-[280px]'") ||
    !layoutSource.includes("'w-12 border-e'") ||
    !layoutSource.includes("matchMedia('(width < 640px)')") ||
    !pageSource.includes("size='sm'")
  ) {
    throw new Error(
      'Course toolbar markup no longer matches the narrow-row regression',
    );
  }

  return {
    columnClassName: quoted(
      layoutSource,
      /data-testid='admin-layout-content'[\s\S]*?<div className='([^']+)'>/,
      'content column',
    ),
    pageColumnClassName: quoted(
      pageSource,
      /<div className='([^']*overflow-hidden[^']*)'>\s*<AdminTitle\b/,
      'course column',
    ),
    containerClassName: wrappedToolbar?.[1] ?? '',
    toolbarClassName: wrappedToolbar?.[2] ?? directToolbar[1],
    outerActionsClassName: actionClasses[1],
    innerActionsClassName: actionClasses[2],
    listClassName: twMerge(
      tabsListBase,
      quoted(
        pageSource,
        /const COURSE_TABS_LIST_CLASS =\s*'([^']*)'/,
        'tabs list class',
      ),
    ),
    triggerClassName: twMerge(
      tabsTriggerBase,
      quoted(
        pageSource,
        /const COURSE_TABS_TRIGGER_CLASS =\s*'([^']*)'/,
        'tabs trigger class',
      ),
    ),
    buttonClassName: twMerge(
      buttonBase,
      buttonVariant,
      buttonSize,
      buttonExtra,
    ),
    compactQuery: '(width < 640px)',
    foldedRailClassName: 'relative shrink-0 bg-stone-50 w-12 border-e',
    expandedRailClassName: 'relative shrink-0 bg-stone-50 w-[280px]',
  };
};

const escapeHtml = (value: string) =>
  value.replace(
    /[&<>"']/g,
    char =>
      ({
        '&': '&amp;',
        '<': '&lt;',
        '>': '&gt;',
        '"': '&quot;',
        "'": '&#39;',
      })[char] ?? char,
  );

const courseDocument = (
  markup: ToolbarMarkup,
  labels: CourseLabels,
  direction: 'ltr' | 'rtl',
) => {
  const container = markup.containerClassName
    ? `<div id="course-container" class="${markup.containerClassName}">`
    : '';
  const containerClose = markup.containerClassName ? '</div>' : '';

  return `<!doctype html>
<html dir="${direction}" lang="${direction === 'rtl' ? 'ar' : 'en'}">
  <head>
    <meta charset="utf-8" />
    <style>${productionCss}</style>
  </head>
  <body class="admin-mode">
    <div class="flex h-dvh overflow-hidden bg-stone-50">
      <aside id="course-rail"></aside>
      <div class="min-w-0 flex-1 overflow-y-auto overflow-x-hidden bg-background">
        <div class="${markup.columnClassName}">
          <div class="h-full p-0">
            <div class="${markup.pageColumnClassName}">
              <div class="shrink-0">
                <div class="py-6 pl-0 pr-0">
                  <h1 style="font-size:var(--heading-md-font-size, 30px);font-weight:700;line-height:36px">${escapeHtml(labels.title)}</h1>
                </div>
              </div>
              ${container}
              <div id="course-toolbar" class="${markup.toolbarClassName}">
                <div>
                  <div id="course-tabs" role="tablist" class="${markup.listClassName}">
                    <button id="active-tab" class="${markup.triggerClassName}" type="button" role="tab" data-state="active" aria-selected="true">${escapeHtml(labels.active)}</button>
                    <button id="archive-tab" class="${markup.triggerClassName}" type="button" role="tab" data-state="inactive">${escapeHtml(labels.archive)}</button>
                  </div>
                </div>
                <div class="${markup.outerActionsClassName}">
                  <div class="${markup.innerActionsClassName}">
                    <button id="create-course" type="button" class="${markup.buttonClassName}">${escapeHtml(labels.create)}</button>
                  </div>
                </div>
              </div>
              ${containerClose}
            </div>
          </div>
        </div>
      </div>
    </div>
  </body>
</html>`;
};

const readToolbarMetrics = (page: Page) =>
  page.evaluate(() => {
    const required = (id: string) => {
      const element = document.getElementById(id);
      if (!element) {
        throw new Error(`Course toolbar fixture is missing #${id}`);
      }
      return element;
    };
    const clipX = (element: HTMLElement) => {
      let left = Number.NEGATIVE_INFINITY;
      let right = Number.POSITIVE_INFINITY;
      let node = element.parentElement;
      while (node && node !== document.documentElement) {
        const overflowX = getComputedStyle(node).overflowX;
        if (
          overflowX === 'hidden' ||
          overflowX === 'clip' ||
          overflowX === 'auto' ||
          overflowX === 'scroll'
        ) {
          const rect = node.getBoundingClientRect();
          left = Math.max(left, rect.left);
          right = Math.min(right, rect.right);
        }
        node = node.parentElement;
      }
      return { left, right };
    };
    const control = (element: HTMLElement): ControlBox => {
      const rect = element.getBoundingClientRect();
      const range = document.createRange();
      range.selectNodeContents(element);
      const text = range.getBoundingClientRect();
      const clip = clipX(element);
      return {
        left: rect.left,
        right: rect.right,
        center: rect.top + rect.height / 2,
        width: rect.width,
        overflow: element.scrollWidth - element.clientWidth,
        textLeft: text.left,
        textRight: text.right,
        textWidth: text.width,
        clipLeft: clip.left,
        clipRight: clip.right,
      };
    };

    const toolbar = required('course-toolbar');
    const tabs = required('course-tabs');
    const container = document.getElementById('course-container') ?? toolbar;
    const tabsRect = tabs.getBoundingClientRect();
    return {
      dir: document.documentElement.dir,
      containerWidth: container.clientWidth,
      toolbarOverflow: toolbar.scrollWidth - toolbar.clientWidth,
      active: control(required('active-tab')),
      archive: control(required('archive-tab')),
      create: control(required('create-course')),
      tabsLeft: tabsRect.left,
      tabsRight: tabsRect.right,
      activeText: required('active-tab').textContent ?? '',
      archiveText: required('archive-tab').textContent ?? '',
      createText: required('create-course').textContent ?? '',
    };
  });

const expectOnOneRow = (metrics: ToolbarMetrics, detail: string) => {
  const centers = [
    metrics.active.center,
    metrics.archive.center,
    metrics.create.center,
  ];
  const spread = Math.max(...centers) - Math.min(...centers);
  expect(spread, detail).toBeGreaterThanOrEqual(0);
  expect(spread, detail).toBeLessThanOrEqual(1);
};

const expectInsideClip = (
  control: ControlBox,
  detail: string,
  minWidth: number,
) => {
  expect(control.textWidth, detail).toBeGreaterThan(8);
  expect(control.textLeft, detail).toBeGreaterThanOrEqual(control.clipLeft - 1);
  expect(control.textRight, detail).toBeLessThanOrEqual(control.clipRight + 1);
  expect(control.left, detail).toBeGreaterThanOrEqual(control.clipLeft - 1);
  expect(control.right, detail).toBeLessThanOrEqual(control.clipRight + 1);
  expect(control.overflow, detail).toBeGreaterThanOrEqual(0);
  expect(control.overflow, detail).toBeLessThanOrEqual(1);
  expect(control.width, detail).toBeGreaterThanOrEqual(minWidth);
};

const expectToolbar = (
  metrics: ToolbarMetrics,
  labels: CourseLabels,
  direction: 'ltr' | 'rtl',
  detail: string,
) => {
  expect(metrics.dir, detail).toBe(direction);
  expect(metrics.activeText, detail).toBe(labels.active);
  expect(metrics.archiveText, detail).toBe(labels.archive);
  expect(metrics.createText, detail).toBe(labels.create);
  expectOnOneRow(metrics, detail);
  expect(metrics.toolbarOverflow, detail).toBeGreaterThanOrEqual(0);
  expect(metrics.toolbarOverflow, detail).toBeLessThanOrEqual(1);

  const minTabWidth = metrics.containerWidth >= 360 ? 100 : 0;
  expectInsideClip(metrics.active, detail, minTabWidth);
  expectInsideClip(metrics.archive, detail, minTabWidth);
  expectInsideClip(metrics.create, detail, 0);
  if (minTabWidth === 0) {
    expect(metrics.active.width, detail).toBeLessThan(100);
    expect(metrics.archive.width, detail).toBeLessThan(100);
  }

  if (direction === 'rtl') {
    expect(metrics.active.left, detail).toBeGreaterThan(metrics.archive.left);
    expect(metrics.create.right, detail).toBeLessThanOrEqual(
      metrics.tabsLeft + 1,
    );
  } else {
    expect(metrics.active.left, detail).toBeLessThan(metrics.archive.left);
    expect(metrics.create.left, detail).toBeGreaterThanOrEqual(
      metrics.tabsRight - 1,
    );
  }
};

test.beforeAll(async () => {
  const from = path.resolve(__dirname, '../src/app/globals.css');
  const result = await postcss([tailwindcss()]).process(
    fs.readFileSync(from, 'utf8'),
    { from },
  );
  productionCss = result.css;
  if (
    !productionCss.includes('container-type:inline-size') &&
    !productionCss.includes('container-type: inline-size')
  ) {
    throw new Error(
      'Production stylesheet is missing the container-query rule',
    );
  }
});

test('keeps Active, Archive, and Create Course fully visible on one row', async ({
  page,
}) => {
  const markup = readCourseToolbarMarkup();
  expect(markup.compactQuery).toBe('(width < 640px)');
  const screenshotDir = process.env.COURSE_TOOLBAR_SCREENSHOT_DIR;

  for (const courseCase of VIEW_CASES) {
    const labels = readCourseLabels(courseCase.locale);
    const direction = LOCALES.locales[courseCase.locale]?.rtl ? 'rtl' : 'ltr';
    await page.setViewportSize({ width: courseCase.viewport, height: 900 });
    await page.setContent(courseDocument(markup, labels, direction), {
      waitUntil: 'load',
    });
    const compact = courseCase.viewport < 640;
    await page.evaluate(folded => {
      const rail = document.getElementById('course-rail');
      if (!rail) {
        throw new Error('Course rail is missing');
      }
      rail.className = folded
        ? 'relative shrink-0 bg-stone-50 w-12 border-e'
        : 'relative shrink-0 bg-stone-50 w-[280px]';
    }, compact);
    if (screenshotDir) {
      await page.screenshot({
        path: path.join(
          screenshotDir,
          `${courseCase.locale}-${courseCase.viewport}.png`,
        ),
        clip: { x: 0, y: 0, width: courseCase.viewport, height: 220 },
      });
    }

    const metrics = await readToolbarMetrics(page);
    expectToolbar(
      metrics,
      labels,
      direction,
      `${courseCase.locale} at ${courseCase.viewport}px ${JSON.stringify(metrics)}`,
    );
  }
});
