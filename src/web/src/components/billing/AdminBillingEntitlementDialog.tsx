'use client';

import React from 'react';
import { ChevronDown, ImagePlus } from 'lucide-react';
import { useSWRConfig } from 'swr';
import { useTranslation } from 'react-i18next';
import api from '@/api';
import { useEnvStore } from '@/store';
import { toast } from '@/hooks/use-toast';
import { useTracking } from '@/hooks/use-tracking';
import {
  isValidContactIdentifier,
  normalizeContactIdentifier,
} from '@/lib/contact-identifier';
import {
  resolveLoginIdentifierTypes,
  selectSingleLoginIdentifierType,
} from '@/lib/login-identifiers';
import type {
  AdminBillingCustomizationDraft,
  AdminBillingEntitlementGrantPayload,
  AdminBillingEntitlementItem,
  BillingCustomization,
  BillingCustomizationIntegration,
  BillingDomainBinding,
  BillingCustomizationProvider,
} from '@/types/billing';
import { Button } from '@/components/ui/Button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/Dialog';
import { Input } from '@/components/ui/Input';
import { Switch } from '@/components/ui/Switch';
import { Textarea } from '@/components/ui/Textarea';
import {
  setAdminBillingConfigStatusState,
  type AdminBillingConfigStatus,
  type AdminBillingConfigStatusRecord,
  resolveAdminBillingCreatorPrimary,
} from './AdminBillingShared';
import {
  isTrackedAdminPaymentProvider,
  trackAdminPaymentIntegrationAttempt,
  trackAdminPaymentIntegrationResult,
} from './admin-payment-integration-tracking';

type AdminBillingEntitlementDialogProps = {
  open: boolean;
  initialItem?: AdminBillingEntitlementItem | null;
  initialConfigRecord?: AdminBillingConfigStatusRecord | null;
  onOpenChange: (open: boolean) => void;
};

const ENTITLEMENT_FIELDS = [
  'branding_enabled',
  'custom_domain_enabled',
  'custom_payment_enabled',
] as const;

type VisibleEntitlementField = (typeof ENTITLEMENT_FIELDS)[number];
type EntitlementField = VisibleEntitlementField | 'custom_wechat_enabled';

type DraftIntegrationConfig = {
  public_config: Record<string, string>;
  secret_config: Record<string, string>;
  secret_configured_fields?: string[];
  cleared_secret_fields?: string[];
};

type DraftDomainStatus = BillingCustomization['domains']['items'][number];
type DomainBindResult = {
  action: string;
  binding: BillingDomainBinding;
};

const EMPTY_VALUES: Record<EntitlementField, boolean> = {
  branding_enabled: false,
  custom_domain_enabled: false,
  custom_wechat_enabled: false,
  custom_payment_enabled: false,
};

const DRAFT_PROVIDER_FIELDS: Record<
  BillingCustomizationProvider,
  { public: string[]; secret: string[] }
> = {
  wechat_oauth: { public: ['app_id'], secret: ['app_secret'] },
  stripe: {
    public: ['publishable_key', 'api_version', 'currency'],
    secret: ['secret_key', 'webhook_secret'],
  },
  alipay: {
    public: ['app_id'],
    secret: ['app_private_key', 'alipay_public_key'],
  },
  wechatpay: {
    public: ['app_id', 'mch_id', 'merchant_serial_no', 'public_key_id'],
    secret: ['api_v3_key', 'private_key', 'platform_cert', 'public_key'],
  },
};

const VISIBLE_DRAFT_PAYMENT_PROVIDERS: BillingCustomizationProvider[] = [
  'wechatpay',
  'alipay',
];

const MULTILINE_SECRET_FIELDS = new Set([
  'private_key',
  'platform_cert',
  'public_key',
  'app_private_key',
  'alipay_public_key',
]);

const CLEARABLE_SECRET_FIELDS: Partial<
  Record<BillingCustomizationProvider, Set<string>>
> = {
  wechatpay: new Set(['platform_cert', 'public_key']),
};

const INLINE_SEPARATOR = '·';

const COLLAPSED_FIELDS_STORAGE_KEY =
  'admin-billing-entitlement-dialog-collapsed-fields';

function readCollapsedFieldsPreference(): Partial<
  Record<VisibleEntitlementField, boolean>
> {
  if (typeof window === 'undefined') {
    return {};
  }
  try {
    const parsed = JSON.parse(
      window.localStorage.getItem(COLLAPSED_FIELDS_STORAGE_KEY) || '{}',
    ) as Partial<Record<VisibleEntitlementField, boolean>>;
    return ENTITLEMENT_FIELDS.reduce<
      Partial<Record<VisibleEntitlementField, boolean>>
    >((result, field) => {
      if (typeof parsed[field] === 'boolean') {
        result[field] = parsed[field];
      }
      return result;
    }, {});
  } catch {
    return {};
  }
}

function writeCollapsedFieldsPreference(
  value: Partial<Record<VisibleEntitlementField, boolean>>,
) {
  if (typeof window === 'undefined') {
    return;
  }
  window.localStorage.setItem(
    COLLAPSED_FIELDS_STORAGE_KEY,
    JSON.stringify(value),
  );
}

function createEmptyDraftIntegrationConfig(): DraftIntegrationConfig {
  return {
    public_config: {},
    secret_config: {},
    secret_configured_fields: [],
    cleared_secret_fields: [],
  };
}

function createEmptyDraftIntegrations(): Record<
  BillingCustomizationProvider,
  DraftIntegrationConfig
> {
  return {
    wechat_oauth: createEmptyDraftIntegrationConfig(),
    stripe: createEmptyDraftIntegrationConfig(),
    alipay: createEmptyDraftIntegrationConfig(),
    wechatpay: createEmptyDraftIntegrationConfig(),
  };
}

function hasDraftIntegrationValue(config: DraftIntegrationConfig): boolean {
  return (
    [
      ...Object.values(config.public_config),
      ...Object.values(config.secret_config),
    ].some(value => String(value || '').trim() !== '') ||
    Boolean(config.secret_configured_fields?.length) ||
    Boolean(config.cleared_secret_fields?.length)
  );
}

function cloneDraftIntegrations(
  source: Record<BillingCustomizationProvider, DraftIntegrationConfig>,
): Record<BillingCustomizationProvider, DraftIntegrationConfig> {
  return {
    wechat_oauth: {
      public_config: { ...source.wechat_oauth.public_config },
      secret_config: { ...source.wechat_oauth.secret_config },
      secret_configured_fields: [
        ...(source.wechat_oauth.secret_configured_fields || []),
      ],
      cleared_secret_fields: [
        ...(source.wechat_oauth.cleared_secret_fields || []),
      ],
    },
    stripe: {
      public_config: { ...source.stripe.public_config },
      secret_config: { ...source.stripe.secret_config },
      secret_configured_fields: [
        ...(source.stripe.secret_configured_fields || []),
      ],
      cleared_secret_fields: [...(source.stripe.cleared_secret_fields || [])],
    },
    alipay: {
      public_config: { ...source.alipay.public_config },
      secret_config: { ...source.alipay.secret_config },
      secret_configured_fields: [
        ...(source.alipay.secret_configured_fields || []),
      ],
      cleared_secret_fields: [...(source.alipay.cleared_secret_fields || [])],
    },
    wechatpay: {
      public_config: { ...source.wechatpay.public_config },
      secret_config: { ...source.wechatpay.secret_config },
      secret_configured_fields: [
        ...(source.wechatpay.secret_configured_fields || []),
      ],
      cleared_secret_fields: [
        ...(source.wechatpay.cleared_secret_fields || []),
      ],
    },
  };
}

function draftIntegrationsFromCustomization(
  data: BillingCustomization,
): Record<BillingCustomizationProvider, DraftIntegrationConfig> {
  const next = createEmptyDraftIntegrations();
  for (const integration of data.integrations) {
    next[integration.provider] = {
      public_config: Object.fromEntries(
        Object.entries(integration.public_config || {}).map(([key, value]) => [
          key,
          String(value ?? ''),
        ]),
      ),
      secret_config: {},
      secret_configured_fields: [
        ...(integration.secret_configured_fields || []),
      ],
      cleared_secret_fields: [],
    };
  }
  return next;
}

