import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react';
import {
  buildPackageCampaignProductsPayload,
  createPackageCampaignFormFromDetail,
  resolvePackageCampaignProviderDiscountLabel,
  resolvePackageCampaignProductSummary,
  resolvePromotionStatusBadgeClassName,
} from './promotion-page-shared';
import {
  mockCreatePackageCampaign,
  mockGetCoupons,
  mockGetPackageCampaignDetail,
  mockGetPackageCampaignProductOptions,
  mockGetPackageCampaigns,
  mockPublishPackageCampaignProviderDiscounts,
  mockRetirePackageCampaignProviderDiscounts,
  mockToast,
  mockUpdatePackageCampaignStatus,
  setMockPaymentChannels,
} from './promotions-test-utils.test-support';
import { useEnvStore } from '@/store/env-store';
import AdminOperationPromotionsPage from './page';

describe('AdminOperationPromotionsPage package campaigns', () => {
  test.each([
    [1e-7, undefined, '0.0000001'],
    [1e-10, undefined, '0.0000000001'],
    [1234.5, undefined, '1234.5'],
    [1234567890.1234567, '1234567890.1234567891', '1234567890.1234567891'],
  ] as const)(
    'preserves a saved bonus of %s during an unrelated campaign edit',
    async (amount, text, expected) => {
      const detail = await mockGetPackageCampaignDetail();
      detail.campaign.benefit_type = 'bonus';
      detail.products[0].campaign_bonus_credit_amount = amount;
      detail.products[0].campaign_bonus_credit_amount_text = text;
      const form = createPackageCampaignFormFromDetail(detail);
      expect(form.product_rules['plan-1'].bonus_credit_amount).toBe(expected);
      expect(
        buildPackageCampaignProductsPayload(form, detail.products)[0]
          .bonus_credit_amount,
      ).toBe(expected);
    },
  );
  test('switches to package campaign tab and loads package campaigns', async () => {
    render(<AdminOperationPromotionsPage />);

    await waitFor(() => expect(mockGetCoupons).toHaveBeenCalledTimes(1));

    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsPromotion.tabs.packageCampaigns',
      }),
    );

    await waitFor(() => {
      expect(mockGetPackageCampaigns).toHaveBeenCalledWith({
        page_index: 1,
        page_size: 20,
        keyword: '',
        product_type: '',
        benefit_type: '',
        status: '',
        start_time: '',
        end_time: '',
      });
    });
    expect(mockGetPackageCampaignProductOptions).toHaveBeenCalledWith({});
    expect(await screen.findByText('Spring Package Promo')).toBeInTheDocument();
    expect(
      screen.queryByText(
        'module.operationsPromotion.packageCampaign.campaignBid',
      ),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText('module.operationsPromotion.table.createdAt'),
    ).not.toBeInTheDocument();
  });
  test('maps package campaign upcoming status and unknown product summary safely', () => {
    const tPromotion = (key: string) => `module.operationsPromotion.${key}`;

    expect(resolvePromotionStatusBadgeClassName('upcoming')).toBe(
      resolvePromotionStatusBadgeClassName('not_started'),
    );
    expect(
      resolvePackageCampaignProductSummary(tPromotion, {
        product_types: ['unknown'],
        product_count: 1,
      }),
    ).toBe('--');
    expect(
      resolvePackageCampaignProviderDiscountLabel(tPromotion, {
        benefit_type: 'discount',
        provider_discount_summary: { active: 1, total: 1 },
      }),
    ).toBe('module.operationsPromotion.packageCampaign.providerDiscountActive');
  });

  test('publishes package campaign provider discounts from row actions', async () => {
    render(<AdminOperationPromotionsPage />);

    await waitFor(() => expect(mockGetCoupons).toHaveBeenCalledTimes(1));

    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsPromotion.tabs.packageCampaigns',
      }),
    );

    await waitFor(() => expect(mockGetPackageCampaigns).toHaveBeenCalled());
    const moreButtons = screen.getAllByRole('button', {
      name: 'common.core.more',
    });
    fireEvent.click(moreButtons[moreButtons.length - 1]);
    fireEvent.click(
      screen.getByText(
        'module.operationsPromotion.actions.publishProviderDiscounts',
      ),
    );

    await waitFor(() =>
      expect(mockPublishPackageCampaignProviderDiscounts).toHaveBeenCalledWith({
        campaign_bid: 'campaign-1',
      }),
    );
    expect(mockToast).toHaveBeenCalledWith({
      description:
        'module.operationsPromotion.messages.packageCampaignProviderPublished',
    });
  });

  test('hides Stripe provider discount column and actions without Stripe channel', async () => {
    setMockPaymentChannels(['alipay', 'wechatpay']);
    render(<AdminOperationPromotionsPage />);

    await waitFor(() => expect(mockGetCoupons).toHaveBeenCalledTimes(1));

    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsPromotion.tabs.packageCampaigns',
      }),
    );

    await screen.findByText('Spring Package Promo');

    expect(
      screen.queryByText(
        'module.operationsPromotion.packageCampaign.providerDiscount',
      ),
    ).not.toBeInTheDocument();

    const moreButtons = screen.getAllByRole('button', {
      name: 'common.core.more',
    });
    fireEvent.click(moreButtons[moreButtons.length - 1]);

    expect(
      screen.queryByText(
        'module.operationsPromotion.actions.publishProviderDiscounts',
      ),
    ).not.toBeInTheDocument();
  });

  test('shows an error when package campaign provider publish request fails', async () => {
    mockPublishPackageCampaignProviderDiscounts.mockRejectedValueOnce(
      new Error('provider publish failed'),
    );
    render(<AdminOperationPromotionsPage />);

    await waitFor(() => expect(mockGetCoupons).toHaveBeenCalledTimes(1));

    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsPromotion.tabs.packageCampaigns',
      }),
    );

    await waitFor(() => expect(mockGetPackageCampaigns).toHaveBeenCalled());
    const moreButtons = screen.getAllByRole('button', {
      name: 'common.core.more',
    });
    fireEvent.click(moreButtons[moreButtons.length - 1]);
    fireEvent.click(
      screen.getByText(
        'module.operationsPromotion.actions.publishProviderDiscounts',
      ),
    );

    await waitFor(() =>
      expect(mockToast).toHaveBeenCalledWith({
        description: 'provider publish failed',
        variant: 'destructive',
      }),
    );
  });

  test('keeps the Stripe stop action available for cleanup-required discounts', async () => {
    mockGetPackageCampaigns.mockResolvedValueOnce({
      items: [
        {
          campaign_bid: 'campaign-cleanup',
          name: 'Cleanup Package Promo',
          note: 'Plan-only promotion',
          benefit_type: 'discount',
          discount_type: 'percent',
          discount_amount: 0,
          discount_percent: 20,
          bonus_credit_amount: 0,
          product_count: 1,
          product_types: ['plan'],
          product_names: ['module.billing.catalog.plans.creatorMonthly.title'],
          has_custom_product_rules: false,
          provider_discount_summary: {
            total: 1,
            active: 0,
            cleanup_required: 1,
            open_provider_coupon_count: 1,
          },
          computed_status: 'active',
          hit_order_count: 0,
          start_at: '2026-04-24T10:00:00Z',
          end_at: '2026-05-24T10:00:00Z',
          enabled: true,
          created_at: '2026-04-24T10:00:00Z',
          updated_at: '2026-04-24T11:00:00Z',
        },
      ],
      page: 1,
      page_count: 1,
      page_size: 20,
      total: 1,
    });
    render(<AdminOperationPromotionsPage />);

    await waitFor(() => expect(mockGetCoupons).toHaveBeenCalledTimes(1));

    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsPromotion.tabs.packageCampaigns',
      }),
    );

    await screen.findByText('Cleanup Package Promo');
    const moreButtons = screen.getAllByRole('button', {
      name: 'common.core.more',
    });
    fireEvent.click(moreButtons[moreButtons.length - 1]);

    expect(
      screen.queryByText(
        'module.operationsPromotion.actions.publishProviderDiscounts',
      ),
    ).not.toBeInTheDocument();

    fireEvent.click(
      screen.getByText(
        'module.operationsPromotion.actions.retireProviderDiscounts',
      ),
    );

    await waitFor(() => {
      expect(mockRetirePackageCampaignProviderDiscounts).toHaveBeenCalledWith({
        campaign_bid: 'campaign-cleanup',
      });
    });
  });

  test('shows an error when provider publish returns failed items', async () => {
    mockPublishPackageCampaignProviderDiscounts.mockResolvedValueOnce({
      items: [
        {
          status: 'failed',
          failure_message: 'Stripe credentials rejected',
        },
      ],
    });
    render(<AdminOperationPromotionsPage />);

    await waitFor(() => expect(mockGetCoupons).toHaveBeenCalledTimes(1));

    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsPromotion.tabs.packageCampaigns',
      }),
    );

    await waitFor(() => expect(mockGetPackageCampaigns).toHaveBeenCalled());
    const moreButtons = screen.getAllByRole('button', {
      name: 'common.core.more',
    });
    fireEvent.click(moreButtons[moreButtons.length - 1]);
    fireEvent.click(
      screen.getByText(
        'module.operationsPromotion.actions.publishProviderDiscounts',
      ),
    );

    await waitFor(() =>
      expect(mockToast).toHaveBeenCalledWith({
        'data-failure-category': 'billing',
        description: 'Stripe credentials rejected',
        variant: 'destructive',
      }),
    );
  });

  test('opens package campaign product details from product column', async () => {
    render(<AdminOperationPromotionsPage />);

    await waitFor(() => expect(mockGetCoupons).toHaveBeenCalledTimes(1));

    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsPromotion.tabs.packageCampaigns',
      }),
    );

    await screen.findByText('Spring Package Promo');

    const campaignRow = screen.getByText('Spring Package Promo').closest('tr');
    expect(campaignRow).not.toBeNull();

    fireEvent.click(
      within(campaignRow as HTMLElement).getByRole('button', {
        name: /module\.operationsPromotion\.packageCampaign\.productTypePlan/,
      }),
    );

    await waitFor(() => {
      expect(mockGetPackageCampaignDetail).toHaveBeenCalledWith({
        campaign_bid: 'campaign-1',
      });
    });

    expect(
      await screen.findByText(
        'module.operationsPromotion.packageCampaign.productDetails',
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        'module.billing.catalog.plans.creatorMonthly.title · module.billing.catalog.labels.perMonth',
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        'module.operationsPromotion.packageCampaign.productDetailsPercent',
      ),
    ).toBeInTheDocument();
  });
  test('creates a package campaign with the selected benefit and product payload', async () => {
    useEnvStore.setState({ billingCreditPrecision: 2 });
    render(<AdminOperationPromotionsPage />);

    await waitFor(() => expect(mockGetCoupons).toHaveBeenCalledTimes(1));

    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsPromotion.tabs.packageCampaigns',
      }),
    );

    await screen.findByText('Spring Package Promo');

    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsPromotion.actions.createPackageCampaign',
      }),
    );

    const dialogTitle = await screen.findByText(
      'module.operationsPromotion.packageCampaign.dialogTitle',
    );
    const dialog = dialogTitle.closest('div')?.parentElement?.parentElement;
    expect(dialog).not.toBeNull();
    const dialogScope = within(dialog as HTMLElement);

    fireEvent.change(
      dialogScope.getByPlaceholderText(
        'module.operationsPromotion.packageCampaign.namePlaceholder',
      ),
      {
        target: { value: 'May Bonus Campaign' },
      },
    );
    fireEvent.click(
      dialogScope.getByRole('button', {
        name: 'module.operationsPromotion.packageCampaign.productTypePlan',
      }),
    );
    fireEvent.click(
      dialogScope.getByRole('button', {
        name: 'module.operationsPromotion.packageCampaign.benefitTypeBonus',
      }),
    );
    fireEvent.click(dialogScope.getByRole('checkbox'));
    const bonus = dialogScope.getByPlaceholderText(
      'module.operationsPromotion.packageCampaign.bonusCreditAmountPlaceholder',
    );
    for (const value of ['10.555', '10000000000']) {
      fireEvent.change(bonus, { target: { value } });
      fireEvent.click(
        dialogScope.getByRole('button', {
          name: 'module.operationsPromotion.actions.confirmCreate',
        }),
      );
      expect(mockCreatePackageCampaign).not.toHaveBeenCalled();
      expect(mockToast).toHaveBeenLastCalledWith(
        expect.objectContaining({
          description:
            'module.operationsPromotion.validation.packageCampaignBonusInvalid',
        }),
      );
    }
    fireEvent.change(bonus, { target: { value: '88.500' } });

    fireEvent.click(
      dialogScope.getByRole('button', {
        name: 'module.operationsPromotion.campaign.startAtPlaceholder',
      }),
    );
    fireEvent.click(screen.getByRole('button', { name: 'select-date' }));
    fireEvent.click(
      screen.getByRole('button', {
        name: 'common.core.confirm',
      }),
    );

    fireEvent.click(
      dialogScope.getByRole('button', {
        name: 'module.operationsPromotion.campaign.endAtPlaceholder',
      }),
    );
    fireEvent.click(screen.getByRole('button', { name: 'select-date' }));
    fireEvent.click(
      screen.getByRole('button', {
        name: 'common.core.confirm',
      }),
    );

    fireEvent.click(
      dialogScope.getByRole('button', {
        name: 'module.operationsPromotion.actions.confirmCreate',
      }),
    );

    await waitFor(() => {
      expect(mockCreatePackageCampaign).toHaveBeenCalledWith({
        name: 'May Bonus Campaign',
        note: '',
        benefit_type: 'bonus',
        enabled: true,
        products: [
          {
            product_bid: 'plan-1',
            discount_type: '',
            campaign_price_amount: 0,
            discount_percent: '',
            bonus_credit_amount: '88.500',
          },
        ],
        start_at: new Date('2026-04-24T00:00:00').toISOString(),
        end_at: new Date('2026-04-24T23:59:00').toISOString(),
      });
    });
  });
  test('shows a percent suffix for package campaign percentage rules', async () => {
    render(<AdminOperationPromotionsPage />);

    await waitFor(() => expect(mockGetCoupons).toHaveBeenCalledTimes(1));

    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsPromotion.tabs.packageCampaigns',
      }),
    );

    await screen.findByText('Spring Package Promo');

    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsPromotion.actions.createPackageCampaign',
      }),
    );

    const dialogTitle = await screen.findByText(
      'module.operationsPromotion.packageCampaign.dialogTitle',
    );
    const dialog = dialogTitle.closest('div')?.parentElement?.parentElement;
    expect(dialog).not.toBeNull();
    const dialogScope = within(dialog as HTMLElement);

    fireEvent.click(
      dialogScope.getByRole('button', {
        name: 'module.operationsPromotion.packageCampaign.productTypePlan',
      }),
    );
    fireEvent.click(
      dialogScope.getByRole('button', {
        name: 'module.operationsPromotion.packageCampaign.benefitTypeDiscount',
      }),
    );
    fireEvent.click(
      dialogScope.getByRole('button', {
        name: 'module.operationsPromotion.discountType.percent',
      }),
    );
    fireEvent.click(dialogScope.getByRole('checkbox'));

    expect(
      dialogScope.queryByPlaceholderText(
        'module.operationsPromotion.packageCampaign.productDiscountPercentPlaceholder',
      ),
    ).not.toBeInTheDocument();
    expect(dialogScope.getByText('%')).toBeInTheDocument();
  });
  test('rejects zero package campaign fixed price before submit', async () => {
    render(<AdminOperationPromotionsPage />);

    await waitFor(() => expect(mockGetCoupons).toHaveBeenCalledTimes(1));

    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsPromotion.tabs.packageCampaigns',
      }),
    );

    await screen.findByText('Spring Package Promo');

    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsPromotion.actions.createPackageCampaign',
      }),
    );

    const dialogTitle = await screen.findByText(
      'module.operationsPromotion.packageCampaign.dialogTitle',
    );
    const dialog = dialogTitle.closest('div')?.parentElement?.parentElement;
    expect(dialog).not.toBeNull();
    const dialogScope = within(dialog as HTMLElement);

    fireEvent.change(
      dialogScope.getByPlaceholderText(
        'module.operationsPromotion.packageCampaign.namePlaceholder',
      ),
      {
        target: { value: 'Zero Price Campaign' },
      },
    );
    fireEvent.click(
      dialogScope.getByRole('button', {
        name: 'module.operationsPromotion.packageCampaign.productTypePlan',
      }),
    );
    fireEvent.click(
      dialogScope.getByRole('button', {
        name: 'module.operationsPromotion.packageCampaign.benefitTypeDiscount',
      }),
    );
    fireEvent.click(dialogScope.getByRole('checkbox'));
    fireEvent.change(
      dialogScope.getByPlaceholderText(
        'module.operationsPromotion.packageCampaign.campaignPricePlaceholder',
      ),
      {
        target: { value: '0' },
      },
    );

    fireEvent.click(
      dialogScope.getByRole('button', {
        name: 'module.operationsPromotion.actions.confirmCreate',
      }),
    );

    expect(mockCreatePackageCampaign).not.toHaveBeenCalled();
    expect(mockToast).toHaveBeenCalledWith(
      expect.objectContaining({
        description:
          'module.operationsPromotion.validation.packageCampaignPriceInvalid',
      }),
    );
  });
  test('rejects invalid package campaign numeric inputs before submit', async () => {
    render(<AdminOperationPromotionsPage />);

    await waitFor(() => expect(mockGetCoupons).toHaveBeenCalledTimes(1));

    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsPromotion.tabs.packageCampaigns',
      }),
    );

    await screen.findByText('Spring Package Promo');

    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsPromotion.actions.createPackageCampaign',
      }),
    );

    const dialogTitle = await screen.findByText(
      'module.operationsPromotion.packageCampaign.dialogTitle',
    );
    const dialog = dialogTitle.closest('div')?.parentElement?.parentElement;
    expect(dialog).not.toBeNull();
    const dialogScope = within(dialog as HTMLElement);

    fireEvent.change(
      dialogScope.getByPlaceholderText(
        'module.operationsPromotion.packageCampaign.namePlaceholder',
      ),
      {
        target: { value: 'Invalid Bonus Campaign' },
      },
    );
    fireEvent.click(
      dialogScope.getByRole('button', {
        name: 'module.operationsPromotion.packageCampaign.productTypePlan',
      }),
    );
    fireEvent.click(
      dialogScope.getByRole('button', {
        name: 'module.operationsPromotion.packageCampaign.benefitTypeBonus',
      }),
    );
    fireEvent.click(dialogScope.getByRole('checkbox'));
    fireEvent.change(
      dialogScope.getByPlaceholderText(
        'module.operationsPromotion.packageCampaign.bonusCreditAmountPlaceholder',
      ),
      {
        target: { value: 'abc' },
      },
    );

    fireEvent.click(
      dialogScope.getByRole('button', {
        name: 'module.operationsPromotion.actions.confirmCreate',
      }),
    );

    expect(mockCreatePackageCampaign).not.toHaveBeenCalled();
    expect(mockToast).toHaveBeenCalledWith(
      expect.objectContaining({
        description:
          'module.operationsPromotion.validation.packageCampaignBonusInvalid',
      }),
    );
  });
  test('hides the trial plan from package campaign product options', async () => {
    render(<AdminOperationPromotionsPage />);

    await waitFor(() => expect(mockGetCoupons).toHaveBeenCalledTimes(1));

    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsPromotion.tabs.packageCampaigns',
      }),
    );

    await screen.findByText('Spring Package Promo');

    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsPromotion.actions.createPackageCampaign',
      }),
    );

    const dialogTitle = await screen.findByText(
      'module.operationsPromotion.packageCampaign.dialogTitle',
    );
    const dialog = dialogTitle.closest('div')?.parentElement?.parentElement;
    expect(dialog).not.toBeNull();
    const dialogScope = within(dialog as HTMLElement);

    fireEvent.click(
      dialogScope.getByRole('button', {
        name: 'module.operationsPromotion.packageCampaign.productTypePlan',
      }),
    );

    expect(
      dialogScope.queryByText('module.billing.catalog.plans.trial.title'),
    ).not.toBeInTheDocument();
    expect(
      dialogScope.getByText(
        'module.billing.catalog.plans.creatorMonthly.title · module.billing.catalog.labels.perMonth',
      ),
    ).toBeInTheDocument();
  });
  test('updates package campaign status through the shared confirmation flow', async () => {
    render(<AdminOperationPromotionsPage />);

    await waitFor(() => expect(mockGetCoupons).toHaveBeenCalledTimes(1));

    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsPromotion.tabs.packageCampaigns',
      }),
    );

    await screen.findByText('Spring Package Promo');

    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsPromotion.actions.disable',
      }),
    );
    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsPromotion.actions.confirmDisable',
      }),
    );

    await waitFor(() => {
      expect(mockUpdatePackageCampaignStatus).toHaveBeenCalledWith({
        campaign_bid: 'campaign-1',
        enabled: false,
      });
    });
  });

  test('blocks enabling a Stripe discount campaign before provider sync completes', async () => {
    mockGetPackageCampaigns.mockResolvedValueOnce({
      items: [
        {
          campaign_bid: 'campaign-unsynced',
          name: 'Unsynced Package Promo',
          note: 'Plan-only promotion',
          benefit_type: 'discount',
          discount_type: 'percent',
          discount_amount: 0,
          discount_percent: 20,
          bonus_credit_amount: 0,
          product_count: 1,
          product_types: ['plan'],
          product_names: ['module.billing.catalog.plans.creatorMonthly.title'],
          has_custom_product_rules: false,
          provider_discount_summary: { total: 0, active: 0 },
          computed_status: 'inactive',
          hit_order_count: 0,
          start_at: '2026-04-24T10:00:00Z',
          end_at: '2026-05-24T10:00:00Z',
          enabled: false,
          created_at: '2026-04-24T10:00:00Z',
          updated_at: '2026-04-24T11:00:00Z',
        },
      ],
      page: 1,
      page_count: 1,
      page_size: 20,
      total: 1,
    });
    render(<AdminOperationPromotionsPage />);

    await waitFor(() => expect(mockGetCoupons).toHaveBeenCalledTimes(1));

    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsPromotion.tabs.packageCampaigns',
      }),
    );

    await screen.findByText('Unsynced Package Promo');

    fireEvent.click(
      screen.getByRole('button', {
        name: 'module.operationsPromotion.actions.enable',
      }),
    );

    expect(mockUpdatePackageCampaignStatus).not.toHaveBeenCalled();
    expect(mockToast).toHaveBeenCalledWith({
      'data-failure-category': 'billing',
      description:
        'module.operationsPromotion.messages.packageCampaignProviderSyncRequired',
      variant: 'destructive',
    });
  });
});
