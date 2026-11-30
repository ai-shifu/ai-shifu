import React from 'react';
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';

import ShifuCard from './ShifuCard';

const mockTrackEvent = jest.fn();

jest.mock('@/hooks/use-tracking', () => ({
  useTracking: () => ({ trackEvent: mockTrackEvent }),
}));

jest.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
  }),
}));

describe('ShifuCard', () => {
  beforeEach(() => {
    mockTrackEvent.mockReset();
  });

  test('keeps the course editor link keyboard focus outline inside the card', () => {
    renderActionCard();
    const link = screen.getByRole('link', { name: /Private course title/ });
    expect(link).toHaveClass(
      'focus-visible:outline-2',
      'focus-visible:-outline-offset-2',
    );
    expect(link).not.toHaveClass('outline-none');
  });

  test('keeps the course actions trigger visible without hover', () => {
    render(
      <ShifuCard
        id='course-1'
        image={undefined}
        title='Course 1'
        description='Course description'
        isFavorite={false}
        onImportActivationRequest={jest.fn()}
      />,
    );

    const actionsTrigger = screen.getByRole('button', {
      name: 'common.core.more',
    });

    expect(actionsTrigger).not.toHaveClass('opacity-0');
    expect(actionsTrigger).toHaveClass('h-8', 'w-8', 'bg-transparent');
    expect(actionsTrigger.closest('a')).toBeNull();
  });

  test('marks the course cover image as decorative', () => {
    const { container } = render(
      <ShifuCard
        id='course-1'
        image='https://example.com/cover.png'
        title='Course 1'
        description='Course description'
        isFavorite={false}
      />,
    );

    expect(screen.queryByRole('img')).toBeNull();

    const cover = container.querySelector(
      'img[src="https://example.com/cover.png"]',
    );
    expect(cover).not.toBeNull();
    expect(cover).toHaveAttribute('alt', '');
    expect(cover).toHaveAttribute('aria-hidden', 'true');
  });
});

const ACTIONS = [
  {
    action: 'activate_learners',
    label: 'module.order.importActivation.action',
    help: 'module.order.importActivation.actionDescription',
  },
  {
    action: 'create_discount_code',
    label: 'module.order.redemptionCodes.action',
    help: 'module.order.redemptionCodes.actionDescription',
  },
  {
    action: 'manage_collaborators',
    label: 'module.shifuSetting.permissionManage',
    help: 'module.shifuSetting.permissionManageHint',
  },
  {
    action: 'archive',
    label: 'module.shifuSetting.archive',
    help: 'module.shifuSetting.archiveHint',
  },
] as const;

const renderActionCard = (
  overrides: Partial<React.ComponentProps<typeof ShifuCard>> = {},
) =>
  render(
    <ShifuCard
      id='private-course-id'
      image='https://private.example.com/cover.png'
      title='Private course title'
      description='Private course description'
      isFavorite={false}
      onImportActivationRequest={jest.fn()}
      onRedemptionCodeRequest={jest.fn()}
      canManagePermissions
      onPermissionRequest={jest.fn()}
      canManageArchive
      onArchiveRequest={jest.fn()}
      {...overrides}
    />,
  );

const pointer = (element: Element, type: string, pointerType = 'mouse') => {
  const event = new MouseEvent(type, { bubbles: true, button: 0 });
  Object.defineProperty(event, 'pointerType', { value: pointerType });
  fireEvent(element, event);
};

const openMenu = () => {
  pointer(
    screen.getByRole('button', { name: 'common.core.more' }),
    'pointerdown',
  );
  return screen.getByRole('menu');
};

const getLearningPageLink = () =>
  screen.getByRole('menuitem', {
    name: 'module.shifuSetting.openLearningPage',
  });

