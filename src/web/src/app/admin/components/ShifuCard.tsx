'use client';

import React from 'react';
import Link from 'next/link';
import { StarIcon } from '@heroicons/react/24/solid';
import { ExternalLink, MoreHorizontal } from 'lucide-react';
import { useTranslation } from 'react-i18next';

import { buildCourseLearningUrl } from '@/components/header/publish-learning-mode';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, CardContent } from '@/components/ui/Card';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/DropdownMenu';
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from '@/components/ui/Tooltip';
import { useTracking } from '@/hooks/use-tracking';
import { buildOnboardingTargetProps } from '@/lib/onboarding-targets';
import { COURSE_CARD_FRAME_CLASS } from './course-card-styles';

type CourseHelpAction =
  | 'activate_learners'
  | 'create_discount_code'
  | 'manage_collaborators'
  | 'archive'
  | 'restore';

type EnrollmentActionBlockReason = 'owner_required' | 'publication_required';
type CourseActionBlockReason =
  | EnrollmentActionBlockReason
  | 'course_access_required';

interface ShifuCardProps {
  id: string;
  image: string | undefined;
  title: string;
  description: string;
  isFavorite: boolean;
  archived?: boolean;
  canManageArchive?: boolean;
  canManagePermissions?: boolean;
  enrollmentActionBlockReason?: EnrollmentActionBlockReason;
  onArchiveRequest?: () => void;
  onPermissionRequest?: () => void;
  onImportActivationRequest?: () => void;
  onRedemptionCodeRequest?: () => void;
  onboardingTargetId?: string;
}

// The course grid scrolls and clips anything painted outside a cell, so the
// focus outline is drawn inside the link.
const COURSE_LINK_CLASS =
  'block h-full w-full rounded-[16px] focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-[var(--ring)]';
const CARD_CONTAINER_CLASS =
  'flex h-full w-full flex-col overflow-hidden rounded-[16px] border border-[var(--base-border,#E5E5E5)] bg-[var(--base-card,#FFF)] shadow-[0_1px_2px_rgba(10,10,10,0.06)] transition-[border-color,box-shadow] duration-200 ease-out group-hover/course:border-[rgba(10,10,10,0.2)] group-hover/course:shadow-[0_10px_28px_-14px_rgba(10,10,10,0.3)] group-has-[[data-state=open]]/course:border-[rgba(10,10,10,0.2)] group-has-[[data-state=open]]/course:shadow-[0_10px_28px_-14px_rgba(10,10,10,0.3)] motion-reduce:transition-none';
const CARD_CONTENT_CLASS =
  'flex min-h-0 flex-1 cursor-pointer flex-col gap-1.5 overflow-hidden p-4 @max-[15.25rem]:py-1 @[22rem]:p-5';
const COURSE_TITLE_CLASS =
  'line-clamp-2 text-balance pe-10 text-[17px] font-semibold leading-[22px] tracking-[-0.015em] text-[var(--base-foreground,#0A0A0A)] [overflow-wrap:anywhere] @max-[13rem]:line-clamp-1 @[18rem]:text-[20px] @[18rem]:leading-[26px] @[22rem]:text-[22px] @[22rem]:leading-[28px]';
const COURSE_DESCRIPTION_CLASS =
  'line-clamp-1 text-sm font-normal leading-5 text-[color:rgba(10,10,10,0.6)] [overflow-wrap:anywhere] @[18rem]:line-clamp-2 @[22rem]:line-clamp-3';
const COURSE_SPINE_CLASS =
  'flex h-12 shrink-0 items-center gap-2 border-t border-[var(--base-border,#E5E5E5)] bg-[var(--base-muted,#F5F5F5)] px-4 @[22rem]:px-5';
const COURSE_SPINE_ARCHIVED_CLASS =
  'bg-[repeating-linear-gradient(135deg,transparent_0_7px,rgba(10,10,10,0.045)_7px_14px)]';
const COURSE_AVATAR_CLASS =
  'flex h-8 w-8 shrink-0 items-center justify-center overflow-hidden rounded-[9px] ring-1 ring-[rgba(10,10,10,0.08)]';
const COURSE_AVATAR_EMPTY_STYLE: React.CSSProperties = {
  backgroundColor: '#CFCED4',
};

