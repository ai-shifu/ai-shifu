import fs from 'node:fs';
import path from 'node:path';

import { expect, type Page, test } from '@playwright/test';

// jsdom does not measure overflow, so this mounts the Orders panel in a
// 700×570 window and checks that expanded filter actions can be scrolled
// into view while the results table keeps its own scrollport.
const VIEWPORT = { width: 700, height: 570 };
const UTILITY_CSS: Array<[string, string]> = [
  ['min-h-0', 'min-height:0'],
  ['min-h-full', 'min-height:100%'],
  ['h-full', 'height:100%'],
  ['flex-1', 'flex:1 1 0%'],
  ['flex', 'display:flex'],
  ['flex-col', 'flex-direction:column'],
  ['gap-5', 'gap:1.25rem'],
  ['pr-1', 'padding-right:0.25rem'],
  ['pb-6', 'padding-bottom:1.5rem'],
  ['overflow-hidden', 'overflow:hidden'],
  ['overflow-auto', 'overflow:auto'],
  ['overflow-y-auto', 'overflow-y:auto'],
  ['overflow-x-hidden', 'overflow-x:hidden'],
  ['max-h-[calc(100vh-20rem)]', 'max-height:calc(100vh - 20rem)'],
];

type OrdersScrollClasses = {
  panelClassName: string;
  columnClassName: string;
  tableWrapperClassName: string;
};

const escapeClass = (token: string) =>
  token.replace(/[^a-zA-Z0-9_-]/g, character => `\\${character}`);

const readOrdersScrollClasses = (): OrdersScrollClasses => {
  const pageSource = fs.readFileSync(
    path.resolve(__dirname, '../src/app/admin/orders/page.tsx'),
    'utf8',
  );
  const region = pageSource.match(
    /<div className='([^']+)'>\s*\{activeTab === 'orders' \? \(\s*<div className='([^']+)'>/,
  );
  if (!region) {
    throw new Error(
      'Orders panel markup no longer matches the scroll regression',
    );
  }

  const tableSource = fs.readFileSync(
    path.resolve(__dirname, '../src/app/admin/orders/OrdersTable.tsx'),
    'utf8',
  );
  const tableWrapperClassName = tableSource.match(
    /tableWrapperClassName='([^']+)'/,
  )?.[1];
  if (!tableWrapperClassName) {
    throw new Error('Orders table wrapper class was not found');
  }

  return {
    panelClassName: region[1],
    columnClassName: region[2],
    tableWrapperClassName,
  };
};

const utilityStylesheet = (classNames: string[]) => {
  const known = new Map(UTILITY_CSS);
  const tokens = [
    ...new Set(classNames.flatMap(className => className.split(/\s+/))),
  ];
  const missing = tokens.filter(token => !known.has(token));
  if (missing.length > 0) {
    throw new Error(`Unmapped orders layout utility: ${missing.join(', ')}`);
  }

  return UTILITY_CSS.filter(([token]) => tokens.includes(token))
    .map(([token, declaration]) => `.${escapeClass(token)}{${declaration}}`)
    .join('\n');
};

const ordersDocument = ({
  panelClassName,
  columnClassName,
  tableWrapperClassName,
}: OrdersScrollClasses) => {
  const fields = Array.from({ length: 8 }, (_unused, index) => {
    return `<div style="height:72px">Filter ${index + 1}</div>`;
  }).join('');

  return `<!doctype html>
<html>
  <head>
    <meta charset="utf-8" />
    <style>
      * { box-sizing: border-box; }
      body { margin: 0; }
      ${utilityStylesheet([
        panelClassName,
        columnClassName,
        tableWrapperClassName,
      ])}
    </style>
  </head>
  <body>
    <div style="height:100vh;display:flex;flex-direction:column;overflow:hidden">
      <header style="flex:none;height:168px"></header>
      <div style="flex:1;min-height:0;overflow-y:auto;overflow-x:hidden">
        <div style="height:100%;min-height:0;display:flex;flex-direction:column;padding:22px 24px">
          <div style="height:100%;min-height:0;display:flex;flex-direction:column;overflow:hidden">
            <div style="flex:none;height:72px">Orders</div>
            <div id="orders-panel" class="${panelClassName}">
              <div id="orders-column" class="${columnClassName}">
                <div>
                  <button id="expand" type="button">Expand</button>
                  <div id="expanded-filters" hidden style="display:flex;flex-direction:column;gap:16px">
                    ${fields}
                    <div style="display:flex;justify-content:flex-end;gap:8px;height:40px">
                      <button id="reset" type="button">Reset</button>
                      <button id="search" type="button">Search</button>
                      <button id="collapse" type="button">Collapse</button>
                    </div>
                  </div>
                </div>
                <div style="display:flex;flex-direction:column;min-height:0">
                  <div id="orders-table" class="${tableWrapperClassName}">
                    <div style="height:720px">order rows</div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
    <script>
      document.getElementById('expand').addEventListener('click', () => {
        const expanded = document.getElementById('expanded-filters');
        expanded.hidden = false;
        expanded.style.display = 'flex';
        document.getElementById('expand').hidden = true;
      });
    </script>
  </body>
</html>`;
};

