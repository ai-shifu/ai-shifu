import fs from 'node:fs';
import path from 'node:path';

import { expect, type Page, test } from '@playwright/test';

// jsdom does not measure wrapping, so this mounts the course toolbar with the
// classes from the admin page inside the narrow admin column and checks the
// real line boxes.
const NARROW_CASES = [
  { viewport: 460, locale: 'en-US', minTabWidth: 100 },
  { viewport: 460, locale: 'ar-SA', minTabWidth: 100 },
  { viewport: 640, locale: 'en-US', minTabWidth: 0 },
  { viewport: 390, locale: 'ar-SA', minTabWidth: 0 },
] as const;

const LAYOUT_UTILITY = new Map<string, string>([
  ['mb-8', 'margin-bottom:2rem'],
  ['mx-auto', 'margin-left:auto;margin-right:auto'],
  ['box-border', 'box-sizing:border-box'],
  ['flex', 'display:flex'],
  ['inline-flex', 'display:inline-flex'],
  ['flex-1', 'flex:1 1 0%'],
  ['flex-col', 'flex-direction:column'],
  ['flex-row', 'flex-direction:row'],
  ['flex-nowrap', 'flex-wrap:nowrap'],
  ['shrink-0', 'flex-shrink:0'],
  ['items-center', 'align-items:center'],
  ['justify-between', 'justify-content:space-between'],
  ['justify-end', 'justify-content:flex-end'],
  ['justify-center', 'justify-content:center'],
  ['gap-2', 'gap:0.5rem'],
  ['gap-3', 'gap:0.75rem'],
  ['gap-4', 'gap:1rem'],
  ['h-auto', 'height:auto'],
  ['h-9', 'height:2.25rem'],
  ['h-full', 'height:100%'],
  ['min-h-0', 'min-height:0'],
  ['min-w-0', 'min-width:0'],
  ['min-w-[100px]', 'min-width:100px'],
  ['w-12', 'width:3rem'],
  ['w-[280px]', 'width:280px'],
  ['max-w-6xl', 'max-width:72rem'],
  ['px-3', 'padding-left:0.75rem;padding-right:0.75rem'],
  ['px-6', 'padding-left:1.5rem;padding-right:1.5rem'],
  ['py-[22px]', 'padding-top:22px;padding-bottom:22px'],
  ['p-[3px]', 'padding:3px'],
  ['whitespace-nowrap', 'white-space:nowrap'],
  ['text-sm', 'font-size:14px;line-height:20px'],
  ['font-medium', 'font-weight:500'],
  ['overflow-x-hidden', 'overflow-x:hidden'],
  ['overflow-y-auto', 'overflow-y:auto'],
]);

const BREAKPOINT = { sm: '640px', lg: '1024px' } as const;

type ToolbarClasses = {
  columnClassName: string;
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

type CourseLabels = {
  title: string;
  active: string;
  archive: string;
  create: string;
};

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

const readCourseToolbarClasses = (): ToolbarClasses => {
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

  const toolbarClassName = pageSource.match(
    /<div className='([^']+)'>\s*<Tabs\b/,
  )?.[1];
  const actionClasses = pageSource.match(
    /<div className='([^']+)'>\s*<div className='([^']+)'>\s*<Button\b/,
  );
  const listClassName = pageSource.match(
    /const COURSE_TABS_LIST_CLASS =\s*'([^']*)'/,
  )?.[1];
  const triggerClassName = pageSource.match(
    /const COURSE_TABS_TRIGGER_CLASS =\s*'([^']*)'/,
  )?.[1];
  const columnClassName = layoutSource.match(
    /data-testid='admin-layout-content'[\s\S]*?<div className='([^']+)'>/,
  )?.[1];
  const compactQuery = layoutSource.match(/matchMedia\('([^']+)'\)/)?.[1];
  const buttonSizeClassName = buttonSource.match(/sm:\s*'([^']+)'/)?.[1];
  const buttonBaseClassName = buttonSource.match(/cva\(\s*'([^']+)'/)?.[1];

  if (
    !toolbarClassName ||
    !actionClasses ||
    !listClassName ||
    !triggerClassName ||
    !columnClassName ||
    !compactQuery ||
    !buttonSizeClassName ||
    !buttonBaseClassName ||
    !layoutSource.includes("'w-[280px]'") ||
    !layoutSource.includes("'w-12 border-e'") ||
    !pageSource.includes("size='sm'")
  ) {
    throw new Error(
      'Course toolbar markup no longer matches the narrow-row regression',
    );
  }

  return {
    columnClassName,
    toolbarClassName,
    outerActionsClassName: actionClasses[1],
    innerActionsClassName: actionClasses[2],
    listClassName,
    triggerClassName,
    buttonClassName: `${buttonBaseClassName} ${buttonSizeClassName}`,
    compactQuery,
    foldedRailClassName: 'w-12',
    expandedRailClassName: 'w-[280px]',
  };
};

