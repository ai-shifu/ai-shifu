import { useEffect, useRef, useState } from 'react';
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
} from '@/components/ui/AlertDialog';
import { useTracking } from '@/hooks/use-tracking';
import { UnresolvedLessonSavesError } from '@/store/use-shifu';
import type { FailedLessonSave, ShifuActions } from '@/types/shifu';
import { trackDraftRecovery } from './draft-recovery-analytics';

export function useCourseDraftConfirmation(surface: 'preview' | 'publish') {
  const { t } = useTranslation();
  const { trackEvent } = useTracking();
  const [failures, setFailures] = useState<FailedLessonSave[]>([]);
  const resolveChoice = useRef<((accepted: boolean) => void) | null>(null);
  const mounted = useRef(false);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      const resolve = resolveChoice.current;
      resolveChoice.current = null;
      resolve?.(false);
    };
  }, []);

  const finish = (accepted: boolean) => {
    const resolve = resolveChoice.current;
    if (!resolve) {
      return;
    }
    resolveChoice.current = null;
    setFailures([]);
    resolve(accepted);
  };

  const prepare = async (
    save: ShifuActions['saveMdflow'],
    {
      onConfirmation,
      onConfirm,
    }: {
      onConfirmation?: () => void;
      onConfirm?: () => void;
    } = {},
  ) => {
    let accepted: FailedLessonSave[] | undefined;
    while (mounted.current) {
      try {
        if (accepted) {
          await save(undefined, accepted);
        } else {
          await save();
        }
        return mounted.current;
      } catch (error) {
        if (!(error instanceof UnresolvedLessonSavesError)) {
          throw error;
        }
        if (!mounted.current) {
          return false;
        }
        onConfirmation?.();
        const proceed = await new Promise<boolean>(resolve => {
          resolveChoice.current = accepted => {
            if (accepted) {
              onConfirm?.();
            }
            resolve(accepted);
            trackDraftRecovery(trackEvent, {
              surface,
              action: accepted ? 'use_saved_draft' : 'return_to_editing',
            });
          };
          setFailures(error.failures);
        });
        if (!proceed) {
          return false;
        }
        accepted = error.failures;
      }
    }
    return false;
  };

  const confirmation = (
    <AlertDialog
      open={failures.length > 0}
      onOpenChange={open => {
        if (!open) finish(false);
      }}
    >
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>
            {t('module.shifu.draftRecovery.unsavedTitle')}
          </AlertDialogTitle>
          <AlertDialogDescription>
            {t('module.shifu.draftRecovery.courseDescription')}
          </AlertDialogDescription>
          <ul className='max-h-40 list-disc overflow-auto ps-5 text-sm'>
            {failures.map(({ outlineId, lessonName }) => (
              <li key={outlineId}>
                {lessonName || t('module.shifu.draftRecovery.unnamedLesson')}
              </li>
            ))}
          </ul>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel onClick={() => finish(false)}>
            {t('module.shifu.draftRecovery.returnToEditing')}
          </AlertDialogCancel>
          <AlertDialogAction onClick={() => finish(true)}>
            {surface === 'preview'
              ? t('module.shifu.draftRecovery.previewSaved')
              : t('module.shifu.draftRecovery.publishSaved')}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );

  return { prepare, confirmation };
}
