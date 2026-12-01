'use client';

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
import { Trans, useTranslation } from 'react-i18next';
import { useEnvStore } from '@/store';
import { EnvStoreState, SupportedLocale } from '@/types/store';
import { normalizeLanguage } from '@/i18n';

interface TermsConfirmDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onConfirm: () => void;
  onCancel: () => void;
}

export function TermsConfirmDialog({
  open,
  onOpenChange,
  onConfirm,
  onCancel,
}: TermsConfirmDialogProps) {
  const { t, i18n } = useTranslation();
  const legalUrls = useEnvStore((state: EnvStoreState) => state.legalUrls);

  // Get current language URL with fallback
  const langKey = normalizeLanguage(i18n.language) as SupportedLocale;
  const agreementUrl =
    legalUrls?.agreement?.[langKey] || legalUrls?.agreement?.['en-US'] || '';
  const privacyUrl =
    legalUrls?.privacy?.[langKey] || legalUrls?.privacy?.['en-US'] || '';

  return (
    <AlertDialog
      open={open}
      onOpenChange={onOpenChange}
    >
      {/* Offset the extra English line to keep the desktop actions in place. */}
      <AlertDialogContent className='max-h-[calc(100dvh-2rem)] w-[calc(100%-2rem)] max-w-md overflow-y-auto rounded-lg sm:[&:lang(en)]:-mt-3'>
        <AlertDialogHeader>
          <AlertDialogTitle className='text-balance text-center leading-snug'>
            {t('module.auth.termsDialogTitle')}
          </AlertDialogTitle>
        </AlertDialogHeader>

        <AlertDialogDescription className='text-balance text-center leading-relaxed max-sm:[&:lang(en)]:-mx-2'>
          <span className='[&:lang(en)]:block'>
            {t('module.auth.termsDialogDescription')}
          </span>{' '}
          <Trans
            i18nKey='module.auth.readAndAgreeLinks'
            components={{
              serviceAgreement: agreementUrl ? (
                <a
                  href={agreementUrl}
                  target='_blank'
                  rel='noopener noreferrer'
                  className='text-primary underline underline-offset-2'
                />
              ) : (
                <span />
              ),
              privacyPolicy: privacyUrl ? (
                <a
                  href={privacyUrl}
                  target='_blank'
                  rel='noopener noreferrer'
                  className='text-primary underline underline-offset-2'
                />
              ) : (
                <span />
              ),
            }}
            values={{
              serviceLabel: t('module.auth.serviceAgreement'),
              privacyLabel: t('module.auth.privacyPolicy'),
            }}
          />
        </AlertDialogDescription>

        <AlertDialogFooter className='flex-col gap-2'>
          <AlertDialogCancel
            className='mt-0 h-auto min-h-11 whitespace-normal sm:flex-1'
            onClick={onCancel}
          >
            {t('module.auth.disagree')}
          </AlertDialogCancel>
          <AlertDialogAction
            className='h-auto min-h-11 whitespace-normal sm:flex-1'
            onClick={onConfirm}
          >
            {t('module.auth.agree')}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