function resolveActiveVisiblePaymentProviders(
  data: BillingCustomization,
): BillingCustomizationProvider[] {
  const activeProviders = new Set(
    data.integrations
      .filter(
        integration =>
          integration.has_active_integration ??
          integration.status === 'verified',
      )
      .map(integration => integration.provider),
  );
  return VISIBLE_DRAFT_PAYMENT_PROVIDERS.filter(provider =>
    activeProviders.has(provider),
  );
}

function resolveSelectedCustomizationPaymentProviders(
  data: BillingCustomization,
): BillingCustomizationProvider[] {
  return resolveActiveVisiblePaymentProviders(data);
}

function mergeDraftWithCustomizationSecrets(
  draftIntegrations: Record<
    BillingCustomizationProvider,
    DraftIntegrationConfig
  >,
  customization: BillingCustomization,
): Record<BillingCustomizationProvider, DraftIntegrationConfig> {
  const merged = cloneDraftIntegrations(draftIntegrations);
  for (const integration of customization.integrations) {
    const entry = merged[integration.provider];
    const cleared = new Set(entry.cleared_secret_fields || []);
    const savedSecrets = (integration.secret_configured_fields || []).filter(
      field => !cleared.has(field),
    );
    entry.secret_configured_fields = Array.from(
      new Set([...(entry.secret_configured_fields || []), ...savedSecrets]),
    );
  }
  return merged;
}

function resolveDraftDomainStatus(
  data: BillingCustomization | null,
): DraftDomainStatus | null {
  return data?.domains.items[0] || null;
}

function resolveSelectedDraftPaymentProviders(
  draftIntegrations: Record<
    BillingCustomizationProvider,
    DraftIntegrationConfig
  >,
): BillingCustomizationProvider[] {
  return VISIBLE_DRAFT_PAYMENT_PROVIDERS.filter(provider =>
    hasDraftIntegrationValue(draftIntegrations[provider]),
  );
}

function isAdminBillingEntitlementsCacheKey(key: unknown): boolean {
  if (Array.isArray(key)) {
    return (
      typeof key[0] === 'string' &&
      key[0].startsWith('admin-billing-entitlements')
    );
  }
  return (
    typeof key === 'string' && key.startsWith('admin-billing-entitlements')
  );
}

function isAdminBillingCustomizationCacheKey(key: unknown): boolean {
  if (Array.isArray(key)) {
    return (
      typeof key[0] === 'string' &&
      key[0].startsWith('admin-billing-customization')
    );
  }
  return (
    typeof key === 'string' && key.startsWith('admin-billing-customization')
  );
}

