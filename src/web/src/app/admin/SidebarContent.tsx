'use client';

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import { ChevronDown } from 'lucide-react';
import LogoWithText from '@/components/logo/LogoWithText';
import MainMenuModal from '@/components/navigation/MainMenuModal';
import NavFooter from '@/components/navigation/NavFooter';
import { BillingHeaderCard } from '@/components/billing/BillingHeaderCard';
import { cn } from '@/lib/utils';
import { CreatorBillingOverview } from '@/types/billing';
import adminSidebarStyles from './SidebarContent.module.scss';
import { AdminMenuItem } from './admin-menu';

const NAV_ITEM_CLASS =
  'inline-flex max-w-full items-center gap-2 rounded-lg px-3 py-2 text-start text-sm font-medium leading-5 text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring [&>svg]:shrink-0';

export type SidebarContentProps = {
  menuItems: AdminMenuItem[];
  loading?: boolean;
  footerRef: React.MutableRefObject<any>;
  userMenuOpen: boolean;
  onFooterClick: () => void;
  onUserMenuClose: (e?: Event | React.MouseEvent) => void;
  onPersonalInfoClick: () => void;
  userMenuClassName?: string;
  activePath?: string;
  showBillingCard?: boolean;
  billingOverviewLoading?: boolean;
  billingOverview?: CreatorBillingOverview;
};

const normalizeRoutePath = (path?: string) => {
  if (!path) {
    return '';
  }
  const trimmed = path.replace(/\/+$/, '');
  return trimmed || '/';
};

const findBestMatchingHref = (
  menuItems: AdminMenuItem[],
  normalizedPath: string,
): string | undefined => {
  if (!normalizedPath) {
    return undefined;
  }

  let bestHref: string | undefined;
  let bestLength = -1;

  const visit = (items: AdminMenuItem[]) => {
    items.forEach(item => {
      if (item.href) {
        const normalizedHref = normalizeRoutePath(item.href);
        const matches =
          normalizedPath === normalizedHref ||
          normalizedPath.startsWith(`${normalizedHref}/`);

        if (matches && normalizedHref.length > bestLength) {
          bestHref = item.href;
          bestLength = normalizedHref.length;
        }
      }

      if (item.children?.length) {
        visit(item.children);
      }
    });
  };

  visit(menuItems);
  return bestHref;
};

const collectExpandedMenuIds = (
  menuItems: AdminMenuItem[],
  normalizedPath: string,
): string[] => {
  const expandedIds = new Set<string>();

  const visit = (item: AdminMenuItem): boolean => {
    if (!normalizedPath) {
      return false;
    }

    const isDirectMatch =
      Boolean(item.href) &&
      findBestMatchingHref([item], normalizedPath) === item.href;
    const hasMatchingChild =
      item.children?.some(child => visit(child)) ?? false;

    if (hasMatchingChild && item.id) {
      expandedIds.add(item.id);
    }

    return isDirectMatch || hasMatchingChild;
  };

  menuItems.forEach(item => visit(item));
  return Array.from(expandedIds);
};

