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
  useId,
  useLayoutEffect,
  useRef,
  type ReactNode,
  type RefObject,
} from 'react';
import useWindowSize from 'react-use/lib/useWindowSize';
import { useTranslation } from 'react-i18next';
import { isRtlLocale, localeEntries } from '@/lib/i18n-locales';

import { type ClassValue } from 'clsx';
import { cn } from '@/lib/utils';
import { useLanguageMenuHover } from './useLanguageMenuHover';

export type AccountLanguageMenuOptions = {
  children?: ReactNode;
  triggerClassName?: string;
  contentClassName?: ClassValue;
  accountMenuRef?: RefObject<HTMLDivElement | null>;
  onDismissAccountMenu?: (event: PointerEvent) => void;
};

type AccountLanguageMenuProps = AccountLanguageMenuOptions & {
  language: string;
  onSelectLanguage: (language: string, openedByHover?: boolean) => void;
  triggerClass: string;
};

const HOVER_SELECT_OPEN_KEYS = ['Enter', ' ', 'ArrowUp', 'ArrowDown'];

export default function AccountLanguageMenu(props: AccountLanguageMenuProps) {
  const { t } = useTranslation();
  const { language, onSelectLanguage, triggerClass } = props;
  const { width } = useWindowSize();
  // Allow space for the expanded or collapsed sidebar, the flyout and its gutter.
  const useSideFlyout = width >= 520;
  const menu = useLanguageMenuHover(useSideFlyout, props.accountMenuRef);
  const rtl = isRtlLocale(language);
  const flyoutSide = rtl ? 'left' : 'right';
  const hoverOpen = menu.openMethod === 'hover';
  const hoverListId = useId();

  const dismissPointerOutside = (event: {
    preventDefault: () => void;
    detail: { originalEvent: Event };
  }) => {
    const press = event.detail.originalEvent;
    const target = press.target;
    if (!(target instanceof Node)) return;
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
    onSelectLanguage(value, menu.openMethod === 'hover');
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
        dir={rtl ? 'rtl' : 'ltr'}
        open={menu.openMethod === 'explicit'}
        onOpenChange={menu.onOpenChange}
        value={language}
        onValueChange={onSelectLanguage}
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
          aria-label={t('component.menus.navigationMenus.language')}
          className={cn(
            triggerClass,
            'data-[state=open]:pointer-events-auto',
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
          side={useSideFlyout ? flyoutSide : 'top'}
          align={useSideFlyout ? 'start' : 'end'}
          sideOffset={useSideFlyout ? 6 : 4}
          collisionPadding={12}
          onPointerDownOutside={dismissPointerOutside}
          className={cn(
            'max-h-[min(24rem,var(--radix-select-content-available-height))]',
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
