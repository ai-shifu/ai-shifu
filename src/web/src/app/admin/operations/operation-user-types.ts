import type {
  BillingPlan,
  BillingUsageMode,
  BillingUsageScene,
} from '@/types/billing';

type LooseString = string & {};

export type AdminOperationUserCourseItem = {
  shifu_bid: string;
  course_name: string;
  course_status: 'published' | 'unpublished' | LooseString;
  completed_lesson_count: number;
  total_lesson_count: number;
};

export type AdminOperationUserItem = {
  user_bid: string;
  mobile: string;
  email: string;
  nickname: string;
  user_status:
    | 'unregistered'
    | 'registered'
    | 'paid'
    | 'cancelled'
    | 'unknown'
    | LooseString;
  user_role:
    | 'regular'
    | 'creator'
    | 'operator'
    | 'learner'
    | 'unknown'
    | LooseString;
  user_roles: string[];
  login_methods: string[];
  registration_source:
    | 'phone'
    | 'email'
    | 'google'
    | 'wechat'
    | 'imported'
    | 'unknown'
    | LooseString;
  language: string;
  learning_courses: AdminOperationUserCourseItem[];
  learning_course_count: number;
  created_courses: AdminOperationUserCourseItem[];
  created_course_count: number;
  total_paid_amount: string;
  available_credits: string;
  subscription_credits: string;
  topup_credits: string;
  credits_expire_at: string;
  has_active_subscription: boolean;
  last_login_at: string;
  last_learning_at: string;
  created_at: string;
  updated_at: string;
  cancelled_at?: string | null;
  cancellation_reason?: string;
  cancellation_operator_user_bid?: string;
  cancellation_operator_mobile?: string;
  cancellation_operator_nickname?: string;
};

export type AccountCancellationIssue = { code: string; count: number };
export type AdminOperationUserCancellationPreview = {
  user: {
    user_bid: string;
    identifier: string;
    masked_identifier: string;
    nickname: string;
    is_creator: boolean;
    is_operator: boolean;
  };
  can_cancel: boolean;
  blockers: AccountCancellationIssue[];
  warnings: AccountCancellationIssue[];
  draft_course_count: number;
  published_courses: Array<{ shifu_bid: string; course_name: string }>;
  subscription_renewal_count: number;
  paid_packages: Array<{
    product_bid: string;
    product_code: string;
    product_name_i18n_key: string;
  }>;
  paid_preorder_count: number;
  preorder_packages: Array<{
    product_bid: string;
    product_code: string;
    product_name_i18n_key: string;
  }>;
  renewing_packages: Array<{
    product_bid: string;
    product_code: string;
    product_name_i18n_key: string;
  }>;
  unsettled_order_count: number;
  available_credits: number;
  reserved_credits: number;
  active_session_count: number;
  preview_version: string;
};

export type AdminOperationUserCancellationStatus = {
  cancellation_bid: string;
  user_bid: string;
  status:
    | 'pending'
    | 'processing'
    | 'retrying'
    | 'completed'
    | 'failed'
    | LooseString;
  failure_code: string;
  attempt_count: number;
  cancelled_at: string | null;
};

export type AdminOperationUserOverview = {
  total_user_count: number;
  registered_user_count: number;
  creator_user_count: number;
  learner_user_count: number;
  paid_user_count: number;
  created_last_30d_user_count: number;
  registered_last_30d_user_count: number;
  learning_active_30d_user_count: number;
  paid_last_30d_user_count: number;
  guest_user_count: number;
};

export type AdminOperationUserListResponse = {
  items: AdminOperationUserItem[];
  page: number;
  page_count: number;
  page_size: number;
  total: number;
};

export type AdminOperationUserDetailResponse = AdminOperationUserItem;

export type AdminOperationUserContactChangeRequest = {
  contact_type: 'phone' | 'email';
  identifier: string;
  reason: string;
};

export type AdminOperationUserCreateRequest = {
  username: string;
  password: string;
  nickname: string;
};

export type AdminOperationUserCreateResponse = {
  user_bid: string;
  username: string;
};

export type AdminOperationUserContactChangeResponse = {
  user_bid: string;
  contact_type: 'phone' | 'email';
  identifier: string;
  revoked_sessions: number;
};

export type AdminOperationUserCreditSummary = {
  available_credits: string;
  subscription_credits: string;
  topup_credits: string;
  credits_expire_at: string;
  has_active_subscription: boolean;
};

export type AdminOperationUserCreditTypeFilter =
  | 'all'
  | 'consume'
  | 'grant'
  | 'other';

export type AdminOperationUserCreditGrantSourceFilter =
  | 'all'
  | 'subscription'
  | 'trial_subscription'
  | 'topup'
  | 'manual';

export type AdminOperationUserCreditUsageModeFilter = 'all' | BillingUsageMode;

