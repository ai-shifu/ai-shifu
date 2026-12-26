import api from './endpoint-definitions';

describe('course model api definitions', () => {
  test('loads numbered course model options from the dedicated endpoint', () => {
    expect(api.getCourseModelOptions).toBe('GET /llm/course-model-options');
  });
});

describe('Ask endpoint compatibility', () => {
  test('uses list and detail routes supported by older servers', () => {
    expect(api.getAdminOperationCourseAsks).toBe(
      'GET /shifu/admin/operations/courses/{shifu_bid}/follow-ups',
    );
    expect(api.getAdminOperationCourseAskDetail).toBe(
      'GET /shifu/admin/operations/courses/{shifu_bid}/follow-ups/{generated_block_bid}/detail',
    );
    expect(api.getDashboardCourseAsks).toBe(
      'GET /dashboard/shifus/{shifu_bid}/follow-ups',
    );
    expect(api.getDashboardCourseAskDetail).toBe(
      'GET /dashboard/shifus/{shifu_bid}/follow-ups/{generated_block_bid}/detail',
    );
  });
});

describe('unused catalog cleanup', () => {
  test('drops unused catalog keys and keeps profile item definitions', () => {
    const unusedCatalogKeys = [
      'requireTmp',
      'getProfile',
      'getProfileList',
      'addBlock',
      'getSystemPrompt',
      'debugPrompt',
      'getVideoInfo',
      'upfileByUrl',
    ];

    unusedCatalogKeys.forEach(key => {
      expect(Object.prototype.hasOwnProperty.call(api, key)).toBe(false);
    });

    expect(api.getProfileItemDefinitions).toBe(
      'GET /profiles/get-profile-item-definitions',
    );
  });
});

describe('auth api definitions', () => {
  test('exposes captcha, SMS, and email login endpoints', () => {
    expect(api.getCaptcha).toBe('GET /user/captcha');
    expect(api.verifyCaptcha).toBe('POST /user/captcha/verify');
    expect(api.sendSmsCode).toBe('POST /user/send_sms_code');
    expect(api.smsLogin).toBe('POST /user/login_sms');
    expect(api.sendEmailCode).toBe('POST /user/send_email_code');
    expect(api.emailLogin).toBe('POST /user/login_email');
    expect(Object.prototype.hasOwnProperty.call(api, 'verifySmsCode')).toBe(
      false,
    );
  });

  test('keeps password setup, change and recovery on distinct POST endpoints', () => {
    expect(api.sendPasswordSmsCode).toBe('POST /user/send_password_sms_code');
    expect(api.setPassword).toBe('POST /user/set_password');
    expect(api.changePassword).toBe('POST /user/change_password');
    expect(api.resetPassword).toBe('POST /user/reset_password');
  });

  test('exposes admin onboarding endpoints', () => {
    expect(api.getCreatorOnboardingStatus).toBe('GET /user/onboarding/status');
    expect(api.completeCreatorOnboarding).toBe(
      'POST /user/onboarding/complete',
    );
  });
});

describe('profile onboarding api definitions', () => {
  test('keeps learner requests in the typed API and exposes operator endpoints', () => {
    expect(
      Object.prototype.hasOwnProperty.call(api, 'getProfileOnboarding'),
    ).toBe(false);
    expect(
      Object.prototype.hasOwnProperty.call(api, 'completeProfileOnboarding'),
    ).toBe(false);
    expect(api.getAdminOperationProfileOnboardingConfig).toBe(
      'GET /shifu/admin/operations/profile-onboarding',
    );
    expect(api.updateAdminOperationProfileOnboardingConfig).toBe(
      'POST /shifu/admin/operations/profile-onboarding',
    );
    expect(api.generateAdminOperationProfileOnboardingAssistantPrompt).toBe(
      'POST /shifu/admin/operations/profile-onboarding/assistant-prompt/generate',
    );
    expect(api.createAdminOperationProfileOnboardingPreview).toBe(
      'POST /shifu/admin/operations/profile-onboarding/preview',
    );
    expect(api.getAdminOperationConfigRates).toBe(
      'GET /shifu/admin/operations/config/rates',
    );
    expect(api.updateAdminOperationConfigRate).toBe(
      'POST /shifu/admin/operations/config/rates',
    );
  });
});

describe('operator voice clone api definitions', () => {
  test('exposes operator MiniMax voice clone record endpoint', () => {
    expect(api.getAdminOperationVoiceClones).toBe(
      'GET /shifu/admin/operations/voice-clones',
    );
  });
});

