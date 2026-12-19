import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { SimpleTreeItemWrapper } from './SimpleTreeItemWrapper';

it('keeps the drag handle pointer-only and prevents it from activating the row', () => {
  const onPointerDown = jest.fn();
  const onItemClick = jest.fn();
  const onCollapse = jest.fn();
  const { container } = render(
    <SimpleTreeItemWrapper
      item={{ id: 'chapter-1' }}
      childCount={1}
      parent={null}
      depth={0}
      indentationWidth={20}
      isLast={false}
      isOver={false}
      isOverParent={false}
      handleProps={{ onPointerDown }}
      onItemClick={onItemClick}
      onCollapse={onCollapse}
    >
      Chapter
    </SimpleTreeItemWrapper>,
  );
  const handle = container.querySelector('.dnd-sortable-tree_simple_handle')!;
  expect(handle).toHaveAttribute('aria-hidden', 'true');
  expect(handle).not.toHaveAttribute('role');
  expect(handle).not.toHaveAttribute('tabindex');

  fireEvent.pointerDown(handle);
  expect(onPointerDown).toHaveBeenCalledTimes(1);
  fireEvent.click(handle, { detail: 0 });
  fireEvent.click(handle, { detail: 1 });
  expect(onItemClick).not.toHaveBeenCalled();
  expect(onCollapse).not.toHaveBeenCalled();

  fireEvent.click(screen.getByText('Chapter'));
  expect(onItemClick).toHaveBeenCalledTimes(1);
  expect(onCollapse).toHaveBeenCalledTimes(1);
});