export type AdminOperationUserCreditUsageSceneFilter =
  | 'all'
  | BillingUsageScene;

export type AdminOperationUserCreditFilters = {
  creditType: AdminOperationUserCreditTypeFilter;
  grantSource: AdminOperationUserCreditGrantSourceFilter;
  courseQuery: string;
  usageScene: AdminOperationUserCreditUsageSceneFilter;
  usageMode: AdminOperationUserCreditUsageModeFilter;
  startTime: string;
  endTime: string;
};

export type AdminOperationUserCreditLedgerItem = {
  ledger_bid: string;
  created_at: string;
  entry_type: string;
  source_type: string;
  display_entry_type: string;
  display_source_type: string;
  amount: string;
  balance_after: string;
  expires_at: string;
  consumable_from: string;
  note: string;
  note_code: string;
  usage_bid: string;
  course_bid: string;
  course_name: string;
  chapter_title: string;
  lesson_title: string;
  usage_scene: string;
  usage_mode: string;
};

export type AdminOperationUserCreditsResponse = {
  summary: AdminOperationUserCreditSummary;
  items: AdminOperationUserCreditLedgerItem[];
  page: number;
  page_count: number;
  page_size: number;
  total: number;
};

export type AdminOperationUserCreditUsageDetailItem = {
  usage_bid: string;
  created_at: string;
  content: string;
  consumed_credits: string;
  usage_units: number;
  input_tokens: number;
  output_tokens: number;
  word_count: number;
  duration_ms: number;
  segment_count: number;
};

export type AdminOperationUserCreditUsageDetailResponse = {
  usage_bid: string;
  course_bid: string;
  course_name: string;
  chapter_title: string;
  lesson_title: string;
  usage_scene: string;
  usage_mode: string;
  total_consumed_credits: string;
  items: AdminOperationUserCreditUsageDetailItem[];
};

export type AdminOperationUserCreditGrantRequest = {
  request_id: string;
  amount: string;
  grant_source: string;
  note?: string;
} & (
  | {
      grant_type?: 'manual_credit';
      validity_value: number;
      validity_unit: 'day' | 'month' | 'year';
    }
  | {
      grant_type: 'referral_reward';
      validity_value?: never;
      validity_unit?: never;
    }
);

export type AdminOperationUserCreditGrantResponse = {
  user_bid: string;
  amount: string;
  grant_type: string;
  grant_source: string;
  validity_value?: number | null;
  validity_unit?: 'day' | 'month' | 'year' | null;
  expires_at: string;
  wallet_bucket_bid: string;
  ledger_bid: string;
  summary: AdminOperationUserCreditSummary;
};

export type AdminOperationUserCreditDeductionReason =
  | 'incorrect_grant'
  | 'account_correction'
  | 'other';

export type AdminOperationUserCreditDeductionRequest = {
  request_id: string;
  amount: string;
  reason: AdminOperationUserCreditDeductionReason;
  note?: string;
};

export type AdminOperationUserCreditDeductionResponse = {
  status: 'deducted' | 'noop_existing' | LooseString;
  user_bid: string;
  amount: string;
  reason: AdminOperationUserCreditDeductionReason;
  note: string;
  wallet_bucket_bids: string[];
  ledger_bids: string[];
  summary: AdminOperationUserCreditSummary;
};

export type AdminOperationUserReferralRewardSummary = {
  available_credits: string;
  expires_at: string;
  wallet_bucket_bid: string;
  grant_count: number;
};

export type AdminOperationUserGrantBootstrapResponse = {
  plans: BillingPlan[];
  package_deferred_start_at: string | null;
  // Absent from an older server.
  package_running_period_end_at?: string | null;
  package_grant_restriction?:
    | 'immediate_only'
    | 'provider_managed'
    | 'renewal_pending'
    | null;
  current_subscription_product_display_name_i18n_key: string;
  notification_status: string;
  server_time: string;
  referral_reward_summary: AdminOperationUserReferralRewardSummary;
};

export type PackageGrantTiming = 'after_current' | 'immediate';

export type AdminOperationUserPackageGrantRequest = {
  request_id: string;
  product_bid: string;
  expected_deferred_start_at: string | null;
  expected_running_period_end_at?: string | null;
  effective_mode?: PackageGrantTiming;
  note?: string;
};

export type AdminOperationUserPackageGrantResponse = {
  user_bid: string;
  product_bid: string;
  effective_mode: PackageGrantTiming;
  subscription_bid: string;
  bill_order_bid: string;
  current_period_start_at: string;
  current_period_end_at: string;
  notification_status: string;
  summary: AdminOperationUserCreditSummary;
};

export type AdminOperationUserBenefitGrantResponse =
  | AdminOperationUserCreditGrantResponse
  | AdminOperationUserPackageGrantResponse;
