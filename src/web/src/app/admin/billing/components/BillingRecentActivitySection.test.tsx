import React from 'react';
import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { SWRConfig } from 'swr';
import api from '@/api';
import { BillingRecentActivitySection } from './BillingRecentActivitySection';

jest.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
    i18n: {
      language: 'en-US',
    },
  }),
}));

jest.mock('@/lib/browser-timezone', () => ({
  __esModule: true,
  getBrowserTimeZone: () => 'Asia/Shanghai',
}));

jest.mock('@/api', () => ({
  __esModule: true,
  default: {
    getBillingLedger: jest.fn(),
  },
}));

const mockGetBillingLedger = api.getBillingLedger as jest.Mock;
const scrollIntoViewMock = jest.fn();

const createLedgerItem = (index: number) => ({
  ledger_bid: `ledger-${index}`,
  wallet_bucket_bid: 'bucket-topup',
  entry_type: 'grant',
  source_type: 'topup',
  source_bid: `topup-${index}`,
  idempotency_key: `topup-${index}-bucket-topup`,
  amount: index,
  balance_after: 100 + index,
  expires_at: null,
  consumable_from: null,
  metadata: {},
  created_at: '2026-04-07T10:00:00Z',
});

function renderSection(
  props?: React.ComponentProps<typeof BillingRecentActivitySection>,
) {
  return render(
    <SWRConfig
      value={{
        provider: () => new Map(),
      }}
    >
      <BillingRecentActivitySection {...props} />
    </SWRConfig>,
  );
}