describe('open learning page', () => {
  beforeEach(() => {
    mockTrackEvent.mockReset();
  });

  test.each([false, true])(
    'offers the learning link without management permissions (archived: %s)',
    archived => {
      renderActionCard({
        id: 'course with spaces',
        archived,
        onImportActivationRequest: undefined,
        onRedemptionCodeRequest: undefined,
        canManagePermissions: false,
        canManageArchive: false,
      });

      openMenu();
      const link = getLearningPageLink();
      const [firstItem, ...managementItems] = screen.getAllByRole('menuitem');
      expect(firstItem).toBe(link);
      expect(managementItems).toHaveLength(4);
      for (const item of managementItems) {
        expect(item).toHaveAttribute('aria-disabled', 'true');
      }
      expect(link.tagName).toBe('A');
      expect(link).toHaveAttribute('href', '/c/course%20with%20spaces');
      expect(link).toHaveAttribute('target', '_blank');
      expect(link).toHaveAttribute('rel', 'noopener noreferrer');
      expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
      expect(mockTrackEvent).not.toHaveBeenCalled();
    },
  );

  test('tracks each deliberate pointer or keyboard activation with only the surface', () => {
    renderActionCard();
    openMenu();
    const link = getLearningPageLink();
    pointer(link, 'pointermove');
    fireEvent.contextMenu(link);
    fireEvent(link, new MouseEvent('auxclick', { button: 1, bubbles: true }));
    expect(mockTrackEvent).not.toHaveBeenCalled();

    fireEvent.click(link);
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
    openMenu();
    const reopenedLink = getLearningPageLink();
    act(() => reopenedLink.focus());
    fireEvent.keyDown(reopenedLink, { key: 'Enter' });

    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
    expect(mockTrackEvent.mock.calls).toEqual([
      ['creator_course_learning_page_click', { surface: 'admin_course_list' }],
      ['creator_course_learning_page_click', { surface: 'admin_course_list' }],
    ]);
  });

  test.each(['throw', 'reject', 'pending'] as const)(
    'allows native navigation when tracking is %s',
    failure => {
      if (failure === 'throw') {
        mockTrackEvent.mockImplementation(() => {
          throw new Error('Tracking unavailable');
        });
      }
      if (failure === 'reject') {
        mockTrackEvent.mockRejectedValue(new Error('Tracking unavailable'));
      }
      if (failure === 'pending') {
        mockTrackEvent.mockReturnValue(new Promise(() => {}));
      }
      renderActionCard();
      openMenu();

      expect(fireEvent.click(getLearningPageLink())).toBe(true);
      expect(screen.queryByRole('menu')).not.toBeInTheDocument();
      expect(mockTrackEvent).toHaveBeenCalledTimes(1);
    },
  );
});