const declarationFor = (token: string) => {
  const responsive = token.match(/^(sm|lg):(.+)$/);
  const utility = responsive?.[2] ?? token;
  const declaration = LAYOUT_UTILITY.get(utility);
  if (!declaration) {
    return null;
  }
  return responsive
    ? { breakpoint: responsive[1] as keyof typeof BREAKPOINT, declaration }
    : { breakpoint: null, declaration };
};

const rulesFor = (selector: string, className: string) => {
  const base: string[] = [];
  const media = new Map<string, string[]>();
  const containers: string[] = [];
  for (const token of className.split(/\s+/).filter(Boolean)) {
    if (token === '@container') {
      base.push('container-type:inline-size');
      continue;
    }
    const containerMin = token.match(/^@min-\[(\d+)px\]:(.+)$/);
    if (containerMin) {
      const declaration = LAYOUT_UTILITY.get(containerMin[2]);
      if (!declaration) {
        throw new Error(`Unmapped course toolbar utility: ${token}`);
      }
      containers.push(
        `@container (width >= ${containerMin[1]}px){${selector}{${declaration}}}`,
      );
      continue;
    }
    if (
      token.startsWith('rounded') ||
      token.startsWith('bg-') ||
      token.startsWith('text-primary') ||
      token.startsWith('hover:') ||
      token.startsWith('focus') ||
      token.startsWith('disabled:') ||
      token.startsWith('ring-') ||
      token.startsWith('transition') ||
      token.startsWith('cursor-') ||
      token.startsWith('border') ||
      token.startsWith('shadow') ||
      token.startsWith('data-') ||
      token.startsWith('[&') ||
      token.startsWith('font-[') ||
      token.startsWith('leading-[') ||
      token.startsWith('text-[') ||
      token.startsWith('px-[') ||
      token.startsWith('py-[') ||
      token.startsWith('gap-[') ||
      token.startsWith('border-[')
    ) {
      continue;
    }
    const resolved = declarationFor(token);
    if (!resolved) {
      throw new Error(`Unmapped course toolbar utility: ${token}`);
    }
    if (resolved.breakpoint) {
      const rules = media.get(resolved.breakpoint) ?? [];
      rules.push(resolved.declaration);
      media.set(resolved.breakpoint, rules);
    } else {
      base.push(resolved.declaration);
    }
  }

  const css = [`${selector}{${base.join(';')}}`, ...containers];
  for (const [breakpoint, rules] of media) {
    css.push(
      `@media (min-width:${BREAKPOINT[breakpoint as keyof typeof BREAKPOINT]}){${selector}{${rules.join(';')}}}`,
    );
  }
  return css.join('\n');
};

const fallbackPx = (className: string, marker: string) => {
  const start = className.indexOf(marker);
  const matched = start >= 0 ? className.slice(start).match(/(\d+)px/) : null;
  if (!matched) {
    throw new Error(`Course control is missing ${marker} fallback px`);
  }
  return matched[1];
};

