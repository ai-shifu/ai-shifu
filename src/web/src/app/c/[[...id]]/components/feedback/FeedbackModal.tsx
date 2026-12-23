import styles from './FeedbackModal.module.scss';

import { useCallback, memo } from 'react';
import { useTranslation } from 'react-i18next';

import { cn } from '@/lib/utils';

import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogFooter,
} from '@/components/ui/Dialog';

import {
  Form,
  FormControl,
  FormField,
  FormItem,
  FormMessage,
} from '@/components/ui/Form';

import { Button } from '@/components/ui/Button';
import { Textarea } from '@/components/ui/Textarea';

import { useForm } from 'react-hook-form';
import { z } from 'zod';
import { zodResolver } from '@hookform/resolvers/zod';

import { submitFeedback } from '@/api/feedback';
import { toast } from '@/hooks/use-toast';
import { resolveLearnerErrorMessage } from '@/lib/learner-error';
import {
  isProductFeedbackTooLong,
  PRODUCT_FEEDBACK_MAX_LENGTH,
} from '@/lib/product-feedback';

export const FeedbackModal = ({ open, onClose }) => {
  const { t } = useTranslation();

  const formSchema = z.object({
    feedback: z
      .string()
      .min(5, { message: t('module.feedback.feedbackPlaceholder') })
      .refine(feedback => !isProductFeedbackTooLong(feedback), {
        message: t('module.feedback.feedbackTooLong', {
          maxLength: PRODUCT_FEEDBACK_MAX_LENGTH,
        }),
      }),
  });

  const form = useForm<z.infer<typeof formSchema>>({
    resolver: zodResolver(formSchema),
    defaultValues: {
      feedback: '',
    },
  });

  const onSubmitFeedback = useCallback(
    async (values: z.infer<typeof formSchema>) => {
      try {
        const { feedback } = values;
        await submitFeedback(feedback);

        toast({
          title: t('module.feedback.feedbackSuccess'),
        });
        form.reset();
        onClose();
      } catch (error) {
        toast({
          title: resolveLearnerErrorMessage({
            error: error as Error,
            fallbackMessage: t('module.feedback.feedbackError'),
          }),
          variant: 'destructive',
        });
      }
    },
    [onClose, t, form],
  );

  function handleOpenChange(open: boolean) {
    if (!open) {
      onClose();
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={handleOpenChange}
    >
      <Form {...form}>
        <form
          onSubmit={form.handleSubmit(onSubmitFeedback)}
          className={styles.formWrapper}
        >
          <DialogContent className={styles.feedbackModal}>
            <DialogHeader>
              <DialogTitle className={cn(styles.title)}>
                {t('module.feedback.feedbackTitle')}
              </DialogTitle>
            </DialogHeader>

            <FormField
              control={form.control}
              name='feedback'
              render={({ field }) => (
                <FormItem>
                  <FormControl>
                    <Textarea
                      minLength={5}
                      placeholder={t('module.feedback.feedbackPlaceholder')}
                      className='resize-none h-24'
                      {...field}
                    />
                  </FormControl>
                  <FormMessage />
                </FormItem>
              )}
            />

            <DialogFooter>
              <Button
                className={cn('w-full', styles.okBtn)}
                onClick={e => {
                  e.preventDefault();
                  form.handleSubmit(onSubmitFeedback)();
                }}
              >
                {t('module.feedback.feedbackSubmit')}
              </Button>
            </DialogFooter>
          </DialogContent>
        </form>
      </Form>
    </Dialog>
  );
};

export default memo(FeedbackModal);
