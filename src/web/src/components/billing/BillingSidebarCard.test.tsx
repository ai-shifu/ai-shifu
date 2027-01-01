import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { BillingSidebarCard } from './BillingSidebarCard';
import type { CreatorBillingOverview } from '@/types/billing';

const mockTrackEvent = jest.fn();
const mockNavigationContinuation = jest.fn();

jest.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
    i18n: { language: 'en-US' },
  }),
}));

jest.mock('next/link', () => ({
  __esModule: true,
  default: ({
    children,
    href,
    onAuxClick,
    onClick,
    onNavigate,
    ...props
  }: React.AnchorHTMLAttributes<HTMLAnchorElement> & {
    children?: React.ReactNode;
    href: string;
    onNavigate?: () => void;
  }) => (
    <a
      href={href}
      onClick={event => {
        onClick?.(event);
        if (!event.defaultPrevented) {
          if (
            !(event.metaKey || event.ctrlKey || event.shiftKey || event.altKey)
          ) {
            onNavigate?.();
          }
          mockNavigationContinuation(href);
        }
        event.preventDefault();
      }}
      onAuxClick={event => {
        onAuxClick?.(event);
        if (!event.defaultPrevented && event.button === 1) {
          mockNavigationContinuation(href);
        }
        event.preventDefault();
      }}
      {...props}
    >
      {children}
    </a>
  ),
}));

jest.mock('@/hooks/use-tracking', () => ({
  useTracking: () => ({
    trackEvent: mockTrackEvent,
  }),
}));

