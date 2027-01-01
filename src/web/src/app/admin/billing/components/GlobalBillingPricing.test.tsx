import React from 'react';
import { act, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { SWRConfig } from 'swr';
import api from '@/api';
import { openBillingCheckoutUrl } from '@/lib/billing';
import { rememberStripeBillingOrderForAnalytics } from '@/lib/stripe-storage';
import type {
  BillingCatalogCampaign,
  BillingPlan,
  BillingSubscription,
  BillingTopupProduct,
} from '@/types/billing';
import {
  GLOBAL_BILLING_PRODUCT_CODES,
  GlobalBillingPricing,
} from './GlobalBillingPricing';

const mockTrackEvent = jest.fn();
const mockToast = jest.fn();
let mockBillingSubscription: BillingSubscription | null = null;
let mockBillingOverview:
  | { subscription: BillingSubscription | null }
  | undefined;
let mockResolvedLanguage = 'zh-CN';

jest.mock('@/hooks/use-tracking', () => ({
  useTracking: () => ({ trackEvent: mockTrackEvent }),
}));

jest.mock('@/hooks/use-toast', () => ({
  toast: (...args: unknown[]) => mockToast(...args),
}));

jest.mock('@/hooks/use-billing-data', () => ({
  useBillingOverview: () => ({
    data: mockBillingOverview,
  }),
}));

jest.mock('@/api', () => ({
  __esModule: true,
  default: {
    getBillingCatalog: jest.fn(),
    checkoutBillingSubscription: jest.fn(),
    checkoutBillingTopup: jest.fn(),
  },
}));

jest.mock('@/components/ui/Tabs', () => {
  const ReactModule = jest.requireActual('react') as typeof React;
  const TabsContext = ReactModule.createContext<{
    value: string;
    onValueChange?: (value: string) => void;
  }>({ value: '' });

  return {
    Tabs: ({
      children,
      value,
      onValueChange,
    }: {
      children: React.ReactNode;
      value: string;
      onValueChange?: (value: string) => void;
    }) => (
      <TabsContext.Provider value={{ value, onValueChange }}>
        <div>{children}</div>
      </TabsContext.Provider>
    ),
    TabsList: ({ children }: { children: React.ReactNode }) => (
      <div role='tablist'>{children}</div>
    ),
    TabsTrigger: ({
      children,
      value,
    }: {
      children: React.ReactNode;
      value: string;
    }) => {
      const context = ReactModule.useContext(TabsContext);
      return (
        <button
          role='tab'
          aria-selected={context.value === value}
          onClick={() => context.onValueChange?.(value)}
        >
          {children}
        </button>
      );
    },
    TabsContent: ({
      children,
      value,
    }: {
      children: React.ReactNode;
      value: string;
    }) => {
      const context = ReactModule.useContext(TabsContext);
      return context.value === value ? <div>{children}</div> : null;
    },
  };
});

jest.mock('@/lib/billing', () => {
  const actual = jest.requireActual('@/lib/billing');
  return {
    ...actual,
    openBillingCheckoutUrl: jest.fn(),
  };
});

jest.mock('@/lib/stripe-storage', () => ({
  rememberStripeBillingOrderForAnalytics: jest.fn(),
}));

jest.mock('react-i18next', () => ({
  useTranslation: () => {
    const translate = (key: string, options?: Record<string, unknown>) => {
      const labels: Record<string, string> = {
        'module.billing.globalPricing.actions.buyCredits': 'Buy credits',
        'module.billing.globalPricing.actions.choosePlan': 'Choose plan',
        'module.billing.globalPricing.actions.checkoutLoading':
          'Opening checkout...',
        'module.billing.globalPricing.actions.cycleSwitchDisabled':
          'Billing cycle change unavailable',
        'module.billing.globalPricing.actions.viewMonthly': 'View monthly plan',
        'module.billing.globalPricing.monthlyOnly': 'Monthly only',
        'module.billing.checkout.unsupported':
          'This payment method is not available right now.',
        'module.billing.checkout.redirect.creating': 'Creating your order...',
        'module.billing.checkout.redirect.description':
          'Please keep this page open. If it does not redirect automatically, use the button below to try again.',
        'module.billing.checkout.redirect.openingStripe':
          'Opening Stripe secure checkout...',
        'module.billing.checkout.redirect.retry': 'Open checkout again',
        'module.billing.package.intervalTabs.yearly': 'Yearly Plans',
        'module.billing.package.intervalTabs.monthly': 'Monthly Plans',
        'module.billing.package.topup.noteFrozen':
          'Credit pack credits can be used only when the account has an active credit plan.',
        'module.billing.package.topup.noteInstant':
          'Credits take effect immediately after purchase and never expire.',
        'module.billing.package.footnote.learningTime':
          'These estimates are based on historical data and are for reference only. Course content, the selected model and interactions all affect actual credit usage. If speech synthesis is enabled, more credits will be used.',
        'module.billing.package.learningTime.label': 'Estimated learning time',
        'module.billing.catalog.badges.recommended': 'Hot',
        'module.billing.globalPricing.plans.business.name': 'Business',
        'module.billing.globalPricing.plans.growth.name': 'Growth',
        'module.billing.globalPricing.plans.scale.name': 'Scale',
        'module.billing.globalPricing.plans.studio.name': 'Studio',
        'module.billing.package.intervalTabs.topup': 'Credit Packs',
        'module.billing.package.intervalTabs.plans': 'Credit Plans',
        'module.billing.package.actions.currentSubscription':
          'Current subscription',
        'module.billing.package.actions.downgradeDisabled':
          'Downgrade unavailable',
        'module.billing.package.actions.monthlySwitchDisabled':
          'Monthly billing unavailable',
        'module.billing.package.actions.upgradeNow': 'Upgrade now',
        'module.billing.globalPricing.actions.waitingPlanUpgradeDisabled':
          'Upgrade unavailable while a plan is waiting',
        'module.billing.package.campaign.discountBadge': 'Discounted price',
        'module.billing.package.campaign.paymentOnly':
          'The offer applies only to this payment.',
        'module.billing.package.table.featuresRowLabel': 'Entitlements',
        'module.billing.package.table.validityRowLabel': 'Credit validity',
        'module.billing.catalog.labels.perMonth': 'monthly',
        'module.billing.catalog.labels.perYear': 'yearly',
        'module.billing.package.features.common.allTeachingAndLearning':
          'All teaching & research features',
        'module.billing.package.features.common.higherConcurrency':
          'Higher concurrency support',
        'module.billing.package.features.pro.branding': 'Custom branding',
        'module.billing.package.features.pro.customDomain': 'Custom domain',
        'module.billing.package.features.pro.techPriority':
          'Priority technical support',
        'module.billing.package.features.premium.dedicatedSupport':
          'Dedicated technical support',
        'module.billing.package.features.premium.onboarding':
          'Exclusive course-building training session',
      };
      if (key === 'module.billing.globalPricing.annualSavings') {
        return `Save ${options?.amount} per year compared with monthly billing`;
      }
      if (key === 'module.billing.globalPricing.renewalPrice') {
        return `Then renews at ${options?.price} / ${options?.period}.`;
      }
      if (key === 'module.billing.package.validityShort.monthly') {
        return `${options?.count} month`;
      }
      if (key === 'module.billing.package.validityShort.yearly') {
        return `${options?.count} year`;
      }
      if (key === 'module.billing.package.campaign.bonusBadge') {
        return `${options?.credits} bonus credits`;
      }
      if (key === 'module.billing.package.topup.creditLabel') {
        return `${options?.credits} credits`;
      }
      if (
        key === 'module.billing.package.learningTime.value' ||
        key === 'module.billing.package.learningTime.compactValue'
      ) {
        return `About ${options?.minutes} minutes`;
      }
      return labels[key] || key;
    };

    return {
      t: translate,
      i18n: {
        getFixedT: () => translate,
        language: mockResolvedLanguage,
        resolvedLanguage: mockResolvedLanguage,
      },
    };
  },
}));

const mockGetBillingCatalog = api.getBillingCatalog as jest.Mock;
const mockCheckoutSubscription = api.checkoutBillingSubscription as jest.Mock;
const mockCheckoutTopup = api.checkoutBillingTopup as jest.Mock;
const mockOpenBillingCheckoutUrl = openBillingCheckoutUrl as jest.Mock;
const mockRememberStripeBillingOrderForAnalytics =
  rememberStripeBillingOrderForAnalytics as jest.Mock;

function plan(
  productCode: string,
  billingInterval: 'month' | 'year',
  priceAmount: number,
  creditAmount: number,
  campaign?: BillingCatalogCampaign | null,
): BillingPlan {
  return {
    product_bid: `bid-${productCode}`,
    product_code: productCode,
    product_type: 'plan',
    display_name: productCode,
    description: productCode,
    billing_interval: billingInterval,
    billing_interval_count: 1,
    currency: 'USD',
    price_amount: priceAmount,
    credit_amount: creditAmount,
    auto_renew_enabled: true,
    campaign,
  };
}

function creditPack(
  productCode: string,
  priceAmount: number,
  creditAmount: number,
  campaign?: BillingCatalogCampaign | null,
): BillingTopupProduct {
  return {
    product_bid: `bid-${productCode}`,
    product_code: productCode,
    product_type: 'topup',
    display_name: productCode,
    description: productCode,
    currency: 'USD',
    price_amount: priceAmount,
    credit_amount: creditAmount,
    campaign,
  };
}

function discountCampaign(campaignPriceAmount: number): BillingCatalogCampaign {
  return {
    campaign_bid: `campaign-${campaignPriceAmount}`,
    benefit_type: 'discount',
    discount_type: 'fixed',
    discount_amount: 1000,
    discount_percent: 0,
    campaign_price_amount: campaignPriceAmount,
    bonus_credit_amount: 0,
  };
}

function buildGlobalCatalog() {
  return {
    plans: [
      plan(GLOBAL_BILLING_PRODUCT_CODES.studioMonthly, 'month', 5900, 1000),
      plan(GLOBAL_BILLING_PRODUCT_CODES.growthMonthly, 'month', 22900, 4000),
      plan(GLOBAL_BILLING_PRODUCT_CODES.growthAnnual, 'year', 219900, 50000),
      plan(GLOBAL_BILLING_PRODUCT_CODES.businessMonthly, 'month', 41900, 8000),
      plan(GLOBAL_BILLING_PRODUCT_CODES.businessAnnual, 'year', 399900, 100000),
      plan(GLOBAL_BILLING_PRODUCT_CODES.scaleMonthly, 'month', 83900, 18000),
      plan(GLOBAL_BILLING_PRODUCT_CODES.scaleAnnual, 'year', 799900, 220000),
    ],
    topups: [
      creditPack(GLOBAL_BILLING_PRODUCT_CODES.credits250, 2900, 250),
      creditPack(GLOBAL_BILLING_PRODUCT_CODES.credits3000, 27900, 3000),
    ],
  };
}

function renderPricing() {
  return render(
    <SWRConfig value={{ provider: () => new Map() }}>
      <GlobalBillingPricing />
    </SWRConfig>,
  );
}

describe('GlobalBillingPricing', () => {
  beforeEach(() => {
    mockGetBillingCatalog.mockReset();
    mockCheckoutSubscription.mockReset();
    mockCheckoutTopup.mockReset();
    mockTrackEvent.mockReset();
    mockToast.mockReset();
    mockOpenBillingCheckoutUrl.mockReset();
    mockRememberStripeBillingOrderForAnalytics.mockReset();
    mockBillingSubscription = null;
    mockBillingOverview = {
      subscription: mockBillingSubscription,
    };
    mockResolvedLanguage = 'zh-CN';
    mockGetBillingCatalog.mockResolvedValue(buildGlobalCatalog());
  });

  test('announces catalog loading until the plan cards are ready', async () => {
    let resolveCatalog!: (
      catalog: ReturnType<typeof buildGlobalCatalog>,
    ) => void;
    mockGetBillingCatalog.mockReturnValue(
      new Promise(resolve => {
        resolveCatalog = resolve;
      }),
    );
    renderPricing();

    expect(screen.getByRole('status')).toHaveTextContent(
      'module.billing.package.loading',
    );
    await act(async () => {
      resolveCatalog(buildGlobalCatalog());
    });
    expect(await screen.findByTestId('global-plan-growth')).toBeInTheDocument();
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });

  test('renders annual plans with learning minutes and one shared explanatory note', async () => {
    renderPricing();

    const studio = await screen.findByTestId('global-plan-studio');
    const growth = screen.getByTestId('global-plan-growth');
    const business = screen.getByTestId('global-plan-business');
    const scale = screen.getByTestId('global-plan-scale');
    for (const tier of ['studio', 'growth', 'business', 'scale']) {
      expect(
        screen.getByTestId(`global-plan-${tier}-title`),
      ).toBeInTheDocument();
      expect(
        screen.getByTestId(`global-plan-${tier}-price`),
      ).toBeInTheDocument();
      expect(
        screen.getByTestId(`global-plan-${tier}-credits`),
      ).toBeInTheDocument();
      expect(
        screen.getByTestId(`global-plan-${tier}-action`),
      ).toBeInTheDocument();
      expect(
        screen.getByTestId(`global-plan-${tier}-estimate`),
      ).toBeInTheDocument();
      expect(
        screen.getByTestId(`global-plan-${tier}-benefits`),
      ).toBeInTheDocument();
    }

    expect(within(studio).getByText('$59')).toBeInTheDocument();
    expect(within(studio).getByText('Monthly only')).toBeInTheDocument();
    expect(within(studio).queryByText(/Save /)).not.toBeInTheDocument();
    expect(within(studio).getByText('About 6,000 minutes')).toBeInTheDocument();
    expect(within(growth).getByText('$2,199')).toBeInTheDocument();
    expect(
      within(growth).getByText(
        'Save $549 per year compared with monthly billing',
      ),
    ).toBeInTheDocument();
    expect(within(growth).getByText('50,000 credits')).toBeInTheDocument();
    expect(within(growth).getByText('About 30 万 minutes')).toBeInTheDocument();
    expect(within(business).getByText('$3,999')).toBeInTheDocument();
    expect(
      within(business).getByText(
        'Save $1,029 per year compared with monthly billing',
      ),
    ).toBeInTheDocument();
    expect(within(business).getByText('Hot')).toBeInTheDocument();
    expect(
      within(business).getByText('About 60 万 minutes'),
    ).toBeInTheDocument();
    expect(within(scale).getByText('$7,999')).toBeInTheDocument();
    expect(
      within(scale).getByText(
        'Save $2,069 per year compared with monthly billing',
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Then renews at/)).not.toBeInTheDocument();
    expect(within(scale).getByText('220,000 credits')).toBeInTheDocument();
    expect(within(scale).getByText('About 132 万 minutes')).toBeInTheDocument();
    expect(screen.queryByText(/extra|bonus/i)).not.toBeInTheDocument();
    expect(
      screen.queryByText('The offer applies only to this payment.'),
    ).not.toBeInTheDocument();
    const inheritedBenefits = [
      'All teaching & research features',
      'Higher concurrency support',
      'Custom branding',
      'Custom domain',
      'Priority technical support',
      'Dedicated technical support',
      'Exclusive course-building training session',
    ];
    for (const [card, featureCount] of [
      [studio, 1],
      [growth, 2],
      [business, 5],
      [scale, 7],
    ] as const) {
      const benefits = within(card).getByText('Entitlements').parentElement!;
      expect(within(benefits).getAllByRole('listitem')).toHaveLength(
        featureCount,
      );
      inheritedBenefits.slice(0, featureCount).forEach(label => {
        expect(within(benefits).getByText(label)).toBeInTheDocument();
      });
    }
    expect(
      screen.getByText(
        'These estimates are based on historical data and are for reference only. Course content, the selected model and interactions all affect actual credit usage. If speech synthesis is enabled, more credits will be used.',
      ),
    ).toBeInTheDocument();
    expect(
      within(screen.getByTestId('billing-overview-footnote')).getAllByRole(
        'listitem',
      ),
    ).toHaveLength(1);
    expect(screen.queryByText('**')).not.toBeInTheDocument();
    expect(within(growth).getByText('Credit validity')).toBeInTheDocument();
    expect(within(growth).getByText('1 year')).toBeInTheDocument();
    expect(within(studio).getByText('1 month')).toBeInTheDocument();
    expect(
      within(growth).queryByText(/Valid for 12 months/),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText('module.billing.globalPricing.title'),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText('module.billing.globalPricing.subtitle'),
    ).not.toBeInTheDocument();
  });

  test('formats the annual price and credits with the active language locale', async () => {
    mockResolvedLanguage = 'fr-FR';

    renderPricing();

    const studio = await screen.findByTestId('global-plan-studio');
    const growth = await screen.findByTestId('global-plan-growth');
    expect(within(studio).getByText(/59\s\$/)).toBeInTheDocument();
    expect(within(growth).getByText(/2\s199\s\$/)).toBeInTheDocument();
    expect(within(growth).getByText(/50\s000 credits/)).toBeInTheDocument();
  });

  test('switches to monthly pricing without a Studio first-month offer', async () => {
    const user = userEvent.setup();
    renderPricing();

    await screen.findByTestId('global-plan-studio');
    await act(async () => {
      await user.click(screen.getByRole('tab', { name: 'Monthly Plans' }));
    });

    expect(
      within(screen.getByTestId('global-plan-studio')).getByText('$59'),
    ).toBeInTheDocument();
    expect(
      within(screen.getByTestId('global-plan-growth')).getByText('$229'),
    ).toBeInTheDocument();
    expect(
      within(screen.getByTestId('global-plan-business')).getByText('$419'),
    ).toBeInTheDocument();
    expect(
      within(screen.getByTestId('global-plan-scale')).getByText('$839'),
    ).toBeInTheDocument();
    expect(
      within(screen.getByTestId('global-plan-growth')).getByText(
        'About 2.4 万 minutes',
      ),
    ).toBeInTheDocument();
    expect(
      within(screen.getByTestId('global-plan-business')).getByText(
        'About 4.8 万 minutes',
      ),
    ).toBeInTheDocument();
    expect(
      within(screen.getByTestId('global-plan-scale')).getByText(
        'About 10.8 万 minutes',
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText(/first month/i)).not.toBeInTheDocument();
    expect(
      screen.queryByText('module.billing.globalPricing.studioBonus'),
    ).not.toBeInTheDocument();
  });

  test('uses updated catalog credits for learning minutes and checkout', async () => {
    const user = userEvent.setup();
    const catalog = buildGlobalCatalog();
    catalog.plans[1].credit_amount = 5000;
    mockGetBillingCatalog.mockResolvedValue(catalog);
    mockCheckoutSubscription.mockResolvedValue({
      bill_order_bid: 'order-growth-updated-credits',
      provider: 'stripe',
      payment_mode: 'subscription',
      status: 'pending',
      redirect_url: 'https://checkout.stripe.test/updated-credits',
    });

    renderPricing();
    await screen.findByTestId('global-plan-growth');
    await act(async () => {
      await user.click(screen.getByRole('tab', { name: 'Monthly Plans' }));
    });

    const growth = screen.getByTestId('global-plan-growth');
    expect(within(growth).getByText('5,000 credits')).toBeInTheDocument();
    expect(within(growth).getByText('About 3 万 minutes')).toBeInTheDocument();
    const checkoutButton = within(growth).getByRole('button', {
      name: 'Choose plan',
    });
    expect(checkoutButton).toBeEnabled();
    await act(async () => {
      await user.click(checkoutButton);
    });

    expect(mockCheckoutSubscription).toHaveBeenCalledWith({
      payment_provider: 'stripe',
      product_bid: `bid-${GLOBAL_BILLING_PRODUCT_CODES.growthMonthly}`,
    });
    expect(mockOpenBillingCheckoutUrl).toHaveBeenCalledWith(
      'https://checkout.stripe.test/updated-credits',
    );
    expect(mockTrackEvent).toHaveBeenCalledWith(
      'creator_billing_checkout_attempt',
      expect.objectContaining({
        product_code: GLOBAL_BILLING_PRODUCT_CODES.growthMonthly,
        credit_amount: 5000,
      }),
    );
  });

  test('shows discount campaign prices on global plan cards', async () => {
    const catalog = buildGlobalCatalog();
    catalog.plans[0] = plan(
      GLOBAL_BILLING_PRODUCT_CODES.studioMonthly,
      'month',
      5900,
      1000,
      discountCampaign(4900),
    );
    mockGetBillingCatalog.mockResolvedValue(catalog);

    renderPricing();

    const studio = await screen.findByTestId('global-plan-studio');
    const studioOriginalPriceSlot = within(studio).getByTestId(
      'global-plan-studio-original-price-slot',
    );
    expect(
      within(studioOriginalPriceSlot).getByText('$59'),
    ).toBeInTheDocument();
    expect(within(studio).getByText('$49')).toBeInTheDocument();
    expect(within(studio).getByText('Discounted price')).toBeInTheDocument();
    expect(
      within(studio).getByText('Then renews at $59 / monthly.'),
    ).toBeInTheDocument();
    expect(
      screen.getByText('The offer applies only to this payment.'),
    ).toBeInTheDocument();
    expect(
      within(screen.getByTestId('global-plan-growth')).getByTestId(
        'global-plan-growth-original-price-slot',
      ),
    ).toBeEmptyDOMElement();
  });

  test('shows full annual campaign and renewal prices with the shared discount note', async () => {
    const user = userEvent.setup();
    const catalog = buildGlobalCatalog();
    catalog.plans[2] = plan(
      GLOBAL_BILLING_PRODUCT_CODES.growthAnnual,
      'year',
      219900,
      50000,
      discountCampaign(199900),
    );
    mockGetBillingCatalog.mockResolvedValue(catalog);

    renderPricing();

    const growth = await screen.findByTestId('global-plan-growth');
    expect(
      within(
        within(growth).getByTestId('global-plan-growth-original-price-slot'),
      ).getByText('$2,199'),
    ).toBeInTheDocument();
    expect(within(growth).getByText('$1,999')).toBeInTheDocument();
    expect(within(growth).getByText('Discounted price')).toBeInTheDocument();
    expect(
      within(growth).getByText('Then renews at $2,199 / yearly.'),
    ).toBeInTheDocument();
    expect(
      within(growth).getByText(
        'Save $549 per year compared with monthly billing',
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText('The offer applies only to this payment.'),
    ).toBeInTheDocument();
    expect(within(growth).getByText('/ yearly')).toBeInTheDocument();

    await act(async () => {
      await user.click(screen.getByRole('tab', { name: 'Monthly Plans' }));
    });
    expect(
      screen.queryByText('The offer applies only to this payment.'),
    ).not.toBeInTheDocument();
    expect(screen.queryByText(/Save /)).not.toBeInTheDocument();
    expect(screen.queryByText(/Then renews at/)).not.toBeInTheDocument();
  });

  test('shows bonus campaign labels on global plan cards', async () => {
    const user = userEvent.setup();
    const catalog = buildGlobalCatalog();
    catalog.plans[1] = {
      ...catalog.plans[1],
      campaign: {
        campaign_bid: 'campaign-bonus-growth',
        benefit_type: 'bonus',
        discount_amount: 0,
        discount_percent: 0,
        campaign_price_amount: 0,
        bonus_credit_amount: 300,
      },
    };
    mockGetBillingCatalog.mockResolvedValue(catalog);

    renderPricing();

    await screen.findByTestId('global-plan-studio');
    await act(async () => {
      await user.click(screen.getByRole('tab', { name: 'Monthly Plans' }));
    });

    const growth = screen.getByTestId('global-plan-growth');
    expect(within(growth).getByText('$229')).toBeInTheDocument();
    expect(within(growth).getByText('300 bonus credits')).toBeInTheDocument();
    expect(
      screen.queryByText('The offer applies only to this payment.'),
    ).not.toBeInTheDocument();
  });

  test('switches Studio to monthly without tracking a payment click', async () => {
    const user = userEvent.setup();
    renderPricing();

    const studio = await screen.findByTestId('global-plan-studio');
    await act(async () => {
      await user.click(
        within(studio).getByRole('button', { name: 'View monthly plan' }),
      );
    });

    expect(mockTrackEvent).not.toHaveBeenCalled();
    expect(
      within(screen.getByTestId('global-plan-studio')).getByRole('button', {
        name: 'Choose plan',
      }),
    ).toBeInTheDocument();
  });

  test('starts Stripe checkout for an annual plan', async () => {
    const user = userEvent.setup();
    mockCheckoutSubscription.mockResolvedValue({
      bill_order_bid: 'order-business-annual',
      provider: 'stripe',
      payment_mode: 'subscription',
      status: 'pending',
      redirect_url: 'https://checkout.stripe.test/session',
      checkout_session_id: 'cs_test_plan',
    });
    renderPricing();

    const business = await screen.findByTestId('global-plan-business');
    await act(async () => {
      await user.click(
        within(business).getByRole('button', { name: 'Choose plan' }),
      );
    });

    const attemptPayload = {
      billing_market: 'global',
      product_type: 'plan',
      product_bid: `bid-${GLOBAL_BILLING_PRODUCT_CODES.businessAnnual}`,
      product_code: GLOBAL_BILLING_PRODUCT_CODES.businessAnnual,
      billing_interval: 'year',
      price_amount: 399900,
      currency: 'USD',
      credit_amount: 100000,
      payment_provider: 'stripe',
      checkout_action: 'subscribe',
      source_surface: 'global_pricing',
      source_tab: 'plans',
    };
    expect(mockTrackEvent).toHaveBeenNthCalledWith(
      1,
      'creator_billing_checkout_attempt',
      attemptPayload,
    );
    expect(mockTrackEvent).toHaveBeenNthCalledWith(
      2,
      'creator_billing_checkout_status',
      {
        ...attemptPayload,
        bill_order_bid: 'order-business-annual',
        status: 'pending',
      },
    );
    for (const [, payload] of mockTrackEvent.mock.calls) {
      expect(payload).not.toHaveProperty('plan_name');
      expect(payload).not.toHaveProperty('checkout_status');
      expect(payload).not.toHaveProperty('redirect_url');
      expect(payload).not.toHaveProperty('raw_error');
    }
    expect(mockCheckoutSubscription).toHaveBeenCalledWith({
      payment_provider: 'stripe',
      product_bid: `bid-${GLOBAL_BILLING_PRODUCT_CODES.businessAnnual}`,
    });
    expect(mockOpenBillingCheckoutUrl).toHaveBeenCalledWith(
      'https://checkout.stripe.test/session',
    );
    expect(mockRememberStripeBillingOrderForAnalytics).toHaveBeenCalledWith(
      'order-business-annual',
    );
    expect(
      mockRememberStripeBillingOrderForAnalytics.mock.invocationCallOrder[0],
    ).toBeLessThan(mockOpenBillingCheckoutUrl.mock.invocationCallOrder[0]);
    expect(mockTrackEvent.mock.invocationCallOrder[1]).toBeLessThan(
      mockOpenBillingCheckoutUrl.mock.invocationCallOrder[0],
    );
    expect(
      screen.getByTestId('billing-stripe-redirect-overlay'),
    ).toHaveTextContent('Opening Stripe secure checkout...');
    expect(
      screen.getByRole('button', { name: 'Open checkout again' }),
    ).toBeInTheDocument();
    expect(mockCheckoutTopup).not.toHaveBeenCalled();
  });

  test('starts Stripe checkout for approved credit packs', async () => {
    const user = userEvent.setup();
    mockCheckoutTopup.mockResolvedValue({
      bill_order_bid: 'order-topup',
      provider: 'stripe',
      payment_mode: 'one_time',
      status: 'pending',
      redirect_url: 'https://checkout.stripe.test/topup',
      checkout_session_id: 'cs_test_topup',
    });
    renderPricing();

    await screen.findByTestId('global-plan-studio');
    await act(async () => {
      await user.click(screen.getByRole('tab', { name: 'Credit Packs' }));
    });

    const smallPack = screen.getByTestId('global-credit-pack-250');
    const largePack = screen.getByTestId('global-credit-pack-3000');
    expect(within(smallPack).getByText('$29')).toBeInTheDocument();
    expect(within(largePack).getByText('$279')).toBeInTheDocument();
    expect(
      within(largePack).getByRole('button', { name: 'Buy credits' }),
    ).toBeEnabled();
    expect(
      screen.getByText(
        'Credits take effect immediately after purchase and never expire.',
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        'Credit pack credits can be used only when the account has an active credit plan.',
      ),
    ).toBeInTheDocument();

    await act(async () => {
      await user.click(
        within(largePack).getByRole('button', { name: 'Buy credits' }),
      );
    });

    expect(mockTrackEvent).toHaveBeenCalledWith(
      'creator_billing_checkout_attempt',
      {
        billing_market: 'global',
        product_type: 'topup',
        product_bid: `bid-${GLOBAL_BILLING_PRODUCT_CODES.credits3000}`,
        product_code: GLOBAL_BILLING_PRODUCT_CODES.credits3000,
        billing_interval: 'one_time',
        price_amount: 27900,
        currency: 'USD',
        credit_amount: 3000,
        payment_provider: 'stripe',
        checkout_action: 'topup',
        source_surface: 'global_pricing',
        source_tab: 'credit_packs',
      },
    );
    expect(mockCheckoutTopup).toHaveBeenCalledWith({
      payment_provider: 'stripe',
      product_bid: `bid-${GLOBAL_BILLING_PRODUCT_CODES.credits3000}`,
    });
    expect(mockOpenBillingCheckoutUrl).toHaveBeenCalledWith(
      'https://checkout.stripe.test/topup',
    );
  });

  test('shows discount campaign prices on global credit packs', async () => {
    const user = userEvent.setup();
    const catalog = buildGlobalCatalog();
    catalog.topups[0] = creditPack(
      GLOBAL_BILLING_PRODUCT_CODES.credits250,
      2900,
      250,
      discountCampaign(1900),
    );
    mockGetBillingCatalog.mockResolvedValue(catalog);

    renderPricing();

    await screen.findByTestId('global-plan-studio');
    await act(async () => {
      await user.click(screen.getByRole('tab', { name: 'Credit Packs' }));
    });

    const smallPack = screen.getByTestId('global-credit-pack-250');
    expect(within(smallPack).getByText('$29')).toBeInTheDocument();
    expect(within(smallPack).getByText('$19')).toBeInTheDocument();
    expect(within(smallPack).getByText('Discounted price')).toBeInTheDocument();
  });

  test('shows an immediate Stripe transition state while checkout is being created', async () => {
    const user = userEvent.setup();
    let resolveCheckout: (
      value: Awaited<ReturnType<typeof mockCheckoutSubscription>>,
    ) => void = () => {};
    mockCheckoutSubscription.mockReturnValue(
      new Promise(resolve => {
        resolveCheckout = resolve;
      }),
    );
    renderPricing();

    const business = await screen.findByTestId('global-plan-business');
    await act(async () => {
      await user.click(
        within(business).getByRole('button', { name: 'Choose plan' }),
      );
    });

    expect(
      screen.getByTestId('billing-stripe-redirect-overlay'),
    ).toHaveTextContent('Creating your order...');
    expect(
      within(business).getByText('Opening checkout...').closest('button'),
    ).toBeDisabled();
    expect(mockTrackEvent).toHaveBeenNthCalledWith(
      1,
      'creator_billing_checkout_attempt',
      expect.objectContaining({
        product_bid: `bid-${GLOBAL_BILLING_PRODUCT_CODES.businessAnnual}`,
      }),
    );
    expect(mockTrackEvent).toHaveBeenCalledTimes(1);
    expect(mockTrackEvent.mock.calls.map(([name]) => name)).not.toContain(
      'creator_billing_checkout_click',
    );
    expect(mockTrackEvent.mock.invocationCallOrder[0]).toBeLessThan(
      mockCheckoutSubscription.mock.invocationCallOrder[0],
    );

    await act(async () => {
      resolveCheckout({
        bill_order_bid: 'order-business-annual',
        provider: 'stripe',
        payment_mode: 'subscription',
        status: 'pending',
        redirect_url: 'https://checkout.stripe.test/session',
        checkout_session_id: 'cs_test_plan',
      });
    });

    expect(
      screen.getByTestId('billing-stripe-redirect-overlay'),
    ).toHaveTextContent('Opening Stripe secure checkout...');
  });

  test('uses immediate upgrade and disables unsupported active plan transitions', async () => {
    const user = userEvent.setup();
    mockBillingSubscription = {
      subscription_bid: 'sub-growth-monthly',
      product_bid: `bid-${GLOBAL_BILLING_PRODUCT_CODES.growthMonthly}`,
      product_code: GLOBAL_BILLING_PRODUCT_CODES.growthMonthly,
      status: 'active',
      billing_provider: 'stripe',
      current_period_start_at: null,
      current_period_end_at: null,
      grace_period_end_at: null,
      cancel_at_period_end: false,
      next_product_bid: null,
      last_renewed_at: null,
      last_failed_at: null,
    };
    mockBillingOverview = {
      subscription: mockBillingSubscription,
    };
    mockCheckoutSubscription.mockResolvedValue({
      bill_order_bid: 'order-upgrade',
      provider: 'stripe',
      payment_mode: 'subscription',
      status: 'pending',
      redirect_url: 'https://checkout.stripe.test/upgrade',
    });
    renderPricing();

    const growth = await screen.findByTestId('global-plan-growth');
    expect(
      within(growth).getByRole('button', {
        name: 'Billing cycle change unavailable',
      }),
    ).toBeDisabled();

    await act(async () => {
      await user.click(screen.getByRole('tab', { name: 'Monthly Plans' }));
    });

    expect(
      within(screen.getByTestId('global-plan-growth')).getByRole('button', {
        name: 'Current subscription',
      }),
    ).toBeDisabled();
    expect(
      within(screen.getByTestId('global-plan-studio')).getByRole('button', {
        name: 'Downgrade unavailable',
      }),
    ).toBeDisabled();

    await act(async () => {
      await user.click(
        within(screen.getByTestId('global-plan-business')).getByRole('button', {
          name: 'Upgrade now',
        }),
      );
    });

    expect(mockCheckoutSubscription).toHaveBeenCalledWith({
      action: 'upgrade_immediate',
      payment_provider: 'stripe',
      product_bid: `bid-${GLOBAL_BILLING_PRODUCT_CODES.businessMonthly}`,
    });
    expect(mockOpenBillingCheckoutUrl).toHaveBeenCalledWith(
      'https://checkout.stripe.test/upgrade',
    );
  });

  test.each([
    { next: 'older-change', waiting: false, allowed: true },
    { next: null, waiting: true, allowed: false },
    { next: 'older-server', waiting: undefined, allowed: false },
  ])(
    'uses queue state for a platform-managed Stripe upgrade ($next, $waiting)',
    async ({ next, waiting, allowed }) => {
      const user = userEvent.setup();
      mockBillingSubscription = {
        subscription_bid: 'sub-growth-monthly',
        product_bid: `bid-${GLOBAL_BILLING_PRODUCT_CODES.growthMonthly}`,
        product_code: GLOBAL_BILLING_PRODUCT_CODES.growthMonthly,
        status: 'active',
        billing_provider: 'manual',
        current_period_start_at: null,
        current_period_end_at: null,
        grace_period_end_at: null,
        cancel_at_period_end: false,
        next_product_bid: next,
        has_waiting_plan: waiting,
        last_renewed_at: null,
        last_failed_at: null,
      };
      mockBillingOverview = {
        subscription: mockBillingSubscription,
      };
      renderPricing();

      await screen.findByTestId('global-plan-growth');
      await act(async () => {
        await user.click(screen.getByRole('tab', { name: 'Monthly Plans' }));
      });

      if (allowed) {
        mockCheckoutSubscription.mockResolvedValue({
          bill_order_bid: 'order-upgrade',
          provider: 'stripe',
          payment_mode: 'subscription',
          status: 'pending',
          redirect_url: 'https://checkout.stripe.test/upgrade',
        });
        await act(async () => {
          await user.click(
            within(screen.getByTestId('global-plan-business')).getByRole(
              'button',
              { name: 'Upgrade now' },
            ),
          );
        });
        expect(mockCheckoutSubscription).toHaveBeenCalledWith({
          action: 'upgrade_immediate',
          payment_provider: 'stripe',
          product_bid: `bid-${GLOBAL_BILLING_PRODUCT_CODES.businessMonthly}`,
        });
        expect(mockTrackEvent).toHaveBeenNthCalledWith(
          1,
          'creator_billing_checkout_attempt',
          expect.objectContaining({
            checkout_action: 'upgrade_immediate',
            payment_provider: 'stripe',
          }),
        );
        expect(JSON.stringify(mockTrackEvent.mock.calls)).not.toContain(
          'older-change',
        );
        return;
      }
      const business = within(
        screen.getByTestId('global-plan-business'),
      ).getByRole('button', {
        name: 'Upgrade unavailable while a plan is waiting',
      });
      expect(business).toBeDisabled();
      await act(async () => {
        await user.click(business);
      });
      expect(mockCheckoutSubscription).not.toHaveBeenCalled();
      expect(mockTrackEvent).not.toHaveBeenCalled();
    },
  );

  test('keeps the existing missing-redirect handling for an immediate paid response', async () => {
    const user = userEvent.setup();
    mockBillingSubscription = {
      subscription_bid: 'sub-growth-monthly',
      product_bid: `bid-${GLOBAL_BILLING_PRODUCT_CODES.growthMonthly}`,
      product_code: GLOBAL_BILLING_PRODUCT_CODES.growthMonthly,
      status: 'active',
      billing_provider: 'stripe',
      current_period_start_at: null,
      current_period_end_at: null,
      grace_period_end_at: null,
      cancel_at_period_end: false,
      next_product_bid: null,
      last_renewed_at: null,
      last_failed_at: null,
    };
    mockBillingOverview = { subscription: mockBillingSubscription };
    mockCheckoutSubscription.mockResolvedValue({
      bill_order_bid: 'order-paid-upgrade',
      provider: 'stripe',
      payment_mode: 'subscription',
      status: 'paid',
    });
    renderPricing();

    await act(async () => {
      await user.click(
        await screen.findByRole('tab', { name: 'Monthly Plans' }),
      );
    });
    const business = await screen.findByTestId('global-plan-business');
    await act(async () => {
      await user.click(
        within(business).getByRole('button', {
          name: 'Upgrade now',
        }),
      );
    });

    expect(mockTrackEvent).toHaveBeenCalledWith(
      'creator_billing_checkout_result',
      expect.objectContaining({
        bill_order_bid: 'order-paid-upgrade',
        outcome: 'success',
      }),
    );
    expect(mockOpenBillingCheckoutUrl).not.toHaveBeenCalled();
    expect(mockRememberStripeBillingOrderForAnalytics).not.toHaveBeenCalled();
    expect(mockToast).toHaveBeenCalledWith({
      'data-failure-category': 'billing',
      title: 'This payment method is not available right now.',
      variant: 'destructive',
    });
  });

  test('keeps plan checkout disabled until the billing overview resolves', async () => {
    const user = userEvent.setup();
    mockBillingOverview = undefined;
    mockCheckoutSubscription.mockResolvedValue({
      bill_order_bid: 'order-business-annual',
      provider: 'stripe',
      payment_mode: 'subscription',
      status: 'pending',
      redirect_url: 'https://checkout.stripe.test/session',
    });
    renderPricing();

    const business = await screen.findByTestId('global-plan-business');
    const choosePlanButton = within(business).getByRole('button', {
      name: 'Choose plan',
    });

    expect(choosePlanButton).toBeDisabled();
    await act(async () => {
      await user.click(choosePlanButton);
    });

    expect(mockCheckoutSubscription).not.toHaveBeenCalled();
    expect(mockOpenBillingCheckoutUrl).not.toHaveBeenCalled();
    expect(mockTrackEvent).not.toHaveBeenCalled();
  });

  test('reports an API rejection without collecting its raw error', async () => {
    const user = userEvent.setup();
    mockCheckoutSubscription.mockRejectedValue(
      new Error('customer person@example.test was declined'),
    );
    renderPricing();

    const business = await screen.findByTestId('global-plan-business');
    await act(async () => {
      await user.click(
        within(business).getByRole('button', { name: 'Choose plan' }),
      );
    });

    expect(mockTrackEvent).toHaveBeenCalledWith(
      'creator_billing_checkout_result',
      expect.objectContaining({
        outcome: 'failed',
        failure_category: 'checkout_request_failed',
      }),
    );
    const resultPayload = mockTrackEvent.mock.calls.find(
      ([name]) => name === 'creator_billing_checkout_result',
    )?.[1];
    expect(resultPayload).not.toHaveProperty('error');
    expect(resultPayload).not.toHaveProperty('raw_error');
    expect(JSON.stringify(resultPayload)).not.toContain('person@example.test');
    expect(mockOpenBillingCheckoutUrl).not.toHaveBeenCalled();
  });

  test('keeps checkout fail-open when tracking throws', async () => {
    const user = userEvent.setup();
    mockTrackEvent.mockImplementation(() => {
      throw new Error('tracking unavailable');
    });
    mockCheckoutSubscription.mockResolvedValue({
      bill_order_bid: 'order-fail-open',
      provider: 'stripe',
      payment_mode: 'subscription',
      status: 'pending',
      redirect_url: 'https://checkout.stripe.test/fail-open',
    });
    renderPricing();

    const business = await screen.findByTestId('global-plan-business');
    await act(async () => {
      await user.click(
        within(business).getByRole('button', { name: 'Choose plan' }),
      );
    });

    expect(mockCheckoutSubscription).toHaveBeenCalled();
    expect(mockOpenBillingCheckoutUrl).toHaveBeenCalledWith(
      'https://checkout.stripe.test/fail-open',
    );
  });

  test('reports a redirect failure with the stable billing order ID', async () => {
    const user = userEvent.setup();
    mockCheckoutSubscription.mockResolvedValue({
      bill_order_bid: 'order-redirect-failed',
      provider: 'stripe',
      payment_mode: 'subscription',
      status: 'pending',
      redirect_url: 'https://checkout.stripe.test/unavailable',
    });
    mockOpenBillingCheckoutUrl.mockImplementation(() => {
      throw new Error('navigation failed for a raw URL');
    });
    renderPricing();

    const business = await screen.findByTestId('global-plan-business');
    await act(async () => {
      await user.click(
        within(business).getByRole('button', { name: 'Choose plan' }),
      );
    });

    expect(mockTrackEvent).toHaveBeenCalledWith(
      'creator_billing_checkout_result',
      expect.objectContaining({
        bill_order_bid: 'order-redirect-failed',
        outcome: 'failed',
        failure_category: 'redirect_failed',
      }),
    );
    expect(JSON.stringify(mockTrackEvent.mock.calls)).not.toContain(
      'navigation failed',
    );
    expect(mockTrackEvent).toHaveBeenCalledWith(
      'creator_billing_checkout_status',
      expect.objectContaining({
        bill_order_bid: 'order-redirect-failed',
        status: 'pending',
      }),
    );
    expect(
      mockTrackEvent.mock.calls.filter(
        ([eventName]) => eventName === 'creator_billing_checkout_result',
      ),
    ).toHaveLength(1);
    expect(mockTrackEvent.mock.invocationCallOrder[1]).toBeLessThan(
      mockOpenBillingCheckoutUrl.mock.invocationCallOrder[0],
    );
    expect(mockOpenBillingCheckoutUrl.mock.invocationCallOrder[0]).toBeLessThan(
      mockTrackEvent.mock.invocationCallOrder[2],
    );
  });

  test('allows upgrades from retired global SKUs so the backend can validate migration', async () => {
    const user = userEvent.setup();
    mockBillingSubscription = {
      subscription_bid: 'sub-retired-growth',
      product_bid: 'bid-retired-global-growth-yearly',
      product_code: 'retired-global-growth-yearly',
      status: 'active',
      billing_provider: 'stripe',
      current_period_start_at: null,
      current_period_end_at: null,
      grace_period_end_at: null,
      cancel_at_period_end: false,
      next_product_bid: null,
      last_renewed_at: null,
      last_failed_at: null,
    };
    mockBillingOverview = {
      subscription: mockBillingSubscription,
    };
    mockCheckoutSubscription.mockResolvedValue({
      bill_order_bid: 'order-legacy-upgrade',
      provider: 'stripe',
      payment_mode: 'subscription',
      status: 'pending',
      redirect_url: 'https://checkout.stripe.test/legacy-upgrade',
    });
    renderPricing();

    const business = await screen.findByTestId('global-plan-business');
    const upgradeButton = within(business).getByRole('button', {
      name: 'Upgrade now',
    });

    expect(upgradeButton).toBeEnabled();
    await act(async () => {
      await user.click(upgradeButton);
    });

    expect(mockCheckoutSubscription).toHaveBeenCalledWith({
      action: 'upgrade_immediate',
      payment_provider: 'stripe',
      product_bid: `bid-${GLOBAL_BILLING_PRODUCT_CODES.businessAnnual}`,
    });
  });

  test('shows a destructive toast when Stripe checkout is unsupported', async () => {
    const user = userEvent.setup();
    mockCheckoutSubscription.mockResolvedValue({
      bill_order_bid: 'order-unsupported',
      provider: 'stripe',
      payment_mode: 'subscription',
      status: 'unsupported',
    });
    renderPricing();

    const business = await screen.findByTestId('global-plan-business');
    await act(async () => {
      await user.click(
        within(business).getByRole('button', { name: 'Choose plan' }),
      );
    });

    expect(mockToast).toHaveBeenCalledWith({
      'data-failure-category': 'billing',
      title: 'This payment method is not available right now.',
      variant: 'destructive',
    });
    expect(mockOpenBillingCheckoutUrl).not.toHaveBeenCalled();
    expect(mockTrackEvent).toHaveBeenCalledWith(
      'creator_billing_checkout_result',
      expect.objectContaining({
        bill_order_bid: 'order-unsupported',
        outcome: 'failed',
        failure_category: 'unsupported',
      }),
    );
  });

  test('fails closed when the global catalog has an unexpected price', async () => {
    const catalog = buildGlobalCatalog();
    catalog.plans[0].price_amount = 1;
    mockGetBillingCatalog.mockResolvedValue(catalog);

    renderPricing();

    expect(
      await screen.findByTestId('global-billing-unavailable'),
    ).toBeInTheDocument();
    expect(screen.queryByText('Choose plan')).not.toBeInTheDocument();
  });

  test.each([0, -1, NaN, Infinity])(
    'fails closed when catalog credits are not a positive finite amount (%s)',
    async creditAmount => {
      const catalog = buildGlobalCatalog();
      catalog.plans[1].credit_amount = creditAmount;
      mockGetBillingCatalog.mockResolvedValue(catalog);

      renderPricing();

      expect(
        await screen.findByTestId('global-billing-unavailable'),
      ).toBeInTheDocument();
      expect(screen.queryByText('Choose plan')).not.toBeInTheDocument();
      expect(mockCheckoutSubscription).not.toHaveBeenCalled();
    },
  );

  test('fails closed instead of crashing when a catalog currency is missing', async () => {
    const catalog = buildGlobalCatalog();
    (catalog.plans[0] as { currency?: string }).currency = undefined;
    mockGetBillingCatalog.mockResolvedValue(catalog);

    renderPricing();

    expect(
      await screen.findByTestId('global-billing-unavailable'),
    ).toBeInTheDocument();
    expect(screen.queryByText('Choose plan')).not.toBeInTheDocument();
  });

  test('opens the Stripe checkout again from the transition state', async () => {
    const user = userEvent.setup();
    mockCheckoutSubscription.mockResolvedValue({
      bill_order_bid: 'order-growth',
      provider: 'stripe',
      payment_mode: 'subscription',
      status: 'pending',
      redirect_url: 'https://checkout.stripe.test/growth',
    });
    renderPricing();

    const growth = await screen.findByTestId('global-plan-growth');
    await act(async () => {
      await user.click(
        within(growth).getByRole('button', { name: 'Choose plan' }),
      );
    });
    expect(mockOpenBillingCheckoutUrl).toHaveBeenCalledTimes(1);

    await act(async () => {
      await user.click(
        screen.getByRole('button', { name: 'Open checkout again' }),
      );
    });

    expect(mockOpenBillingCheckoutUrl).toHaveBeenCalledTimes(2);
    expect(mockOpenBillingCheckoutUrl).toHaveBeenLastCalledWith(
      'https://checkout.stripe.test/growth',
    );
  });
});
