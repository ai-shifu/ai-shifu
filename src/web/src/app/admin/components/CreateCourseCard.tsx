'use client';

import React from 'react';
import { Plus } from 'lucide-react';
import { useTranslation } from 'react-i18next';

import { COURSE_CARD_FRAME_CLASS } from './course-card-styles';

interface CreateCourseCardProps {
  disabled: boolean;
  onCreate: () => void;
}

const CREATE_CARD_BUTTON_CLASS =
  'group/create flex h-full w-full flex-col items-center justify-center gap-1 rounded-[16px] border-[1.5px] border-dashed border-primary/40 bg-primary/[0.035] px-6 text-center transition-[background-color,border-color] duration-200 ease-out hover:border-primary/70 hover:bg-primary/[0.07] focus-visible:border-primary focus-visible:bg-primary/[0.07] focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-primary disabled:border-[var(--base-border,#E5E5E5)] disabled:bg-[var(--base-muted,#F5F5F5)] motion-reduce:transition-none';
const CREATE_CARD_MARK_CLASS =
  'mb-2 flex h-11 w-11 items-center justify-center rounded-full bg-primary text-primary-foreground shadow-[0_6px_16px_-6px_rgba(15,99,238,0.6)] transition-transform duration-200 ease-out motion-safe:group-hover/create:scale-105 group-disabled/create:scale-100 group-disabled/create:bg-[rgba(10,10,10,0.25)] group-disabled/create:shadow-none motion-reduce:transition-none @[22rem]:h-12 @[22rem]:w-12';
const CREATE_CARD_LABEL_CLASS =
  'text-base font-semibold leading-6 text-primary group-disabled/create:text-muted-foreground @[22rem]:text-[17px]';
const CREATE_CARD_HINT_CLASS =
  'line-clamp-2 text-[13px] leading-[18px] text-foreground/70';

const CreateCourseCard = ({ disabled, onCreate }: CreateCourseCardProps) => {
  const { t } = useTranslation();
  const labelId = React.useId();
  const hintId = React.useId();

  return (
    <div className={COURSE_CARD_FRAME_CLASS}>
      <button
        type='button'
        className={CREATE_CARD_BUTTON_CLASS}
        disabled={disabled}
        aria-labelledby={labelId}
        aria-describedby={hintId}
        onClick={onCreate}
      >
        <span
          aria-hidden='true'
          className={CREATE_CARD_MARK_CLASS}
        >
          <Plus
            className='h-6 w-6'
            strokeWidth={2.25}
          />
        </span>
        <span
          id={labelId}
          className={CREATE_CARD_LABEL_CLASS}
        >
          {t('common.core.createBlankShifu')}
        </span>
        <span
          id={hintId}
          className={CREATE_CARD_HINT_CLASS}
        >
          {t('module.shifuSetting.createCourseCardHint')}
        </span>
      </button>
    </div>
  );
};

export default CreateCourseCard;
