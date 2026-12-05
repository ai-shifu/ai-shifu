'use client';
import {
  SortableTree,
  TreeItemComponentProps,
  TreeItems,
} from '../dnd-kit-sortable-tree';
import React, { useMemo } from 'react';
import { Outline } from '@/types/shifu';
import { useShifu } from '@/store/use-shifu';
import { useTracking } from '@/hooks/use-tracking';
import { ItemChangedReason } from '../dnd-kit-sortable-tree/types';
import './outline-tree.css';
import MinimalTreeItemComponent from './MinimalTreeItem';

interface ICataTreeProps {
  currentNode?: Outline;
  items: TreeItems<Outline>;
  onChange?: (data: TreeItems<Outline>) => void;
  onAddNodeClick?: (node: Outline) => void;
  onChapterSelect?: () => void;
  addLessonTargetId?: string;
  forceShowAddLessonAction?: boolean;
}

const getReorderOutlineDto = (items: TreeItems<Outline>) => {
  return items.map(item => {
    return {
      bid: item.bid,
      children: getReorderOutlineDto(item?.children || []),
    };
  });
};

export const CataTree = React.memo((props: ICataTreeProps) => {
  const {
    items,
    onChange,
    onChapterSelect,
    addLessonTargetId,
    forceShowAddLessonAction,
  } = props;
  const { actions, focusId, currentShifu } = useShifu();
  const { trackEvent } = useTracking();
  const TreeItemWithSelect = useMemo(() => {
    const ForwardRefComponent = React.forwardRef<
      HTMLDivElement,
      TreeItemComponentProps<Outline>
    >((minimalProps, ref) => (
      <MinimalTreeItemComponent
        {...minimalProps}
        ref={ref}
        onChapterSelect={onChapterSelect}
        addLessonTargetId={addLessonTargetId}
        forceShowAddLessonAction={forceShowAddLessonAction}
      />
    ));
    ForwardRefComponent.displayName = 'TreeItemWithSelect';
    return ForwardRefComponent;
  }, [addLessonTargetId, forceShowAddLessonAction, onChapterSelect]);

  const onItemsChanged = async (
    data: TreeItems<Outline>,
    reason: ItemChangedReason<Outline>,
  ) => {
    if (reason.type == 'dropped') {
      const reorderOutlineDtos = getReorderOutlineDto(data);
      const shouldTrackSave =
        currentShifu?.bid &&
        !currentShifu.readonly &&
        JSON.stringify(reorderOutlineDtos) !==
          JSON.stringify(getReorderOutlineDto(items));
      await actions.reorderOutlineTree(reorderOutlineDtos);
      if (shouldTrackSave) {
        void trackEvent('creator_catalog_reorder_save', {});
      }
    }

    onChange?.(data);
  };

  return (
    <SortableTree
      disableSorting={!!focusId}
      items={items}
      indentationWidth={20}
      onItemsChanged={onItemsChanged}
      TreeItemComponent={TreeItemWithSelect}
      dropAnimation={null}
    />
  );
});

export default CataTree;
CataTree.displayName = 'CataTree';