const readReach = (page: Page) =>
  page.evaluate(() => {
    const panel = document.getElementById('orders-panel');
    const search = document.getElementById('search');
    const collapse = document.getElementById('collapse');
    if (!panel || !search || !collapse) {
      throw new Error('Orders scroll fixture is missing a measured element');
    }

    const bounds = panel.getBoundingClientRect();
    const insidePanel = (element: HTMLElement) => {
      const rect = element.getBoundingClientRect();
      return (
        rect.height > 0 &&
        rect.top >= bounds.top - 1 &&
        rect.bottom <= bounds.bottom + 1
      );
    };

    return {
      search: insidePanel(search),
      collapse: insidePanel(collapse),
      overflowY: getComputedStyle(panel).overflowY,
      scrollTop: panel.scrollTop,
    };
  });

const wheelPanel = async (page: Page) => {
  const panel = page.locator('#orders-panel');
  const box = await panel.boundingBox();
  if (!box) {
    throw new Error('Orders panel has no layout box');
  }

  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  for (let step = 0; step < 20; step += 1) {
    const reached = await readReach(page);
    if (reached.search && reached.collapse) {
      return;
    }

    const previous = reached.scrollTop;
    await page.mouse.wheel(0, 140);
    const moved = await page
      .waitForFunction(
        start => {
          const ordersPanel = document.getElementById('orders-panel');
          return Boolean(ordersPanel && ordersPanel.scrollTop > start);
        },
        previous,
        { timeout: 500 },
      )
      .then(() => true)
      .catch(() => false);
    if (!moved) {
      return;
    }
  }
};

test.use({ viewport: VIEWPORT });

test('expanded order filters can reach Search and Collapse in a short window', async ({
  page,
}) => {
  const classes = readOrdersScrollClasses();
  await page.setContent(ordersDocument(classes));
  await page.getByRole('button', { name: 'Expand' }).click();

  const before = await readReach(page);
  expect(before.collapse).toBe(false);

  await wheelPanel(page);
  const after = await readReach(page);
  const reached = JSON.stringify(after);

  expect(after.overflowY, reached).toBe('auto');
  expect(after.scrollTop, reached).toBeGreaterThan(0);
  expect(after.search, reached).toBe(true);
  expect(after.collapse, reached).toBe(true);

  const tableScroll = await page.evaluate(() => {
    const panel = document.getElementById('orders-panel');
    const table = document.getElementById('orders-table');
    if (!panel || !table) {
      throw new Error('Orders scroll fixture is missing the results table');
    }

    const panelScrollTop = panel.scrollTop;
    const tableScrollTop = table.scrollTop;
    table.scrollTop = tableScrollTop + 160;

    return {
      overflowY: getComputedStyle(table).overflowY,
      clientHeight: table.clientHeight,
      scrollHeight: table.scrollHeight,
      tableMoved: table.scrollTop > tableScrollTop,
      panelUnchanged: panel.scrollTop === panelScrollTop,
    };
  });

  expect(tableScroll.overflowY).toBe('auto');
  expect(tableScroll.clientHeight).toBeGreaterThan(80);
  expect(tableScroll.scrollHeight).toBeGreaterThan(tableScroll.clientHeight);
  expect(tableScroll.tableMoved).toBe(true);
  expect(tableScroll.panelUnchanged).toBe(true);
});
