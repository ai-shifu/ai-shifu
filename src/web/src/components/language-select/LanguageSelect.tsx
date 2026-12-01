import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/Select';
import { useEffect, useRef } from 'react';
import { Globe } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import i18n from '@/i18n';
import { browserLanguage, normalizeLanguage } from '@/i18n';
import { localeCodes, localeEntries } from '@/lib/i18n-locales';
import { useTracking } from '@/hooks/use-tracking';

import { cn } from '@/lib/utils';

import AccountLanguageMenu, {
  type AccountLanguageMenuOptions,
} from './AccountLanguageMenu';

type LanguageSelectProps = AccountLanguageMenuOptions & {
  variant?: 'login' | 'standard';
  analyticsSurface: 'login' | 'learner_menu' | 'admin_menu';
  language?: string;
  onSetLanguage?: (value: string) => void;
};

export const LANGUAGE_SELECTION_EVENT = 'user_language_selected';

export default function LanguageSelect(props: LanguageSelectProps) {
  const { t, i18n: i18nInstance } = useTranslation();
  const { trackEvent } = useTracking();
  const pendingSelectionRef = useRef<string | null>(null);
  const isLogin = props.variant === 'login';
  const triggerClass = isLogin
    ? 'h-[35px] w-auto gap-1.5 whitespace-nowrap rounded-lg border-none px-1 py-0 shadow-none'
    : 'w-full flex items-center justify-between px-3 py-2 rounded-lg border-none hover:bg-gray-100 focus:ring-0 focus:ring-offset-0';

  const language = normalizeLanguage(
    props?.language || i18nInstance.language || browserLanguage,
  );

  useEffect(() => {
    pendingSelectionRef.current = null;
  }, [language]);

  const handleSetLanguage = (value: string, openedByHover = false) => {
    if (!localeCodes.includes(value)) {
      return;
    }
    const normalizedValue = normalizeLanguage(value);
    if (
      normalizedValue === language ||
      pendingSelectionRef.current === normalizedValue
    ) {
      return;
    }
    pendingSelectionRef.current = normalizedValue;
    try {
      void Promise.resolve(
        trackEvent(LANGUAGE_SELECTION_EVENT, {
          selected_locale: normalizedValue,
          surface: props.analyticsSurface,
          ...(openedByHover && { opened_by_hover: true }),
        }),
      ).catch(() => {});
    } catch {
      // Analytics must not block a language change.
    }
    try {
      void Promise.resolve(i18n.changeLanguage(normalizedValue)).catch(() => {
        if (pendingSelectionRef.current === normalizedValue) {
          pendingSelectionRef.current = null;
        }
      });
    } catch (error) {
      pendingSelectionRef.current = null;
      throw error;
    }
    props.onSetLanguage?.(normalizedValue);
  };

  if (!isLogin) {
    return (
      <AccountLanguageMenu
        language={language}
        onSelectLanguage={handleSetLanguage}
        triggerClass={triggerClass}
        triggerClassName={props.triggerClassName}
        contentClassName={props.contentClassName}
        accountMenuRef={props.accountMenuRef}
        onDismissAccountMenu={props.onDismissAccountMenu}
      >
        {props.children}
      </AccountLanguageMenu>
    );
  }

  return (
    <Select
      value={language}
      onValueChange={handleSetLanguage}
    >
      <SelectTrigger
        className={triggerClass}
        aria-label={
          isLogin ? t('component.menus.navigationMenus.language') : undefined
        }
      >
        {isLogin && (
          <Globe
            aria-hidden='true'
            strokeWidth={1.5}
            className='h-3.5 w-3.5 shrink-0 text-muted-foreground'
          />
        )}
        <SelectValue placeholder={t('common.language.name')} />
      </SelectTrigger>
      <SelectContent
        className={cn(
          'max-h-[min(24rem,var(--radix-select-content-available-height))]',
          props.contentClassName,
        )}
      >
        {localeEntries.map(([code, info]) => (
          <SelectItem
            key={code}
            value={code}
          >
            {info.label ?? code}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