const courseDocument = (classes: ToolbarClasses, labels: CourseLabels) => {
  const tabPaddingX = fallbackPx(classes.triggerClassName, 'px-[');
  const tabPaddingY = fallbackPx(classes.triggerClassName, 'py-[');
  const tabFontSize = fallbackPx(classes.triggerClassName, 'text-[length:');
  const tabLineHeight = fallbackPx(classes.triggerClassName, 'leading-[');
  const listPadding = fallbackPx(classes.listClassName, 'p-[');
  const selectors = {
    column: '#course-column',
    toolbar: '#course-toolbar',
    outer: '#course-actions',
    inner: '#course-actions-inner',
    list: '#course-tabs',
    tab: '.course-tab',
    button: '#create-course',
    railFolded: '#course-rail.folded',
    railExpanded: '#course-rail.expanded',
    scroller: '#course-scroller',
  };

  return `<!doctype html>
<html>
  <head>
    <meta charset="utf-8" />
    <style>
      * { box-sizing: border-box; }
      body { margin: 0; font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Oxygen, Ubuntu, Cantarell, "Fira Sans", "Droid Sans", "Open Sans", "Helvetica Neue", sans-serif; }
      #course-shell { display: flex; height: 100vh; overflow: hidden; background: #fafaf9; }
      ${rulesFor(selectors.scroller, 'min-w-0 flex-1 overflow-y-auto overflow-x-hidden')}
      #course-scroller { background: #fff; }
      ${rulesFor(selectors.column, classes.columnClassName)}
      ${rulesFor(selectors.toolbar, classes.toolbarClassName)}
      ${rulesFor(selectors.outer, classes.outerActionsClassName)}
      ${rulesFor(selectors.inner, classes.innerActionsClassName)}
      ${rulesFor(selectors.list, `inline-flex items-center ${classes.listClassName}`)}
      ${rulesFor(selectors.tab, `inline-flex items-center justify-center whitespace-nowrap ${classes.triggerClassName}`)}
      ${rulesFor(selectors.button, classes.buttonClassName)}
      ${rulesFor(selectors.railFolded, classes.foldedRailClassName)}
      ${rulesFor(selectors.railExpanded, classes.expandedRailClassName)}
      #course-rail { flex: none; border-right: 1px solid #e7e5e4; background: #fafaf9; }
      #course-title { margin: 24px 0; font-size: 30px; font-weight: 700; line-height: 36px; }
      #course-tabs { border-radius: 10px; background: #f5f5f5; }
      .course-tab {
        border: 1px solid transparent;
        border-radius: 8px;
        padding: ${tabPaddingY}px ${tabPaddingX}px;
        font-size: ${tabFontSize}px;
        font-weight: 500;
        line-height: ${tabLineHeight}px;
        background: transparent;
      }
      .course-tab[aria-selected='true'] { background: #fff; box-shadow: 0 1px 2px rgba(0,0,0,.1); }
      #create-course { border: 0; border-radius: 6px; background: #0f63ee; color: #fff; }
      #course-list { display: grid; gap: 16px; }
      .course-card { height: 118px; border: 1px solid #e5e5e5; border-radius: 14px; padding: 16px; }
      #course-tabs { padding: ${listPadding}px; }
    </style>
  </head>
  <body>
    <div id="course-shell">
      <div id="course-rail"></div>
      <div id="course-scroller">
        <div id="course-column">
          <h1 id="course-title">${labels.title}</h1>
          <div id="course-toolbar">
            <div>
              <div id="course-tabs" role="tablist">
                <button id="active-tab" class="course-tab" type="button" role="tab" aria-selected="true">${labels.active}</button>
                <button id="archive-tab" class="course-tab" type="button" role="tab">${labels.archive}</button>
              </div>
            </div>
            <div id="course-actions">
              <div id="course-actions-inner">
                <button id="create-course" type="button">${labels.create}</button>
              </div>
            </div>
          </div>
          <div id="course-list">
            <article class="course-card">Algebra</article>
            <article class="course-card">Advanced Algebra and Number Theory</article>
          </div>
        </div>
      </div>
    </div>
  </body>
</html>`;
};

const readToolbarMetrics = (page: Page) =>
  page.evaluate(() => {
    const toolbar = document.getElementById('course-toolbar');
    const tabs = document.getElementById('course-tabs');
    const button = document.getElementById('create-course');
    const active = document.getElementById('active-tab');
    const archive = document.getElementById('archive-tab');
    if (!toolbar || !tabs || !button || !active || !archive) {
      throw new Error('Course toolbar fixture is missing a measured element');
    }

    const toolbarRect = toolbar.getBoundingClientRect();
    const tabsRect = tabs.getBoundingClientRect();
    const buttonRect = button.getBoundingClientRect();
    const activeRect = active.getBoundingClientRect();
    const archiveRect = archive.getBoundingClientRect();
    const overlap =
      Math.min(tabsRect.bottom, buttonRect.bottom) -
      Math.max(tabsRect.top, buttonRect.top);

    return {
      sameLine:
        overlap > 0 &&
        overlap >= Math.min(tabsRect.height, buttonRect.height) - 1,
      separated:
        buttonRect.left >= tabsRect.right - 1 ||
        tabsRect.left >= buttonRect.right - 1,
      toolbarLeft: toolbarRect.left,
      toolbarRight: toolbarRect.right,
      toolbarClientWidth: toolbar.clientWidth,
      toolbarScrollWidth: toolbar.scrollWidth,
      tabsLeft: tabsRect.left,
      tabsRight: tabsRect.right,
      tabsWidth: tabsRect.width,
      buttonLeft: buttonRect.left,
      buttonRight: buttonRect.right,
      buttonWidth: buttonRect.width,
      buttonClientWidth: button.clientWidth,
      buttonScrollWidth: button.scrollWidth,
      activeWidth: activeRect.width,
      activeClientWidth: active.clientWidth,
      activeScrollWidth: active.scrollWidth,
      archiveWidth: archiveRect.width,
      archiveClientWidth: archive.clientWidth,
      archiveScrollWidth: archive.scrollWidth,
    };
  });