describe('blocked course actions', () => {
  beforeEach(() => {
    mockTrackEvent.mockReset();
  });

  test.each([
    {
      label: 'module.shifuSetting.unarchive',
      action: 'restore',
      reason: 'course_access_required',
      hint: 'courseAccessRequired',
      props: { archived: true, canManageArchive: false },
      callback: 'onArchiveRequest',
    },
    {
      label: 'module.shifuSetting.permissionManage',
      action: 'manage_collaborators',
      reason: 'owner_required',
      hint: 'ownerRequired',
      props: { canManagePermissions: false },
      callback: 'onPermissionRequest',
    },
    {
      label: 'module.order.importActivation.action',
      action: 'activate_learners',
      reason: 'publication_required',
      hint: 'publicationRequired',
      props: { enrollmentActionBlockReason: 'publication_required' },
      callback: 'onImportActivationRequest',
    },
  ] as const)(
    'explains $reason without allowing $action',
    ({ label, action, reason, hint, props, callback }) => {
      jest.useFakeTimers();
      const select = jest.fn();
      mockTrackEvent.mockImplementation(() => {
        throw new Error('Tracking unavailable');
      });
      const view = renderActionCard({ ...props, [callback]: select });
      try {
        openMenu();
        const item = screen.getByRole('menuitem', { name: label });
        expect(item).toBeVisible();
        expect(item).toHaveAttribute('aria-disabled', 'true');
        expect(item).toHaveClass('aria-disabled:opacity-50');
        fireEvent.click(item);
        fireEvent.keyDown(item, { key: 'Enter' });
        fireEvent.keyDown(item, { key: ' ' });
        expect(select).not.toHaveBeenCalled();
        expect(screen.getByRole('menu')).toBeVisible();

        pointer(item, 'pointermove');
        act(() => jest.advanceTimersByTime(299));
        expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
        expect(mockTrackEvent).not.toHaveBeenCalled();
        act(() => jest.advanceTimersByTime(1));
        const permissionHelp = `module.shifuSetting.courseActionBlocked.${hint}`;
        expect(screen.getByRole('tooltip')).toHaveTextContent(permissionHelp);
        expect(mockTrackEvent.mock.calls).toEqual([
          [
            'creator_course_action_blocked_help_view',
            { surface: 'admin_course_list', action, reason },
          ],
        ]);

        pointer(item, 'pointerout');
        expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
        pointer(item, 'pointermove');
        act(() => jest.advanceTimersByTime(300));
        expect(screen.getByRole('tooltip')).toHaveTextContent(permissionHelp);
        expect(mockTrackEvent).toHaveBeenCalledTimes(1);
      } finally {
        view.unmount();
        jest.useRealTimers();
      }
    },
  );

  test('exposes a blocked requirement immediately during keyboard navigation', async () => {
    const select = jest.fn();
    renderActionCard({ canManageArchive: false, onArchiveRequest: select });

    const trigger = screen.getByRole('button', { name: 'common.core.more' });
    fireEvent.keyDown(trigger, { key: 'ArrowDown' });
    const learningLink = getLearningPageLink();
    await waitFor(() => expect(learningLink).toHaveFocus());
    expect(mockTrackEvent).not.toHaveBeenCalled();

    fireEvent.keyDown(learningLink, { key: 'ArrowDown' });
    const archiveItem = screen.getByRole('menuitem', {
      name: ACTIONS[3].label,
    });
    await waitFor(() => expect(archiveItem).toHaveFocus());
    const requirement =
      'module.shifuSetting.courseActionBlocked.courseAccessRequired';
    expect(screen.getByRole('tooltip')).toHaveTextContent(requirement);
    expect(archiveItem).toHaveAccessibleDescription(requirement);
    expect(archiveItem).toHaveAttribute('aria-disabled', 'true');
    expect(mockTrackEvent.mock.calls).toEqual([
      [
        'creator_course_action_blocked_help_view',
        {
          surface: 'admin_course_list',
          action: 'archive',
          reason: 'course_access_required',
        },
      ],
    ]);

    fireEvent.keyDown(archiveItem, { key: 'Enter' });
    fireEvent.keyDown(archiveItem, { key: ' ' });
    fireEvent.click(archiveItem);
    expect(select).not.toHaveBeenCalled();
    expect(archiveItem).toHaveFocus();
    expect(screen.getByRole('menu')).toBeVisible();

    fireEvent.keyDown(archiveItem, { key: 'ArrowUp' });
    await waitFor(() => expect(learningLink).toHaveFocus());
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
    fireEvent.keyDown(learningLink, { key: 'ArrowDown' });
    await waitFor(() => expect(archiveItem).toHaveFocus());
    expect(screen.getByRole('tooltip')).toHaveTextContent(requirement);
    expect(mockTrackEvent).toHaveBeenCalledTimes(1);
  });
});