describe('BillingSidebarCard', () => {
  beforeEach(() => {
    mockTrackEvent.mockReset();
    mockNavigationContinuation.mockReset();
  });

  const renderCard = () => {
    render(<BillingSidebarCard />);
    return screen.getByRole('link', {
      name: 'module.billing.sidebar.summaryTitle module.billing.sidebar.upgradeCta',
    });
  };

  test('shows whole credits and distinguishes a small frozen pack from zero', () => {
    const overview = {
      wallet: { available_credits: 1234.99 },
      credit_balances: [
        {
          category: 'topup',
          amount: 0.25,
          status: 'frozen',
          effective_to: null,
        },
      ],
    } as CreatorBillingOverview;
    render(<BillingSidebarCard overview={overview} />);
    expect(
      screen.getByTestId('admin-billing-sidebar-balance'),
    ).toHaveTextContent(/^1,234$/);
    expect(screen.getByText('<1')).toBeVisible();
  });

  test('distinguishes an available fraction from a frozen pack and updates after renewal', () => {
    const overview = {
      wallet: { available_credits: 0.25 },
      subscription: {
        status: 'expired',
        current_period_end_at: '2020-01-01T00:00:00Z',
      },
      credit_balances: [
        {
          category: 'gift',
          amount: 0.25,
          status: 'available',
          effective_to: null,
        },
        {
          category: 'topup',
          amount: 42.75,
          status: 'frozen',
          effective_to: null,
        },
      ],
    } as CreatorBillingOverview;
    const { rerender } = render(<BillingSidebarCard overview={overview} />);
    expect(
      screen.getByTestId('admin-billing-sidebar-balance'),
    ).toHaveTextContent(/^<1$/);
    expect(
      screen.getByText('module.billing.sidebar.frozenPack'),
    ).toBeInTheDocument();
    expect(screen.getByText('42')).toBeInTheDocument();
    expect(
      screen.getByText('module.billing.sidebar.expired'),
    ).toBeInTheDocument();
    const renew = screen.getByRole('link', {
      name: 'module.billing.sidebar.summaryTitle module.billing.sidebar.renewCta',
    });
    expect(renew).toHaveAttribute('href', '/admin/billing?tab=packages');
    fireEvent.click(renew);
    expect(mockTrackEvent.mock.calls).toEqual([
      ['creator_billing_sidebar_packages_click', {}],
    ]);
    rerender(
      <BillingSidebarCard
        overview={{
          ...overview,
          subscription: {
            ...overview.subscription!,
            status: 'active',
            current_period_end_at: '2099-01-01T00:00:00Z',
          },
          wallet: { ...overview.wallet, available_credits: 43 },
          credit_balances: overview.credit_balances?.map(row => ({
            ...row,
            status: 'available',
          })),
        }}
      />,
    );
    expect(
      screen.getByTestId('admin-billing-sidebar-balance'),
    ).toHaveTextContent(/^43$/);
    expect(screen.queryByText('module.billing.sidebar.frozenPack')).toBeNull();
    expect(
      screen.getByText('module.billing.sidebar.upgradeCta'),
    ).toBeInTheDocument();
  });

  test('tracks one privacy-safe event for a primary packages activation', () => {
    const packagesLink = renderCard();

    expect(mockTrackEvent).not.toHaveBeenCalled();

    fireEvent.click(packagesLink);

    expect(mockTrackEvent).toHaveBeenCalledTimes(1);
    expect(mockTrackEvent).toHaveBeenCalledWith(
      'creator_billing_sidebar_packages_click',
      {},
    );
    expect(mockNavigationContinuation).toHaveBeenCalledWith(
      '/admin/billing?tab=packages',
    );
  });

  test('tracks keyboard, modifier, and middle-button new-tab activations once each', async () => {
    const user = userEvent.setup();
    const packagesLink = renderCard();

    packagesLink.focus();
    await user.keyboard('{Enter}');
    fireEvent.click(packagesLink, { metaKey: true });
    fireEvent.click(packagesLink, { ctrlKey: true });
    fireEvent.click(packagesLink, { shiftKey: true });
    fireEvent(
      packagesLink,
      new MouseEvent('auxclick', {
        bubbles: true,
        button: 1,
        cancelable: true,
      }),
    );

    expect(mockTrackEvent.mock.calls).toEqual(
      Array.from({ length: 5 }, () => [
        'creator_billing_sidebar_packages_click',
        {},
      ]),
    );
    expect(mockNavigationContinuation).toHaveBeenCalledTimes(5);
    expect(mockNavigationContinuation).toHaveBeenCalledWith(
      '/admin/billing?tab=packages',
    );
  });

  test('does not track render, rerender, Space, or a right-button auxiliary click', async () => {
    const user = userEvent.setup();
    const { rerender } = render(<BillingSidebarCard />);
    const packagesLink = screen.getByRole('link', {
      name: 'module.billing.sidebar.summaryTitle module.billing.sidebar.upgradeCta',
    });

    rerender(<BillingSidebarCard isLoading />);
    packagesLink.focus();
    await user.keyboard(' ');
    fireEvent(
      packagesLink,
      new MouseEvent('auxclick', {
        bubbles: true,
        button: 2,
        cancelable: true,
      }),
    );

    expect(mockTrackEvent).not.toHaveBeenCalled();
    expect(mockNavigationContinuation).not.toHaveBeenCalled();
  });

  test('does not track the independent billing-details link', () => {
    renderCard();

    fireEvent.click(
      screen.getByRole('link', {
        name: 'module.billing.sidebar.usageCta',
      }),
    );

    expect(mockTrackEvent).not.toHaveBeenCalled();
    expect(mockNavigationContinuation).toHaveBeenCalledWith(
      '/admin/billing?tab=details',
    );
  });

  test('reports same-tab navigation from either billing link', () => {
    const onNavigate = jest.fn();
    render(<BillingSidebarCard onNavigate={onNavigate} />);
    const packages = screen.getByRole('link', {
      name: 'module.billing.sidebar.summaryTitle module.billing.sidebar.upgradeCta',
    });
    const details = screen.getByRole('link', {
      name: 'module.billing.sidebar.usageCta',
    });

    fireEvent.click(packages, { metaKey: true });
    fireEvent.click(details, { ctrlKey: true });
    expect(onNavigate).not.toHaveBeenCalled();

    fireEvent.click(packages);
    expect(onNavigate).toHaveBeenCalledTimes(1);
    fireEvent.click(details);
    expect(onNavigate).toHaveBeenCalledTimes(2);
  });

  test('keeps native link navigation available when tracking throws', () => {
    mockTrackEvent.mockImplementationOnce(() => {
      throw new Error('tracking unavailable');
    });
    const packagesLink = renderCard();

    expect(() => fireEvent.click(packagesLink)).not.toThrow();
    expect(mockNavigationContinuation).toHaveBeenCalledWith(
      '/admin/billing?tab=packages',
    );
  });

  test('keeps native link navigation available when tracking rejects', async () => {
    mockTrackEvent.mockRejectedValueOnce(new Error('tracking unavailable'));
    const packagesLink = renderCard();

    fireEvent.click(packagesLink);
    await Promise.resolve();

    expect(mockNavigationContinuation).toHaveBeenCalledWith(
      '/admin/billing?tab=packages',
    );
  });
});