const expectInsideToolbar = (
  metrics: Awaited<ReturnType<typeof readToolbarMetrics>>,
  detail: string,
  minTabWidth: number,
) => {
  expect(metrics.sameLine, detail).toBe(true);
  expect(metrics.separated, detail).toBe(true);
  expect(metrics.tabsLeft, detail).toBeGreaterThanOrEqual(
    metrics.toolbarLeft - 1,
  );
  expect(metrics.tabsRight, detail).toBeLessThanOrEqual(
    metrics.toolbarRight + 1,
  );
  expect(metrics.buttonLeft, detail).toBeGreaterThanOrEqual(
    metrics.toolbarLeft - 1,
  );
  expect(metrics.buttonRight, detail).toBeLessThanOrEqual(
    metrics.toolbarRight + 1,
  );
  expect(metrics.toolbarScrollWidth, detail).toBeLessThanOrEqual(
    metrics.toolbarClientWidth + 1,
  );
  expect(metrics.toolbarClientWidth, detail).toBeGreaterThanOrEqual(
    metrics.tabsWidth + metrics.buttonWidth - 1,
  );
  expect(metrics.buttonClientWidth, detail).toBeGreaterThanOrEqual(
    metrics.buttonScrollWidth - 1,
  );
  expect(metrics.activeClientWidth, detail).toBeGreaterThanOrEqual(
    metrics.activeScrollWidth - 1,
  );
  expect(metrics.archiveClientWidth, detail).toBeGreaterThanOrEqual(
    metrics.archiveScrollWidth - 1,
  );
  expect(metrics.activeWidth, detail).toBeGreaterThanOrEqual(minTabWidth - 1);
  expect(metrics.archiveWidth, detail).toBeGreaterThanOrEqual(minTabWidth - 1);
  expect(metrics.tabsWidth, detail).toBeGreaterThan(40);
  expect(metrics.buttonWidth, detail).toBeGreaterThan(40);
};

test('keeps Active, Archive, and Create Course on one row in a narrow window', async ({
  page,
}) => {
  const classes = readCourseToolbarClasses();
  expect(classes.compactQuery).toBe('(width < 640px)');

  for (const courseCase of NARROW_CASES) {
    const labels = readCourseLabels(courseCase.locale);
    await page.setViewportSize({ width: courseCase.viewport, height: 900 });
    await page.setContent(courseDocument(classes, labels));
    const compact = windowMatch(classes.compactQuery, courseCase.viewport);
    await page.evaluate(folded => {
      const rail = document.getElementById('course-rail');
      if (!rail) {
        throw new Error('Course rail is missing');
      }
      rail.className = folded ? 'folded' : 'expanded';
    }, compact);

    if (
      process.env.COURSE_TOOLBAR_SCREENSHOT &&
      courseCase.viewport === 460 &&
      courseCase.locale === 'en-US'
    ) {
      await page.screenshot({
        path: process.env.COURSE_TOOLBAR_SCREENSHOT,
      });
    }

    const metrics = await readToolbarMetrics(page);
    expectInsideToolbar(
      metrics,
      `${courseCase.locale} at ${courseCase.viewport}px ${JSON.stringify(metrics)}`,
      courseCase.minTabWidth,
    );
  }
});

test('keeps desktop course tabs at least 100px wide', async ({ page }) => {
  const classes = readCourseToolbarClasses();
  const labels = readCourseLabels('en-US');
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.setContent(courseDocument(classes, labels));
  await page.evaluate(() => {
    const rail = document.getElementById('course-rail');
    if (!rail) {
      throw new Error('Course rail is missing');
    }
    rail.className = 'expanded';
  });

  const metrics = await readToolbarMetrics(page);
  expectInsideToolbar(metrics, JSON.stringify(metrics), 100);
});

const windowMatch = (query: string, viewport: number) => {
  const maxWidth = query.match(/^\(width < (\d+)px\)$/);
  if (!maxWidth) {
    throw new Error(`Unsupported compact query: ${query}`);
  }
  return viewport < Number(maxWidth[1]);
};
