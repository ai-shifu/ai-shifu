import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/Select';
import { useEffect, useRef, type ReactNode, type RefObject } from 'react';
import useWindowSize from 'react-use/lib/useWindowSize';
import { useTranslation } from 'react-i18next';
import i18n from '@/i18n';
import { browserLanguage, normalizeLanguage } from '@/i18n';
import { isRtlLocale, localeCodes, localeEntries } from '@/lib/i18n-locales';
import { useTracking } from '@/hooks/use-tracking';

import { type ClassValue } from 'clsx';
import { cn } from '@/lib/utils';
import { useLanguageMenuHover } from './useLanguageMenuHover';

type languageProps = {
  variant?: 'login' | 'standard';
  analyticsSurface: 'login' | 'learner_menu' | 'admin_menu';
  language?: string;
  children?: ReactNode;
  triggerClassName?: string;
  contentClassName?: ClassValue;
  accountMenuRef?: RefObject<HTMLDivElement | null>;
  onDismissAccountMenu?: (event: PointerEvent) => void;
  onSetLanguage?: (value: string) => void;
};

export const LANGUAGE_SELECTION_EVENT = 'user_language_selected';

export default function LanguageSelect(props: languageProps) {
  const { t, i18n: i18nInstance } = useTranslation();
  const { trackEvent } = useTracking();
  const pendingSelectionRef = useRef<string | null>(null);
  const isLogin = props.variant === 'login';
  const { width } = useWindowSize();
  // Allow space for the expanded or collapsed sidebar, the flyout and its gutter.
  const useSideFlyout = !isLogin && width >= 520;
  const menu = useLanguageMenuHover(useSideFlyout, props.accountMenuRef);
  const triggerClass = isLogin
    ? 'w-[80px] h-[35px] rounded-lg p-0 flex items-center justify-center border-none shadow-none focus:outline-none'
    : 'w-full flex items-center justify-between px-3 py-2 rounded-lg border-none hover:bg-gray-100 focus:ring-0 focus:ring-offset-0';

  const language = normalizeLanguage(
    props?.language || i18nInstance.language || browserLanguage,
  );

  const rtl = !isLogin && isRtlLocale(language);
  const flyoutSide = rtl ? 'left' : 'right';

  useEffect(() => {
    pendingSelectionRef.current = null;
  }, [language]);

  const handleSetLanguage = (value: string) => {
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
          ...(menu.openMethod === 'hover' && { opened_by_hover: true }),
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

  return (
    <Select
      dir={isLogin ? undefined : rtl ? 'rtl' : 'ltr'}
      open={isLogin ? undefined : menu.openMethod !== null}
      onOpenChange={isLogin ? undefined : menu.onOpenChange}
      value={language}
      onValueChange={handleSetLanguage}
    >
      <SelectTrigger
        ref={menu.triggerRef}
        onPointerMove={menu.onTriggerMove}
        onPointerLeave={menu.cancelHoverOpen}
        aria-label={
          isLogin ? undefined : t('component.menus.navigationMenus.language')
        }
        className={cn(
          triggerClass,
          !isLogin && 'data-[state=open]:pointer-events-auto',
          useSideFlyout &&
            (rtl
              ? '[&>svg:last-child]:rotate-90'
              : '[&>svg:last-child]:-rotate-90'),
          props.triggerClassName,
        )}
      >
        {props.children}
        <SelectValue placeholder={t('common.language.name')} />
      </SelectTrigger>
      <SelectContent
        ref={menu.contentRef}
        side={isLogin ? undefined : useSideFlyout ? flyoutSide : 'top'}
        align={!isLogin && !useSideFlyout ? 'end' : 'start'}
        sideOffset={isLogin ? undefined : useSideFlyout ? 6 : 4}
        collisionPadding={isLogin ? undefined : 12}
        onPointerDownOutside={event => {
          const press = event.detail.originalEvent;
          const target = press.target;
          if (isLogin || !(target instanceof Node)) return;
          if (menu.triggerRef.current?.contains(target)) {
            event.preventDefault();
          } else if (
            props.accountMenuRef?.current &&
            !props.accountMenuRef.current.contains(target)
          ) {
            props.onDismissAccountMenu?.(press);
          }
        }}
        className={cn(
          'max-h-[min(24rem,var(--radix-select-content-available-height))]',
          !isLogin &&
            'w-44 max-w-[calc(100vw-24px)] [&_[data-radix-select-viewport]]:min-w-0',
          props.contentClassName,
        )}
      >
        {localeEntries.map(([code, info]) => (
          <SelectItem
            key={code}
            className={
              useSideFlyout
                ? 'data-[highlighted]:bg-primary data-[highlighted]:text-primary-foreground'
                : undefined
            }
            value={code}
          >
            {info.label ?? code}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
