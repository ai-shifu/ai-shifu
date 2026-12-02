import styles from './ChatMobileHeader.module.scss';

import { memo } from 'react';
import { useTranslation } from 'react-i18next';
import { cn } from '@/lib/utils';
import { useShallow } from 'zustand/react/shallow';
import { useSystemStore } from '@/store/use-system-store';
import { Menu, X } from 'lucide-react';
import MobileHeaderIconPopover from './MobileHeaderIconPopover';
import { useDisclosure } from '@/hooks/use-disclosure';
import { shifu } from '@/lib/shifu/shifu-runtime';
import CourseHeaderSummary from './CourseHeaderSummary';
import LearningModeSwitch from './LearningModeSwitch';
import LearnerCourseShareButton from './LearnerCourseShareButton';
import PreviewHeaderBanner from './PreviewHeaderBanner';
import LessonUpdateNotice from './LessonUpdateNotice';

type ChatMobileHeaderProps = {
  className?: string;
  onSettingClick: () => void;
  navOpen: boolean;
  iconPopoverPayload?: React.ComponentProps<
    typeof MobileHeaderIconPopover
  >['payload'];
  lessonUpdateNoticeVisible?: boolean;
  courseId: string;
  chapterId: string;
  lessonId?: string;
  lessonTitle?: string;
  titleLanguage?: string;
  children?: React.ReactNode;
};

export const ChatMobileHeader = ({
  className,
  onSettingClick,
  navOpen,
  iconPopoverPayload,
  lessonUpdateNoticeVisible = false,
  children,
  courseId,
  chapterId,
  lessonId,
  lessonTitle,
  titleLanguage,
}: ChatMobileHeaderProps) => {
  const { t } = useTranslation();
  const { onOpen: onIconPopoverOpen, onClose: onIconPopoverClose } =
    useDisclosure();

  const hasPopoverContentControl = shifu.hasControl(
    shifu.ControlTypes.MOBILE_HEADER_ICON_POPOVER,
  );

  const { previewMode, showLearningModeToggle } = useSystemStore(
    useShallow(state => ({
      previewMode: state.previewMode,
      showLearningModeToggle: state.showLearningModeToggle,
    })),
  );
  const MenuIcon = navOpen ? X : Menu;

  return (
    <div className={cn(styles.ChatMobileHeader, className)}>
      {iconPopoverPayload && hasPopoverContentControl ? (
        <div
          className='hidden'
          style={{ display: 'none' }}
        >
          <MobileHeaderIconPopover
            payload={iconPopoverPayload}
            onOpen={onIconPopoverOpen}
            onClose={onIconPopoverClose}
          />
        </div>
      ) : null}
      {previewMode ? (
        <PreviewHeaderBanner
          courseId={courseId}
          lessonId={lessonId}
          className={styles.previewHeaderBanner}
        />
      ) : null}
      <div className={styles.headerRow}>
        <CourseHeaderSummary titleLanguage={titleLanguage} />

        <div className={styles.actionGroup}>
          {showLearningModeToggle ? <LearningModeSwitch /> : null}

          {previewMode ? null : (
            <LearnerCourseShareButton
              surface='learner_mobile_header'
              className='h-8 w-8 shrink-0 text-neutral-500 shadow-none hover:bg-muted/50 hover:text-foreground'
              tooltipSide='bottom'
            />
          )}

          {children}
          <button
            type='button'
            aria-label={
              navOpen
                ? t('module.chat.closeCatalog')
                : t('module.chat.openCatalog')
            }
            className={styles.iconButton}
            onClick={onSettingClick}
          >
            <MenuIcon
              size={20}
              strokeWidth={2}
              className='text-neutral-500'
            />
          </button>
        </div>
      </div>
      {lessonUpdateNoticeVisible ? (
        <div className={styles.noticeRow}>
          <LessonUpdateNotice
            chapterId={chapterId}
            lessonId={lessonId}
            lessonTitle={lessonTitle}
            compact
            className={styles.lessonUpdateNotice}
          />
        </div>
      ) : null}
    </div>
  );
};

export default memo(ChatMobileHeader);