describe('BillingRecentActivitySection', () => {
  const originalScrollIntoViewDescriptor = Object.getOwnPropertyDescriptor(
    HTMLElement.prototype,
    'scrollIntoView',
  );
  const originalMatchMediaDescriptor = Object.getOwnPropertyDescriptor(
    window,
    'matchMedia',
  );

  beforeEach(() => {
    mockGetBillingLedger.mockReset();
    scrollIntoViewMock.mockClear();
    Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', {
      configurable: true,
      value: scrollIntoViewMock,
    });

    mockGetBillingLedger.mockImplementation(({ page_index, page_size }) => {
      if (page_index === 2) {
        return Promise.resolve({
          items: [
            {
              ledger_bid: 'ledger-11',
              wallet_bucket_bid: 'bucket-topup',
              entry_type: 'grant',
              source_type: 'topup',
              source_bid: 'topup-11',
              idempotency_key: 'topup-11-bucket-topup',
              amount: 5,
              balance_after: 102.5,
              expires_at: null,
              consumable_from: null,
              metadata: {},
              created_at: '2026-04-07T10:00:00Z',
            },
          ],
          page: 2,
          page_count: 2,
          page_size,
          total: 21,
        });
      }

      return Promise.resolve({
        items: [
          {
            ledger_bid: 'ledger-1',
            wallet_bucket_bid: 'bucket-free',
            entry_type: 'consume',
            source_type: 'usage',
            source_bid: 'usage-1',
            idempotency_key: 'usage-1-bucket-free',
            amount: -2.5,
            balance_after: 97.5,
            expires_at: null,
            consumable_from: null,
            metadata: {
              usage_bid: 'usage-1',
              usage_type: 1102,
              usage_scene: 'production',
              course_name: 'Published Course 1',
              user_identify: 'learner@example.com',
              metric_breakdown: [
                {
                  billing_metric: 'tts_request_count',
                  raw_amount: 1,
                  unit_size: 1,
                  credits_per_unit: 0.01,
                  rounding_mode: 'ceil',
                  consumed_credits: 0.01,
                },
              ],
            },
            created_at: '2026-04-06T10:00:00Z',
          },
          {
            ledger_bid: 'ledger-2',
            wallet_bucket_bid: 'bucket-free',
            entry_type: 'consume',
            source_type: 'usage',
            source_bid: 'usage-2',
            idempotency_key: 'usage-2-bucket-free',
            amount: -1.25,
            balance_after: 96.25,
            expires_at: null,
            consumable_from: null,
            metadata: {
              usage_bid: 'usage-2',
              usage_type: 1101,
              usage_scene: 'preview',
              course_name: 'Debug Course 1',
              user_identify: '15811237246',
            },
            created_at: '2026-04-06T09:00:00Z',
          },
        ],
        page: 1,
        page_count: 2,
        page_size,
        total: 21,
      });
    });
  });

  afterEach(() => {
    if (originalScrollIntoViewDescriptor) {
      Object.defineProperty(
        HTMLElement.prototype,
        'scrollIntoView',
        originalScrollIntoViewDescriptor,
      );
    } else {
      Reflect.deleteProperty(HTMLElement.prototype, 'scrollIntoView');
    }
    if (originalMatchMediaDescriptor) {
      Object.defineProperty(window, 'matchMedia', originalMatchMediaDescriptor);
    } else {
      Reflect.deleteProperty(window, 'matchMedia');
    }
  });

  test('renders the credit usage details table from recent ledger entries', async () => {
    const { container } = renderSection();

    await waitFor(() => {
      expect(mockGetBillingLedger).toHaveBeenCalledWith(
        {
          page_index: 1,
          page_size: 20,
        },
        { skipErrorToast: true },
      );
    });

    expect(
      await screen.findByText(
        'module.billing.details.usageTable.columns.scene',
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText('module.billing.details.usageTable.title'),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('heading', {
        level: 2,
        name: 'module.billing.details.usageTable.title',
      }),
    ).toHaveClass('text-xl');
    expect(
      await screen.findByText(
        'module.billing.ledger.usageScene.learn - module.billing.ledger.usageScene.tts - Published Course 1 - learner@example.com',
      ),
    ).toBeInTheDocument();
    expect(
      await screen.findByText(
        'module.billing.ledger.usageScene.preview - Debug Course 1 - 15811237246',
      ),
    ).toBeInTheDocument();
    const dateCells = await screen.findAllByText(/^2026-04-06 /);
    expect(dateCells).toHaveLength(2);
    expect(dateCells[0].tagName).toBe('TD');
    const amountValue = await screen.findByText('-2.50');
    expect(amountValue).toBeInTheDocument();
    expect(amountValue).toHaveClass('justify-end');
    expect(amountValue.closest('td')).toBeInTheDocument();
    expect(
      screen.queryByText('module.billing.orders.title'),
    ).not.toBeInTheDocument();
    expect(screen.queryByText('usage-1')).not.toBeInTheDocument();
    expect(
      screen.getByRole('navigation', {
        name: 'component.navigation.pagination',
      }),
    ).toBeInTheDocument();
    expect(screen.getByRole('link', { name: '1' })).toBeInTheDocument();
    const scrollContainer = screen.getByTestId('billing-usage-table-scroll');
    expect(scrollContainer).toHaveClass('overflow-x-auto');
    expect(scrollContainer).not.toHaveClass('overflow-visible');
    expect(scrollContainer).not.toHaveClass('overflow-auto');
    const columns = Array.from(container.querySelectorAll('col'));
    expect(columns.map(column => column.className)).toEqual([
      'w-[64%]',
      'w-[24%]',
      'w-[12%]',
    ]);
    const amountHeader = screen.getByRole('columnheader', {
      name: 'module.billing.ledger.table.amount',
    });
    expect(amountHeader.firstElementChild).toHaveClass('justify-end');
    expect(
      within(scrollContainer).getByText(
        'module.billing.details.usageTable.columns.scene',
      ),
    ).toBeInTheDocument();
    expect(
      within(scrollContainer).getByText(
        'module.billing.ledger.usageScene.learn - module.billing.ledger.usageScene.tts - Published Course 1 - learner@example.com',
      ),
    ).toBeInTheDocument();
  });

  test('requests the next ledger page when pagination is used', async () => {
    const user = userEvent.setup();
    renderSection();

    expect(
      await screen.findByText(
        'module.billing.ledger.usageScene.learn - module.billing.ledger.usageScene.tts - Published Course 1 - learner@example.com',
      ),
    ).toBeInTheDocument();
    expect(scrollIntoViewMock).not.toHaveBeenCalled();

    await act(async () => {
      await user.click(screen.getByRole('link', { name: '2' }));
    });

    await waitFor(() => {
      expect(mockGetBillingLedger).toHaveBeenCalledWith(
        {
          page_index: 2,
          page_size: 20,
        },
        { skipErrorToast: true },
      );
    });

    expect(
      await screen.findByText('module.billing.ledger.source.topup'),
    ).toBeInTheDocument();
    expect(await screen.findByText('+5.00')).toBeInTheDocument();
    await waitFor(() => {
      expect(scrollIntoViewMock).toHaveBeenCalledTimes(1);
    });
    expect(scrollIntoViewMock).toHaveBeenCalledWith({
      behavior: 'smooth',
      block: 'start',
    });
    const usageHeading = screen.getByRole('heading', {
      name: 'module.billing.details.usageTable.title',
    });
    expect(usageHeading).toHaveFocus();
    expect(usageHeading).toHaveClass(
      'focus-visible:outline-none',
      'focus-visible:ring-2',
      'focus-visible:ring-primary/20',
      'focus-visible:ring-offset-2',
    );
  });

  test('does not smooth scroll when reduced motion is preferred', async () => {
    const user = userEvent.setup();
    Object.defineProperty(window, 'matchMedia', {
      configurable: true,
      value: jest.fn().mockImplementation((query: string) => ({
        matches: query === '(prefers-reduced-motion: reduce)',
        media: query,
        onchange: null,
        addListener: jest.fn(),
        removeListener: jest.fn(),
        addEventListener: jest.fn(),
        removeEventListener: jest.fn(),
        dispatchEvent: jest.fn(),
      })),
    });

    renderSection();

    expect(
      await screen.findByText(
        'module.billing.ledger.usageScene.learn - module.billing.ledger.usageScene.tts - Published Course 1 - learner@example.com',
      ),
    ).toBeInTheDocument();

    await act(async () => {
      await user.click(screen.getByRole('link', { name: '2' }));
    });

    await waitFor(() => {
      expect(scrollIntoViewMock).toHaveBeenCalledTimes(1);
    });
    expect(scrollIntoViewMock).toHaveBeenCalledWith({
      behavior: 'auto',
      block: 'start',
    });
  });

  test('renders a full usage page without fixed vertical scrolling', async () => {
    mockGetBillingLedger.mockResolvedValueOnce({
      items: Array.from({ length: 20 }, (_, index) =>
        createLedgerItem(index + 1),
      ),
      page: 1,
      page_count: 3,
      page_size: 20,
      total: 60,
    });

    renderSection();

    expect(await screen.findByText('+1.00')).toBeInTheDocument();
    const scrollContainer = screen.getByTestId('billing-usage-table-scroll');
    expect(scrollContainer).not.toHaveClass('flex-1');
    expect(scrollContainer).toHaveClass('overflow-x-auto');
    expect(scrollContainer.style.minHeight).toBe('');
    expect(scrollContainer.parentElement).not.toHaveStyle({
      minHeight: '1100px',
    });
  });

  test('does not force page height when a usage page has fewer rows', async () => {
    mockGetBillingLedger.mockResolvedValueOnce({
      items: [createLedgerItem(1)],
      page: 2,
      page_count: 2,
      page_size: 20,
      total: 21,
    });

    renderSection();

    expect(await screen.findByText('+1.00')).toBeInTheDocument();
    const scrollContainer = screen.getByTestId('billing-usage-table-scroll');
    expect(scrollContainer).toHaveClass('overflow-x-auto');
    expect(scrollContainer).not.toHaveClass('flex-1');
    expect(scrollContainer.style.minHeight).toBe('');
    expect(scrollContainer.parentElement).not.toHaveClass('flex-1');
  });

  test('does not render an empty pagination footer for a single page result', async () => {
    mockGetBillingLedger.mockResolvedValueOnce({
      items: [
        {
          ledger_bid: 'ledger-1',
          wallet_bucket_bid: 'bucket-free',
          entry_type: 'consume',
          source_type: 'usage',
          source_bid: 'usage-1',
          idempotency_key: 'usage-1-bucket-free',
          amount: -2.5,
          balance_after: 97.5,
          expires_at: null,
          consumable_from: null,
          metadata: {
            course_name: 'Published Course 1',
            user_identify: 'learner@example.com',
          },
          created_at: '2026-04-06T10:00:00Z',
        },
      ],
      page: 1,
      page_count: 1,
      page_size: 20,
      total: 1,
    });

    renderSection();

    expect(await screen.findByText('-2.50')).toBeInTheDocument();
    expect(
      screen.getByTestId('billing-usage-table-scroll').style.minHeight,
    ).toBe('');
    expect(
      screen.queryByRole('navigation', {
        name: 'component.navigation.pagination',
      }),
    ).not.toBeInTheDocument();
  });

  test('hides pagination when the ledger request fails', async () => {
    mockGetBillingLedger.mockRejectedValueOnce(new Error('network error'));

    renderSection();

    expect(
      await screen.findByText('module.billing.ledger.loadError'),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('navigation', {
        name: 'component.navigation.pagination',
      }),
    ).not.toBeInTheDocument();
  });

  test('keeps a full 20-row skeleton height while the next ledger page is loading', async () => {
    const user = userEvent.setup();
    let resolveSecondPage:
      | ((value: {
          items: Array<Record<string, unknown>>;
          page: number;
          page_count: number;
          page_size: number;
          total: number;
        }) => void)
      | null = null;

    mockGetBillingLedger.mockImplementation(({ page_index, page_size }) => {
      if (page_index === 2) {
        return new Promise(resolve => {
          resolveSecondPage = resolve;
        });
      }

      return Promise.resolve({
        items: [
          {
            ledger_bid: 'ledger-1',
            wallet_bucket_bid: 'bucket-free',
            entry_type: 'consume',
            source_type: 'usage',
            source_bid: 'usage-1',
            idempotency_key: 'usage-1-bucket-free',
            amount: -2.5,
            balance_after: 97.5,
            expires_at: null,
            consumable_from: null,
            metadata: {
              usage_bid: 'usage-1',
              usage_type: 1102,
              usage_scene: 'production',
              course_name: 'Published Course 1',
              user_identify: 'learner@example.com',
            },
            created_at: '2026-04-06T10:00:00Z',
          },
          {
            ledger_bid: 'ledger-2',
            wallet_bucket_bid: 'bucket-free',
            entry_type: 'consume',
            source_type: 'usage',
            source_bid: 'usage-2',
            idempotency_key: 'usage-2-bucket-free',
            amount: -1.25,
            balance_after: 96.25,
            expires_at: null,
            consumable_from: null,
            metadata: {
              usage_bid: 'usage-2',
              usage_type: 1101,
              usage_scene: 'preview',
              course_name: 'Debug Course 1',
              user_identify: '15811237246',
            },
            created_at: '2026-04-06T09:00:00Z',
          },
        ],
        page: 1,
        page_count: 2,
        page_size,
        total: 21,
      });
    });

    renderSection();

    expect(
      await screen.findByText(
        'module.billing.ledger.usageScene.learn - module.billing.ledger.usageScene.tts - Published Course 1 - learner@example.com',
      ),
    ).toBeInTheDocument();
    expect(
      await screen.findByText(
        'module.billing.ledger.usageScene.preview - Debug Course 1 - 15811237246',
      ),
    ).toBeInTheDocument();

    await act(async () => {
      await user.click(screen.getByRole('link', { name: '2' }));
    });

    const skeleton = await screen.findByTestId('billing-usage-table-skeleton');
    expect(skeleton).toBeInTheDocument();
    const skeletonRows = screen.getAllByTestId('billing-usage-skeleton-row');
    expect(skeletonRows).toHaveLength(20);
    expect(skeletonRows[0]).toHaveClass('hover:!bg-transparent');
    expect(skeletonRows[0].querySelector('td:last-child > div')).toHaveClass(
      'ml-auto',
    );
    expect(
      screen.getByRole('navigation', {
        name: 'component.navigation.pagination',
      }),
    ).toBeInTheDocument();
    expect(screen.getByRole('link', { name: '2' })).toHaveAttribute(
      'aria-current',
      'page',
    );

    await act(async () => {
      resolveSecondPage?.({
        items: [
          {
            ledger_bid: 'ledger-11',
            wallet_bucket_bid: 'bucket-topup',
            entry_type: 'grant',
            source_type: 'topup',
            source_bid: 'topup-11',
            idempotency_key: 'topup-11-bucket-topup',
            amount: 5,
            balance_after: 102.5,
            expires_at: null,
            consumable_from: null,
            metadata: {},
            created_at: '2026-04-07T10:00:00Z',
          },
        ],
        page: 2,
        page_count: 2,
        page_size: 20,
        total: 21,
      });
    });

    expect(
      await screen.findByText('module.billing.ledger.source.topup'),
    ).toBeInTheDocument();
  });
});
