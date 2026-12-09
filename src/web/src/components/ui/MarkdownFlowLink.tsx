import React from 'react';
import { useTranslation } from 'react-i18next';
import { cn } from '@/lib/utils';

interface MarkdownFlowLinkProps {
  prefix?: string;
  suffix?: string;
  linkText?: string;
  className?: string;
  linkClassName?: string;
  title?: string;
  targetUrl?: string;
}

/**
 * A reusable component for displaying MarkdownFlow links with customizable prefix and suffix text
 * Link inherits text color from parent and only adds underline to indicate clickability
 */
export const MarkdownFlowLink: React.FC<MarkdownFlowLinkProps> = ({
  prefix = '',
  suffix = '',
  linkText,
  className = '',
  linkClassName = '',
  title,
  targetUrl = 'https://markdownflow.ai/',
}) => {
  const { t } = useTranslation();
  const resolvedLinkText = linkText ?? t('module.chat.markdownFlow');
  const defaultLinkClass =
    'underline hover:opacity-80 transition-opacity duration-200';

  // Build content parts array and filter out empty elements
  const contentParts: React.ReactNode[] = [
    prefix && <span key='prefix'>{prefix}</span>,
    resolvedLinkText && (
      <a
        key='link'
        href={targetUrl}
        target='_blank'
        rel='noopener noreferrer'
        className={cn(defaultLinkClass, linkClassName)}
      >
        {resolvedLinkText}
      </a>
    ),
    suffix && <span key='suffix'>{suffix}</span>,
  ].filter(Boolean);

  // Use reduce to join parts with proper spacing
  const renderedContent =
    contentParts.length > 0
      ? contentParts.reduce((prev, curr) => (
          <>
            {prev} {curr}
          </>
        ))
      : null;

  return (
    <span
      className={cn('inline', className)}
      title={
        title ?? [prefix, resolvedLinkText, suffix].filter(Boolean).join(' ')
      }
    >
      {renderedContent}
    </span>
  );
};

export default MarkdownFlowLink;
