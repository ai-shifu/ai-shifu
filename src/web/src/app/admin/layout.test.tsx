import React from 'react';
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import api from '@/api';
import { useBillingOverview } from '@/hooks/use-billing-data';
import { CONTACT_RAIL_I18N_KEY } from '@/components/contact/ContactSideRail';
import { buildAdminMenuItems } from './admin-menu';
import AdminLayout from './layout';
import { SidebarContent } from './SidebarContent';

const footerLabel = 'footer';
let mockI18nLanguage = 'en-US';
let mockTranslationPrefix = '';
const mockTranslate = (key: string) => `${mockTranslationPrefix}${key}`;
const mockUsePathname = jest.fn(() => '/admin');
const mockApplyCreatorBranding = jest.fn();
const mockRefreshUserInfo = jest.fn();
const mockTrackEvent = jest.fn();
let mockSearchParamsValue = '';

interface MockMainMenuModalProps {
  open: boolean;
  onClose?: (event: React.MouseEvent<HTMLButtonElement>) => void;
  onPersonalInfoClick: () => void;
  onAboutCloseAutoFocus?: () => void;
  surface: 'learner' | 'admin';
}

interface MockLearnerProfileDialogProps {
  autoStartCollection?: boolean;
  draftStorageScope: string;
  exitPolicy: 'blocking' | 'dismissible';
  onClose: (reason: 'dismiss' | 'saved') => void | Promise<void>;
  onSaved?: () => void | Promise<void>;
  open: boolean;
}

const openPersonalInfoLabel = 'open personal info';
const savePersonalInfoLabel = 'save personal info';
const dismissPersonalInfoLabel = 'dismiss personal info';

const mockMainMenuModal = jest.fn(
  ({ open, onClose, onPersonalInfoClick, surface }: MockMainMenuModalProps) =>
    open ? (
      <button
        type='button'
        data-surface={surface}
        onClick={event => {
          onClose?.(event);
          onPersonalInfoClick();
        }}
      >
        {openPersonalInfoLabel}
      </button>
    ) : null,
);

const mockLearnerProfileDialog = jest.fn(
  ({
    autoStartCollection,
    draftStorageScope,
    exitPolicy,
    onClose,
    onSaved,
    open,
  }: MockLearnerProfileDialogProps) =>
    open ? (
      <div
        data-testid='learner-profile-dialog'
        data-auto-start-collection={String(Boolean(autoStartCollection))}
        data-exit-policy={exitPolicy}
        data-scope={draftStorageScope}
      >
        <button
          type='button'
          onClick={() => {
            void (async () => {
              await onSaved?.();
              await onClose('saved');
            })();
          }}
        >
          {savePersonalInfoLabel}
        </button>
        <button
          type='button'
          onClick={() => {
            void onClose('dismiss');
          }}
        >
          {dismissPersonalInfoLabel}
        </button>
      </div>
    ) : null,
);

jest.mock('next/image', () => ({
  __esModule: true,
  default: ({ alt, src }: { alt: string; src: string }) =>
    React.createElement('img', { alt, src }),
}));

jest.mock('next/link', () => ({
  __esModule: true,
  default: ({
    children,
    href,
    onNavigate,
    onClick,
    ...props
  }: {
    children: React.ReactNode;
    href: string;
    onNavigate?: () => void;
    onClick?: React.MouseEventHandler<HTMLAnchorElement>;
  }) => (
    <a
      href={href}
      onClick={event => {
        onClick?.(event);
        if (event.defaultPrevented) {
          return;
        }
        const openTarget = event.currentTarget.getAttribute('target');
        // Next.js leaves modifier and middle-button clicks to the browser.
        if (
          (openTarget && openTarget !== '_self') ||
          event.metaKey ||
          event.ctrlKey ||
          event.shiftKey ||
          event.altKey ||
          event.nativeEvent.which === 2
        ) {
          return;
        }
        event.preventDefault();
        onNavigate?.();
      }}
      {...props}
    >
      {children}
    </a>
  ),
}));

jest.mock('next/navigation', () => ({
  usePathname: () => mockUsePathname(),
  useSearchParams: () => new URLSearchParams(mockSearchParamsValue),
  useRouter: () => ({
    push: jest.fn(),
    replace: jest.fn(),
    refresh: jest.fn(),
    prefetch: jest.fn(),
  }),
}));

jest.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: mockTranslate,
    i18n: {
      language: mockI18nLanguage,
      resolvedLanguage: mockI18nLanguage,
    },
  }),
}));

jest.mock('@/api', () => ({
  __esModule: true,
  default: {
    completeCreatorOnboarding: jest.fn(),
    getReferralInviteProfile: jest.fn(),
  },
}));

jest.mock('@/components/contact/ContactSideRail', () => ({
  __esModule: true,
  CONTACT_RAIL_I18N_KEY: 'component.navigation.contactUs',
  ContactSideRail: ({ label }: { label?: string }) =>
    mockEnvState.contactUsUrl ? (
      <a
        href={mockEnvState.contactUsUrl}
        rel='noopener noreferrer'
        target='_blank'
      >
        {label ?? 'component.navigation.contactUs'}
      </a>
    ) : null,
}));

jest.mock('@/lib/initialize-runtime-config', () => ({
  __esModule: true,
  applyCreatorBranding: (creatorBid: string) =>
    mockApplyCreatorBranding(creatorBid),
}));

