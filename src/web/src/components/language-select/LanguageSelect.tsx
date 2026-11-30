import {
  Select,
  SelectContent,
  SELECT_CONTENT_BASE_CLASS,
  SELECT_CONTENT_LAYER_CLASS,
  SELECT_ITEM_BASE_CLASS,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/Select';
import { Check } from 'lucide-react';
import * as PopoverPrimitive from '@radix-ui/react-popover';
import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  type ReactNode,
  type RefObject,
} from 'react';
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

const HOVER_SELECT_OPEN_KEYS = ['Enter', ' ', 'ArrowUp', 'ArrowDown'];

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
  const hoverOpen = menu.openMethod === 'hover';
  const hoverListId = useId();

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

  const dismissPointerOutside = (event: {
    preventDefault: () => void;
    detail: { originalEvent: Event };
  }) => {
    const press = event.detail.originalEvent;
    const target = press.target;
    if (isLogin || !(target instanceof Node)) return;
    if (menu.triggerRef.current?.contains(target)) {
      event.preventDefault();
    } else if (
      props.accountMenuRef?.current &&
      !props.accountMenuRef.current.contains(target)
    ) {
      props.onDismissAccountMenu?.(press as PointerEvent);
    }
  };

  const chooseHoveredLanguage = (value: string) => {
    handleSetLanguage(value);
    menu.onOpenChange(false);
  };

  // The hover list and the explicit select exchange this node in one commit.
  // Ignore null so the surface that just closed cannot clear the one that opened.
  const contentNodeRef = menu.contentRef;
  const assignContentRef = useRef((node: HTMLDivElement | null) => {
    if (node) contentNodeRef.current = node;
  }).current;

  useLayoutEffect(() => {
    if (!menu.openMethod) contentNodeRef.current = null;
  }, [contentNodeRef, menu.openMethod]);

  return (
    <>
      <Select
        dir={isLogin ? undefined : rtl ? 'rtl' : 'ltr'}
        open={isLogin ? undefined : menu.openMethod === 'explicit'}
        onOpenChange={isLogin ? undefined : menu.onOpenChange}
        value={language}
        onValueChange={handleSetLanguage}
      >
        <SelectTrigger
          ref={menu.triggerRef}
          onPointerMove={menu.onTriggerMove}
          onPointerLeave={menu.cancelHoverOpen}
          onKeyDown={event => {
            if (hoverOpen && HOVER_SELECT_OPEN_KEYS.includes(event.key)) {
              menu.promoteToExplicit();
            }
          }}
          {...(hoverOpen
            ? {
                'aria-expanded': true,
                'aria-controls': hoverListId,
                'data-state': 'open' as const,
              }
            : {})}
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
          ref={assignContentRef}
          side={isLogin ? undefined : useSideFlyout ? flyoutSide : 'top'}
          align={!isLogin && !useSideFlyout ? 'end' : 'start'}
          sideOffset={isLogin ? undefined : useSideFlyout ? 6 : 4}
          collisionPadding={isLogin ? undefined : 12}
          onPointerDownOutside={dismissPointerOutside}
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
      {useSideFlyout ? (
        // Hover must not open the modal Select: that list takes focus and traps Tab.
        <PopoverPrimitive.Root
          modal={false}
          open={hoverOpen}
          onOpenChange={open => {
            if (!open) menu.onOpenChange(false);
          }}
        >
          <PopoverPrimitive.Anchor virtualRef={menu.triggerRef} />
          {hoverOpen ? (
            <PopoverPrimitive.Portal>
              <PopoverPrimitive.Content
                ref={assignContentRef}
                id={hoverListId}
                role='listbox'
                dir={rtl ? 'rtl' : 'ltr'}
                aria-label={t('component.menus.navigationMenus.language')}
                side={flyoutSide}
                align='start'
                sideOffset={6}
                collisionPadding={12}
                tabIndex={-1}
                onOpenAutoFocus={event => event.preventDefault()}
                onCloseAutoFocus={event => event.preventDefault()}
                onFocusOutside={event => {
                  const target = event.target;
                  if (
                    target instanceof Node &&
                    menu.triggerRef.current?.contains(target)
                  ) {
                    event.preventDefault();
                  }
                }}
                onPointerDownOutside={dismissPointerOutside}
                // PopupModal counts this portaled list as inside the account menu.
                data-popup-modal-inside=''
                className={cn(
                  SELECT_CONTENT_BASE_CLASS,
                  SELECT_CONTENT_LAYER_CLASS,
                  'p-1 outline-none',
                  'data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0 data-[state=closed]:zoom-out-95 data-[state=open]:zoom-in-95 data-[side=bottom]:slide-in-from-top-2 data-[side=left]:slide-in-from-right-2 data-[side=right]:slide-in-from-left-2 data-[side=top]:slide-in-from-bottom-2',
                  'max-h-[min(24rem,var(--radix-popover-content-available-height))] w-44 max-w-[calc(100vw-24px)]',
                  props.contentClassName,
                )}
              >
                {localeEntries.map(([code, info]) => (
                  <button
                    key={code}
                    type='button'
                    role='option'
                    tabIndex={-1}
                    aria-selected={code === language}
                    className={cn(
                      SELECT_ITEM_BASE_CLASS,
                      'hover:bg-primary hover:text-primary-foreground',
                    )}
                    onMouseDown={event => event.preventDefault()}
                    onClick={() => chooseHoveredLanguage(code)}
                  >
                    <span className='absolute end-2 flex h-3.5 w-3.5 items-center justify-center'>
                      {code === language ? (
                        <Check
                          className='h-4 w-4'
                          aria-hidden
                        />
                      ) : null}
                    </span>
                    <span className='flex min-w-0 flex-1'>
                      {info.label ?? code}
                    </span>
                  </button>
                ))}
              </PopoverPrimitive.Content>
            </PopoverPrimitive.Portal>
          ) : null}
        </PopoverPrimitive.Root>
      ) : null}
    </>
  );
}
