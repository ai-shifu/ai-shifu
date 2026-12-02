import {
  CONSUME_LEDGER_COLUMN_MIN_WIDTHS,
  CREDIT_LEDGER_TABLE_CHROME_PX,
  creditLedgerUsesStackedLayout,
} from './credit-ledger-layout';

// max-w-6xl (1152) minus admin px-6 (48), a 15px classic scrollbar gutter,
// user-detail horizontal padding (12), the card border (2), and CardContent
// padding (48). Widening the viewport cannot make the measured ledger wider.
const LEDGER_WIDTH_WITH_CLASSIC_SCROLLBAR_GUTTER = 1027;

describe('credit ledger layout', () => {
  it('shows the consume table when a classic scrollbar gutter caps the ledger', () => {
    expect(
      CONSUME_LEDGER_COLUMN_MIN_WIDTHS.reduce(
        (total, width) => total + width,
        CREDIT_LEDGER_TABLE_CHROME_PX,
      ),
    ).toBeLessThanOrEqual(LEDGER_WIDTH_WITH_CLASSIC_SCROLLBAR_GUTTER);
    expect(
      creditLedgerUsesStackedLayout(
        LEDGER_WIDTH_WITH_CLASSIC_SCROLLBAR_GUTTER,
        CONSUME_LEDGER_COLUMN_MIN_WIDTHS,
      ),
    ).toBe(false);
  });

  it('keeps the consume ledger stacked when the measured width is narrow', () => {
    expect(
      creditLedgerUsesStackedLayout(390, CONSUME_LEDGER_COLUMN_MIN_WIDTHS),
    ).toBe(true);
  });
});
