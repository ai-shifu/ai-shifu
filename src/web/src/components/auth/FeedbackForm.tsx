'use client';

import { requestFailureCategory } from '@/lib/toast-variant';
import type React from 'react';
import type { I18nKey } from '@/types/i18n-keys';

import { useState } from 'react';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { Label } from '@/components/ui/Label';
import { Textarea } from '@/components/ui/Textarea';
import { useToast } from '@/hooks/use-toast';
import { Loader2 } from 'lucide-react';
import apiService from '@/api';
import { isValidEmail } from '@/lib/validators';
import {
  isProductFeedbackTooLong,
  PRODUCT_FEEDBACK_MAX_LENGTH,
} from '@/lib/product-feedback';
import { useTranslation } from 'react-i18next';

interface FeedbackFormProps {
  onComplete: () => void;
}

export function FeedbackForm({ onComplete }: FeedbackFormProps) {
  const { toast } = useToast();
  const [isLoading, setIsLoading] = useState(false);
  const [email, setEmail] = useState('');
  const [content, setContent] = useState('');
  const [emailErrorKey, setEmailErrorKey] = useState<I18nKey | null>(null);
  const [contentErrorKey, setContentErrorKey] = useState<I18nKey | null>(null);
  const { t } = useTranslation();
  const validateEmail = (email: string) => {
    if (!email) {
      setEmailErrorKey('module.auth.emailEmpty');
      return false;
    }

    if (!isValidEmail(email)) {
      setEmailErrorKey('module.auth.emailError');
      return false;
    }

    setEmailErrorKey(null);
    return true;
  };

  const validateContent = (content: string) => {
    if (!content) {
      setContentErrorKey('module.auth.contentEmpty');
      return false;
    }

    if (content.length < 10) {
      setContentErrorKey('module.auth.contentError');
      return false;
    }
    if (isProductFeedbackTooLong(content)) {
      setContentErrorKey('module.feedback.feedbackTooLong');
      return false;
    }

    setContentErrorKey(null);
    return true;
  };

  const handleEmailChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const value = e.target.value;
    setEmail(value);
    if (value) {
      validateEmail(value);
    } else {
      setEmailErrorKey(null);
    }
  };

  const handleContentChange = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    const value = e.target.value;
    setContent(value);
    if (value) {
      validateContent(value);
    } else {
      setContentErrorKey(null);
    }
  };

  const handleSubmit = async () => {
    const isEmailValid = validateEmail(email);
    const isContentValid = validateContent(content);

    if (!isEmailValid || !isContentValid) {
      return;
    }

    try {
      setIsLoading(true);

      const response = await apiService.submitFeedback({
        mail: email,
        feedback: content,
      });
      if (response?.code) {
        return;
      }
      if (response) {
        toast({
          title: t('module.auth.feedbackSubmitted'),
          description: t('module.auth.feedbackSubmittedDescription'),
        });
        onComplete();
      } else {
        toast({
          title: t('common.core.submitFailed'),
          'data-failure-category': 'network',
          description: t('common.core.networkError'),
          variant: 'destructive',
        });
      }
    } catch (error: any) {
      toast({
        title: t('common.core.submitFailed'),
        'data-failure-category': requestFailureCategory(
          error,
          error?.message ? 'unavailable' : 'network',
        ),
        description: error?.message || t('common.core.networkError'),
        variant: 'destructive',
      });
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className='space-y-4'>
      <div className='space-y-2'>
        <Label
          htmlFor='feedback-email'
          className={emailErrorKey ? 'text-red-500' : ''}
        >
          {t('module.auth.yourEmail')}
        </Label>
        <Input
          id='feedback-email'
          type='email'
          placeholder={t('module.auth.emailPlaceholder')}
          value={email}
          onChange={handleEmailChange}
          disabled={isLoading}
          className={
            emailErrorKey ? 'border-red-500 focus-visible:ring-red-500' : ''
          }
        />
        {emailErrorKey && (
          <p className='text-xs text-red-500'>{t(emailErrorKey)}</p>
        )}
      </div>
      <div className='space-y-2'>
        <Label
          htmlFor='feedback-content'
          className={contentErrorKey ? 'text-red-500' : ''}
        >
          {t('module.auth.feedbackContent')}
        </Label>
        <Textarea
          id='feedback-content'
          placeholder={t('module.auth.contentPlaceholder')}
          rows={5}
          value={content}
          onChange={handleContentChange}
          disabled={isLoading}
          className={
            contentErrorKey ? 'border-red-500 focus-visible:ring-red-500' : ''
          }
        />
        {contentErrorKey && (
          <p className='text-xs text-red-500'>
            {t(contentErrorKey, { maxLength: PRODUCT_FEEDBACK_MAX_LENGTH })}
          </p>
        )}
      </div>
      <Button
        className='w-full h-8'
        onClick={handleSubmit}
        disabled={isLoading}
      >
        {isLoading ? <Loader2 className='h-4 w-4 animate-spin mr-2' /> : null}
        {t('module.auth.submitFeedback')}
      </Button>
    </div>
  );
}