export function AdminBillingEntitlementDialog({
  open,
  initialItem,
  initialConfigRecord,
  onOpenChange,
}: AdminBillingEntitlementDialogProps) {
  const { t } = useTranslation();
  const { mutate } = useSWRConfig();
  const { trackEvent } = useTracking();
  const isCreateFlow = !initialItem;
  const [resolvedItem, setResolvedItem] =
    React.useState<AdminBillingEntitlementItem | null>(initialItem || null);
  const [creatorIdentifier, setCreatorIdentifier] = React.useState('');
  const loginMethodsEnabled = useEnvStore(state => state.loginMethodsEnabled);
  const defaultLoginMethod = useEnvStore(state => state.defaultLoginMethod);
  // This form looks up one account identifier at a time using the existing
  // single-field policy; deployment methods may configure more than one type.
  const creatorIdentifierType = React.useMemo(
    () =>
      selectSingleLoginIdentifierType(
        resolveLoginIdentifierTypes(loginMethodsEnabled),
        defaultLoginMethod,
      ),
    [defaultLoginMethod, loginMethodsEnabled],
  );
  const isEmailIdentifier = creatorIdentifierType === 'email';
  const [values, setValues] =
    React.useState<Record<EntitlementField, boolean>>(EMPTY_VALUES);
  const [collapsedFields, setCollapsedFields] = React.useState<
    Partial<Record<VisibleEntitlementField, boolean>>
  >({});
  const [configStatus, setConfigStatus] =
    React.useState<AdminBillingConfigStatus>('pending');
  const [note, setNote] = React.useState('');
  const [draftWideLogo, setDraftWideLogo] = React.useState('');
  const [draftSquareLogo, setDraftSquareLogo] = React.useState('');
  const [draftWideLogoFile, setDraftWideLogoFile] = React.useState<File | null>(
    null,
  );
  const [draftSquareLogoFile, setDraftSquareLogoFile] =
    React.useState<File | null>(null);
  const [draftWideLogoPreview, setDraftWideLogoPreview] = React.useState('');
  const [draftSquareLogoPreview, setDraftSquareLogoPreview] =
    React.useState('');
  const [draftFavicon, setDraftFavicon] = React.useState('');
  const [draftFaviconFile, setDraftFaviconFile] = React.useState<File | null>(
    null,
  );
  const [draftFaviconPreview, setDraftFaviconPreview] = React.useState('');
  const [draftHomeUrl, setDraftHomeUrl] = React.useState('');
  const [persistedHomeUrl, setPersistedHomeUrl] = React.useState('');
  const [draftDomain, setDraftDomain] = React.useState('');
  const [draftDomainStatus, setDraftDomainStatus] =
    React.useState<DraftDomainStatus | null>(null);
  const [draftIntegrations, setDraftIntegrations] = React.useState<
    Record<BillingCustomizationProvider, DraftIntegrationConfig>
  >(createEmptyDraftIntegrations());
  const [selectedDraftPaymentProviders, setSelectedDraftPaymentProviders] =
    React.useState<BillingCustomizationProvider[]>([]);
  const [initialActivePaymentProviders, setInitialActivePaymentProviders] =
    React.useState<BillingCustomizationProvider[]>([]);
  const [submitting, setSubmitting] = React.useState(false);
  const [hydratingExistingCustomization, setHydratingExistingCustomization] =
    React.useState(false);
  const [verifyingDomain, setVerifyingDomain] = React.useState(false);
  const draftHydratedRef = React.useRef(false);
  const customizationLoadedRef = React.useRef(false);
  const lastDraftTargetRef = React.useRef('');
  const draftLoadTokenRef = React.useRef(0);
  const isApplyingDraftRef = React.useRef(false);
  const pendingDraftDeletionTargetRef = React.useRef<{
    creatorBid: string;
    contact: string;
  } | null>(null);

  React.useEffect(() => {
    if (!open) return;
    setResolvedItem(initialItem || null);
    setCreatorIdentifier(resolveAdminBillingCreatorPrimary(initialItem || {}));
    setValues(
      initialItem
        ? {
            branding_enabled: initialItem.branding_enabled,
            custom_domain_enabled: initialItem.custom_domain_enabled,
            custom_wechat_enabled: initialItem.custom_wechat_enabled,
            custom_payment_enabled: initialItem.custom_payment_enabled,
          }
        : EMPTY_VALUES,
    );
    setCollapsedFields(readCollapsedFieldsPreference());
    setConfigStatus(initialConfigRecord?.status || 'pending');
    setNote(initialConfigRecord?.note || '');
    setDraftWideLogo('');
    setDraftSquareLogo('');
    setDraftWideLogoFile(null);
    setDraftSquareLogoFile(null);
    setDraftWideLogoPreview('');
    setDraftSquareLogoPreview('');
    setDraftFavicon('');
    setDraftFaviconFile(null);
    setDraftFaviconPreview('');
    setDraftHomeUrl('');
    setPersistedHomeUrl('');
    setDraftDomain('');
    setDraftDomainStatus(null);
    setDraftIntegrations(createEmptyDraftIntegrations());
    setSelectedDraftPaymentProviders([]);
    setInitialActivePaymentProviders([]);
    setHydratingExistingCustomization(Boolean(initialItem?.creator_bid));
    setVerifyingDomain(false);
    draftHydratedRef.current = false;
    customizationLoadedRef.current = false;
    lastDraftTargetRef.current = '';
    pendingDraftDeletionTargetRef.current = null;
    draftLoadTokenRef.current += 1;
  }, [initialConfigRecord, initialItem, open]);

  React.useEffect(() => {
    if (
      !open ||
      submitting ||
      isApplyingDraftRef.current ||
      !draftHydratedRef.current
    ) {
      return;
    }
    const creatorBid = String(resolvedItem?.creator_bid || '').trim();
    const normalizedCreatorIdentifier = normalizeContactIdentifier(
      creatorIdentifierType,
      creatorIdentifier,
    );
    const canPersistByIdentifier =
      !creatorBid &&
      isValidContactIdentifier(
        creatorIdentifierType,
        normalizedCreatorIdentifier,
      );
    if (!creatorBid && !canPersistByIdentifier) {
      return;
    }

    const timer = window.setTimeout(() => {
      const persistedIntegrations = createEmptyDraftIntegrations();
      for (const provider of selectedDraftPaymentProviders) {
        persistedIntegrations[provider] = {
          public_config: { ...draftIntegrations[provider].public_config },
          secret_config: { ...draftIntegrations[provider].secret_config },
          secret_configured_fields: [
            ...(draftIntegrations[provider].secret_configured_fields || []),
          ],
          cleared_secret_fields: [
            ...(draftIntegrations[provider].cleared_secret_fields || []),
          ],
        };
      }
      void api.saveAdminBillingCustomizationDraft({
        creator_bid: creatorBid || undefined,
        creator_mobile: normalizedCreatorIdentifier || undefined,
        branding_enabled: values.branding_enabled,
        custom_domain_enabled: values.custom_domain_enabled,
        custom_wechat_enabled: values.custom_wechat_enabled,
        custom_payment_enabled: values.custom_payment_enabled,
        config_status: configStatus,
        note,
        branding: {
          logo_wide_url: draftWideLogo,
          logo_square_url: draftSquareLogo,
          favicon_url: draftFavicon,
          home_url: draftHomeUrl,
        },
        domain: {
          host: draftDomain,
        },
        integrations: persistedIntegrations,
      });
    }, 500);

    return () => window.clearTimeout(timer);
  }, [
    configStatus,
    creatorIdentifierType,
    creatorIdentifier,
    draftDomain,
    draftDomainStatus,
    draftFavicon,
    draftHomeUrl,
    draftIntegrations,
    draftSquareLogo,
    draftSquareLogoFile,
    draftSquareLogoPreview,
    draftWideLogo,
    draftWideLogoFile,
    draftWideLogoPreview,
    note,
    open,
    resolvedItem?.creator_bid,
    selectedDraftPaymentProviders,
    submitting,
    values,
  ]);

  React.useEffect(() => {
    if (!open || submitting) {
      return;
    }
    const creatorBid = String(resolvedItem?.creator_bid || '').trim();
    const normalizedCreatorIdentifier = normalizeContactIdentifier(
      creatorIdentifierType,
      creatorIdentifier,
    );
    const targetKey = creatorBid
      ? `creator:${creatorBid}`
      : isValidContactIdentifier(
            creatorIdentifierType,
            normalizedCreatorIdentifier,
          )
        ? `contact:${normalizedCreatorIdentifier}`
        : '';
    if (!targetKey || lastDraftTargetRef.current === targetKey) {
      return;
    }

    lastDraftTargetRef.current = targetKey;
    draftHydratedRef.current = false;
    customizationLoadedRef.current = false;
    if (creatorBid) {
      setHydratingExistingCustomization(true);
    }
    const loadToken = draftLoadTokenRef.current + 1;
    draftLoadTokenRef.current = loadToken;
    void (async () => {
      try {
        const draft = (await api.getAdminBillingCustomizationDraft(
          creatorBid
            ? { creator_bid: creatorBid }
            : { creator_mobile: normalizedCreatorIdentifier },
          { skipErrorToast: true },
        )) as AdminBillingCustomizationDraft;
        if (
          draftLoadTokenRef.current !== loadToken ||
          lastDraftTargetRef.current !== targetKey
        ) {
          return;
        }
        const hasSavedDraftContent =
          draft.branding_enabled ||
          draft.custom_domain_enabled ||
          draft.custom_wechat_enabled ||
          draft.custom_payment_enabled ||
          draft.config_status !== 'pending' ||
          Boolean(draft.note?.trim()) ||
          Boolean(draft.branding?.logo_wide_url) ||
          Boolean(draft.branding?.logo_square_url) ||
          Boolean(draft.branding?.favicon_url) ||
          Boolean(draft.branding?.home_url) ||
          Boolean(draft.domain?.host) ||
          Object.values(draft.integrations || {}).some(
            integration =>
              [
                ...Object.values(integration?.public_config || {}),
                ...Object.values(integration?.secret_config || {}),
              ].some(value => String(value || '').trim() !== '') ||
              Boolean(integration?.secret_configured_fields?.length) ||
              Boolean(integration?.cleared_secret_fields?.length),
          );
        if (!hasSavedDraftContent) {
          if (creatorBid) {
            const customization = (await api.getAdminBillingCustomization(
              { creator_bid: creatorBid },
              { skipErrorToast: true },
            )) as BillingCustomization;
            if (
              draftLoadTokenRef.current !== loadToken ||
              lastDraftTargetRef.current !== targetKey
            ) {
              return;
            }
            const nextDraftIntegrations =
              draftIntegrationsFromCustomization(customization);
            const nextDraftDomainStatus =
              resolveDraftDomainStatus(customization);
            isApplyingDraftRef.current = true;
            setDraftWideLogo(customization.branding.logo_wide_url || '');
            setDraftSquareLogo(customization.branding.logo_square_url || '');
            setDraftWideLogoPreview(customization.branding.logo_wide_url || '');
            setDraftSquareLogoPreview(
              customization.branding.logo_square_url || '',
            );
            setDraftFavicon(customization.branding.favicon_url || '');
            setDraftFaviconPreview(customization.branding.favicon_url || '');
            setDraftHomeUrl(customization.branding.home_url || '');
            setPersistedHomeUrl(customization.branding.home_url || '');
            setDraftDomain(customization.domains.items[0]?.host || '');
            setDraftDomainStatus(nextDraftDomainStatus);
            setDraftIntegrations(nextDraftIntegrations);
            setSelectedDraftPaymentProviders(
              resolveSelectedCustomizationPaymentProviders(customization),
            );
            setInitialActivePaymentProviders(
              resolveActiveVisiblePaymentProviders(customization),
            );
            customizationLoadedRef.current = true;
          }
          draftHydratedRef.current = true;
          return;
        }
        isApplyingDraftRef.current = true;
        setValues({
          branding_enabled: draft.branding_enabled,
          custom_domain_enabled: draft.custom_domain_enabled,
          custom_wechat_enabled: draft.custom_wechat_enabled,
          custom_payment_enabled: draft.custom_payment_enabled,
        });
        setConfigStatus(draft.config_status);
        setNote(draft.note || '');
        setDraftWideLogo(draft.branding.logo_wide_url || '');
        setDraftSquareLogo(draft.branding.logo_square_url || '');
        setDraftWideLogoPreview(draft.branding.logo_wide_url || '');
        setDraftSquareLogoPreview(draft.branding.logo_square_url || '');
        setDraftFavicon(draft.branding.favicon_url || '');
        setDraftFaviconPreview(draft.branding.favicon_url || '');
        setDraftHomeUrl(draft.branding.home_url || '');
        setDraftDomain(draft.domain.host || '');
        let loadedCustomization: BillingCustomization | null = null;
        if (creatorBid) {
          const customization = (await api.getAdminBillingCustomization(
            { creator_bid: creatorBid },
            { skipErrorToast: true },
          )) as BillingCustomization;
          if (
            draftLoadTokenRef.current !== loadToken ||
            lastDraftTargetRef.current !== targetKey
          ) {
            return;
          }
          loadedCustomization = customization;
          setPersistedHomeUrl(customization.branding.home_url || '');
          setDraftDomainStatus(resolveDraftDomainStatus(customization));
          setInitialActivePaymentProviders(
            resolveActiveVisiblePaymentProviders(customization),
          );
          customizationLoadedRef.current = true;
        }
        const rawDraftIntegrations = cloneDraftIntegrations(
          draft.integrations || createEmptyDraftIntegrations(),
        );
        const nextDraftIntegrations = loadedCustomization
          ? mergeDraftWithCustomizationSecrets(
              rawDraftIntegrations,
              loadedCustomization,
            )
          : rawDraftIntegrations;
        setDraftIntegrations(nextDraftIntegrations);
        setSelectedDraftPaymentProviders(
          resolveSelectedDraftPaymentProviders(rawDraftIntegrations),
        );
        draftHydratedRef.current = true;
      } catch {
        if (draftLoadTokenRef.current === loadToken) {
          lastDraftTargetRef.current = '';
          if (!creatorBid) {
            draftHydratedRef.current = true;
          }
        }
      } finally {
        if (draftLoadTokenRef.current === loadToken) {
          setHydratingExistingCustomization(false);
        }
        window.setTimeout(() => {
          if (draftLoadTokenRef.current === loadToken) {
            isApplyingDraftRef.current = false;
          }
        }, 0);
      }
    })();
  }, [
    creatorIdentifierType,
    creatorIdentifier,
    open,
    resolvedItem?.creator_bid,
    submitting,
  ]);

  const handleDraftLogoSelection = React.useCallback(
    async (target: 'wide' | 'square' | 'favicon', file: File | null) => {
      if (!file) {
        if (target === 'wide') {
          setDraftWideLogoFile(null);
          setDraftWideLogoPreview('');
        } else if (target === 'square') {
          setDraftSquareLogoFile(null);
          setDraftSquareLogoPreview('');
        } else {
          setDraftFaviconFile(null);
          setDraftFaviconPreview('');
        }
        return;
      }

      const localPreview = URL.createObjectURL(file);
      if (target === 'wide') {
        setDraftWideLogoFile(file);
        setDraftWideLogoPreview(localPreview);
      } else if (target === 'square') {
        setDraftSquareLogoFile(file);
        setDraftSquareLogoPreview(localPreview);
      } else {
        setDraftFaviconFile(file);
        setDraftFaviconPreview(localPreview);
      }
    },
    [],
  );

  const handleSubmit = async () => {
    const normalizedCreatorIdentifier = normalizeContactIdentifier(
      creatorIdentifierType,
      creatorIdentifier,
    );
    if (!resolvedItem && !normalizedCreatorIdentifier) {
      toast({
        'data-failure-category': 'input',
        title: t(
          isEmailIdentifier
            ? 'module.billing.admin.entitlements.grant.errors.creatorEmailRequired'
            : 'module.billing.admin.entitlements.grant.errors.creatorMobileRequired',
        ),
        variant: 'destructive',
      });
      return;
    }
    // The dialog never submits a native form, so type='email' does not gate
    // this. Reject a malformed value here instead of relaying a generic
    // backend param error.
    if (
      !resolvedItem &&
      !isValidContactIdentifier(
        creatorIdentifierType,
        normalizedCreatorIdentifier,
      )
    ) {
      toast({
        'data-failure-category': 'input',
        title: t(
          isEmailIdentifier
            ? 'module.billing.admin.entitlements.grant.errors.creatorEmailInvalid'
            : 'module.billing.admin.entitlements.grant.errors.creatorMobileInvalid',
        ),
        variant: 'destructive',
      });
      return;
    }

    setSubmitting(true);
    try {
      const effectiveValues = { ...values };

      const draftCreatorBid = String(resolvedItem?.creator_bid || '').trim();
      const payload: AdminBillingEntitlementGrantPayload = {
        ...(draftCreatorBid
          ? { creator_bid: draftCreatorBid }
          : { creator_mobile: normalizedCreatorIdentifier }),
        ...effectiveValues,
        clear_draft: false,
      };
      const response = await api.grantAdminBillingEntitlement(payload);
      if (!pendingDraftDeletionTargetRef.current) {
        pendingDraftDeletionTargetRef.current = {
          creatorBid: draftCreatorBid,
          contact: normalizedCreatorIdentifier,
        };
      }
      const nextCreatorBid = String(
        (response as { creator_bid?: string } | undefined)?.creator_bid ||
          resolvedItem?.creator_bid ||
          '',
      ).trim();

      if (nextCreatorBid) {
        let nextWideLogo = draftWideLogo;
        let nextSquareLogo = draftSquareLogo;
        let nextFavicon = draftFavicon;

        if (
          values.branding_enabled &&
          (draftWideLogoFile || draftSquareLogoFile || draftFaviconFile)
        ) {
          const { uploadFile } = await import('@/lib/file-upload');
          if (draftWideLogoFile) {
            const response = await uploadFile(
              draftWideLogoFile,
              `/api/admin/billing/customization/${nextCreatorBid}/branding/logo`,
              { target: 'wide' },
            );
            const payload = await response.json();
            if (!response.ok || payload.code !== 0) {
              throw new Error(
                payload.message ||
                  t('module.billing.customization.branding.uploadFailed'),
              );
            }
            nextWideLogo = String(payload.data || '');
            setDraftWideLogo(nextWideLogo);
            setDraftWideLogoPreview(nextWideLogo);
            setDraftWideLogoFile(null);
          }
          if (draftSquareLogoFile) {
            const response = await uploadFile(
              draftSquareLogoFile,
              `/api/admin/billing/customization/${nextCreatorBid}/branding/logo`,
              { target: 'square' },
            );
            const payload = await response.json();
            if (!response.ok || payload.code !== 0) {
              throw new Error(
                payload.message ||
                  t('module.billing.customization.branding.uploadFailed'),
              );
            }
            nextSquareLogo = String(payload.data || '');
            setDraftSquareLogo(nextSquareLogo);
            setDraftSquareLogoPreview(nextSquareLogo);
            setDraftSquareLogoFile(null);
          }
          if (draftFaviconFile) {
            const response = await uploadFile(
              draftFaviconFile,
              `/api/admin/billing/customization/${nextCreatorBid}/branding/logo`,
              { target: 'favicon' },
            );
            const payload = await response.json();
            if (!response.ok || payload.code !== 0) {
              throw new Error(
                payload.message ||
                  t('module.billing.customization.branding.uploadFailed'),
              );
            }
            nextFavicon = String(payload.data || '');
            setDraftFavicon(nextFavicon);
            setDraftFaviconPreview(nextFavicon);
            setDraftFaviconFile(null);
          }
        }

        const nextHomeUrl = draftHomeUrl.trim();
        const homeUrlChanged = nextHomeUrl !== persistedHomeUrl.trim();
        if (
          values.branding_enabled &&
          (nextWideLogo || nextSquareLogo || nextFavicon || homeUrlChanged)
        ) {
          await api.updateAdminBillingCustomizationBranding({
            creator_bid: nextCreatorBid,
            logo_wide_url: nextWideLogo,
            logo_square_url: nextSquareLogo,
            favicon_url: nextFavicon,
            home_url: nextHomeUrl,
          });
          setPersistedHomeUrl(nextHomeUrl);
        }

        const normalizedDraftDomain = draftDomain.trim();
        const existingDomain = draftDomainStatus?.host || '';
        if (
          values.custom_domain_enabled &&
          normalizedDraftDomain &&
          normalizedDraftDomain !== existingDomain
        ) {
          await api.createAdminBillingCustomizationDomain({
            creator_bid: nextCreatorBid,
            host: normalizedDraftDomain,
          });
        }

        let activeProvidersSnapshot = initialActivePaymentProviders;
        const hasLoadedPaymentSelection = customizationLoadedRef.current;
        if (
          resolvedItem?.creator_bid &&
          !hasLoadedPaymentSelection &&
          !values.custom_payment_enabled
        ) {
          const latestCustomization = (await api.getAdminBillingCustomization(
            { creator_bid: resolvedItem.creator_bid },
            { skipErrorToast: true },
          )) as BillingCustomization;
          activeProvidersSnapshot =
            resolveActiveVisiblePaymentProviders(latestCustomization);
          setInitialActivePaymentProviders(activeProvidersSnapshot);
          customizationLoadedRef.current = true;
        }
        const providersToApply = values.custom_payment_enabled
          ? selectedDraftPaymentProviders.filter(provider =>
              hasDraftIntegrationValue(draftIntegrations[provider]),
            )
          : [];
        const providersToDisable = activeProvidersSnapshot.filter(provider => {
          if (!values.custom_payment_enabled) {
            return true;
          }
          if (!hasLoadedPaymentSelection) {
            return false;
          }
          return !selectedDraftPaymentProviders.includes(provider);
        });

        for (const provider of providersToDisable) {
          if (isTrackedAdminPaymentProvider(provider)) {
            trackAdminPaymentIntegrationAttempt(trackEvent, {
              provider,
              action: 'disable',
              isCreateFlow,
            });
          }
          try {
            await api.disableAdminBillingCustomizationIntegration({
              creator_bid: nextCreatorBid,
              provider,
            });
            setInitialActivePaymentProviders(current =>
              current.filter(item => item !== provider),
            );
            if (isTrackedAdminPaymentProvider(provider)) {
              trackAdminPaymentIntegrationResult(trackEvent, {
                provider,
                action: 'disable',
                isCreateFlow,
                outcome: 'success',
                errorCategory: 'none',
              });
            }
          } catch (error) {
            if (isTrackedAdminPaymentProvider(provider)) {
              trackAdminPaymentIntegrationResult(trackEvent, {
                provider,
                action: 'disable',
                isCreateFlow,
                outcome: 'failed',
                errorCategory: 'request_error',
              });
            }
            throw error;
          }
        }

        for (const provider of providersToApply) {
          const integrationDraft = draftIntegrations[provider];
          if (!hasDraftIntegrationValue(integrationDraft)) {
            continue;
          }

          if (isTrackedAdminPaymentProvider(provider)) {
            trackAdminPaymentIntegrationAttempt(trackEvent, {
              provider,
              action: 'activate',
              isCreateFlow,
            });
          }
          let verified: BillingCustomizationIntegration | undefined;
          try {
            const saved = (await api.saveAdminBillingCustomizationIntegration({
              creator_bid: nextCreatorBid,
              provider,
              public_config: integrationDraft.public_config,
              secret_config: integrationDraft.secret_config,
              ...(integrationDraft.cleared_secret_fields?.length
                ? {
                    clear_secret_fields: integrationDraft.cleared_secret_fields,
                  }
                : {}),
            })) as BillingCustomizationIntegration | undefined;

            verified = (await api.verifyAdminBillingCustomizationIntegration({
              creator_bid: nextCreatorBid,
              provider,
              integration_bid: saved?.integration_bid || undefined,
            })) as BillingCustomizationIntegration | undefined;
          } catch (error) {
            if (isTrackedAdminPaymentProvider(provider)) {
              trackAdminPaymentIntegrationResult(trackEvent, {
                provider,
                action: 'activate',
                isCreateFlow,
                outcome: 'failed',
                errorCategory: 'request_error',
              });
            }
            throw error;
          }

          if (verified?.status === 'failed') {
            if (isTrackedAdminPaymentProvider(provider)) {
              trackAdminPaymentIntegrationResult(trackEvent, {
                provider,
                action: 'activate',
                isCreateFlow,
                outcome: 'failed',
                errorCategory: 'invalid_config',
              });
            }
            await mutate(isAdminBillingEntitlementsCacheKey);
            await mutate(isAdminBillingCustomizationCacheKey);
            toast({
              'data-failure-category': 'input',
              title:
                verified.last_error_message ||
                t(
                  'module.billing.admin.entitlements.customization.integrationStatus.failed',
                ),
              variant: 'destructive',
            });
            return;
          }
          setInitialActivePaymentProviders(current =>
            current.includes(provider) ? current : [...current, provider],
          );
          if (isTrackedAdminPaymentProvider(provider)) {
            trackAdminPaymentIntegrationResult(trackEvent, {
              provider,
              action: 'activate',
              isCreateFlow,
              outcome: 'success',
              errorCategory: 'none',
            });
          }
        }
      }

      if (nextCreatorBid) {
        setResolvedItem(current => ({
          creator_bid: nextCreatorBid,
          creator_mobile: isEmailIdentifier
            ? current?.creator_mobile || ''
            : normalizedCreatorIdentifier || current?.creator_mobile || '',
          creator_email: isEmailIdentifier
            ? normalizedCreatorIdentifier || current?.creator_email || ''
            : current?.creator_email || '',
          creator_nickname: current?.creator_nickname || '',
          creator_identify: current?.creator_identify || '',
          source_kind: current?.source_kind || 'default',
          source_type: current?.source_type || '',
          source_bid: current?.source_bid || '',
          product_bid: current?.product_bid || '',
          product_name_key: current?.product_name_key || '',
          effective_from: current?.effective_from || null,
          effective_to: current?.effective_to || null,
          feature_payload: current?.feature_payload || {},
          branding_enabled: effectiveValues.branding_enabled,
          custom_domain_enabled: effectiveValues.custom_domain_enabled,
          custom_wechat_enabled: effectiveValues.custom_wechat_enabled,
          custom_payment_enabled: effectiveValues.custom_payment_enabled,
          priority_class: current?.priority_class || 'standard',
          analytics_tier: current?.analytics_tier || 'basic',
          support_tier: current?.support_tier || 'self_serve',
        }));
      }

      if (nextCreatorBid) {
        await setAdminBillingConfigStatusState(nextCreatorBid, {
          status: configStatus,
          note: note.trim(),
        });
      }
      const draftDeletionTarget = pendingDraftDeletionTargetRef.current || {
        creatorBid: draftCreatorBid,
        contact: normalizedCreatorIdentifier,
      };
      await api.deleteAdminBillingCustomizationDraft(
        draftDeletionTarget.creatorBid
          ? { creator_bid: draftDeletionTarget.creatorBid }
          : { creator_mobile: draftDeletionTarget.contact },
      );
      pendingDraftDeletionTargetRef.current = null;
      await mutate(isAdminBillingEntitlementsCacheKey);
      await mutate(isAdminBillingCustomizationCacheKey);
      if (!resolvedItem && nextCreatorBid) {
        toast({
          title: t('module.billing.admin.entitlements.grant.createdContinue', {
            creator: normalizedCreatorIdentifier,
          }),
        });
        return;
      }

      onOpenChange(false);
      toast({
        title: t('module.billing.admin.entitlements.grant.success', {
          creator:
            normalizedCreatorIdentifier ||
            resolveAdminBillingCreatorPrimary(resolvedItem || {}),
        }),
      });
    } catch {
      // The shared request layer already surfaces backend errors.
    } finally {
      setSubmitting(false);
    }
  };

  const renderInlineConfig = (field: VisibleEntitlementField) => {
    if (!values[field] || collapsedFields[field]) {
      return null;
    }

    return (
      <div className='border-t border-slate-200 bg-slate-50/70 px-4 py-4'>
        <CreateDraftSection
          field={field}
          draftDomain={draftDomain}
          draftDomainStatus={draftDomainStatus}
          creatorBid={resolvedItem?.creator_bid || ''}
          draftIntegrations={draftIntegrations}
          verifyingDomain={verifyingDomain}
          draftSquareLogoFile={draftSquareLogoFile}
          draftSquareLogoPreview={draftSquareLogoPreview}
          draftSquareLogo={draftSquareLogo}
          draftWideLogoFile={draftWideLogoFile}
          draftWideLogoPreview={draftWideLogoPreview}
          draftWideLogo={draftWideLogo}
          draftFaviconFile={draftFaviconFile}
          draftFaviconPreview={draftFaviconPreview}
          draftFavicon={draftFavicon}
          onDraftFaviconFileChange={file => {
            void handleDraftLogoSelection('favicon', file).catch(error => {
              toast({
                title:
                  error instanceof Error
                    ? error.message
                    : t('module.billing.customization.branding.uploadFailed'),
                variant: 'destructive',
              });
            });
          }}
          onDraftFaviconChange={setDraftFavicon}
          draftHomeUrl={draftHomeUrl}
          onDraftHomeUrlChange={setDraftHomeUrl}
          selectedPaymentProviders={selectedDraftPaymentProviders}
          onSelectedPaymentProvidersChange={setSelectedDraftPaymentProviders}
          onDraftDomainChange={setDraftDomain}
          onDraftDomainStatusChange={setDraftDomainStatus}
          onVerifyDraftDomain={async domain => {
            if (!resolvedItem?.creator_bid || !domain.domain_binding_bid) {
              return;
            }
            setVerifyingDomain(true);
            try {
              const result = (await api.verifyAdminBillingCustomizationDomain({
                creator_bid: resolvedItem.creator_bid,
                domain_binding_bid: domain.domain_binding_bid,
              })) as DomainBindResult;
              const nextBinding = result.binding || domain;
              setDraftDomainStatus(nextBinding);
              toast({
                'data-failure-category': 'verification',
                variant:
                  nextBinding.status !== 'verified' ? 'destructive' : undefined,
                title: t(
                  nextBinding.status === 'verified'
                    ? 'module.billing.customization.domain.verifySuccess'
                    : 'module.billing.customization.domain.verifyFailed',
                ),
              });
              await mutate(isAdminBillingCustomizationCacheKey);
            } finally {
              setVerifyingDomain(false);
            }
          }}
          onDraftIntegrationChange={(provider, section, key, value) => {
            setDraftIntegrations(current => {
              const previous = current[provider];
              return {
                ...current,
                [provider]: {
                  ...previous,
                  [section]: {
                    ...previous[section],
                    [key]: value,
                  },
                },
              };
            });
          }}
          onClearSavedSecretField={(provider, key) => {
            setDraftIntegrations(current => {
              const previous = current[provider];
              const nextSecretConfig = { ...previous.secret_config };
              delete nextSecretConfig[key];
              const nextConfigured = (
                previous.secret_configured_fields || []
              ).filter(item => item !== key);
              const nextCleared = Array.from(
                new Set([...(previous.cleared_secret_fields || []), key]),
              );
              return {
                ...current,
                [provider]: {
                  ...previous,
                  secret_config: nextSecretConfig,
                  secret_configured_fields: nextConfigured,
                  cleared_secret_fields: nextCleared,
                },
              };
            });
          }}
          onDraftSquareLogoFileChange={file => {
            void handleDraftLogoSelection('square', file).catch(error => {
              toast({
                title:
                  error instanceof Error
                    ? error.message
                    : t('module.billing.customization.branding.uploadFailed'),
                variant: 'destructive',
              });
            });
          }}
          onDraftSquareLogoChange={setDraftSquareLogo}
          onDraftWideLogoFileChange={file => {
            void handleDraftLogoSelection('wide', file).catch(error => {
              toast({
                title:
                  error instanceof Error
                    ? error.message
                    : t('module.billing.customization.branding.uploadFailed'),
                variant: 'destructive',
              });
            });
          }}
          onDraftWideLogoChange={setDraftWideLogo}
        />
      </div>
    );
  };

  return (
    <Dialog
      open={open}
      onOpenChange={nextOpen => {
        if (!submitting) onOpenChange(nextOpen);
      }}
    >
      <DialogContent className='flex max-h-[88vh] w-[calc(100vw-32px)] flex-col gap-0 overflow-hidden border-slate-200 bg-white p-0 shadow-xl sm:max-w-[760px]'>
        <DialogHeader className='shrink-0 border-b border-slate-200 px-6 pb-5 pt-6'>
          <DialogTitle>
            {t(
              isCreateFlow
                ? 'module.billing.admin.entitlements.grant.title'
                : resolvedItem
                  ? 'module.billing.admin.entitlements.grant.editTitle'
                  : 'module.billing.admin.entitlements.grant.title',
            )}
          </DialogTitle>
          <DialogDescription>
            {t('module.billing.admin.entitlements.grant.description')}
          </DialogDescription>
        </DialogHeader>

        <div className='min-h-0 flex-1 overflow-y-auto px-6 py-5'>
          <div className='space-y-5'>
            <div className='grid gap-2'>
              <div className='grid gap-2'>
                <label
                  htmlFor='admin-billing-entitlement-creator-contact'
                  className='text-sm font-medium text-slate-900'
                >
                  {t(
                    isEmailIdentifier
                      ? 'module.billing.admin.entitlements.grant.fields.creatorEmail'
                      : 'module.billing.admin.entitlements.grant.fields.creatorMobile',
                  )}
                </label>
                <Input
                  id='admin-billing-entitlement-creator-contact'
                  value={creatorIdentifier}
                  type={isEmailIdentifier ? 'email' : 'tel'}
                  disabled={Boolean(resolvedItem) || submitting}
                  placeholder={t(
                    isEmailIdentifier
                      ? 'module.billing.admin.entitlements.grant.creatorEmailPlaceholder'
                      : 'module.billing.admin.entitlements.grant.creatorMobilePlaceholder',
                  )}
                  onChange={event => setCreatorIdentifier(event.target.value)}
                />
                {resolvedItem ? null : (
                  <p className='text-xs text-slate-500'>
                    {t(
                      isEmailIdentifier
                        ? 'module.billing.admin.entitlements.grant.emailHint'
                        : 'module.billing.admin.entitlements.grant.mobileHint',
                    )}
                  </p>
                )}
              </div>
            </div>

            <div className='space-y-3'>
              {ENTITLEMENT_FIELDS.map(field => (
                <div
                  key={field}
                  className='overflow-hidden rounded-xl border border-slate-200 bg-white'
                >
                  <div
                    role='button'
                    tabIndex={submitting ? -1 : 0}
                    data-clickable='true'
                    aria-disabled={submitting}
                    className='flex cursor-pointer items-start justify-between gap-4 px-4 py-4 transition-colors hover:bg-slate-50'
                    onClick={() => {
                      if (submitting) {
                        return;
                      }
                      setValues(current => {
                        const nextValue = !current[field];
                        if (nextValue) {
                          setCollapsedFields(fields => ({
                            ...fields,
                            [field]: false,
                          }));
                        }
                        return { ...current, [field]: nextValue };
                      });
                    }}
                    onKeyDown={event => {
                      if (submitting) {
                        return;
                      }
                      if (event.key === 'Enter' || event.key === ' ') {
                        event.preventDefault();
                        setValues(current => {
                          const nextValue = !current[field];
                          if (nextValue) {
                            setCollapsedFields(fields => ({
                              ...fields,
                              [field]: false,
                            }));
                          }
                          return {
                            ...current,
                            [field]: nextValue,
                          };
                        });
                      }
                    }}
                  >
                    <div className='min-w-0 space-y-2'>
                      <div className='flex flex-wrap items-center gap-2'>
                        <label
                          htmlFor={`admin-billing-entitlement-${field}`}
                          className='cursor-pointer text-sm font-medium text-slate-900'
                        >
                          {t(
                            `module.billing.admin.entitlements.grant.fields.${field}`,
                          )}
                        </label>
                        <span
                          className={
                            values[field]
                              ? 'rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-700'
                              : 'rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-500'
                          }
                        >
                          {values[field]
                            ? t(
                                'module.billing.admin.entitlements.grant.enabled',
                              )
                            : t(
                                'module.billing.admin.entitlements.grant.disabled',
                              )}
                        </span>
                      </div>
                      <p className='text-xs leading-5 text-slate-500'>
                        {t(
                          `module.billing.admin.entitlements.grant.pendingConfiguration.${field}`,
                        )}
                      </p>
                    </div>
                    <div className='flex shrink-0 items-center gap-2'>
                      {values[field] ? (
                        <button
                          type='button'
                          data-clickable='true'
                          className='inline-flex h-8 w-8 items-center justify-center rounded-full text-slate-500 transition-colors hover:bg-slate-100 hover:text-slate-900'
                          aria-label={t(
                            collapsedFields[field]
                              ? 'common.expand'
                              : 'common.collapse',
                          )}
                          aria-expanded={!collapsedFields[field]}
                          onClick={event => {
                            event.stopPropagation();
                            setCollapsedFields(current => {
                              const next = {
                                ...current,
                                [field]: !current[field],
                              };
                              writeCollapsedFieldsPreference(next);
                              return next;
                            });
                          }}
                        >
                          <ChevronDown
                            className={`h-4 w-4 transition-transform ${
                              collapsedFields[field] ? '-rotate-90' : ''
                            }`}
                          />
                        </button>
                      ) : null}
                      <Switch
                        id={`admin-billing-entitlement-${field}`}
                        checked={values[field]}
                        disabled={submitting}
                        className='mt-0.5 data-[state=unchecked]:bg-slate-300'
                        onClick={event => {
                          event.stopPropagation();
                        }}
                        onCheckedChange={checked => {
                          if (checked) {
                            setCollapsedFields(current => ({
                              ...current,
                              [field]: false,
                            }));
                          }
                          setValues(current => ({
                            ...current,
                            [field]: checked,
                          }));
                        }}
                      />
                    </div>
                  </div>

                  {renderInlineConfig(field)}
                </div>
              ))}
            </div>

            <div className='rounded-xl border border-slate-200 bg-white p-4'>
              <label
                htmlFor='admin-billing-entitlement-note'
                className='text-sm font-medium text-slate-900'
              >
                {t('module.billing.admin.entitlements.grant.fields.note')}
              </label>
              <Textarea
                id='admin-billing-entitlement-note'
                className='mt-3'
                value={note}
                disabled={submitting}
                placeholder={t(
                  'module.billing.admin.entitlements.grant.notePlaceholder',
                )}
                onChange={event => setNote(event.target.value)}
              />
            </div>
          </div>
        </div>

        <DialogFooter className='shrink-0 border-t border-slate-200 px-6 py-4'>
          <Button
            type='button'
            variant='outline'
            disabled={submitting}
            onClick={() => onOpenChange(false)}
          >
            {t('module.billing.admin.entitlements.grant.cancel')}
          </Button>
          <Button
            type='button'
            disabled={submitting || hydratingExistingCustomization}
            onClick={handleSubmit}
          >
            {submitting
              ? t('module.billing.admin.entitlements.grant.submitting')
              : t('module.billing.admin.entitlements.grant.submit')}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function CreateDraftSection({
  field,
  creatorBid,
  draftDomain,
  draftDomainStatus,
  draftIntegrations,
  verifyingDomain,
  draftSquareLogoFile,
  draftSquareLogoPreview,
  draftSquareLogo,
  draftWideLogoFile,
  draftWideLogoPreview,
  draftWideLogo,
  selectedPaymentProviders,
  onSelectedPaymentProvidersChange,
  onDraftDomainChange,
  onDraftDomainStatusChange,
  onVerifyDraftDomain,
  onDraftIntegrationChange,
  onClearSavedSecretField,
  onDraftSquareLogoFileChange,
  onDraftSquareLogoChange,
  onDraftWideLogoFileChange,
  onDraftWideLogoChange,
  draftFavicon,
  draftFaviconFile,
  draftFaviconPreview,
  onDraftFaviconFileChange,
  onDraftFaviconChange,
  draftHomeUrl,
  onDraftHomeUrlChange,
}: {
  field: VisibleEntitlementField;
  creatorBid: string;
  draftDomain: string;
  draftDomainStatus: DraftDomainStatus | null;
  draftIntegrations: Record<
    BillingCustomizationProvider,
    DraftIntegrationConfig
  >;
  verifyingDomain: boolean;
  draftSquareLogoFile: File | null;
  draftSquareLogoPreview: string;
  draftSquareLogo: string;
  draftWideLogoFile: File | null;
  draftWideLogoPreview: string;
  draftWideLogo: string;
  selectedPaymentProviders: BillingCustomizationProvider[];
  onSelectedPaymentProvidersChange: (
    providers: BillingCustomizationProvider[],
  ) => void;
  onDraftDomainChange: (value: string) => void;
  onDraftDomainStatusChange: (value: DraftDomainStatus | null) => void;
  onVerifyDraftDomain: (domain: DraftDomainStatus) => Promise<void>;
  onDraftIntegrationChange: (
    provider: BillingCustomizationProvider,
    section: 'public_config' | 'secret_config',
    key: string,
    value: string,
  ) => void;
  onClearSavedSecretField: (
    provider: BillingCustomizationProvider,
    key: string,
  ) => void;
  onDraftSquareLogoFileChange: (file: File | null) => void;
  onDraftSquareLogoChange: (value: string) => void;
  onDraftWideLogoFileChange: (file: File | null) => void;
  onDraftWideLogoChange: (value: string) => void;
  draftFavicon: string;
  draftFaviconFile: File | null;
  draftFaviconPreview: string;
  onDraftFaviconFileChange: (file: File | null) => void;
  onDraftFaviconChange: (value: string) => void;
  draftHomeUrl: string;
  onDraftHomeUrlChange: (value: string) => void;
}) {
  const { t } = useTranslation();

  if (field === 'branding_enabled') {
    return (
      <div className='grid gap-4 md:grid-cols-2'>
        <CreateDraftLogoField
          label={t('module.billing.customization.branding.wideLogo')}
          hint={t('module.billing.customization.branding.wideHint')}
          uploadLabel={t('module.billing.customization.branding.uploadWide')}
          previewUrl={draftWideLogoPreview}
          shape='wide'
          file={draftWideLogoFile}
          value={draftWideLogo}
          onChange={onDraftWideLogoChange}
          onFileChange={onDraftWideLogoFileChange}
        />
        <CreateDraftLogoField
          label={t('module.billing.customization.branding.squareLogo')}
          hint={t('module.billing.customization.branding.squareHint')}
          uploadLabel={t('module.billing.customization.branding.uploadSquare')}
          previewUrl={draftSquareLogoPreview}
          shape='square'
          file={draftSquareLogoFile}
          value={draftSquareLogo}
          onChange={onDraftSquareLogoChange}
          onFileChange={onDraftSquareLogoFileChange}
        />
        <CreateDraftLogoField
          label={t('module.billing.customization.branding.favicon')}
          hint={t('module.billing.customization.branding.faviconHint')}
          uploadLabel={t('module.billing.customization.branding.uploadFavicon')}
          previewUrl={draftFaviconPreview}
          shape='square'
          accept='image/png,image/jpeg,image/webp,image/x-icon,image/vnd.microsoft.icon,.ico'
          file={draftFaviconFile}
          value={draftFavicon}
          onChange={onDraftFaviconChange}
          onFileChange={onDraftFaviconFileChange}
        />
        <div className='md:col-span-2'>
          <CreateDraftInput
            label={t('module.billing.customization.branding.homeUrl')}
            hint={t('module.billing.customization.branding.homeUrlHint')}
            placeholder={t(
              'module.billing.customization.branding.homeUrlPlaceholder',
            )}
            value={draftHomeUrl}
            onChange={onDraftHomeUrlChange}
          />
        </div>
      </div>
    );
  }

  if (field === 'custom_domain_enabled') {
    return (
      <div className='space-y-3'>
        <CreateDraftInput
          label={t('module.billing.customization.domain.title')}
          value={draftDomain}
          onChange={value => {
            onDraftDomainChange(value);
            if (draftDomainStatus && value.trim() !== draftDomainStatus.host) {
              onDraftDomainStatusChange(null);
            }
          }}
          placeholder={t('module.billing.customization.domain.placeholder')}
        />
        {draftDomainStatus ? (
          <div className='rounded-xl border border-slate-200 bg-white px-3 py-3 text-sm'>
            <div className='font-medium text-slate-900'>
              {draftDomainStatus.host}
            </div>
            <div className='mt-1 text-xs text-slate-500'>
              {t(`module.billing.domains.status.${draftDomainStatus.status}`)}{' '}
              {INLINE_SEPARATOR}{' '}
              {t(`module.billing.domains.ssl.${draftDomainStatus.ssl_status}`)}
            </div>
            {draftDomainStatus.verification_record_name &&
            draftDomainStatus.verification_record_value ? (
              <div className='mt-2 break-all rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-500'>
                {t('module.billing.customization.domain.record', {
                  name: draftDomainStatus.verification_record_name,
                  value: draftDomainStatus.verification_record_value,
                })}
              </div>
            ) : null}
            {creatorBid ? (
              <div className='mt-3'>
                <Button
                  type='button'
                  variant='outline'
                  size='sm'
                  disabled={verifyingDomain}
                  onClick={() => {
                    void onVerifyDraftDomain(draftDomainStatus);
                  }}
                >
                  {t('module.billing.customization.domain.verify')}
                </Button>
              </div>
            ) : null}
          </div>
        ) : null}
      </div>
    );
  }

  return (
    <div className='space-y-4'>
      <PaymentProviderSelector
        selectedProviders={selectedPaymentProviders}
        onSelectedProvidersChange={onSelectedPaymentProvidersChange}
      />
      {selectedPaymentProviders.map(provider => (
        <CreateDraftIntegrationFields
          key={provider}
          provider={provider}
          config={draftIntegrations[provider]}
          onChange={onDraftIntegrationChange}
          onClearSavedSecret={onClearSavedSecretField}
        />
      ))}
    </div>
  );
}

function PaymentProviderSelector({
  selectedProviders,
  onSelectedProvidersChange,
}: {
  selectedProviders: BillingCustomizationProvider[];
  onSelectedProvidersChange: (
    providers: BillingCustomizationProvider[],
  ) => void;
}) {
  const { t } = useTranslation();
  return (
    <div className='space-y-3'>
      <div className='space-y-1'>
        <div className='text-sm font-medium text-slate-900'>
          {t('module.billing.customization.paymentProvider.title')}
        </div>
        <p className='text-xs leading-5 text-slate-500'>
          {t('module.billing.customization.paymentProvider.description')}
        </p>
      </div>
      <div className='grid gap-2 sm:grid-cols-2'>
        {VISIBLE_DRAFT_PAYMENT_PROVIDERS.map(provider => {
          const selected = selectedProviders.includes(provider);
          return (
            <button
              key={provider}
              type='button'
              role='checkbox'
              data-clickable='true'
              className={`flex items-center gap-3 rounded-xl border px-3 py-3 text-left text-sm transition-colors ${
                selected
                  ? 'border-blue-300 bg-blue-50 text-slate-950 shadow-[0_0_0_1px_rgba(59,130,246,0.18)]'
                  : 'border-slate-200 bg-white text-slate-600 hover:border-slate-300 hover:text-slate-900'
              }`}
              aria-checked={selected}
              onClick={() => {
                onSelectedProvidersChange(
                  selected
                    ? selectedProviders.filter(item => item !== provider)
                    : [...selectedProviders, provider],
                );
              }}
            >
              <span
                className={`flex h-4 w-4 shrink-0 items-center justify-center rounded border ${
                  selected ? 'border-blue-600 bg-blue-600' : 'border-slate-300'
                }`}
              >
                {selected ? (
                  <span className='h-2 w-2 rounded-sm bg-white' />
                ) : null}
              </span>
              <span className='font-medium'>
                {t(`module.billing.customization.providers.${provider}`)}
              </span>
            </button>
          );
        })}
      </div>
    </div>
  );
}

function CreateDraftLogoField({
  accept = 'image/png,image/jpeg,image/webp',
  file,
  hint,
  label,
  onChange,
  onFileChange,
  previewUrl,
  shape = 'wide',
  uploadLabel,
  value,
}: {
  accept?: string;
  file: File | null;
  hint: string;
  label: string;
  onChange: (value: string) => void;
  onFileChange: (file: File | null) => void;
  previewUrl: string;
  shape?: 'wide' | 'square';
  uploadLabel: string;
  value: string;
}) {
  const { t } = useTranslation();
  const inputRef = React.useRef<HTMLInputElement | null>(null);

  return (
    <div className='flex h-full flex-col gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm'>
      <div className='min-h-[88px] space-y-1'>
        <div className='text-sm font-medium text-slate-900'>{label}</div>
        <div className='text-xs leading-5 text-slate-500'>{hint}</div>
      </div>
      <div
        className={`flex items-center justify-center overflow-hidden rounded-xl border border-dashed border-slate-300 bg-slate-50 ${
          shape === 'square' ? 'min-h-[116px] w-[116px]' : 'min-h-[116px]'
        }`}
      >
        {previewUrl || value ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={previewUrl || value}
            alt={label}
            className={
              shape === 'square'
                ? 'h-[116px] w-[116px] object-contain'
                : 'max-h-[116px] max-w-full object-contain'
            }
          />
        ) : (
          <div className='flex flex-col items-center gap-2 px-4 py-6 text-center text-slate-400'>
            <ImagePlus className='h-7 w-7' />
            <span className='text-xs'>{uploadLabel}</span>
          </div>
        )}
      </div>
      <input
        ref={inputRef}
        type='file'
        accept={accept}
        className='hidden'
        onChange={event => {
          const nextFile = event.target.files?.[0] || null;
          onFileChange(nextFile);
          event.currentTarget.value = '';
        }}
      />
      <Input
        value={value}
        onChange={event => onChange(event.target.value)}
        placeholder={
          file
            ? file.name
            : t('module.billing.customization.branding.urlPlaceholder')
        }
      />
      <div className='mt-auto flex flex-wrap gap-2 pt-1'>
        <Button
          type='button'
          variant='outline'
          onClick={() => inputRef.current?.click()}
        >
          {uploadLabel}
        </Button>
        {previewUrl || value ? (
          <Button
            type='button'
            variant='ghost'
            onClick={() => {
              onFileChange(null);
              onChange('');
            }}
          >
            {t('module.billing.customization.actions.clear')}
          </Button>
        ) : null}
      </div>
    </div>
  );
}

function CreateDraftInput({
  hint,
  label,
  onChange,
  placeholder,
  value,
}: {
  hint?: string;
  label: string;
  onChange: (value: string) => void;
  placeholder?: string;
  value: string;
}) {
  return (
    <label className='grid gap-2 text-sm'>
      <span className='font-medium text-slate-900'>{label}</span>
      {hint ? (
        <span className='text-xs leading-5 text-slate-500'>{hint}</span>
      ) : null}
      <Input
        value={value}
        placeholder={placeholder}
        onChange={event => onChange(event.target.value)}
      />
    </label>
  );
}

function CreateDraftIntegrationFields({
  provider,
  config,
  onChange,
  onClearSavedSecret,
}: {
  provider: BillingCustomizationProvider;
  config: DraftIntegrationConfig;
  onChange: (
    provider: BillingCustomizationProvider,
    section: 'public_config' | 'secret_config',
    key: string,
    value: string,
  ) => void;
  onClearSavedSecret: (
    provider: BillingCustomizationProvider,
    key: string,
  ) => void;
}) {
  const { t } = useTranslation();
  const fields = DRAFT_PROVIDER_FIELDS[provider];
  const configFields = [
    ...fields.public.map(field => ({
      field,
      section: 'public_config' as const,
    })),
    ...fields.secret.map(field => ({
      field,
      section: 'secret_config' as const,
    })),
  ];

  return (
    <div className='rounded-xl border border-slate-200 bg-white p-4 shadow-sm'>
      <div className='mb-3 text-sm font-medium text-slate-900'>
        {t(`module.billing.customization.providers.${provider}`)}
      </div>
      {configFields.length ? (
        <div className='grid gap-4 md:grid-cols-2'>
          {configFields.map(({ field, section }) => {
            const isSecret = section === 'secret_config';
            const value = isSecret
              ? config.secret_config[field] || ''
              : config.public_config[field] || '';
            const isSavedSecret = Boolean(
              isSecret && config.secret_configured_fields?.includes(field),
            );
            const canClearSavedSecret = Boolean(
              isSavedSecret && CLEARABLE_SECRET_FIELDS[provider]?.has(field),
            );
            const secretPlaceholder = isSavedSecret
              ? t('module.billing.customization.actions.secretSaved')
              : undefined;
            const fieldId = `admin-billing-integration-${provider}-${section}-${field}`;

            return (
              <div
                key={`${provider}-${section}-${field}`}
                className='grid gap-2 text-sm'
              >
                <div className='flex items-center justify-between gap-2'>
                  <label
                    htmlFor={fieldId}
                    className='font-medium text-slate-900'
                  >
                    {field}
                  </label>
                  {canClearSavedSecret ? (
                    <Button
                      type='button'
                      variant='ghost'
                      size='sm'
                      className='h-6 px-2 text-xs'
                      aria-label={`${t('module.billing.customization.actions.clear')} ${field}`}
                      onClick={() => onClearSavedSecret(provider, field)}
                    >
                      {t('module.billing.customization.actions.clear')}
                    </Button>
                  ) : null}
                </div>
                {isSecret && MULTILINE_SECRET_FIELDS.has(field) ? (
                  <Textarea
                    id={fieldId}
                    rows={3}
                    data-bidi='ltr'
                    className='min-h-[88px] font-mono text-xs'
                    value={value}
                    placeholder={secretPlaceholder}
                    onChange={event =>
                      onChange(provider, section, field, event.target.value)
                    }
                  />
                ) : (
                  <Input
                    id={fieldId}
                    type={isSecret ? 'password' : 'text'}
                    data-bidi='ltr'
                    value={value}
                    placeholder={secretPlaceholder}
                    onChange={event =>
                      onChange(provider, section, field, event.target.value)
                    }
                  />
                )}
              </div>
            );
          })}
        </div>
      ) : null}
    </div>
  );
}