export const SidebarContent = ({
  menuItems,
  loading = false,
  footerRef,
  userMenuOpen,
  onFooterClick,
  onUserMenuClose,
  onPersonalInfoClick,
  userMenuClassName,
  activePath,
  showBillingCard = true,
  billingOverviewLoading = false,
  billingOverview,
}: SidebarContentProps) => {
  const normalizedPath = useMemo(
    () => normalizeRoutePath(activePath),
    [activePath],
  );

  const activeHref = useMemo(() => {
    return findBestMatchingHref(menuItems, normalizedPath);
  }, [menuItems, normalizedPath]);

  const defaultExpandedMenuIds = useMemo(
    () => collectExpandedMenuIds(menuItems, normalizedPath),
    [menuItems, normalizedPath],
  );
  const [expandedMenuIds, setExpandedMenuIds] = useState<string[]>(
    defaultExpandedMenuIds,
  );

  useEffect(() => {
    setExpandedMenuIds(prevExpandedIds => {
      const nextExpandedIds = new Set(prevExpandedIds);
      defaultExpandedMenuIds.forEach(id => nextExpandedIds.add(id));
      return Array.from(nextExpandedIds);
    });
  }, [defaultExpandedMenuIds]);

  const toggleMenuItem = useCallback((itemId: string) => {
    setExpandedMenuIds(prevExpandedIds =>
      prevExpandedIds.includes(itemId)
        ? prevExpandedIds.filter(id => id !== itemId)
        : [...prevExpandedIds, itemId],
    );
  }, []);

  const renderMenuItems = useCallback(
    (items: AdminMenuItem[], level = 0) =>
      items.map((item, index) => {
        if (item.type == 'divider') {
          return (
            <div
              key={item.id || `divider-${level}-${index}`}
              className='h-px basis-full bg-border'
            ></div>
          );
        }

        const key = item.id || item.href || `item-${level}-${index}`;
        const hasChildren = Boolean(item.children?.length);
        const isExpanded = item.id ? expandedMenuIds.includes(item.id) : false;
        const isActive = Boolean(activeHref) && item.href === activeHref;
        const itemId = item.id;

        if (hasChildren && itemId) {
          return (
            <div
              key={key}
              className='contents'
            >
              <button
                type='button'
                className={NAV_ITEM_CLASS}
                aria-expanded={isExpanded}
                onClick={() => toggleMenuItem(itemId)}
              >
                {item.icon}
                <span className='min-w-0 [overflow-wrap:anywhere]'>
                  {item.label}
                </span>
                <ChevronDown
                  className={cn(
                    'h-4 w-4 shrink-0 text-gray-500 transition-transform duration-200',
                    isExpanded && 'rotate-180',
                  )}
                />
              </button>
              {isExpanded ? (
                <div className='flex basis-full flex-wrap gap-1 border-t border-border pt-1'>
                  {renderMenuItems(item.children || [], level + 1)}
                </div>
              ) : null}
            </div>
          );
        }

        return (
          <Link
            key={key}
            href={item.href || '#'}
            data-testid={item.id ? `admin-nav-${item.id}` : undefined}
            className={cn(
              NAV_ITEM_CLASS,
              isActive && 'bg-muted text-foreground',
            )}
            aria-current={isActive ? 'page' : undefined}
          >
            {item.icon ? item.icon : null}
            <span className='min-w-0 [overflow-wrap:anywhere]'>
              {item.label}
            </span>
          </Link>
        );
      }),
    [activeHref, expandedMenuIds, toggleMenuItem],
  );

  return (
    <header className='relative z-10 shrink-0 border-b border-border bg-background'>
      <div className='mx-auto grid max-w-6xl grid-cols-[1fr_auto] items-center gap-x-5 px-4 py-2 sm:px-6 md:grid-cols-[auto_minmax(0,1fr)_auto]'>
        <h1 className='min-w-0'>
          <LogoWithText
            direction='row'
            size={28}
          />
        </h1>
        <div className='col-span-full row-start-2 min-w-0 pt-1 md:col-span-1 md:col-start-2 md:row-start-1 md:pt-0'>
          {loading ? (
            <div
              aria-label='admin-sidebar-loading'
              className='flex h-9 items-center gap-2 animate-pulse'
            >
              <div className='h-6 w-20 rounded-lg bg-muted' />
              <div className='h-6 w-20 rounded-lg bg-muted' />
              <div className='h-6 w-24 rounded-lg bg-muted' />
            </div>
          ) : (
            <nav
              className='flex max-h-[26dvh] flex-wrap items-center gap-1 overflow-y-auto'
              data-testid='admin-sidebar-nav'
            >
              {renderMenuItems(menuItems)}
            </nav>
          )}
        </div>
        <div className={adminSidebarStyles.account}>
          <NavFooter
            placement='header'
            ref={footerRef}
            onClick={onFooterClick}
          />
          <MainMenuModal
            open={userMenuOpen}
            onClose={onUserMenuClose}
            className={userMenuClassName || adminSidebarStyles.navMenuPopup}
            onPersonalInfoClick={onPersonalInfoClick}
            onAboutCloseAutoFocus={() => footerRef.current?.focus()}
            surface='admin'
          />
        </div>
        {!loading && showBillingCard && !userMenuOpen ? (
          <div className='col-span-full pt-2'>
            <BillingHeaderCard
              overview={billingOverview}
              isLoading={billingOverviewLoading}
            />
          </div>
        ) : null}
      </div>
    </header>
  );
};