const mockEnvState = {
  logoWideUrl: '/logo.png',
  logoHorizontal: '',
  logoSquareUrl: '',
  logoVertical: '',
  homeUrl: 'https://creator.example.com/home',
  contactUsUrl: 'https://ai-shifu.cn/contact.html',
  billingEnabled: 'true',
};

jest.mock('@/store', () => ({
  __esModule: true,
  useEnvStore: (
    selector: ((state: typeof mockEnvState) => unknown) | undefined,
  ) => selector?.(mockEnvState) ?? mockEnvState.logoWideUrl,
  useUserStore: (selector: (state: typeof mockUserStoreState) => unknown) =>
    selector(mockUserStoreState),
}));

jest.mock('@/store/env-store', () => ({
  __esModule: true,
  useEnvStore: (
    selector: ((state: typeof mockEnvState) => unknown) | undefined,
  ) => selector?.(mockEnvState) ?? mockEnvState.logoWideUrl,
}));

const mockUserStoreState = {
  isInitialized: true,
  isGuest: false,
  isLoggedIn: true,
  userInfo: {
    user_id: 'user-1',
    is_operator: false,
  },
  refreshUserInfo: mockRefreshUserInfo,
};

jest.mock('@/components/navigation/NavFooter', () => ({
  __esModule: true,
  default: React.forwardRef(function MockNavFooter(
    {
      onClick,
    }: {
      onClick?: () => void;
    },
    ref,
  ) {
    const button = React.useRef<HTMLButtonElement>(null);
    React.useImperativeHandle(ref, () => ({
      containElement: (elem: EventTarget | null) =>
        Boolean(elem instanceof Node && button.current?.contains(elem)),
      focus: () => button.current?.focus(),
    }));
    return (
      <button
        ref={button}
        onClick={onClick}
      >
        {footerLabel}
      </button>
    );
  }),
}));

jest.mock('@/components/navigation/MainMenuModal', () => ({
  __esModule: true,
  default: (props: MockMainMenuModalProps) => mockMainMenuModal(props),
}));

jest.mock('@/components/profile-onboarding/LearnerProfileDialog', () => ({
  __esModule: true,
  default: (props: MockLearnerProfileDialogProps) =>
    mockLearnerProfileDialog(props),
}));

jest.mock('@/hooks/use-billing-data', () => ({
  __esModule: true,
  useBillingOverview: jest.fn(),
}));

jest.mock('@/hooks/use-tracking', () => ({
  __esModule: true,
  useTracking: () => ({
    trackEvent: mockTrackEvent,
  }),
}));

const mockUseBillingOverview = useBillingOverview as jest.Mock;
const mockMutateBillingOverview = jest.fn();
const mockGetReferralInviteProfile = api.getReferralInviteProfile as jest.Mock;

describe('SidebarContent', () => {
  const t = (key: string) => key;
  const findOperationsCourseLink = () =>
    screen.queryByRole('link', { name: 'common.core.courseManagement' });
  const findOperationsUserLink = () =>
    screen.queryByRole('link', { name: 'common.core.userManagement' });
  const baseProps = {
    footerRef: { current: null },
    userMenuOpen: false,
    onFooterClick: jest.fn(),
    onUserMenuClose: jest.fn(),
    onAboutCloseAutoFocus: jest.fn(),
    onPersonalInfoClick: jest.fn(),
    userMenuClassName: 'user-menu',
    billingOverviewLoading: false,
    billingOverview: undefined,
  };

  beforeEach(() => {
    baseProps.onFooterClick.mockReset();
    baseProps.onUserMenuClose.mockReset();
    baseProps.onPersonalInfoClick.mockReset();
    mockMainMenuModal.mockClear();
  });

  test('auto expands the operations menu when the course submenu is active', () => {
    render(
      <SidebarContent
        {...baseProps}
        menuItems={buildAdminMenuItems({ t, isOperator: true })}
        activePath='/admin/operations'
      />,
    );

    const operationsButton = screen.getByRole('button', {
      name: 'common.core.operations',
    });
    const courseLink = findOperationsCourseLink();

    expect(operationsButton).toHaveAttribute('aria-expanded', 'true');
    expect(courseLink).toBeDefined();
    expect(courseLink).toHaveAttribute('href', '/admin/operations');
    expect(courseLink).toHaveAttribute('aria-current', 'page');
    expect(findOperationsUserLink()).toHaveAttribute(
      'href',
      '/admin/operations/users',
    );
  });

  test('toggles the operations submenu open and closed', () => {
    render(
      <SidebarContent
        {...baseProps}
        menuItems={buildAdminMenuItems({ t, isOperator: true })}
        activePath='/admin'
      />,
    );

    const operationsButton = screen.getByRole('button', {
      name: 'common.core.operations',
    });

    expect(operationsButton).toHaveAttribute('aria-expanded', 'false');
    expect(findOperationsCourseLink()).toBeNull();

    fireEvent.click(operationsButton);

    expect(operationsButton).toHaveAttribute('aria-expanded', 'true');
    expect(findOperationsCourseLink()).toHaveAttribute(
      'href',
      '/admin/operations',
    );
    expect(findOperationsUserLink()).toHaveAttribute(
      'href',
      '/admin/operations/users',
    );

    fireEvent.click(operationsButton);

    expect(operationsButton).toHaveAttribute('aria-expanded', 'false');
    expect(findOperationsCourseLink()).toBeNull();
  });

  test('hides the billing card while the user menu popup is open', () => {
    render(
      <SidebarContent
        {...baseProps}
        userMenuOpen
        billingOverview={{
          creator_bid: 'creator-1',
          wallet: {
            available_credits: 12500,
            reserved_credits: 0,
            lifetime_granted_credits: 20000,
            lifetime_consumed_credits: 7500,
          },
          subscription: null,
          billing_alerts: [],
          trial_offer: {
            enabled: true,
            status: 'ineligible',
            product_bid: 'bill-product-plan-trial',
            product_code: 'creator-plan-trial',
            display_name: 'module.billing.package.free.title',
            description: 'module.billing.package.free.description',
            currency: 'CNY',
            price_amount: 0,
            credit_amount: 100,
            valid_days: 15,
            highlights: [
              'module.billing.package.features.free.publish',
              'module.billing.package.features.free.preview',
            ],
            starts_on_first_grant: true,
            granted_at: null,
            expires_at: null,
          },
        }}
        menuItems={buildAdminMenuItems({ t, isOperator: true })}
        activePath='/admin'
      />,
    );

    expect(
      screen.queryByTestId('admin-billing-sidebar-card'),
    ).not.toBeInTheDocument();
  });

  test('configures the shared user menu for the admin surface', () => {
    render(
      <SidebarContent
        {...baseProps}
        userMenuOpen
        menuItems={buildAdminMenuItems({ t, isOperator: false })}
        activePath='/admin'
      />,
    );

    expect(mockMainMenuModal).toHaveBeenLastCalledWith(
      expect.objectContaining({
        open: true,
        onPersonalInfoClick: baseProps.onPersonalInfoClick,
        surface: 'admin',
      }),
    );

    fireEvent.click(
      screen.getByRole('button', { name: openPersonalInfoLabel }),
    );

    expect(baseProps.onUserMenuClose).toHaveBeenCalledTimes(1);
    expect(baseProps.onPersonalInfoClick).toHaveBeenCalledTimes(1);
  });

  test('does not render operations submenu items for non-operators', () => {
    render(
      <SidebarContent
        {...baseProps}
        menuItems={buildAdminMenuItems({ t, isOperator: false })}
        activePath='/admin'
      />,
    );

    expect(
      screen.queryByRole('button', { name: 'common.core.operations' }),
    ).toBeNull();
    expect(findOperationsCourseLink()).toBeNull();
    expect(findOperationsUserLink()).toBeNull();
  });
});

