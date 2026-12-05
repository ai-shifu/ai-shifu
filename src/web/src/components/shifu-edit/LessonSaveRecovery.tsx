import { useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';

import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from '@/components/ui/AlertDialog';
import { Button } from '@/components/ui/Button';
import { toast } from '@/hooks/use-toast';
import { useTracking } from '@/hooks/use-tracking';
import { copyText } from '@/lib/text-utils';
import type { FailedLessonSave, ShifuActions } from '@/types/shifu';
import { trackDraftRecovery } from './draft-recovery-analytics';

type RecoveryProps = {
  failure: FailedLessonSave;
  actions: Pick<ShifuActions, 'getRetainedLessonContent' | 'recoverLessonSave'>;
};

function FailedLesson({ failure, actions }: RecoveryProps) {
  const { t } = useTranslation();
  const { trackEvent } = useTracking();
  const busy = useRef(false);
  const [working, setWorking] = useState(false);
  const lesson =
    failure.lessonName || t('module.shifu.draftRecovery.unnamedLesson');

  const recover = async (action: 'retry' | 'copy' | 'discard') => {
    const content = actions.getRetainedLessonContent(failure);
    if (busy.current || content === undefined) {
      return;
    }
    busy.current = true;
    setWorking(true);
    trackDraftRecovery(trackEvent, { surface: 'editor', action });
    try {
      if (action === 'copy') {
        await copyText(content);
        toast({ title: t('module.shifu.draftRecovery.copied') });
      } else {
        await actions.recoverLessonSave(failure, action);
      }
    } catch {
      toast({
        title: t('module.shifu.draftRecovery.actionFailed'),
        variant: 'destructive',
      });
    } finally {
      busy.current = false;
      setWorking(false);
    }
  };

  return (
    <li className='flex flex-wrap items-center justify-between gap-x-3 gap-y-1 py-2'>
      <p
        className='min-w-0 break-words text-sm'
        role='status'
      >
        {failure.reason === 'conflict'
          ? t('module.shifu.draftRecovery.conflict', { lesson })
          : failure.reason === 'validation'
            ? t('module.shifu.draftRecovery.validation', { lesson })
            : t('module.shifu.draftRecovery.failed', { lesson })}
      </p>
      <div className='flex flex-wrap gap-2'>
        {failure.reason !== 'conflict' && (
          <Button
            type='button'
            variant='outline'
            size='sm'
            disabled={working}
            onClick={() => void recover('retry')}
          >
            {t('module.shifu.draftRecovery.retry')}
          </Button>
        )}
        <Button
          type='button'
          variant='outline'
          size='sm'
          disabled={working}
          onClick={() => void recover('copy')}
        >
          {t('module.shifu.draftRecovery.copy')}
        </Button>
        <AlertDialog>
          <AlertDialogTrigger asChild>
            <Button
              type='button'
              variant='ghost'
              size='sm'
              disabled={working}
            >
              {t('module.shifu.draftRecovery.discard')}
            </Button>
          </AlertDialogTrigger>
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>
                {t('module.shifu.draftRecovery.discard')}
              </AlertDialogTitle>
              <AlertDialogDescription>
                {t('module.shifu.draftRecovery.discardDescription', { lesson })}
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel>{t('common.core.cancel')}</AlertDialogCancel>
              <AlertDialogAction onClick={() => void recover('discard')}>
                {t('module.shifu.draftRecovery.useSaved')}
              </AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      </div>
    </li>
  );
}

export function LessonSaveRecovery({
  failures,
  actions,
  historyBlocked,
}: {
  failures: FailedLessonSave[];
  actions: RecoveryProps['actions'];
  historyBlocked: boolean;
}) {
  const { t } = useTranslation();
  if (!failures.length) {
    return null;
  }
  return (
    <div className='max-h-40 shrink-0 overflow-auto border-b border-amber-200 bg-amber-50 px-4 text-amber-950'>
      {historyBlocked && (
        <p className='border-b border-amber-200 py-2 text-sm'>
          {t('module.shifu.draftRecovery.historyBlocked')}
        </p>
      )}
      <ul className='divide-y divide-amber-200'>
        {failures.map(failure => (
          <FailedLesson
            key={failure.outlineId}
            failure={failure}
            actions={actions}
          />
        ))}
      </ul>
    </div>
  );
}
