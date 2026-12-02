export const CONSUME_LEDGER_COLUMN_MIN_WIDTHS = [
  170, 105, 85, 85, 110, 155, 105, 96, 85,
] as const;

// Table shell border (2px) plus one classic scrollbar gutter (15px).
// A second gutter keeps the consume table stacked once the page scroller
// has already reserved its own classic gutter.
export const CREDIT_LEDGER_TABLE_CHROME_PX = 17;

export function creditLedgerUsesStackedLayout(
  ledgerWidth: number,
  columnMinWidths: readonly number[],
): boolean {
  const minimumTableWidth =
    columnMinWidths.reduce((total, width) => total + width, 0) +
    CREDIT_LEDGER_TABLE_CHROME_PX;
  return ledgerWidth > 0 && ledgerWidth < minimumTableWidth;
}