describe('AdminLayout', () => {
  const childText = 'content';
  const openLearnerProfileSettings = () => {
    fireEvent.click(screen.getByRole('button', { name: footerLabel }));
    fireEvent.click(
      screen.getByRole('button', { name: openPersonalInfoLabel }),
    );
  };
  const buildBillingOverview = ({
    availableCredits = 12500,
    subscription = {
      subscription_bid: 'sub-1',
      product_bid: 'plan-1',
      product_code: 'creator-plan-monthly',
      status: 'active' as const,
      billing_provider: 'stripe' as const,
      current_period_start_at: '2026-04-01T00:00:00Z',
      current_period_end_at: '2026-05-01T00:00:00Z',
      grace_period_end_at: null,
      cancel_at_period_end: false,
      next_product_bid: null,
      last_renewed_at: null,
      last_failed_at: null,
    },
  }: {
    availableCredits?: number;
    subscription?: {
      subscription_bid: string;
      product_bid: string;
      product_code: string;
      status: 'active';
      billing_provider: 'stripe';
      current_period_start_at: string | null;
      current_period_end_at: string | null;
      grace_period_end_at: string | null;
      cancel_at_period_end: boolean;
      next_product_bid: string | null;
      last_renewed_at: string | null;
      last_failed_at: string | null;
    } | null;
  }) => ({
    creator_bid: 'creator-1',
    wallet: {
      available_credits: availableCredits,
      reserved_credits: 0,
      lifetime_granted_credits: 20000,
      lifetime_consumed_credits: 7500,
    },
    subscription,
    billing_alerts: [],
    trial_offer: {
      enabled: true,
      status: 'ineligible',
      product_bid: 'bill-product-plan-trial',
      product_code: 'creator-plan-trial',
      display_name: 'module.billing.package.free.title',
      description: 'module.billing.package.free.description',
      currency: 'CNY',
      price_amount: 0,
      credit_amount: 100,
      valid_days: 15,
      highlights: [
        'module.billing.package.features.free.publish',
        'module.billing.package.features.free.preview',
      ],
      starts_on_first_grant: true,
      granted_at: null,
      expires_at: null,
      welcome_dialog_acknowledged_at: null,
    },
  });

  beforeEach(() => {
    window.matchMedia = jest.fn().mockReturnValue({
      matches: false,
      addEventListener: jest.fn(),
      removeEventListener: jest.fn(),
    });
    mockTrackEvent.mockReset();
    document.title = '';
    mockUsePathname.mockReturnValue('/admin');
    mockApplyCreatorBranding.mockReset();
    mockRefreshUserInfo.mockReset();
    mockRefreshUserInfo.mockResolvedValue(undefined);
    mockMainMenuModal.mockClear();
    mockLearnerProfileDialog.mockClear();
    mockSearchParamsValue = '';
    mockI18nLanguage = 'en-US';
    mockTranslationPrefix = '';
    mockEnvState.logoWideUrl = '/logo.png';
    mockEnvState.logoHorizontal = '';
    mockEnvState.logoSquareUrl = '';
    mockEnvState.logoVertical = '';
    mockEnvState.homeUrl = 'https://creator.example.com/home';
    mockEnvState.contactUsUrl = 'https://ai-shifu.cn/contact.html';
    mockEnvState.billingEnabled = 'true';
    mockUserStoreState.isInitialized = true;
    mockUserStoreState.isGuest = false;
    mockUserStoreState.isLoggedIn = true;
    mockUserStoreState.userInfo = {
      user_id: 'user-1',
      is_operator: false,
    };
    Object.assign(window.location, {
      href: 'http://localhost:3000',
      pathname: '/',
      search: '',
    });
    mockMutateBillingOverview.mockReset();
    mockGetReferralInviteProfile.mockReset();
    mockGetReferralInviteProfile.mockResolvedValue({
      available: false,
    });
    mockUseBillingOverview.mockReturnValue({
      data: buildBillingOverview({}),
      error: undefined,
      isLoading: false,
      mutate: mockMutateBillingOverview,
    });
  });

  test('changes the default at the breakpoint and records only deliberate toggles', async () => {
    const media = {
      matches: false,
      addEventListener: jest.fn(),
      removeEventListener: jest.fn(),
    };
    (window.matchMedia as jest.Mock).mockReturnValue(media);
    await act(async () => {
      render(<AdminLayout>{childText}</AdminLayout>);
    });
    const toggle = screen.getByRole('button', {
      name: 'component.navigation.foldSidebar',
    });
    const courseLink = screen.getByTestId('admin-nav-shifu');
    courseLink.focus();
    media.matches = true;
    act(() => media.addEventListener.mock.calls[0][1]());
    expect(toggle).toHaveFocus();
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(courseLink).not.toBeVisible();
    expect(mockTrackEvent).not.toHaveBeenCalled();

    fireEvent.click(toggle);
    expect(courseLink).toBeVisible();
    expect(screen.getByTestId('admin-layout-content')).not.toBeVisible();
    fireEvent.keyDown(toggle, { key: 'Escape' });
    expect(screen.getByTestId('admin-layout-content')).toBeVisible();
    expect(mockTrackEvent.mock.calls).toEqual([
      ['admin_navigation_toggle', { layout: 'compact', expanded: true }],
      ['admin_navigation_toggle', { layout: 'compact', expanded: false }],
    ]);
    expect(JSON.stringify(mockTrackEvent.mock.calls)).not.toContain('user-1');

    fireEvent.click(toggle);
    fireEvent.click(courseLink);
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(mockTrackEvent).toHaveBeenCalledTimes(3);
    fireEvent.click(toggle);
    fireEvent.popState(window);
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    media.matches = false;
    act(() => media.addEventListener.mock.calls[0][1]());
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    expect(mockTrackEvent).toHaveBeenCalledTimes(4);
  });

  test('Escape closes the account menu before folding compact navigation', async () => {
    const media = {
      matches: true,
      addEventListener: jest.fn(),
      removeEventListener: jest.fn(),
    };
    (window.matchMedia as jest.Mock).mockReturnValue(media);
    await act(async () => {
      render(<AdminLayout>{childText}</AdminLayout>);
    });
    const toggle = screen.getByRole('button', {
      name: 'component.navigation.openSidebar',
    });
    fireEvent.click(toggle);
    const footer = screen.getByRole('button', { name: footerLabel });
    fireEvent.click(footer);
    footer.focus();
    expect(
      screen.getByRole('button', { name: openPersonalInfoLabel }),
    ).toBeVisible();
    expect(screen.getByTestId('admin-layout-content')).not.toBeVisible();

    fireEvent.keyDown(footer, { key: 'Escape' });

    expect(mockMainMenuModal.mock.calls.at(-1)?.[0].open).toBe(false);
    expect(
      screen.queryByRole('button', { name: openPersonalInfoLabel }),
    ).not.toBeInTheDocument();
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByTestId('admin-layout-content')).not.toBeVisible();
    expect(mockTrackEvent.mock.calls).toEqual([
      ['admin_navigation_toggle', { layout: 'compact', expanded: true }],
    ]);

    fireEvent.keyDown(footer, { key: 'Escape' });
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(screen.getByTestId('admin-layout-content')).toBeVisible();
    expect(mockTrackEvent.mock.calls).toEqual([
      ['admin_navigation_toggle', { layout: 'compact', expanded: true }],
      ['admin_navigation_toggle', { layout: 'compact', expanded: false }],
    ]);
  });

  test('expanded sidebar width and destination collapse follow the compact breakpoint', async () => {
    const media = {
      matches: false,
      addEventListener: jest.fn(),
      removeEventListener: jest.fn(),
    };
    (window.matchMedia as jest.Mock).mockReturnValue(media);
    await act(async () => {
      render(<AdminLayout>{childText}</AdminLayout>);
    });
    const aside = screen.getByRole('complementary');
    const toggle = screen.getByRole('button', {
      name: 'component.navigation.foldSidebar',
    });

    expect(aside).toHaveClass('w-[280px]');
    expect(aside).not.toHaveClass('w-full');
    expect(aside.className).not.toContain('sm:');
    fireEvent.click(screen.getByTestId('admin-nav-orders'));
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByTestId('admin-layout-content')).toBeVisible();

    media.matches = true;
    act(() => media.addEventListener.mock.calls[0][1]());
    fireEvent.click(toggle);
    expect(aside).toHaveClass('w-full');
    expect(aside).not.toHaveClass('w-[280px]');
    expect(aside).not.toHaveClass('sm:w-[280px]');
    expect(screen.getByTestId('admin-layout-content')).not.toBeVisible();
    fireEvent.click(screen.getByTestId('admin-nav-shifu'));
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(screen.getByTestId('admin-layout-content')).toBeVisible();
  });

  test('modifier clicks on course and order links do not fold compact navigation', async () => {
    const media = {
      matches: true,
      addEventListener: jest.fn(),
      removeEventListener: jest.fn(),
    };
    (window.matchMedia as jest.Mock).mockReturnValue(media);
    await act(async () => {
      render(<AdminLayout>{childText}</AdminLayout>);
    });
    const toggle = screen.getByRole('button', {
      name: 'component.navigation.openSidebar',
    });
    fireEvent.click(toggle);
    const courseLink = screen.getByTestId('admin-nav-shifu');
    const orderLink = screen.getByTestId('admin-nav-orders');

    const modifierClicks = [
      new MouseEvent('click', {
        bubbles: true,
        cancelable: true,
        metaKey: true,
      }),
      new MouseEvent('click', {
        bubbles: true,
        cancelable: true,
        ctrlKey: true,
      }),
      new MouseEvent('click', {
        bubbles: true,
        cancelable: true,
        shiftKey: true,
      }),
      new MouseEvent('click', {
        bubbles: true,
        cancelable: true,
        altKey: true,
      }),
      new MouseEvent('click', {
        bubbles: true,
        cancelable: true,
        button: 1,
        which: 2,
      } as MouseEventInit),
    ];
    const preventedBeforeBrowserNavigation: boolean[] = [];
    const keepJsdomFromFollowingTheLink = (event: MouseEvent) => {
      preventedBeforeBrowserNavigation.push(event.defaultPrevented);
      event.preventDefault();
    };
    window.addEventListener('click', keepJsdomFromFollowingTheLink);
    try {
      modifierClicks.forEach((event, index) => {
        act(() => {
          (index % 2 === 0 ? courseLink : orderLink).dispatchEvent(event);
        });
      });
    } finally {
      window.removeEventListener('click', keepJsdomFromFollowingTheLink);
    }

    expect({
      expanded: toggle.getAttribute('aria-expanded'),
      contentHidden: screen.getByTestId('admin-layout-content').hidden,
      prevented: preventedBeforeBrowserNavigation,
      trackedToggles: mockTrackEvent.mock.calls.length,
    }).toEqual({
      expanded: 'true',
      contentHidden: true,
      prevented: [false, false, false, false, false],
      trackedToggles: 1,
    });

    const inAppClick = new MouseEvent('click', {
      bubbles: true,
      cancelable: true,
    });
    act(() => {
      orderLink.dispatchEvent(inAppClick);
    });
    expect(inAppClick.defaultPrevented).toBe(true);
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(screen.getByTestId('admin-layout-content')).toBeVisible();
  });

  test.each([false, true])(
    'restores About focus to the visible sidebar control (folded=%s)',
    async folded => {
      const media = {
        matches: false,
        addEventListener: jest.fn(),
        removeEventListener: jest.fn(),
      };
      (window.matchMedia as jest.Mock).mockReturnValue(media);
      await act(async () => {
        render(<AdminLayout>{childText}</AdminLayout>);
      });
      const footer = screen.getByRole('button', { name: footerLabel });
      const toggle = screen.getByRole('button', {
        name: 'component.navigation.foldSidebar',
      });
      fireEvent.click(footer);
      if (folded) {
        media.matches = true;
        act(() => media.addEventListener.mock.calls[0][1]());
        expect(footer).not.toBeVisible();
      }
      const menuProps = mockMainMenuModal.mock.calls.at(-1)?.[0];
      menuProps?.onAboutCloseAutoFocus?.();
      expect(folded ? toggle : footer).toHaveFocus();
    },
  );

  test('keeps wide navigation usable when tracking throws or rejects', async () => {
    mockTrackEvent
      .mockImplementationOnce(() => {
        throw new Error('unavailable');
      })
      .mockRejectedValueOnce(new Error('unavailable'));
    await act(async () => {
      render(<AdminLayout>{childText}</AdminLayout>);
    });
    const toggle = screen.getByRole('button', {
      name: 'component.navigation.foldSidebar',
    });
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(screen.getByTestId('admin-layout-content')).toBeVisible();
    fireEvent.click(toggle);
    expect(screen.getByTestId('admin-nav-shifu')).toBeVisible();
    expect(mockTrackEvent.mock.calls).toEqual([
      ['admin_navigation_toggle', { layout: 'wide', expanded: false }],
      ['admin_navigation_toggle', { layout: 'wide', expanded: true }],
    ]);
  });

  test('omits sidebar analytics until the authenticated account resolves', () => {
    mockUserStoreState.isGuest = true;
    render(<AdminLayout>{childText}</AdminLayout>);
    fireEvent.click(
      screen.getByRole('button', { name: 'component.navigation.foldSidebar' }),
    );
    expect(mockTrackEvent).not.toHaveBeenCalled();
  });

  test('shows sidebar loading placeholder before user state is ready', () => {
    mockUserStoreState.isInitialized = false;
    mockUserStoreState.userInfo = null as unknown as {
      user_id: string;
      is_operator: false;
    };

    render(
      <AdminLayout>
        <div>{childText}</div>
      </AdminLayout>,
    );

    expect(screen.getByTestId('admin-sidebar-loading')).toHaveAttribute(
      'aria-hidden',
      'true',
    );
    expect(
      screen.queryByRole('link', { name: 'common.core.shifu' }),
    ).not.toBeInTheDocument();
  });

  test('keeps sidebar in loading state for guests before redirect completes', () => {
    mockUserStoreState.isInitialized = true;
    mockUserStoreState.isGuest = true;
    mockUserStoreState.isLoggedIn = false;
    mockUserStoreState.userInfo = null as unknown as {
      user_id: string;
      is_operator: false;
    };

    render(
      <AdminLayout>
        <div>{childText}</div>
      </AdminLayout>,
    );

    expect(screen.getByTestId('admin-sidebar-loading')).toHaveAttribute(
      'aria-hidden',
      'true',
    );
    expect(
      screen.queryByRole('link', { name: 'common.core.shifu' }),
    ).not.toBeInTheDocument();
  });

  test('keeps sidebar loading when user info is missing after initialization', () => {
    mockUserStoreState.isInitialized = true;
    mockUserStoreState.isGuest = false;
    mockUserStoreState.isLoggedIn = true;
    mockUserStoreState.userInfo = null as unknown as {
      user_id: string;
      is_operator: false;
    };

    render(
      <AdminLayout>
        <div>{childText}</div>
      </AdminLayout>,
    );

    expect(screen.getByTestId('admin-sidebar-loading')).toHaveAttribute(
      'aria-hidden',
      'true',
    );
    expect(
      screen.queryByRole('link', { name: 'common.core.shifu' }),
    ).not.toBeInTheDocument();
    expect(window.location.href).toBe('http://localhost:3000');
  });

  test('refreshes sidebar menu labels when the active language changes', () => {
    mockUserStoreState.userInfo = {
      user_id: 'user-1',
      is_operator: true,
    };
    mockI18nLanguage = 'en-US';
    mockTranslationPrefix = 'en:';

    const { rerender } = render(
      <AdminLayout>
        <div>{childText}</div>
      </AdminLayout>,
    );

    fireEvent.click(
      screen.getByRole('button', { name: 'en:common.core.operations' }),
    );
    expect(
      screen.getByRole('link', { name: 'en:common.core.courseManagement' }),
    ).toBeInTheDocument();

    mockI18nLanguage = 'zh-CN';
    mockTranslationPrefix = 'zh:';
    rerender(
      <AdminLayout>
        <div>{childText}</div>
      </AdminLayout>,
    );

    expect(
      screen.getByRole('link', { name: 'zh:common.core.courseManagement' }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('link', { name: 'en:common.core.courseManagement' }),
    ).not.toBeInTheDocument();
  });

  test('opens learner profile settings for the current account and refreshes user info after save', async () => {
    render(
      <AdminLayout>
        <div>{childText}</div>
      </AdminLayout>,
    );

    expect(
      screen.queryByTestId('learner-profile-dialog'),
    ).not.toBeInTheDocument();
    openLearnerProfileSettings();

    expect(screen.getByTestId('learner-profile-dialog')).toHaveAttribute(
      'data-auto-start-collection',
      'false',
    );
    expect(screen.getByTestId('learner-profile-dialog')).toHaveAttribute(
      'data-exit-policy',
      'dismissible',
    );
    expect(screen.getByTestId('learner-profile-dialog')).toHaveAttribute(
      'data-scope',
      'user-1',
    );

    fireEvent.click(
      screen.getByRole('button', { name: savePersonalInfoLabel }),
    );

    await waitFor(() => {
      expect(mockRefreshUserInfo).toHaveBeenCalledTimes(1);
      expect(
        screen.queryByTestId('learner-profile-dialog'),
      ).not.toBeInTheDocument();
    });
  });

  test('closes learner profile settings when dismissed', async () => {
    render(
      <AdminLayout>
        <div>{childText}</div>
      </AdminLayout>,
    );

    openLearnerProfileSettings();
    fireEvent.click(
      screen.getByRole('button', { name: dismissPersonalInfoLabel }),
    );

    await waitFor(() => {
      expect(
        screen.queryByTestId('learner-profile-dialog'),
      ).not.toBeInTheDocument();
    });
    expect(mockRefreshUserInfo).not.toHaveBeenCalled();
  });

  test('unmounts learner profile settings across account and login changes', async () => {
    const { rerender } = render(
      <AdminLayout>
        <div>{childText}</div>
      </AdminLayout>,
    );

    openLearnerProfileSettings();
    expect(screen.getByTestId('learner-profile-dialog')).toHaveAttribute(
      'data-scope',
      'user-1',
    );

    mockUserStoreState.userInfo = {
      user_id: 'user-2',
      is_operator: false,
    };
    rerender(
      <AdminLayout>
        <div>{childText}</div>
      </AdminLayout>,
    );

    await waitFor(() => {
      expect(
        screen.queryByTestId('learner-profile-dialog'),
      ).not.toBeInTheDocument();
    });
    expect(mockLearnerProfileDialog).not.toHaveBeenCalledWith(
      expect.objectContaining({ draftStorageScope: 'user-2' }),
    );

    openLearnerProfileSettings();
    expect(screen.getByTestId('learner-profile-dialog')).toHaveAttribute(
      'data-scope',
      'user-2',
    );

    mockUserStoreState.isLoggedIn = false;
    rerender(
      <AdminLayout>
        <div>{childText}</div>
      </AdminLayout>,
    );

    await waitFor(() => {
      expect(
        screen.queryByTestId('learner-profile-dialog'),
      ).not.toBeInTheDocument();
    });

    mockUserStoreState.isLoggedIn = true;
    rerender(
      <AdminLayout>
        <div>{childText}</div>
      </AdminLayout>,
    );

    await waitFor(() => {
      expect(
        screen.queryByTestId('learner-profile-dialog'),
      ).not.toBeInTheDocument();
    });
  });

  test('restores the admin document title after same-route search params update on orders page', async () => {
    mockUsePathname.mockReturnValue('/admin/orders');

    const { rerender } = render(
      <AdminLayout>
        <div>{childText}</div>
      </AdminLayout>,
    );

    await waitFor(() => {
      expect(document.title).toBe('common.core.adminTitle');
    });

    document.title = 'AI-Shifu';
    mockSearchParamsValue = 'status=';

    rerender(
      <AdminLayout>
        <div>{childText}</div>
      </AdminLayout>,
    );

    await waitFor(() => {
      expect(document.title).toBe('common.core.adminTitle');
    });
  });

  test('renders the shared contact side rail for admin routes', () => {
    render(
      <AdminLayout>
        <div>{childText}</div>
      </AdminLayout>,
    );

    const contactLink = screen.getByRole('link', {
      name: CONTACT_RAIL_I18N_KEY,
    });

    expect(contactLink).toHaveAttribute(
      'href',
      'https://ai-shifu.cn/contact.html',
    );
    expect(contactLink).toHaveAttribute('target', '_blank');
    expect(contactLink).toHaveAttribute('rel', 'noopener noreferrer');
  });

  test('does not render the shared contact side rail when contact url is empty', () => {
    mockEnvState.contactUsUrl = '';

    render(
      <AdminLayout>
        <div>{childText}</div>
      </AdminLayout>,
    );

    expect(
      screen.queryByRole('link', { name: CONTACT_RAIL_I18N_KEY }),
    ).not.toBeInTheDocument();
  });

  test('redirects guests to login from admin routes handled only by the layout', async () => {
    mockUserStoreState.isInitialized = true;
    mockUserStoreState.isGuest = true;
    mockUserStoreState.isLoggedIn = false;
    mockUserStoreState.userInfo = null as unknown as {
      user_id: string;
      is_operator: false;
    };
    Object.assign(window.location, {
      href: '',
      pathname: '/admin/billing',
      search: '?tab=details',
    });

    render(
      <AdminLayout>
        <div>{childText}</div>
      </AdminLayout>,
    );

    await waitFor(() => {
      expect(window.location.href).toContain(
        '/login?redirect=%2Fadmin%2Fbilling%3Ftab%3Ddetails',
      );
    });
  });

  test('keeps sidebar loading until user info resolves after initialization', () => {
    mockUserStoreState.isInitialized = true;
    mockUserStoreState.isGuest = false;
    mockUserStoreState.isLoggedIn = true;
    mockUserStoreState.userInfo = null as unknown as {
      user_id: string;
      is_operator: false;
    };

    render(
      <AdminLayout>
        <div>{childText}</div>
      </AdminLayout>,
    );

    expect(screen.getByTestId('admin-sidebar-loading')).toHaveAttribute(
      'aria-hidden',
      'true',
    );
    expect(
      screen.queryByRole('link', { name: 'common.core.shifu' }),
    ).not.toBeInTheDocument();
  });

  test('links the admin logo to the configured home URL', () => {
    render(
      <AdminLayout>
        <div>{childText}</div>
      </AdminLayout>,
    );

    const homeLink = screen.getByRole('link', { name: 'common.core.home' });
    expect(homeLink).toHaveAttribute(
      'href',
      'https://creator.example.com/home',
    );
    expect(homeLink).toHaveAttribute('target', '_blank');
    expect(homeLink.querySelectorAll('img[alt=""]')).toHaveLength(2);
  });

  test.each([
    ['https://app.ai-shifu.test', '/platform-logo.png', '/admin'],
    [
      'https://academy.example.test',
      '/academy-logo.png',
      'https://academy.example.test/home',
    ],
  ])(
    'keeps runtime host branding on %s across account and admin route changes',
    (origin, logoUrl, homeUrl) => {
      Object.assign(window.location, { href: `${origin}/admin`, origin });
      mockEnvState.logoWideUrl = logoUrl;
      mockEnvState.homeUrl = homeUrl;

      const { rerender } = render(
        <AdminLayout>
          <div>{childText}</div>
        </AdminLayout>,
      );

      const expectHostBranding = () => {
        const homeLink = screen.getByRole('link', { name: 'common.core.home' });
        expect(homeLink.querySelector('img')).toHaveAttribute('src', logoUrl);
        expect(homeLink).toHaveAttribute('href', homeUrl);
        expect(mockApplyCreatorBranding).not.toHaveBeenCalled();
      };

      expectHostBranding();
      mockUserStoreState.userInfo = {
        user_id: 'other-creator',
        is_operator: true,
      };
      mockUsePathname.mockReturnValue('/admin/operations/billing');
      rerender(
        <AdminLayout>
          <div>{childText}</div>
        </AdminLayout>,
      );

      expectHostBranding();
    },
  );

  test('renders the billing navigation entry and membership card with credits', () => {
    render(
      <AdminLayout>
        <div data-testid='child-content' />
      </AdminLayout>,
    );

    expect(document.documentElement).toHaveClass('admin-mode');
    expect(document.body).toHaveClass('admin-mode');
    expect(screen.getByTestId('admin-layout-content')).toHaveClass(
      'overflow-y-auto',
    );
    expect(
      screen.getByTestId('admin-layout-content').parentElement,
    ).toHaveClass('h-dvh', 'overflow-hidden');
    expect(
      screen.getByTestId('admin-layout-content').firstElementChild,
    ).toHaveClass('box-border');
    expect(screen.getByTestId('admin-sidebar-nav')).toHaveClass('flex-1');
    expect(
      screen.getByTestId('admin-billing-sidebar-card'),
    ).toBeInTheDocument();
    expect(
      screen.getByText('module.billing.sidebar.summaryTitle'),
    ).toBeInTheDocument();
    expect(
      screen.getByText('module.billing.sidebar.nonMemberBalanceTitle'),
    ).toBeInTheDocument();
    expect(screen.getByText('12,500')).toBeInTheDocument();
    const billingCard = screen.getByTestId('admin-billing-sidebar-card');
    expect(billingCard).not.toHaveAttribute('role');
    expect(billingCard).not.toHaveAttribute('tabindex');
    const packagesLink = screen.getByRole('link', {
      name: 'module.billing.sidebar.summaryTitle module.billing.sidebar.upgradeCta',
    });
    const detailsLink = screen.getByRole('link', {
      name: 'module.billing.sidebar.usageCta',
    });
    expect(packagesLink).toHaveAttribute('href', '/admin/billing?tab=packages');
    expect(packagesLink).not.toContainElement(detailsLink);
    expect(detailsLink).toHaveAttribute('href', '/admin/billing?tab=details');
    expect(
      screen.queryByText('module.billing.sidebar.subscriptionStatusLabel'),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText('module.billing.sidebar.cta'),
    ).not.toBeInTheDocument();
  });

  test('does not render the billing card when billing is disabled', () => {
    mockEnvState.billingEnabled = 'false';

    render(
      <AdminLayout>
        <div data-testid='child-content' />
      </AdminLayout>,
    );

    expect(
      screen.queryByTestId('admin-billing-sidebar-card'),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByTestId('admin-billing-sidebar-primary-link'),
    ).not.toBeInTheDocument();
  });

  test('hides referral invite navigation when campaign is unavailable', async () => {
    mockGetReferralInviteProfile.mockResolvedValueOnce({
      available: false,
    });

    render(
      <AdminLayout>
        <div data-testid='child-content' />
      </AdminLayout>,
    );

    await waitFor(() =>
      expect(mockGetReferralInviteProfile).toHaveBeenCalledTimes(1),
    );

    expect(
      screen.queryByRole('link', { name: 'common.core.referralInvitation' }),
    ).not.toBeInTheDocument();
  });

  test('shows referral invite navigation when campaign is available', async () => {
    mockGetReferralInviteProfile.mockResolvedValueOnce({
      available: true,
      invite_url: 'https://app.example.com/invite/AB12CD34',
    });

    render(
      <AdminLayout>
        <div data-testid='child-content' />
      </AdminLayout>,
    );

    expect(
      await screen.findByRole('link', {
        name: 'common.core.referralInvitation',
      }),
    ).toHaveAttribute('href', '/admin/referral');
  });

  test('renders zero when available credits are zero', () => {
    mockUseBillingOverview.mockReturnValue({
      data: buildBillingOverview({ availableCredits: 0, subscription: null }),
      error: undefined,
      isLoading: false,
      mutate: mockMutateBillingOverview,
    });

    render(
      <AdminLayout>
        <div data-testid='child-content' />
      </AdminLayout>,
    );

    expect(
      screen.getByText('module.billing.sidebar.nonMemberBalanceTitle'),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('link', {
        name: 'module.billing.sidebar.summaryTitle module.billing.sidebar.upgradeCta',
      }),
    ).toHaveAttribute('href', '/admin/billing?tab=packages');
    expect(
      screen.getByTestId('admin-billing-sidebar-balance'),
    ).toHaveTextContent('0');
    expect(
      screen.queryByText('module.billing.sidebar.placeholderValue'),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole('link', {
        name: 'module.billing.sidebar.usageCta',
      }),
    ).toHaveAttribute('href', '/admin/billing?tab=details');
  });

  test('keeps the generic billing title for yearly subscription plans', () => {
    mockUseBillingOverview.mockReturnValue({
      data: buildBillingOverview({
        subscription: {
          subscription_bid: 'sub-yearly',
          product_bid: 'plan-yearly',
          product_code: 'creator-plan-yearly',
          status: 'active',
          billing_provider: 'stripe',
          current_period_start_at: '2026-01-01T00:00:00Z',
          current_period_end_at: '2027-01-01T00:00:00Z',
          grace_period_end_at: null,
          cancel_at_period_end: false,
          next_product_bid: null,
          last_renewed_at: null,
          last_failed_at: null,
        },
      }),
      error: undefined,
      isLoading: false,
      mutate: mockMutateBillingOverview,
    });

    render(
      <AdminLayout>
        <div data-testid='child-content' />
      </AdminLayout>,
    );

    expect(
      screen.getByText('module.billing.sidebar.summaryTitle'),
    ).toBeInTheDocument();
  });
});