describe('referral api definitions', () => {
  test('exposes creator and anonymous referral endpoints', () => {
    expect(api.getReferralInviteProfile).toBe('GET /referral/invite-profile');
    expect(api.getReferralInvitePreview).toBe('GET /referral/invite-preview');
    expect(api.recordReferralInviteEvent).toBe('POST /referral/invite-event');
  });

  test('exposes operator referral endpoints', () => {
    expect(api.getAdminOperationReferrals).toBe(
      'GET /shifu/admin/operations/referrals',
    );
    expect(api.getAdminOperationReferralsOverview).toBe(
      'GET /shifu/admin/operations/referrals/overview',
    );
    expect(api.getAdminOperationReferralDetail).toBe(
      'GET /shifu/admin/operations/referrals/{relation_bid}',
    );
    expect(api.updateAdminOperationReferralStatus).toBe(
      'POST /shifu/admin/operations/referrals/{relation_bid}/status',
    );
    expect(api.adjustAdminOperationReferral).toBe(
      'POST /shifu/admin/operations/referrals/{relation_bid}/adjustment',
    );
  });

  test('exposes operator referral campaign promotion endpoints', () => {
    expect(api.getAdminOperationPromotionReferralCampaigns).toBe(
      'GET /shifu/admin/operations/promotions/referral-campaigns',
    );
    expect(api.createAdminOperationPromotionReferralCampaign).toBe(
      'POST /shifu/admin/operations/promotions/referral-campaigns',
    );
    expect(api.getAdminOperationPromotionReferralCampaignDetail).toBe(
      'GET /shifu/admin/operations/promotions/referral-campaigns/{campaign_bid}',
    );
    expect(api.updateAdminOperationPromotionReferralCampaign).toBe(
      'POST /shifu/admin/operations/promotions/referral-campaigns/{campaign_bid}',
    );
    expect(api.updateAdminOperationPromotionReferralCampaignStatus).toBe(
      'POST /shifu/admin/operations/promotions/referral-campaigns/{campaign_bid}/status',
    );
    expect(api.getAdminOperationPromotionReferralCampaignRelations).toBe(
      'GET /shifu/admin/operations/promotions/referral-campaigns/{campaign_bid}/relations',
    );
    expect(api.getAdminOperationPromotionReferralCampaignInvitations).toBe(
      'GET /shifu/admin/operations/promotions/referral-campaigns/{campaign_bid}/invitations',
    );
  });
});

describe('billing api definitions', () => {
  test('exposes creator billing endpoints', () => {
    expect(api.getBillingCatalog).toBe('GET /billing/catalog');
    expect(api.getBillingOverview).toBe('GET /billing/overview');
    expect(api.acknowledgeBillingTrialWelcome).toBe(
      'POST /billing/trial-offer/welcome/ack',
    );
    expect(api.getBillingWalletBuckets).toBe('GET /billing/wallet-buckets');
    expect(api.getBillingLedger).toBe('GET /billing/ledger');
    expect(api.checkoutBillingOrder).toBe(
      'POST /billing/orders/{bill_order_bid}/checkout',
    );
    expect(api.syncBillingOrder).toBe(
      'POST /billing/orders/{bill_order_bid}/sync',
    );
    expect(api.checkoutBillingSubscription).toBe(
      'POST /billing/subscriptions/checkout',
    );
    expect(api.cancelBillingSubscription).toBe(
      'POST /billing/subscriptions/cancel',
    );
    expect(api.resumeBillingSubscription).toBe(
      'POST /billing/subscriptions/resume',
    );
    expect(api.checkoutBillingTopup).toBe('POST /billing/topups/checkout');
  });

  test('exposes admin billing endpoints', () => {
    expect(api.getAdminBillingSubscriptions).toBe(
      'GET /admin/billing/subscriptions',
    );
    expect(api.getAdminBillingCampaignProductOptions).toBe(
      'GET /admin/billing/products/options',
    );
    expect(api.getAdminBillingProviderPrices).toBe(
      'GET /admin/billing/provider-prices',
    );
    expect(api.createAdminBillingProviderPrice).toBe(
      'POST /admin/billing/provider-prices',
    );
    expect(api.validateAdminBillingProviderPrice).toBe(
      'POST /admin/billing/provider-prices/{provider_price_bid}/validate',
    );
    expect(api.activateAdminBillingProviderPrice).toBe(
      'POST /admin/billing/provider-prices/{provider_price_bid}/activate',
    );
    expect(api.retireAdminBillingProviderPrice).toBe(
      'POST /admin/billing/provider-prices/{provider_price_bid}/retire',
    );
    expect(api.restoreAdminBillingProviderPrice).toBe(
      'POST /admin/billing/provider-prices/{provider_price_bid}/restore',
    );
    expect(api.getAdminBillingCampaigns).toBe('GET /admin/billing/campaigns');
    expect(api.createAdminBillingCampaign).toBe(
      'POST /admin/billing/campaigns',
    );
    expect(api.getAdminBillingCampaignDetail).toBe(
      'GET /admin/billing/campaigns/{campaign_bid}',
    );
    expect(api.updateAdminBillingCampaign).toBe(
      'POST /admin/billing/campaigns/{campaign_bid}',
    );
    expect(api.updateAdminBillingCampaignStatus).toBe(
      'POST /admin/billing/campaigns/{campaign_bid}/status',
    );
    expect(api.getAdminBillingCampaignProviderDiscounts).toBe(
      'GET /admin/billing/campaigns/{campaign_bid}/provider-discounts',
    );
    expect(api.publishAdminBillingCampaign).toBe(
      'POST /admin/billing/campaigns/{campaign_bid}/publish',
    );
    expect(api.retryPublishAdminBillingCampaign).toBe(
      'POST /admin/billing/campaigns/{campaign_bid}/publish/retry',
    );
    expect(api.retireAdminBillingCampaign).toBe(
      'POST /admin/billing/campaigns/{campaign_bid}/retire',
    );
    expect(api.validateAdminBillingCampaignProviderDiscount).toBe(
      'POST /admin/billing/campaign-provider-discounts/{campaign_provider_discount_bid}/validate',
    );
    expect(api.getAdminBillingEntitlements).toBe(
      'GET /admin/billing/entitlements',
    );
    expect(api.grantAdminBillingEntitlement).toBe(
      'POST /admin/billing/entitlements/grants',
    );
    expect(api.getAdminBillingOpsState).toBe('GET /admin/billing/ops-state');
    expect(api.updateAdminBillingConfigStatus).toBe(
      'POST /admin/billing/ops-state/config-status',
    );
    expect(api.getAdminBillingFocusTeachers).toBe(
      'GET /admin/billing/reports/focus-teachers',
    );
  });
});
