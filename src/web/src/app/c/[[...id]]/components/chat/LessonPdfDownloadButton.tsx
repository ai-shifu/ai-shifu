import { useCallback, useState } from 'react';
import { FileDown } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useTracking } from '@/hooks/use-tracking';
import { Button } from '@/components/ui/Button';
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from '@/components/ui/Tooltip';

interface LessonPdfDownloadState {
  isAskStreaming: boolean;
  isPreparing: boolean;
}

export interface LessonPdfDownloadButtonProps extends LessonPdfDownloadState {
  isContentReady: boolean;
  onDownload?: () => void;
}

export interface LessonPdfDownloadAction extends LessonPdfDownloadState {
  lessonId: string;
  onDownload: () => void;
}

export function useLessonPdfDownloadAction(lessonId?: string) {
  const { trackEvent } = useTracking();
  const [action, setAction] = useState<LessonPdfDownloadAction | null>(null);
  const current = action?.lessonId === (lessonId || '') ? action : null;
  const acceptDownload = useCallback(() => {
    if (!current) {
      return;
    }
    try {
      void Promise.resolve(trackEvent('learner_lesson_pdf_download', {})).catch(
        () => {},
      );
    } catch {
      // Analytics delivery does not affect printing.
    }
    current.onDownload();
  }, [current, trackEvent]);
  return {
    onLessonPdfActionChange: setAction,
    lessonPdfButton: (
      <LessonPdfDownloadButton
        isContentReady={Boolean(current)}
        isAskStreaming={current?.isAskStreaming ?? false}
        isPreparing={current?.isPreparing ?? false}
        onDownload={current ? acceptDownload : undefined}
      />
    ),
  };
}

export default function LessonPdfDownloadButton({
  isContentReady,
  isAskStreaming,
  isPreparing,
  onDownload,
}: LessonPdfDownloadButtonProps) {
  const { t } = useTranslation();
  const isContentAvailable = isContentReady && Boolean(onDownload);
  const isDisabled = !isContentAvailable || isAskStreaming || isPreparing;
  const hint = isPreparing
    ? t('module.chat.lessonPdfPreparing')
    : !isContentAvailable
      ? t('module.chat.lessonPdfContentInProgress')
      : isAskStreaming
        ? t('module.chat.lessonPdfAskInProgress')
        : t('module.chat.lessonPdfPrintHint');
  const accessibleLabel = isPreparing
    ? t('module.chat.lessonPdfPreparing')
    : t('module.chat.lessonPdfDownload');
  const button = (
    <Button
      data-lesson-print-exclude='true'
      type='button'
      variant='ghost'
      size='icon'
      className='h-8 w-8 shrink-0 text-gray-600 shadow-none hover:bg-muted/50 hover:text-foreground aria-disabled:cursor-not-allowed aria-disabled:opacity-50'
      aria-disabled={isDisabled}
      aria-label={accessibleLabel}
      aria-busy={isPreparing}
      onClick={isDisabled ? undefined : onDownload}
    >
      <FileDown
        className={isPreparing ? 'animate-pulse' : undefined}
        aria-hidden='true'
      />
    </Button>
  );

  return (
    <TooltipProvider delayDuration={200}>
      <Tooltip>
        <TooltipTrigger asChild>{button}</TooltipTrigger>
        <TooltipContent>{hint}</TooltipContent>
      </Tooltip>
    </TooltipProvider>
  );
}