describe('course action help', () => {
  beforeEach(() => {
    mockTrackEvent.mockReset();
  });

  test('keeps menu descriptions hidden until a tooltip actually opens', () => {
    renderActionCard();
    expect(mockTrackEvent).not.toHaveBeenCalled();
    const menu = openMenu();

    expect(menu).toHaveClass(
      'min-w-[8rem]',
      'max-w-[calc(100vw-2rem)]',
      'max-h-[var(--radix-dropdown-menu-content-available-height)]',
      'overflow-y-auto',
    );
    expect(screen.getAllByRole('menuitem')).toEqual([
      getLearningPageLink(),
      ...[ACTIONS[3], ACTIONS[2], ACTIONS[0], ACTIONS[1]].map(action =>
        screen.getByRole('menuitem', { name: action.label }),
      ),
    ]);
    for (const action of ACTIONS) {
      const item = screen.getByRole('menuitem', { name: action.label });
      expect(item).toHaveTextContent(action.label);
      expect(item).not.toHaveTextContent(action.help);
      expect(screen.queryByText(action.help)).not.toBeInTheDocument();
    }
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
    expect(mockTrackEvent).not.toHaveBeenCalled();
  });

  test('requires 300 ms pointer dwell even when menu navigation focuses the item', () => {
    jest.useFakeTimers();
    const view = renderActionCard();
    try {
      openMenu();
      const item = screen.getByRole('menuitem', { name: ACTIONS[0].label });
      pointer(item, 'pointermove');
      expect(item).toHaveFocus();
      expect(item).toHaveAttribute('data-highlighted');
      expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
      expect(mockTrackEvent).not.toHaveBeenCalled();
      act(() => jest.advanceTimersByTime(299));
      expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
      expect(mockTrackEvent).not.toHaveBeenCalled();
      pointer(item, 'pointerout');
      act(() => jest.advanceTimersByTime(300));
      expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
      expect(mockTrackEvent).not.toHaveBeenCalled();

      pointer(item, 'pointermove');
      act(() => jest.advanceTimersByTime(299));
      expect(mockTrackEvent).not.toHaveBeenCalled();
      act(() => jest.advanceTimersByTime(1));
      expect(screen.getByRole('tooltip')).toHaveTextContent(ACTIONS[0].help);
      expect(mockTrackEvent).toHaveBeenCalledTimes(1);
    } finally {
      view.unmount();
      jest.useRealTimers();
    }
  });

  test('opens keyboard-focus help immediately without waiting for pointer timers', () => {
    jest.useFakeTimers();
    const view = renderActionCard();
    try {
      openMenu();
      const item = screen.getByRole('menuitem', { name: ACTIONS[0].label });
      act(() => item.focus());
      expect(screen.getByRole('tooltip')).toHaveTextContent(ACTIONS[0].help);
      expect(mockTrackEvent).toHaveBeenCalledTimes(1);
    } finally {
      view.unmount();
      jest.useRealTimers();
    }
  });

  test.each(ACTIONS)(
    'tracks only the displayed $action tooltip with a safe payload',
    async action => {
      renderActionCard();
      openMenu();
      const item = screen.getByRole('menuitem', { name: action.label });
      pointer(item, 'pointermove');

      await waitFor(() => {
        expect(screen.getByRole('tooltip')).toHaveTextContent(action.help);
      });
      expect(mockTrackEvent).toHaveBeenCalledTimes(1);
      expect(mockTrackEvent).toHaveBeenCalledWith(
        'creator_course_action_help_view',
        {
          surface: 'admin_course_list',
          action: action.action,
        },
      );
      const payload = mockTrackEvent.mock.calls[0][1];
      for (const key of [
        'shifu_bid',
        'title',
        'description',
        'help',
        'email',
        'phone',
        'code',
        'url',
        'error',
      ]) {
        expect(payload).not.toHaveProperty(key);
      }
      const event = JSON.stringify(mockTrackEvent.mock.calls[0]);
      expect(event).not.toContain('private-course-id');
      expect(event).not.toContain('Private course');
      expect(event).not.toContain('private.example.com');
      expect(event).not.toContain(action.help);
    },
  );

  test('opens help with keyboard focus and deduplicates per action until the menu reopens', async () => {
    renderActionCard();
    const trigger = screen.getByRole('button', { name: 'common.core.more' });
    fireEvent.keyDown(trigger, { key: 'ArrowDown' });
    const learningLink = getLearningPageLink();
    await waitFor(() => expect(learningLink).toHaveFocus());
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
    expect(mockTrackEvent).not.toHaveBeenCalled();

    fireEvent.keyDown(learningLink, { key: 'ArrowDown' });
    const archiveAction = ACTIONS[3];
    const archiveItem = screen.getByRole('menuitem', {
      name: archiveAction.label,
    });
    await waitFor(() => expect(archiveItem).toHaveFocus());
    expect(screen.getByRole('tooltip')).toHaveTextContent(archiveAction.help);
    expect(mockTrackEvent).toHaveBeenCalledTimes(1);

    fireEvent.keyDown(archiveItem, { key: 'ArrowDown' });
    const collaboratorItem = screen.getByRole('menuitem', {
      name: ACTIONS[2].label,
    });
    await waitFor(() => expect(collaboratorItem).toHaveFocus());
    expect(mockTrackEvent).toHaveBeenCalledTimes(2);

    fireEvent.keyDown(collaboratorItem, { key: 'ArrowUp' });
    await waitFor(() => expect(archiveItem).toHaveFocus());
    expect(mockTrackEvent).toHaveBeenCalledTimes(2);
    fireEvent.click(archiveItem);
    await waitFor(() =>
      expect(screen.queryByRole('menu')).not.toBeInTheDocument(),
    );

    openMenu();
    act(() =>
      screen.getByRole('menuitem', { name: archiveAction.label }).focus(),
    );
    await waitFor(() =>
      expect(screen.getByRole('tooltip')).toHaveTextContent(archiveAction.help),
    );
    expect(mockTrackEvent).toHaveBeenCalledTimes(3);
    expect(mockTrackEvent).toHaveBeenLastCalledWith(
      'creator_course_action_help_view',
      {
        surface: 'admin_course_list',
        action: archiveAction.action,
      },
    );
  });

  test('reports help for restoring an archived course separately', async () => {
    renderActionCard({
      archived: true,
      onImportActivationRequest: undefined,
      onRedemptionCodeRequest: undefined,
      canManagePermissions: false,
    });
    openMenu();
    expect(screen.getAllByRole('menuitem')).toHaveLength(5);
    for (const action of ACTIONS) {
      expect(screen.queryByText(action.help)).not.toBeInTheDocument();
    }
    const restore = screen.getByRole('menuitem', {
      name: 'module.shifuSetting.unarchive',
    });
    act(() => restore.focus());
    await waitFor(() =>
      expect(screen.getByRole('tooltip')).toHaveTextContent(
        'module.shifuSetting.unarchiveHint',
      ),
    );
    expect(mockTrackEvent).toHaveBeenCalledTimes(1);
    expect(mockTrackEvent).toHaveBeenCalledWith(
      'creator_course_action_help_view',
      {
        surface: 'admin_course_list',
        action: 'restore',
      },
    );
  });

  test.each(['throw', 'reject', 'pending'] as const)(
    'keeps tooltip and action selection working when tracking is %s',
    async failure => {
      if (failure === 'throw')
        mockTrackEvent.mockImplementation(() => {
          throw new Error('Private tracking error');
        });
      if (failure === 'reject')
        mockTrackEvent.mockRejectedValue(new Error('Private tracking error'));
      if (failure === 'pending')
        mockTrackEvent.mockReturnValue(new Promise(() => {}));
      const activate = jest.fn();
      renderActionCard({ onImportActivationRequest: activate });
      openMenu();
      const item = screen.getByRole('menuitem', { name: ACTIONS[0].label });
      act(() => item.focus());
      await waitFor(() =>
        expect(screen.getByRole('tooltip')).toHaveTextContent(ACTIONS[0].help),
      );
      fireEvent.click(item);

      expect(activate).toHaveBeenCalledTimes(1);
      await waitFor(() =>
        expect(screen.queryByRole('menu')).not.toBeInTheDocument(),
      );
      expect(mockTrackEvent).toHaveBeenCalledTimes(1);
    },
  );
});
