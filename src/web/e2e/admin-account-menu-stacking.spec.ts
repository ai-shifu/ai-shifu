import fs from 'node:fs';
import path from 'node:path';

import { expect, type Page, test } from '@playwright/test';

// jsdom does not hit-test. This browser check reads the shipped stacking
// classes so it fails when the admin shell lets page controls cover the
// account menu, and when a portaled dialog drops behind the header.
const webSrc = path.resolve(__dirname, '../src');

const readSource = (relativePath: string) =>
  fs.readFileSync(path.join(webSrc, relativePath), 'utf8');

const readClassName = (relativePath: string, marker: string) => {
  const source = readSource(relativePath);
  const markerIndex = source.indexOf(marker);
  if (markerIndex < 0) {
    throw new Error(`Missing ${marker} in ${relativePath}`);
  }
  const tagStart = source.lastIndexOf('<', markerIndex);
  const tagEnd = source.indexOf('>', markerIndex);
  const tag = source.slice(tagStart, tagEnd);
  const classMatch = tag.match(/className=(['"])([^'"]+)\1/);
  if (!classMatch?.[2]) {
    throw new Error(`Missing className for ${marker} in ${relativePath}`);
  }
  return classMatch[2];
};

const readQuotedClass = (relativePath: string, marker: string) => {
  if (!readSource(relativePath).includes(marker)) {
    throw new Error(`Missing ${marker} in ${relativePath}`);
  }
  return marker;
};

const stackingClasses = {
  header: readClassName('app/admin/SidebarContent.tsx', '<header className='),
  content: readClassName(
    'app/admin/layout.tsx',
    "data-testid='admin-layout-content'",
  ),
  courseMore: readClassName(
    'app/admin/components/ShifuCard.tsx',
    'absolute right-2 top-2 z-10',
  ),
  tableHeader: readQuotedClass(
    'components/ui/Table.tsx',
    'bg-background sticky top-0 z-20',
  ),
  dialog: readQuotedClass('components/ui/Dialog.tsx', 'z-[101]'),
};

const STACKING_STYLES = `
  html, body { margin: 0; height: 100%; }
  .relative { position: relative; }
  .absolute { position: absolute; }
  .fixed { position: fixed; }
  .sticky { position: sticky; }
  .isolate { isolation: isolate; }
  .z-10 { z-index: 10; }
  .z-20 { z-index: 20; }
  .z-\\[101\\] { z-index: 101; }
  .top-0 { top: 0; }
  .top-2 { top: 0.5rem; }
  .right-2 { right: 0.5rem; }
  .h-8 { height: 2rem; }
  .w-8 { width: 2rem; }
  .min-h-0 { min-height: 0; }
  .flex-1 { flex: 1 1 0%; }
  .overflow-y-auto { overflow-y: auto; }
  .overflow-x-hidden { overflow-x: hidden; }
  #shell {
    display: flex;
    flex-direction: column;
    height: 100vh;
    overflow: hidden;
  }
  header { height: 72px; }
  #account {
    position: relative;
    width: 48px;
    height: 40px;
    margin-top: 16px;
    margin-right: 16px;
    margin-left: auto;
  }
  #account-popup {
    position: absolute;
    z-index: 1;
    top: calc(100% + 4px);
    right: 0;
    width: 250px;
    height: 240px;
    background: #fff;
  }
  #course-card {
    position: absolute;
    top: 80px;
    right: 16px;
    width: 220px;
    height: 140px;
  }
  #table-header { height: 48px; }
  table { width: 100%; border-collapse: collapse; }
  #dialog { inset: 0; background: rgba(0, 0, 0, 0.4); }
`;

type PageControls = 'course-more' | 'table-header';

const buildDocument = (controls: PageControls, includeDialog: boolean) => {
  const courseCard =
    controls === 'course-more'
      ? `<div id="course-card" class="relative">
          <button id="course-more" type="button" class="${stackingClasses.courseMore}">More</button>
        </div>`
      : '';
  const table =
    controls === 'table-header'
      ? `<table>
          <thead id="table-header" class="${stackingClasses.tableHeader}">
            <tr><th><button id="table-header-control" type="button">Sort</button></th></tr>
          </thead>
        </table>`
      : '';
  const dialog = includeDialog
    ? `<div id="dialog" role="dialog" class="fixed ${stackingClasses.dialog}">
        <button id="dialog-action" type="button">Confirm</button>
      </div>`
    : '';

  return `<!doctype html>
<html>
  <head>
    <meta charset="utf-8" />
    <style>${STACKING_STYLES}</style>
  </head>
  <body>
    <div id="shell">
      <header class="${stackingClasses.header}">
        <div id="account">
          <button id="account-trigger" type="button">Account</button>
          <div id="account-popup">
            <button id="account-menu-item" type="button">Personal info</button>
          </div>
        </div>
      </header>
      <div id="content" class="${stackingClasses.content}" data-testid="admin-layout-content">
        ${table}
        ${courseCard}
      </div>
    </div>
    ${dialog}
  </body>
</html>`;
};

type HitTarget = {
  overlaps: boolean;
  id: string | null;
  popup: boolean;
  dialog: boolean;
  x: number;
  y: number;
};

const hitOverlap = (page: Page, targetSelector: string) =>
  page.evaluate(selector => {
    const target = document.querySelector(selector);
    const popup = document.querySelector('#account-popup');
    if (!(target instanceof HTMLElement) || !(popup instanceof HTMLElement)) {
      throw new Error(`Missing hit target ${selector}`);
    }
    const targetRect = target.getBoundingClientRect();
    const popupRect = popup.getBoundingClientRect();
    const left = Math.max(targetRect.left, popupRect.left);
    const right = Math.min(targetRect.right, popupRect.right);
    const top = Math.max(targetRect.top, popupRect.top);
    const bottom = Math.min(targetRect.bottom, popupRect.bottom);
    if (right - left < 2 || bottom - top < 2) {
      return {
        overlaps: false,
        id: null,
        popup: false,
        dialog: false,
        x: 0,
        y: 0,
      } satisfies HitTarget;
    }
    const x = (left + right) / 2;
    const y = (top + bottom) / 2;
    const hit = document.elementFromPoint(x, y);
    return {
      overlaps: true,
      id: hit instanceof HTMLElement ? hit.id || hit.tagName : null,
      popup: Boolean(hit?.closest('#account-popup')),
      dialog: Boolean(hit?.closest('#dialog')),
      x,
      y,
    } satisfies HitTarget;
  }, targetSelector);

test.use({ viewport: { width: 1280, height: 800 } });

test('account popup receives hits over the rightmost course More button', async ({
  page,
}) => {
  await page.setContent(buildDocument('course-more', false));
  const hit = await hitOverlap(page, '#course-more');

  expect(hit.overlaps).toBe(true);
  expect(hit.popup, JSON.stringify(hit)).toBe(true);
});

test('account popup receives hits over a sticky table header', async ({
  page,
}) => {
  await page.setContent(buildDocument('table-header', false));
  const hit = await hitOverlap(page, '#table-header');

  expect(hit.overlaps).toBe(true);
  expect(hit.popup, JSON.stringify(hit)).toBe(true);
});

test('portaled dialog receives hits over the admin header', async ({
  page,
}) => {
  await page.setContent(buildDocument('course-more', true));
  const hit = await page.evaluate(() => {
    const header = document.querySelector('header');
    if (!(header instanceof HTMLElement)) {
      throw new Error('Missing admin header');
    }
    const rect = header.getBoundingClientRect();
    const x = rect.left + 24;
    const y = rect.top + rect.height / 2;
    const target = document.elementFromPoint(x, y);
    return {
      id: target instanceof HTMLElement ? target.id || target.tagName : null,
      dialog: Boolean(target?.closest('#dialog')),
    };
  });

  expect(hit.dialog).toBe(true);
});