const ShifuCard = ({
  id,
  image,
  title,
  description,
  isFavorite,
  archived,
  canManageArchive,
  canManagePermissions,
  enrollmentActionBlockReason,
  onArchiveRequest,
  onPermissionRequest,
  onImportActivationRequest,
  onRedemptionCodeRequest,
  onboardingTargetId,
}: ShifuCardProps) => {
  const { t } = useTranslation();
  const { trackEvent } = useTracking();
  const blockedHelp = {
    course_access_required: t(
      'module.shifuSetting.courseActionBlocked.courseAccessRequired',
    ),
    owner_required: t('module.shifuSetting.courseActionBlocked.ownerRequired'),
    publication_required: t(
      'module.shifuSetting.courseActionBlocked.publicationRequired',
    ),
  };
  const menuOpenRef = React.useRef(false);
  const viewedHelpActionsRef = React.useRef(new Set<CourseHelpAction>());
  const [openHelpAction, setOpenHelpAction] =
    React.useState<CourseHelpAction | null>(null);
  const helpInputRef = React.useRef<'pointer' | 'keyboard'>('keyboard');
  const hoveredHelpActionRef = React.useRef<CourseHelpAction | null>(null);
  const pendingHelpRef = React.useRef<{
    action: CourseHelpAction;
    timer: ReturnType<typeof setTimeout>;
  } | null>(null);
  const clearPendingHelp = React.useCallback(() => {
    if (pendingHelpRef.current) {
      clearTimeout(pendingHelpRef.current.timer);
      pendingHelpRef.current = null;
    }
  }, []);
  React.useEffect(() => clearPendingHelp, [clearPendingHelp]);

  const showHelp = (
    action: CourseHelpAction,
    blockedReason?: CourseActionBlockReason,
  ) => {
    if (!menuOpenRef.current) return;
    setOpenHelpAction(action);
    if (viewedHelpActionsRef.current.has(action)) return;
    viewedHelpActionsRef.current.add(action);
    try {
      void Promise.resolve(
        blockedReason
          ? trackEvent('creator_course_action_blocked_help_view', {
              surface: 'admin_course_list',
              action,
              reason: blockedReason,
            })
          : trackEvent('creator_course_action_help_view', {
              surface: 'admin_course_list',
              action,
            }),
      ).catch(() => {});
    } catch {}
  };

  const schedulePointerHelp = (
    action: CourseHelpAction,
    blockedReason?: CourseActionBlockReason,
  ) => {
    if (
      pendingHelpRef.current?.action === action ||
      openHelpAction === action
    ) {
      return;
    }
    clearPendingHelp();
    pendingHelpRef.current = {
      action,
      timer: setTimeout(() => {
        pendingHelpRef.current = null;
        if (hoveredHelpActionRef.current === action) {
          showHelp(action, blockedReason);
        }
      }, 300),
    };
  };
  const trackLearningPageClick = () => {
    try {
      void Promise.resolve(
        trackEvent('creator_course_learning_page_click', {
          surface: 'admin_course_list',
        }),
      ).catch(() => {});
    } catch {
      // Keep native link navigation independent of analytics.
    }
  };

  const renderAction = (
    action: CourseHelpAction,
    label: string,
    help: string,
    onSelect?: () => void,
    blockedReason?: CourseActionBlockReason,
  ) => (
    <Tooltip
      open={openHelpAction === action}
      onOpenChange={open => {
        if (!open) {
          if (pendingHelpRef.current?.action === action) clearPendingHelp();
          setOpenHelpAction(current => (current === action ? null : current));
          return;
        }
        if (helpInputRef.current === 'pointer') {
          schedulePointerHelp(action, blockedReason);
        } else {
          clearPendingHelp();
          showHelp(action, blockedReason);
        }
      }}
    >
      <TooltipTrigger asChild>
        <DropdownMenuItem
          aria-label={label}
          // Keep unavailable items in the arrow-key sequence for their help tooltip.
          aria-disabled={blockedReason ? true : undefined}
          className='aria-disabled:opacity-50'
          onPointerMoveCapture={event => {
            if (event.pointerType === 'touch') return;
            // Radix menu pointer navigation focuses the item immediately.
            // Keep that focus from bypassing the pointer dwell requirement.
            helpInputRef.current = 'pointer';
            hoveredHelpActionRef.current = action;
            schedulePointerHelp(action, blockedReason);
          }}
          onPointerLeave={() => {
            if (hoveredHelpActionRef.current === action) {
              hoveredHelpActionRef.current = null;
            }
            if (pendingHelpRef.current?.action === action) clearPendingHelp();
            setOpenHelpAction(current => (current === action ? null : current));
          }}
          onSelect={event => {
            event.stopPropagation();
            if (blockedReason) {
              event.preventDefault();
              return;
            }
            onSelect?.();
          }}
        >
          <span className='truncate'>{label}</span>
        </DropdownMenuItem>
      </TooltipTrigger>
      <TooltipContent
        side='left'
        className='z-[113] max-w-64 break-words'
      >
        {blockedReason ? blockedHelp[blockedReason] : help}
      </TooltipContent>
    </Tooltip>
  );

  return (
    <div
      className={`${COURSE_CARD_FRAME_CLASS} group/course`}
      {...(onboardingTargetId
        ? buildOnboardingTargetProps(onboardingTargetId)
        : {})}
    >
      <Link
        href={`/shifu/${id}`}
        className={COURSE_LINK_CLASS}
      >
        <Card className={CARD_CONTAINER_CLASS}>
          <CardContent className={CARD_CONTENT_CLASS}>
            <h3 className={COURSE_TITLE_CLASS}>{title}</h3>
            <p className={COURSE_DESCRIPTION_CLASS}>{description || ''}</p>
          </CardContent>
          <div
            className={
              archived
                ? `${COURSE_SPINE_CLASS} ${COURSE_SPINE_ARCHIVED_CLASS}`
                : COURSE_SPINE_CLASS
            }
          >
            <div
              className={COURSE_AVATAR_CLASS}
              style={!image ? COURSE_AVATAR_EMPTY_STYLE : undefined}
            >
              {image ? (
                <img
                  src={image}
                  alt=''
                  aria-hidden='true'
                  className='h-full w-full object-cover'
                />
              ) : (
                <img
                  src='/icons/logo.svg'
                  alt=''
                  aria-hidden='true'
                  className='h-[19px] w-4 object-contain'
                />
              )}
            </div>
            <div className='ms-auto flex min-w-0 items-center gap-2'>
              {isFavorite && (
                <StarIcon className='h-[18px] w-[18px] shrink-0 text-yellow-400' />
              )}
              {archived && (
                <Badge className='whitespace-nowrap rounded-full border border-[var(--base-border,#E5E5E5)] bg-[var(--base-card,#FFF)] px-2 py-0 text-xs font-medium text-muted-foreground shadow-none hover:bg-[var(--base-card,#FFF)]'>
                  {t('common.core.archived')}
                </Badge>
              )}
            </div>
          </div>
        </Card>
      </Link>
      <TooltipProvider delayDuration={300}>
        <DropdownMenu
          onOpenChange={open => {
            menuOpenRef.current = open;
            clearPendingHelp();
            setOpenHelpAction(null);
            hoveredHelpActionRef.current = null;
            helpInputRef.current = 'keyboard';
            if (open) {
              viewedHelpActionsRef.current.clear();
            }
          }}
        >
          <div className='absolute end-3 top-[11px] z-10 flex h-8 w-8 items-center justify-center @max-[15.25rem]:top-0 @[18rem]:top-[13px] @[22rem]:end-4 @[22rem]:top-[18px]'>
            <DropdownMenuTrigger asChild>
              <Button
                type='button'
                variant='ghost'
                size='icon'
                className='h-8 w-8 bg-transparent text-muted-foreground transition-colors hover:bg-muted hover:text-foreground focus-visible:bg-muted data-[state=open]:bg-muted data-[state=open]:text-foreground'
                title={t('common.core.more')}
                aria-label={t('common.core.more')}
                onClick={event => {
                  event.preventDefault();
                  event.stopPropagation();
                }}
              >
                <MoreHorizontal className='h-5 w-5' />
              </Button>
            </DropdownMenuTrigger>
          </div>
          <DropdownMenuContent
            align='end'
            sideOffset={4}
            onKeyDownCapture={() => {
              helpInputRef.current = 'keyboard';
              hoveredHelpActionRef.current = null;
              clearPendingHelp();
            }}
            className='max-w-[calc(100vw-2rem)] max-h-[var(--radix-dropdown-menu-content-available-height)] overflow-y-auto'
          >
            <DropdownMenuItem
              asChild
              className='gap-1.5 [&_svg]:size-3.5'
            >
              <a
                href={buildCourseLearningUrl(id)}
                target='_blank'
                rel='noopener noreferrer'
                onClick={trackLearningPageClick}
              >
                {t('module.shifuSetting.openLearningPage')}
                <ExternalLink
                  aria-hidden='true'
                  className='text-muted-foreground'
                />
              </a>
            </DropdownMenuItem>
            {renderAction(
              archived ? 'restore' : 'archive',
              archived
                ? t('module.shifuSetting.unarchive')
                : t('module.shifuSetting.archive'),
              archived
                ? t('module.shifuSetting.unarchiveHint')
                : t('module.shifuSetting.archiveHint'),
              onArchiveRequest,
              canManageArchive ? undefined : 'course_access_required',
            )}
            {renderAction(
              'manage_collaborators',
              t('module.shifuSetting.permissionManage'),
              t('module.shifuSetting.permissionManageHint'),
              onPermissionRequest,
              canManagePermissions ? undefined : 'owner_required',
            )}
            {renderAction(
              'activate_learners',
              t('module.order.importActivation.action'),
              t('module.order.importActivation.actionDescription'),
              onImportActivationRequest,
              enrollmentActionBlockReason ??
                (onImportActivationRequest ? undefined : 'owner_required'),
            )}
            {renderAction(
              'create_discount_code',
              t('module.order.redemptionCodes.action'),
              t('module.order.redemptionCodes.actionDescription'),
              onRedemptionCodeRequest,
              enrollmentActionBlockReason ??
                (onRedemptionCodeRequest ? undefined : 'owner_required'),
            )}
          </DropdownMenuContent>
        </DropdownMenu>
      </TooltipProvider>
    </div>
  );
};

export default ShifuCard;
