/* eslint-disable react/display-name */
/* eslint-disable @typescript-eslint/no-empty-object-type */
/* eslint-disable @typescript-eslint/no-unused-vars */
import clsx from 'clsx';
import { ChevronDown, ChevronRight, Plus, Settings } from 'lucide-react';
import React, { forwardRef } from 'react';
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from '@/components/ui/Tooltip';
import type { TreeItemComponentProps } from '../../types';
import './simple-tree-item-wrapper.css';

interface SimpleTreeItemWrapperProps<T = {}> extends TreeItemComponentProps<T> {
  onChapterSelect?: () => void;
  readonly?: boolean;
  chapter?: {
    label?: string;
    lessonStatus?: {
      badges: React.ReactNode;
      description: string;
    };
    onSettingsClick?: React.MouseEventHandler<HTMLButtonElement>;
    onAddClick?: React.MouseEventHandler<HTMLButtonElement>;
    showAdd?: boolean;
    forceShowActions?: boolean;
    addActionTargetProps?: Record<string, string>;
  };
  onItemClick?: React.MouseEventHandler<HTMLDivElement>;
  onCollapse?: (event?: React.MouseEvent<HTMLElement>) => void;
}

export const SimpleTreeItemWrapper = forwardRef<
  HTMLDivElement,
  React.PropsWithChildren<SimpleTreeItemWrapperProps<{}>>
>((props, ref) => {
  const {
    clone,
    depth,
    disableSelection,
    disableInteraction,
    disableSorting,
    ghost,
    handleProps,
    indentationWidth,
    indicator,
    collapsed,
    onCollapse,
    onRemove,
    item,
    wrapperRef,
    style,
    hideCollapseButton,
    childCount,
    manualDrag,
    showDragHandle,
    disableCollapseOnItemClick,
    isLast,
    parent,
    className,
    contentClassName,
    isOver,
    isOverParent,
    onChapterSelect,
    chapter,
    readonly = false,
    onItemClick,
    ...rest
  } = props;
  const shouldHandleCollapse = !disableCollapseOnItemClick && !!onCollapse;
  const hasCustomItemClick = typeof onItemClick === 'function';
  const handleWrapperClick =
    shouldHandleCollapse || hasCustomItemClick
      ? (event: React.MouseEvent<HTMLDivElement>) => {
          onItemClick?.(event);

          if (event.defaultPrevented) {
            return;
          }

          if (shouldHandleCollapse) {
            onCollapse?.(event);
          }
        }
      : undefined;
  const { onPointerDown, ...sortableRowProps } = (handleProps ?? {}) as {
    onPointerDown?: React.PointerEventHandler<HTMLDivElement>;
  };
  const handleWrapperKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
    if (
      !handleWrapperClick ||
      disableInteraction ||
      event.repeat ||
      event.target !== event.currentTarget ||
      (event.key !== 'Enter' && event.key !== ' ')
    ) {
      return;
    }
    event.preventDefault();
    event.currentTarget.click();
  };
  const lessonStatus = chapter?.lessonStatus;
  const settingsButton = chapter?.onSettingsClick && (
    <button
      type='button'
      className={clsx('outline-tree_action-button', !lessonStatus && 'mr-1')}
      onMouseDown={event => {
        event.stopPropagation();
        event.preventDefault();
      }}
      onClick={chapter.onSettingsClick}
      aria-label='chapter-settings'
    >
      <Settings size={16} />
    </button>
  );

  return (
    <li
      ref={wrapperRef}
      {...rest}
      className={clsx(
        'dnd-sortable-tree_simple_wrapper',
        clone && 'dnd-sortable-tree_simple_clone',
        ghost && 'dnd-sortable-tree_simple_ghost',
        disableSelection && 'dnd-sortable-tree_simple_disable-selection',
        disableInteraction && 'dnd-sortable-tree_simple_disable-interaction',
        className,
      )}
      style={{
        ...style,
      }}
    >
      <div
        className={clsx(
          'dnd-sortable-tree_simple_tree-item group',
          contentClassName,
        )}
        data-clickable={
          handleWrapperClick && !disableInteraction ? 'true' : undefined
        }
        ref={ref}
        {...(manualDrag ? undefined : sortableRowProps)}
        onClick={handleWrapperClick}
        onKeyDown={handleWrapperClick ? handleWrapperKeyDown : undefined}
      >
        {!disableSorting && showDragHandle !== false && (
          <div
            className='dnd-sortable-tree_simple_handle'
            aria-hidden='true'
            onPointerDown={onPointerDown}
            onClick={event => event.stopPropagation()}
          />
        )}
        {!manualDrag && !hideCollapseButton && !!onCollapse && !!childCount ? (
          <button
            type='button'
            onClick={e => {
              if (!disableCollapseOnItemClick) {
                return;
              }
              e.preventDefault();
              e.stopPropagation();
              onCollapse?.(e);
            }}
            className={clsx(
              'dnd-sortable-tree_simple_tree-item-collapse_button',
            )}
          >
            {collapsed ? <ChevronRight size={16} /> : <ChevronDown size={16} />}
          </button>
        ) : (
          <div
            className='dnd-sortable-tree_simple_tree-item-collapse_button spacer'
            aria-hidden='true'
          />
        )}
        {props.children}
        {chapter && (
          <div
            className={clsx(
              'outline-tree_actions',
              lessonStatus && 'outline-tree_lesson-actions',
            )}
          >
            {lessonStatus && (
              <div className='outline-tree_badges'>{lessonStatus.badges}</div>
            )}
            {chapter.label ? (
              <span className='outline-tree_section-count group-hover:hidden'>
                {chapter.label}
              </span>
            ) : null}
            <div
              className={clsx(
                'outline-tree_action-buttons',
                !lessonStatus && 'mx-2',
                chapter.forceShowActions ? 'flex' : 'hidden group-hover:flex',
              )}
            >
              {settingsButton && lessonStatus?.description ? (
                <TooltipProvider delayDuration={200}>
                  <Tooltip>
                    <TooltipTrigger asChild>{settingsButton}</TooltipTrigger>
                    <TooltipContent>{lessonStatus.description}</TooltipContent>
                  </Tooltip>
                </TooltipProvider>
              ) : (
                settingsButton
              )}
              {chapter.showAdd !== false && chapter.onAddClick && !readonly && (
                <button
                  type='button'
                  className='outline-tree_action-button'
                  {...chapter.addActionTargetProps}
                  onMouseDown={e => {
                    // prevent drag/collapse event intercept, ensure click takes effect immediately
                    e.stopPropagation();
                    e.preventDefault();
                  }}
                  onClick={chapter.onAddClick}
                  aria-label='chapter-add-section'
                >
                  <Plus size={16} />
                </button>
              )}
            </div>
          </div>
        )}
      </div>
    </li>
  );
}) as <T>(
  p: React.PropsWithChildren<
    SimpleTreeItemWrapperProps<T> & React.RefAttributes<HTMLDivElement>
  >,
) => React.ReactElement;
