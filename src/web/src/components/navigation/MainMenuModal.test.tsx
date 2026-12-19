import React from 'react';
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import MainMenuModal from './MainMenuModal';
import LanguageSelect from '@/components/language-select';
import i18n from '@/i18n';
import NavFooter, { type NavFooterHandle } from './NavFooter';
import { DEFAULT_WIDE_LOGO } from '@/components/logo/logo-source';
import arabicMenus from '../../../../i18n/ar-SA/components/menus.json';
import germanMenus from '../../../../i18n/de-DE/components/menus.json';
import englishMenus from '../../../../i18n/en-US/components/menus.json';
import spanishMenus from '../../../../i18n/es-ES/components/menus.json';
import frenchMenus from '../../../../i18n/fr-FR/components/menus.json';
import thaiMenus from '../../../../i18n/th-TH/components/menus.json';
import urduMenus from '../../../../i18n/ur-PK/components/menus.json';
import chineseMenus from '../../../../i18n/zh-CN/components/menus.json';

const mockUpdateUserInfo = jest.fn();
const mockTrackEvent = jest.fn();
let mockTrackEventCallback = mockTrackEvent;
const mockRefreshUserInfo = jest.fn();
const mockEnvironment = {
  appVersion: '2.3.3',
  appBuildSha: 'a1b2c3d4e5f678901234567890123456789012345',
};
let mockVersionLabel = 'Version';
let mockAboutLabel = 'About';
let mockOpenSourceLabel = 'Open source';

const mockEnvState = {
  loginMethodsEnabled: ['password', 'phone'],
  logoWideUrl: '',
  logoHorizontal: '',
};
const mockSystemState = { previewMode: false };

const mockUserStoreState = {
  isLoggedIn: true,
  userInfo: {
    mobile: '13800000000',
    email: 'user@example.com',
    is_creator: false,
    has_password: false,
  },
  logout: jest.fn(),
  refreshUserInfo: mockRefreshUserInfo,
  updateUserInfo: jest.fn(),
};

jest.mock('next/image', () => ({
  __esModule: true,
  default: ({ alt, src }: { alt: string; src: string | { src: string } }) =>
    React.createElement('img', {
      alt,
      src: typeof src === 'string' ? src : src.src,
    }),
}));

jest.mock('react-i18next', () => ({
  useTranslation: () => ({
    i18n: { language: 'en-US' },
    t: (key: string, options?: { version?: string }) => {
      if (key === 'component.menus.navigationMenus.versionNumber') {
        return `v${options?.version}`;
      }
      if (key === 'component.menus.navigationMenus.version') {
        return mockVersionLabel;
      }
      if (key === 'component.menus.navigationMenus.about') {
        return mockAboutLabel;
      }
      if (key === 'component.menus.navigationMenus.openSource') {
        return mockOpenSourceLabel;
      }
      return key;
    },
  }),
}));

jest.mock('@/config/environment', () => ({
  get environment() {
    return mockEnvironment;
  },
}));

jest.mock('@/i18n', () => ({
  __esModule: true,
  default: {
    language: 'en-US',
    changeLanguage: jest.fn(),
  },
  normalizeLanguage: (language: string) => language,
}));

jest.mock('@/lib/utils', () => ({
  cn: (...values: Array<string | false | null | undefined>) =>
    values.filter(Boolean).join(' '),
}));

jest.mock('@/store/env-store', () => ({
  __esModule: true,
  useEnvStore: (selector: (state: typeof mockEnvState) => unknown) =>
    selector(mockEnvState),
}));

jest.mock('@/store', () => ({
  __esModule: true,
  useUserStore: Object.assign(
    (selector: (state: typeof mockUserStoreState) => unknown) =>
      selector(mockUserStoreState),
    {
      getState: () => mockUserStoreState,
    },
  ),
}));

jest.mock('@/hooks/use-tracking', () => ({
  EVENT_NAMES: {
    USER_MENU_BASIC_INFO: 'USER_MENU_BASIC_INFO',
    USER_MENU_PERSONALIZED: 'USER_MENU_PERSONALIZED',
    USER_MENU_SET_PASSWORD: 'USER_MENU_SET_PASSWORD',
    USER_MENU_CHANGE_PASSWORD: 'USER_MENU_CHANGE_PASSWORD',
    USER_APP_ABOUT_VIEWED:
      jest.requireActual('@/lib/tracking').EVENT_NAMES.USER_APP_ABOUT_VIEWED,
    USER_APP_ABOUT_CLOSED:
      jest.requireActual('@/lib/tracking').EVENT_NAMES.USER_APP_ABOUT_CLOSED,
    USER_APP_OPEN_SOURCE_CLICKED:
      jest.requireActual('@/lib/tracking').EVENT_NAMES
        .USER_APP_OPEN_SOURCE_CLICKED,
    POP_LOGIN: 'POP_LOGIN',
  },
  useTracking: () => ({
    trackEvent: mockTrackEventCallback,
  }),
}));

jest.mock('@/lib/shifu/shifu-runtime', () => ({
  shifu: {
    loginTools: {
      openLogin: jest.fn(),
    },
  },
}));

jest.mock('@/api', () => ({
  __esModule: true,
  default: {
    updateUserInfo: (...args: unknown[]) => mockUpdateUserInfo(...args),
  },
}));

jest.mock('@/store/use-system-store', () => ({
  useSystemStore: Object.assign(
    (selector: (state: typeof mockSystemState) => unknown) =>
      selector(mockSystemState),
    {
      getState: () => ({
        updateLanguage: jest.fn(),
      }),
    },
  ),
}));

jest.mock('../settings/CourseMemoryDialog', () => ({
  __esModule: true,
  default: ({
    courseId,
    previewMode,
  }: {
    courseId: string;
    previewMode: boolean;
  }) => (
    <div
      data-testid='course-memory'
      data-preview={String(previewMode)}
    >
      {courseId}
    </div>
  ),
}));

jest.mock('@/components/language-select', () => ({
  __esModule: true,
  default: jest.fn(jest.requireActual('@/components/language-select').default),
}));

jest.mock('@/lib/i18n-locales', () => ({
  ...jest.requireActual('@/lib/i18n-locales'),
  localeEntries: [
    ['en-US', { label: 'English' }],
    ['de-DE', { label: 'Deutsch' }],
  ],
  localeCodes: ['en-US', 'de-DE'],
}));

jest.mock('../settings/PasswordModal', () => ({
  __esModule: true,
  default: ({ open, mode }: { open: boolean; mode: 'set' | 'change' }) =>
    open ? <div data-testid={`${mode}-password-modal`} /> : null,
}));

jest.mock('@/components/ui/AlertDialog', () => ({
  AlertDialog: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
  AlertDialogAction: ({
    children,
    onClick,
  }: {
    children: React.ReactNode;
    onClick?: () => void;
  }) => <button onClick={onClick}>{children}</button>,
  AlertDialogCancel: ({ children }: { children: React.ReactNode }) => (
    <button>{children}</button>
  ),
  AlertDialogContent: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
  AlertDialogDescription: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
  AlertDialogFooter: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
  AlertDialogHeader: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
  AlertDialogTitle: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
}));

const AboutFocusHarness = ({
  surface,
  onFocusRestore,
}: {
  surface: 'admin' | 'learner';
  onFocusRestore: () => void;
}) => {
  const footerRef = React.useRef<NavFooterHandle | null>(null);
  const [menuOpen, setMenuOpen] = React.useState(false);
  return (
    <div data-testid='fullscreen-root'>
      <NavFooter
        ref={footerRef}
        onClick={() => setMenuOpen(open => !open)}
      />
      <MainMenuModal
        open={menuOpen}
        onClose={() => setMenuOpen(false)}
        surface={surface}
        onPersonalInfoClick={jest.fn()}
        onAboutCloseAutoFocus={() => {
          onFocusRestore();
          footerRef.current?.focus();
        }}
      />
    </div>
  );
};

const pointerDown = (
  target: Element,
  {
    pointerType = 'mouse',
    button = 0,
    ctrlKey = false,
  }: { pointerType?: string; button?: number; ctrlKey?: boolean } = {},
) =>
  fireEvent(
    target,
    Object.assign(
      new MouseEvent('pointerdown', { bubbles: true, button, ctrlKey }),
      {
        pointerType,
      },
    ),
  );

describe('MainMenuModal', () => {
  beforeEach(() => {
    mockTrackEvent.mockReset();
    mockTrackEventCallback = mockTrackEvent;
    mockRefreshUserInfo.mockReset();
    mockUpdateUserInfo.mockReset();
    mockUserStoreState.isLoggedIn = true;
    mockUserStoreState.userInfo = {
      mobile: '13800000000',
      email: 'user@example.com',
      is_creator: false,
      has_password: false,
    };
    mockEnvState.loginMethodsEnabled = ['password', 'phone'];
    mockEnvState.logoWideUrl = '';
    mockEnvState.logoHorizontal = '';
    mockSystemState.previewMode = false;
    mockEnvironment.appVersion = '2.3.3';
    mockEnvironment.appBuildSha = 'a1b2c3d4e5f678901234567890123456789012345';
    mockVersionLabel = 'Version';
    mockAboutLabel = 'About';
    mockOpenSourceLabel = 'Open source';
    (i18n.changeLanguage as jest.Mock).mockClear();
  });

  test.each([
    ['admin', false, false],
    ['admin', true, true],
    ['learner', false, true],
    ['learner', true, false],
  ] as const)(
    'opens and tracks About for surface=%s member=%s mobile=%s',
    (surface, member, mobileStyle) => {
      mockUserStoreState.isLoggedIn = member;
      let versionPresentAtEmission = false;
      mockTrackEvent.mockImplementation(() => {
        const dialog = screen.queryByRole('dialog', { name: 'About' });
        versionPresentAtEmission = !!(
          dialog && within(dialog).queryByText('v2.3.3 (a1b2c3d)')
        );
      });
      const onClose = jest.fn();
      render(
        <MainMenuModal
          open
          surface={surface}
          mobileStyle={mobileStyle}
          onClose={onClose}
          onPersonalInfoClick={jest.fn()}
        />,
      );

      const aboutButton = screen.getByRole('button', { name: 'About' });
      expect(aboutButton).toHaveAttribute('type', 'button');
      expect(aboutButton.nextElementSibling).toHaveTextContent(
        member ? 'module.user.logout' : 'module.user.login',
      );
      expect(screen.queryByText(/v2\.3\.3/)).not.toBeInTheDocument();
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
      expect(mockTrackEvent).not.toHaveBeenCalled();

      fireEvent.click(aboutButton);

      const dialog = screen.getByRole('dialog', { name: 'About' });
      const build = within(dialog).getByText('v2.3.3 (a1b2c3d)');
      const version = build.parentElement;
      expect(version).toHaveTextContent('Version v2.3.3 (a1b2c3d)');
      expect(build).toHaveAttribute('dir', 'ltr');
      expect(version).not.toHaveAttribute('role');
      expect(version).not.toHaveAttribute('tabindex');
      expect(dialog).toHaveAccessibleDescription('Version v2.3.3 (a1b2c3d)');
      expect(onClose).toHaveBeenCalledTimes(1);
      expect(mockTrackEvent).toHaveBeenCalledTimes(1);
      expect(versionPresentAtEmission).toBe(true);
      expect(mockTrackEvent).toHaveBeenCalledWith('user_app_about_viewed', {
        surface,
      });
      expect(Object.keys(mockTrackEvent.mock.calls[0][1])).toEqual(['surface']);
      for (const field of [
        'version',
        'sha',
        'user_id',
        'account_id',
        'course_id',
        'mobile',
        'email',
        'title',
        'url',
        'error',
      ]) {
        expect(mockTrackEvent.mock.calls[0][1]).not.toHaveProperty(field);
      }
    },
  );

  test.each([
    [
      'wide URL',
      'https://cdn.example.com/wide.png',
      'https://cdn.example.com/legacy.png',
    ],
    ['legacy horizontal URL', '', 'https://cdn.example.com/legacy.png'],
    ['bundled default', '', ''],
  ])(
    'shows the configured About logo with %s',
    (_scenario, wideUrl, horizontalUrl) => {
      mockEnvState.logoWideUrl = wideUrl;
      mockEnvState.logoHorizontal = horizontalUrl;
      render(
        <MainMenuModal
          open
          surface='admin'
          onPersonalInfoClick={jest.fn()}
        />,
      );
      fireEvent.click(screen.getByRole('button', { name: 'About' }));

      const dialog = screen.getByRole('dialog', { name: 'About' });
      const logo = dialog.querySelector('img');
      expect(logo).toHaveAttribute(
        'src',
        wideUrl || horizontalUrl || DEFAULT_WIDE_LOGO.src,
      );
      expect(logo).toHaveAttribute('alt', '');
      expect(logo?.closest('a')).toBeNull();
    },
  );

  test.each([
    ['admin', true],
    ['admin', false],
    ['learner', true],
    ['learner', false],
  ] as const)(
    'tracks each open-source link activation for surface=%s member=%s',
    (surface, member) => {
      mockUserStoreState.isLoggedIn = member;
      const props = {
        open: true,
        surface,
        onPersonalInfoClick: jest.fn(),
      };
      const { rerender } = render(<MainMenuModal {...props} />);
      expect(
        screen.queryByRole('link', { name: 'Open source' }),
      ).not.toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: 'About' }));
      rerender(
        <MainMenuModal
          {...props}
          mobileStyle
        />,
      );
      expect(mockTrackEvent.mock.calls).toEqual([
        ['user_app_about_viewed', { surface }],
      ]);

      const dialog = screen.getByRole('dialog', { name: 'About' });
      const link = within(dialog).getByRole('link', { name: 'Open source' });
      expect(link).toHaveAttribute(
        'href',
        'https://github.com/ai-shifu/ai-shifu',
      );
      expect(link).toHaveAttribute('target', '_blank');
      expect(link).toHaveAttribute('rel', 'noopener noreferrer');

      expect(fireEvent.click(link)).toBe(true);
      expect(fireEvent.click(link)).toBe(true);

      expect(mockTrackEvent.mock.calls).toEqual([
        ['user_app_about_viewed', { surface }],
        ['user_app_open_source_clicked', { surface }],
        ['user_app_open_source_clicked', { surface }],
      ]);
      const clickPayload = mockTrackEvent.mock.calls[1][1];
      expect(Object.keys(clickPayload)).toEqual(['surface']);
      for (const field of [
        'url',
        'title',
        'user_id',
        'email',
        'mobile',
        'error',
      ]) {
        expect(clickPayload).not.toHaveProperty(field);
      }
      expect(dialog).toBeInTheDocument();
    },
  );

  test.each(['learner', 'admin'] as const)(
    'keeps the open-source link usable with preview mode on %s',
    surface => {
      mockSystemState.previewMode = true;
      render(
        <MainMenuModal
          open
          surface={surface}
          onPersonalInfoClick={jest.fn()}
        />,
      );
      fireEvent.click(screen.getByRole('button', { name: 'About' }));
      mockTrackEvent.mockClear();
      const link = screen.getByRole('link', { name: 'Open source' });
      expect(fireEvent.click(link)).toBe(true);
      expect(link).toHaveAttribute(
        'href',
        'https://github.com/ai-shifu/ai-shifu',
      );
      expect(mockTrackEvent.mock.calls).toEqual(
        surface === 'admin'
          ? [['user_app_open_source_clicked', { surface }]]
          : [],
      );
    },
  );

  test.each(['throws', 'rejects'])(
    'allows open-source link navigation when analytics %s',
    async failure => {
      render(
        <MainMenuModal
          open
          surface='admin'
          onPersonalInfoClick={jest.fn()}
        />,
      );
      fireEvent.click(screen.getByRole('button', { name: 'About' }));
      mockTrackEvent.mockClear();
      if (failure === 'throws') {
        mockTrackEvent.mockImplementationOnce(() => {
          throw new Error('Analytics unavailable');
        });
      } else {
        mockTrackEvent.mockRejectedValueOnce(
          new Error('Analytics unavailable'),
        );
      }

      const link = screen.getByRole('link', { name: 'Open source' });
      await act(async () => {
        expect(fireEvent.click(link)).toBe(true);
      });
      expect(link).toHaveAttribute(
        'href',
        'https://github.com/ai-shifu/ai-shifu',
      );
      expect(link).toHaveAttribute('target', '_blank');
      expect(mockTrackEvent.mock.calls).toEqual([
        ['user_app_open_source_clicked', { surface: 'admin' }],
      ]);
      expect(screen.getByRole('dialog', { name: 'About' })).toBeInTheDocument();
    },
  );

  test.each([
    ['ar-SA', arabicMenus],
    ['de-DE', germanMenus],
    ['en-US', englishMenus],
    ['es-ES', spanishMenus],
    ['fr-FR', frenchMenus],
    ['th-TH', thaiMenus],
    ['ur-PK', urduMenus],
    ['zh-CN', chineseMenus],
  ] as const)(
    'renders the localized About, version, and open-source labels for %s',
    (_locale, menus) => {
      mockVersionLabel = menus.navigationMenus.version;
      mockAboutLabel = menus.navigationMenus.about;
      mockOpenSourceLabel = menus.navigationMenus.openSource;
      render(
        <MainMenuModal
          open
          surface='learner'
          onPersonalInfoClick={jest.fn()}
        />,
      );
      fireEvent.click(
        screen.getByRole('button', { name: menus.navigationMenus.about }),
      );
      const dialog = screen.getByRole('dialog', {
        name: menus.navigationMenus.about,
      });
      expect(
        within(dialog).getByText('v2.3.3 (a1b2c3d)').parentElement,
      ).toHaveTextContent(`${menus.navigationMenus.version} v2.3.3 (a1b2c3d)`);
      expect(
        within(dialog).getByRole('link', {
          name: menus.navigationMenus.openSource,
        }),
      ).toHaveAttribute('href', 'https://github.com/ai-shifu/ai-shifu');
    },
  );

  test('shows only the release version when the build SHA is unavailable', () => {
    mockEnvironment.appBuildSha = '';
    render(
      <MainMenuModal
        open
        surface='admin'
        onPersonalInfoClick={jest.fn()}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: 'About' }));
    expect(screen.getByText('v2.3.3').parentElement).toHaveTextContent(
      /^Version v2\.3\.3$/,
    );
    expect(mockTrackEvent).toHaveBeenCalledWith('user_app_about_viewed', {
      surface: 'admin',
    });
  });

  test('opens About without rendering or tracking an unavailable version', () => {
    mockEnvironment.appVersion = '';
    render(
      <MainMenuModal
        open
        surface='admin'
        onPersonalInfoClick={jest.fn()}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: 'About' }));
    expect(screen.getByRole('dialog', { name: 'About' })).toBeInTheDocument();
    expect(screen.queryByText('Version')).not.toBeInTheDocument();
    expect(screen.queryByText(/a1b2c3d/)).not.toBeInTheDocument();
    fireEvent.click(
      screen.getByRole('button', { name: 'component.header.close' }),
    );
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(mockTrackEvent).not.toHaveBeenCalled();
  });

  test('tracks once per About open and keeps it open when the menu closes', () => {
    const props = {
      surface: 'learner' as const,
      onPersonalInfoClick: jest.fn(),
    };
    const { rerender } = render(
      <MainMenuModal
        {...props}
        open={false}
      />,
    );
    expect(screen.queryByText('v2.3.3 (a1b2c3d)')).not.toBeInTheDocument();
    expect(mockTrackEvent).not.toHaveBeenCalled();

    rerender(
      <MainMenuModal
        {...props}
        open
      />,
    );
    expect(mockTrackEvent).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'About' }));
    mockAboutLabel = 'About this app';
    mockVersionLabel = 'App version';
    mockUserStoreState.isLoggedIn = false;
    mockTrackEventCallback = jest.fn((...args: unknown[]) =>
      mockTrackEvent(...args),
    );
    rerender(
      <MainMenuModal
        {...props}
        open
        mobileStyle
      />,
    );
    expect(mockTrackEvent).toHaveBeenCalledTimes(1);

    rerender(
      <MainMenuModal
        {...props}
        open={false}
      />,
    );
    expect(
      screen.getByRole('dialog', { name: 'About this app' }),
    ).toHaveAccessibleDescription('App version v2.3.3 (a1b2c3d)');
    expect(
      screen.queryByText('component.menus.navigationMenus.personalInfo'),
    ).not.toBeInTheDocument();
    expect(mockTrackEvent).toHaveBeenCalledTimes(1);

    fireEvent.click(
      screen.getByRole('button', { name: 'component.header.close' }),
    );
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    rerender(
      <MainMenuModal
        {...props}
        open
      />,
    );
    expect(mockTrackEvent).toHaveBeenCalledTimes(2);
    fireEvent.click(screen.getByRole('button', { name: 'About this app' }));
    expect(mockTrackEvent.mock.calls).toEqual([
      ['user_app_about_viewed', { surface: 'learner' }],
      ['user_app_about_closed', { surface: 'learner', method: 'close_button' }],
      ['user_app_about_viewed', { surface: 'learner' }],
    ]);
  });

  test('does not count Strict Mode effect replay as another About open', () => {
    render(
      <React.StrictMode>
        <MainMenuModal
          open
          surface='admin'
          onPersonalInfoClick={jest.fn()}
        />
      </React.StrictMode>,
    );
    expect(mockTrackEvent).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'About' }));
    expect(mockTrackEvent).toHaveBeenCalledTimes(1);
  });

  test.each([
    ['fullscreenElement', 'fullscreenchange'],
    ['webkitFullscreenElement', 'webkitfullscreenchange'],
  ])(
    'tracks once per About open while migrating the %s portal',
    (fullscreenProperty, fullscreenEvent) => {
      const originalDescriptor = Object.getOwnPropertyDescriptor(
        document,
        fullscreenProperty,
      );
      let fullscreenElement: Element | null = null;
      Object.defineProperty(document, fullscreenProperty, {
        configurable: true,
        get: () => fullscreenElement,
      });
      const { unmount } = render(
        <>
          <div data-testid='fullscreen-root' />
          <MainMenuModal
            open
            surface='learner'
            onPersonalInfoClick={jest.fn()}
          />
        </>,
      );

      try {
        const fullscreenRoot = screen.getByTestId('fullscreen-root');
        const setFullscreen = (element: Element | null) => {
          act(() => {
            fullscreenElement = element;
            document.dispatchEvent(new Event(fullscreenEvent));
          });
        };
        setFullscreen(fullscreenRoot);
        expect(mockTrackEvent).not.toHaveBeenCalled();
        fireEvent.click(screen.getByRole('button', { name: 'About' }));
        const firstDialog = screen.getByRole('dialog', { name: 'About' });
        expect(fullscreenRoot).toContainElement(firstDialog);
        expect(mockTrackEvent.mock.calls).toEqual([
          ['user_app_about_viewed', { surface: 'learner' }],
        ]);

        setFullscreen(null);
        const windowedDialog = screen.getByRole('dialog', { name: 'About' });
        expect(windowedDialog).not.toBe(firstDialog);
        expect(firstDialog).not.toBeInTheDocument();
        expect(fullscreenRoot).not.toContainElement(windowedDialog);
        expect(mockTrackEvent).toHaveBeenCalledTimes(1);

        setFullscreen(fullscreenRoot);
        const fullscreenDialog = screen.getByRole('dialog', { name: 'About' });
        expect(fullscreenDialog).not.toBe(windowedDialog);
        expect(windowedDialog).not.toBeInTheDocument();
        expect(fullscreenRoot).toContainElement(fullscreenDialog);
        expect(mockTrackEvent).toHaveBeenCalledTimes(1);

        fireEvent.click(
          screen.getByRole('button', { name: 'component.header.close' }),
        );
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: 'About' }));
        expect(fullscreenRoot).toContainElement(
          screen.getByRole('dialog', { name: 'About' }),
        );
        expect(mockTrackEvent.mock.calls).toEqual([
          ['user_app_about_viewed', { surface: 'learner' }],
          [
            'user_app_about_closed',
            { surface: 'learner', method: 'close_button' },
          ],
          ['user_app_about_viewed', { surface: 'learner' }],
        ]);
      } finally {
        unmount();
        if (originalDescriptor) {
          Object.defineProperty(
            document,
            fullscreenProperty,
            originalDescriptor,
          );
        } else {
          Reflect.deleteProperty(document, fullscreenProperty);
        }
      }
    },
  );

  test.each([
    ['admin', 'close'],
    ['admin', 'Escape'],
    ['learner', 'close'],
    ['learner', 'Escape'],
  ] as const)(
    'restores focus to the persistent %s footer after About %s',
    (surface, dismissal) => {
      jest.useFakeTimers();
      const onFocusRestore = jest.fn();
      const { unmount } = render(
        <AboutFocusHarness
          surface={surface}
          onFocusRestore={onFocusRestore}
        />,
      );

      try {
        const footer = screen
          .getByText('module.user.defaultUserName')
          .closest('[data-clickable]') as HTMLDivElement;
        expect(footer).toHaveAttribute('tabindex', '-1');
        fireEvent.click(footer);
        const aboutEntry = screen.getByRole('button', { name: 'About' });
        aboutEntry.focus();
        fireEvent.click(aboutEntry);
        expect(aboutEntry).not.toBeInTheDocument();
        const dialog = screen.getByRole('dialog', { name: 'About' });
        expect(dialog).toContainElement(document.activeElement as HTMLElement);
        const focusFooter = jest.spyOn(footer, 'focus');

        if (dismissal === 'Escape') {
          fireEvent.keyDown(dialog, { key: 'Escape' });
        } else {
          fireEvent.click(
            screen.getByRole('button', { name: 'component.header.close' }),
          );
        }
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
        expect(onFocusRestore).not.toHaveBeenCalled();
        act(() => jest.runOnlyPendingTimers());

        expect(footer).toHaveFocus();
        expect(onFocusRestore).toHaveBeenCalledTimes(1);
        expect(focusFooter).toHaveBeenCalledTimes(1);
        expect(focusFooter).toHaveBeenCalledWith({ preventScroll: true });
        expect(screen.queryByRole('button', { name: 'About' })).toBeNull();
        expect(mockTrackEvent.mock.calls).toEqual([
          ['user_app_about_viewed', { surface }],
          [
            'user_app_about_closed',
            {
              surface,
              method: dismissal === 'Escape' ? 'escape' : 'close_button',
            },
          ],
        ]);
      } finally {
        unmount();
        act(() => jest.runOnlyPendingTimers());
        jest.useRealTimers();
      }
    },
  );

  test.each([
    ['fullscreenElement', 'fullscreenchange', false],
    ['fullscreenElement', 'fullscreenchange', true],
    ['webkitFullscreenElement', 'webkitfullscreenchange', false],
    ['webkitFullscreenElement', 'webkitfullscreenchange', true],
  ] as const)(
    'restores footer focus only on close after %s/%s migration with immediateClose=%s',
    (fullscreenProperty, fullscreenEvent, immediateClose) => {
      jest.useFakeTimers();
      const originalDescriptor = Object.getOwnPropertyDescriptor(
        document,
        fullscreenProperty,
      );
      let fullscreenElement: Element | null = null;
      Object.defineProperty(document, fullscreenProperty, {
        configurable: true,
        get: () => fullscreenElement,
      });
      const onFocusRestore = jest.fn();
      const { unmount } = render(
        <AboutFocusHarness
          surface='learner'
          onFocusRestore={onFocusRestore}
        />,
      );

      try {
        const fullscreenRoot = screen.getByTestId('fullscreen-root');
        const footer = screen
          .getByText('module.user.defaultUserName')
          .closest('[data-clickable]') as HTMLDivElement;
        const setFullscreen = (element: Element | null) => {
          act(() => {
            fullscreenElement = element;
            document.dispatchEvent(new Event(fullscreenEvent));
          });
        };
        fireEvent.click(footer);
        fireEvent.click(screen.getByRole('button', { name: 'About' }));

        for (const element of [fullscreenRoot, null, fullscreenRoot]) {
          const oldDialog = screen.getByRole('dialog', { name: 'About' });
          setFullscreen(element);
          const dialog = screen.getByRole('dialog', { name: 'About' });
          expect(dialog).not.toBe(oldDialog);
          expect(dialog).toContainElement(
            document.activeElement as HTMLElement,
          );
          if (!immediateClose) {
            act(() => jest.runOnlyPendingTimers());
            expect(dialog).toContainElement(
              document.activeElement as HTMLElement,
            );
            expect(onFocusRestore).not.toHaveBeenCalled();
          }
        }

        fireEvent.click(
          screen.getByRole('button', { name: 'component.header.close' }),
        );
        expect(onFocusRestore).not.toHaveBeenCalled();
        act(() => jest.runOnlyPendingTimers());
        expect(footer).toHaveFocus();
        expect(onFocusRestore).toHaveBeenCalledTimes(1);
        expect(mockTrackEvent.mock.calls).toEqual([
          ['user_app_about_viewed', { surface: 'learner' }],
          [
            'user_app_about_closed',
            { surface: 'learner', method: 'close_button' },
          ],
        ]);
      } finally {
        unmount();
        act(() => jest.runOnlyPendingTimers());
        jest.useRealTimers();
        if (originalDescriptor) {
          Object.defineProperty(
            document,
            fullscreenProperty,
            originalDescriptor,
          );
        } else {
          Reflect.deleteProperty(document, fullscreenProperty);
        }
      }
    },
  );

  test('closes About with Escape', () => {
    render(
      <MainMenuModal
        open
        surface='admin'
        onPersonalInfoClick={jest.fn()}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: 'About' }));
    const dialog = screen.getByRole('dialog', { name: 'About' });
    fireEvent.keyDown(dialog, { key: 'Escape' });
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(mockTrackEvent.mock.calls).toEqual([
      ['user_app_about_viewed', { surface: 'admin' }],
      ['user_app_about_closed', { surface: 'admin', method: 'escape' }],
    ]);
  });

  test.each([
    ['admin', true],
    ['admin', false],
    ['learner', true],
    ['learner', false],
  ] as const)(
    'dismisses About outside and restores footer focus for surface=%s member=%s',
    (surface, member) => {
      jest.useFakeTimers();
      mockUserStoreState.isLoggedIn = member;
      const onFocusRestore = jest.fn();
      const { unmount } = render(
        <AboutFocusHarness
          surface={surface}
          onFocusRestore={onFocusRestore}
        />,
      );

      try {
        const footer = screen
          .getByText(
            member ? 'module.user.defaultUserName' : 'module.user.notLogin',
          )
          .closest('[data-clickable]') as HTMLDivElement;
        fireEvent.click(footer);
        fireEvent.click(screen.getByRole('button', { name: 'About' }));
        act(() => jest.runOnlyPendingTimers());
        const closingDialog = screen.getByRole('dialog');
        mockTrackEvent.mockImplementationOnce(() => {
          // A second dismiss callback can run before the accepted close commits.
          fireEvent.keyDown(closingDialog, { key: 'Escape' });
        });
        pointerDown(document.body);
        fireEvent.click(document.body);
        pointerDown(document.body);
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
        act(() => jest.runOnlyPendingTimers());
        expect(footer).toHaveFocus();
        expect(onFocusRestore).toHaveBeenCalledTimes(1);
        expect(mockTrackEvent.mock.calls).toEqual([
          ['user_app_about_viewed', { surface }],
          ['user_app_about_closed', { surface, method: 'outside' }],
        ]);
        const closePayload = mockTrackEvent.mock.calls[1][1];
        expect(Object.keys(closePayload)).toEqual(['surface', 'method']);
        for (const field of [
          'version',
          'sha',
          'user_id',
          'account_id',
          'course_id',
          'mobile',
          'email',
          'title',
          'url',
          'pointerType',
          'error',
        ]) {
          expect(closePayload).not.toHaveProperty(field);
        }

        fireEvent.click(footer);
        fireEvent.click(screen.getByRole('button', { name: 'About' }));
        fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' });
        act(() => jest.runOnlyPendingTimers());
        expect(onFocusRestore).toHaveBeenCalledTimes(2);
        expect(mockTrackEvent.mock.calls).toEqual([
          ['user_app_about_viewed', { surface }],
          ['user_app_about_closed', { surface, method: 'outside' }],
          ['user_app_about_viewed', { surface }],
          ['user_app_about_closed', { surface, method: 'escape' }],
        ]);
      } finally {
        unmount();
        act(() => jest.runOnlyPendingTimers());
        jest.useRealTimers();
      }
    },
  );

  test('ignores internal and prevented outside interactions before a close-button dismissal', () => {
    jest.useFakeTimers();
    const { unmount } = render(
      <MainMenuModal
        open
        surface='admin'
        onPersonalInfoClick={jest.fn()}
      />,
    );
    try {
      fireEvent.click(screen.getByRole('button', { name: 'About' }));
      act(() => jest.runOnlyPendingTimers());
      const dialog = screen.getByRole('dialog');
      pointerDown(dialog);
      fireEvent.click(dialog);
      pointerDown(document.body, { button: 2 });
      pointerDown(document.body, { button: 0, ctrlKey: true });
      expect(dialog).toBeInTheDocument();
      expect(mockTrackEvent.mock.calls).toEqual([
        ['user_app_about_viewed', { surface: 'admin' }],
      ]);
      fireEvent.click(
        screen.getByRole('button', { name: 'component.header.close' }),
      );
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
      expect(mockTrackEvent.mock.calls).toEqual([
        ['user_app_about_viewed', { surface: 'admin' }],
        ['user_app_about_closed', { surface: 'admin', method: 'close_button' }],
      ]);
    } finally {
      unmount();
      act(() => jest.runOnlyPendingTimers());
      jest.useRealTimers();
    }
  });

  test('waits for the accepted click before dismissing an outside touch', () => {
    jest.useFakeTimers();
    const { unmount } = render(
      <MainMenuModal
        open
        surface='learner'
        mobileStyle
        onPersonalInfoClick={jest.fn()}
      />,
    );
    try {
      fireEvent.click(screen.getByRole('button', { name: 'About' }));
      act(() => jest.runOnlyPendingTimers());
      pointerDown(document.body, { pointerType: 'touch' });
      expect(screen.getByRole('dialog')).toBeInTheDocument();
      expect(mockTrackEvent.mock.calls).toEqual([
        ['user_app_about_viewed', { surface: 'learner' }],
      ]);
      fireEvent.click(document.body);
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
      expect(mockTrackEvent.mock.calls).toEqual([
        ['user_app_about_viewed', { surface: 'learner' }],
        ['user_app_about_closed', { surface: 'learner', method: 'outside' }],
      ]);
    } finally {
      unmount();
      act(() => jest.runOnlyPendingTimers());
      jest.useRealTimers();
    }
  });

  test('does not count unmounting an open About as a dismissal', () => {
    const { unmount } = render(
      <MainMenuModal
        open
        surface='admin'
        onPersonalInfoClick={jest.fn()}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: 'About' }));
    unmount();
    expect(mockTrackEvent.mock.calls).toEqual([
      ['user_app_about_viewed', { surface: 'admin' }],
    ]);
  });

  test.each(['throws', 'rejects'])(
    'dismisses outside and restores focus when close analytics %s',
    async failure => {
      jest.useFakeTimers();
      const onFocusRestore = jest.fn();
      const { unmount } = render(
        <AboutFocusHarness
          surface='admin'
          onFocusRestore={onFocusRestore}
        />,
      );
      try {
        const footer = screen
          .getByText('module.user.defaultUserName')
          .closest('[data-clickable]') as HTMLDivElement;
        fireEvent.click(footer);
        fireEvent.click(screen.getByRole('button', { name: 'About' }));
        act(() => jest.runOnlyPendingTimers());
        if (failure === 'throws') {
          mockTrackEvent.mockImplementationOnce(() => {
            throw new Error('Analytics unavailable');
          });
        } else {
          mockTrackEvent.mockRejectedValueOnce(
            new Error('Analytics unavailable'),
          );
        }
        await act(async () => {
          pointerDown(document.body);
        });
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
        act(() => jest.runOnlyPendingTimers());
        expect(footer).toHaveFocus();
        expect(onFocusRestore).toHaveBeenCalledTimes(1);
        expect(mockTrackEvent).toHaveBeenLastCalledWith(
          'user_app_about_closed',
          {
            surface: 'admin',
            method: 'outside',
          },
        );
      } finally {
        unmount();
        act(() => jest.runOnlyPendingTimers());
        jest.useRealTimers();
      }
    },
  );

  test.each(['learner', 'admin'] as const)(
    'excludes learner preview only from About tracking on %s',
    surface => {
      mockSystemState.previewMode = true;
      render(
        <MainMenuModal
          open
          surface={surface}
          onPersonalInfoClick={jest.fn()}
        />,
      );
      fireEvent.click(screen.getByRole('button', { name: 'About' }));
      expect(screen.getByText('v2.3.3 (a1b2c3d)')).toBeInTheDocument();
      fireEvent.click(
        screen.getByRole('button', { name: 'component.header.close' }),
      );
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
      expect(mockTrackEvent.mock.calls).toEqual(
        surface === 'admin'
          ? [
              ['user_app_about_viewed', { surface }],
              ['user_app_about_closed', { surface, method: 'close_button' }],
            ]
          : [],
      );
    },
  );

  test.each(['throws', 'rejects'])(
    'keeps About usable when analytics %s',
    async failure => {
      if (failure === 'throws') {
        mockTrackEvent.mockImplementationOnce(() => {
          throw new Error('Analytics unavailable');
        });
      } else {
        mockTrackEvent.mockRejectedValueOnce(
          new Error('Analytics unavailable'),
        );
      }

      render(
        <MainMenuModal
          open
          surface='admin'
          onPersonalInfoClick={jest.fn()}
        />,
      );
      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: 'About' }));
      });
      expect(screen.getByText('v2.3.3 (a1b2c3d)')).toBeInTheDocument();
      expect(mockTrackEvent).toHaveBeenCalledTimes(1);
      fireEvent.click(
        screen.getByRole('button', { name: 'component.header.close' }),
      );
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'About' })).toBeInTheDocument();
    },
  );

  test.each([
    { member: true, previewMode: false },
    { member: false, previewMode: false },
    { member: true, previewMode: true },
  ])(
    'opens course memory once on double click (member=$member, preview=$previewMode)',
    ({ member, previewMode }) => {
      mockUserStoreState.isLoggedIn = member;
      mockSystemState.previewMode = previewMode;
      const close = jest.fn();
      render(
        <MainMenuModal
          open
          surface='learner'
          courseId='course-id'
          onClose={close}
          onPersonalInfoClick={jest.fn()}
        />,
      );
      const entry = screen.getByRole('button', {
        name: 'module.settings.memoryTitle',
      });
      expect(screen.queryByTestId('course-memory')).not.toBeInTheDocument();
      fireEvent.click(entry);
      fireEvent.click(entry);
      const dialog = screen.getByTestId('course-memory');
      expect(dialog).toHaveTextContent('course-id');
      expect(dialog).toHaveAttribute('data-preview', String(previewMode));
      expect(close).toHaveBeenCalledTimes(1);
    },
  );

  test.each(['admin', 'no-course'])(
    'excludes %s from memory management',
    excluded => {
      render(
        <MainMenuModal
          open
          surface={excluded === 'admin' ? 'admin' : 'learner'}
          courseId={excluded === 'no-course' ? undefined : 'course-id'}
          onPersonalInfoClick={jest.fn()}
        />,
      );
      expect(
        screen.queryByRole('button', { name: 'module.settings.memoryTitle' }),
      ).not.toBeInTheDocument();
      expect(screen.queryByTestId('course-memory')).not.toBeInTheDocument();
      if (excluded === 'admin') {
        expect(
          screen.queryByRole('button', {
            name: 'component.menus.navigationMenus.createCourse',
          }),
        ).not.toBeInTheDocument();
      } else {
        expect(
          screen.getByRole('button', {
            name: 'component.menus.navigationMenus.createCourse',
          }),
        ).toBeInTheDocument();
      }
    },
  );

  test.each([
    {
      scenario: 'non-teacher learner',
      surface: 'learner' as const,
      isCreator: false,
      sceneLabel: 'component.menus.navigationMenus.createCourse',
      excludedSceneLabels: [
        'component.menus.navigationMenus.adminConsole',
        'component.menus.navigationMenus.onboardingGuide',
      ],
    },
    {
      scenario: 'teacher learner',
      surface: 'learner' as const,
      isCreator: true,
      sceneLabel: 'component.menus.navigationMenus.adminConsole',
      excludedSceneLabels: [
        'component.menus.navigationMenus.createCourse',
        'component.menus.navigationMenus.onboardingGuide',
      ],
    },
    {
      scenario: 'admin',
      surface: 'admin' as const,
      isCreator: false,
      sceneLabel: null,
      excludedSceneLabels: [
        'component.menus.navigationMenus.createCourse',
        'component.menus.navigationMenus.adminConsole',
      ],
    },
  ])(
    'renders shared rows in order with only the $scenario scene entry',
    ({ surface, isCreator, sceneLabel, excludedSceneLabels }) => {
      mockUserStoreState.userInfo = {
        mobile: '13800000000',
        email: 'user@example.com',
        is_creator: isCreator,
        has_password: false,
      };

      render(
        <MainMenuModal
          open
          onClose={jest.fn()}
          onPersonalInfoClick={jest.fn()}
          surface={surface}
          courseId='course-id'
        />,
      );

      const personalInfoButton = screen.getByRole('button', {
        name: 'component.menus.navigationMenus.personalInfo',
      });
      const menuText = personalInfoButton.parentElement?.textContent ?? '';
      const expectedLabels = [
        ...(sceneLabel ? ['module.settings.memoryTitle', sceneLabel] : []),
        'component.menus.navigationMenus.personalInfo',
        'component.menus.navigationMenus.language',
        'module.settings.setPassword',
        'module.settings.sessions',
        'About',
        'module.user.logout',
      ];
      const positions = expectedLabels.map(label => menuText.indexOf(label));

      expect(positions.every(position => position >= 0)).toBe(true);
      expect(positions).toEqual([...positions].sort((a, b) => a - b));
      const languageTrigger = screen.getByRole('combobox', {
        name: 'component.menus.navigationMenus.language',
      });
      const languageLabel = within(languageTrigger).getByText(
        'component.menus.navigationMenus.language',
      );
      expect(within(languageTrigger).getByText('English')).toBeVisible();
      fireEvent.click(languageLabel);
      expect(languageTrigger).toHaveAttribute('aria-expanded', 'true');
      expect(screen.getByRole('option', { name: 'Deutsch' })).toBeVisible();
      expect(
        jest.mocked(LanguageSelect).mock.lastCall?.[0].analyticsSurface,
      ).toBe(surface === 'admin' ? 'admin_menu' : 'learner_menu');
      fireEvent.keyDown(screen.getByRole('listbox'), { key: 'Escape' });
      expect(languageTrigger).toHaveAttribute('aria-expanded', 'false');
      fireEvent.keyDown(languageTrigger, { key: 'Enter' });
      expect(screen.getByRole('listbox')).toBeVisible();
      fireEvent.keyDown(screen.getByRole('listbox'), { key: 'Escape' });
      expect(
        screen.getByRole('button', { name: 'module.settings.setPassword' }),
      ).toBeInTheDocument();
      expect(
        screen.queryByText(
          'component.menus.navigationMenus.learningAndTeaching',
        ),
      ).not.toBeInTheDocument();
      if (sceneLabel) {
        expect(
          screen.getByRole('button', { name: sceneLabel }),
        ).toBeInTheDocument();
      } else {
        expect(
          screen.queryByRole('button', { name: 'module.settings.memoryTitle' }),
        ).not.toBeInTheDocument();
      }
      excludedSceneLabels.forEach(excludedSceneLabel => {
        expect(screen.queryByText(excludedSceneLabel)).not.toBeInTheDocument();
      });
    },
  );

  test('keeps the globe on the sign-in trigger and opens its language choices by keyboard', () => {
    render(
      <LanguageSelect
        analyticsSurface='login'
        variant='login'
      />,
    );
    const trigger = screen.getByRole('combobox', {
      name: 'component.menus.navigationMenus.language',
    });
    expect(trigger.querySelector('svg.lucide-globe')).toHaveAttribute(
      'aria-hidden',
      'true',
    );
    fireEvent.keyDown(trigger, { key: 'Enter' });
    expect(screen.getByRole('option', { name: 'Deutsch' })).toBeVisible();
  });

  test.each(['learner_menu', 'admin_menu'] as const)(
    'counts a changed locale only after a completed hover-open selection on %s',
    surface => {
      jest.useFakeTimers();
      try {
        const onSetLanguage = jest.fn();
        const { rerender } = render(
          <LanguageSelect
            analyticsSurface={surface}
            onSetLanguage={onSetLanguage}
          />,
        );
        const trigger = screen.getByRole('combobox');
        const move = (pointerType: string) =>
          fireEvent(
            trigger,
            Object.assign(new MouseEvent('pointermove', { bubbles: true }), {
              pointerType,
            }),
          );
        const dwell = (ms = 200) =>
          act(() => {
            jest.advanceTimersByTime(ms);
          });

        move('touch');
        dwell();
        expect(trigger).toHaveAttribute('aria-expanded', 'false');
        move('mouse');
        dwell(199);
        fireEvent.pointerOut(trigger, { relatedTarget: document.body });
        dwell();
        expect(trigger).toHaveAttribute('aria-expanded', 'false');

        move('mouse');
        dwell(199);
        expect(trigger).toHaveAttribute('aria-expanded', 'false');
        dwell(1);
        expect(trigger).toHaveAttribute('aria-expanded', 'true');
        fireEvent.click(screen.getByRole('option', { name: 'English' }));
        expect(mockTrackEvent).not.toHaveBeenCalled();

        move('mouse');
        dwell();
        fireEvent.click(trigger);
        expect(mockTrackEvent).not.toHaveBeenCalled();
        mockTrackEvent.mockImplementationOnce(() => {
          throw new Error('analytics offline');
        });
        fireEvent.click(screen.getByRole('option', { name: 'Deutsch' }));
        expect(onSetLanguage).toHaveBeenCalledWith('de-DE');
        expect(mockTrackEvent.mock.calls).toEqual([
          [
            'user_language_selected',
            { selected_locale: 'de-DE', surface, opened_by_hover: true },
          ],
        ]);

        rerender(
          <LanguageSelect
            analyticsSurface={surface}
            language='de-DE'
            onSetLanguage={onSetLanguage}
          />,
        );
        fireEvent.keyDown(trigger, { key: 'Enter' });
        fireEvent.click(screen.getByRole('option', { name: 'English' }));
        expect(trigger).toHaveAttribute('aria-expanded', 'false');
        expect(mockTrackEvent.mock.calls[1]).toEqual([
          'user_language_selected',
          { selected_locale: 'en-US', surface },
        ]);
      } finally {
        jest.useRealTimers();
      }
    },
  );

  test('hovering language keeps the current focus', () => {
    jest.useFakeTimers();
    const beforeLabel = 'Before';
    const afterLabel = 'After';
    try {
      render(
        <>
          <button type='button'>{beforeLabel}</button>
          <LanguageSelect
            analyticsSurface='learner_menu'
            onSetLanguage={jest.fn()}
          />
          <button type='button'>{afterLabel}</button>
        </>,
      );
      const before = screen.getByRole('button', { name: beforeLabel });
      const after = screen.getByRole('button', { name: afterLabel });
      const trigger = screen.getByRole('combobox');
      before.focus();
      expect(before).toHaveFocus();

      fireEvent(
        trigger,
        Object.assign(new MouseEvent('pointermove', { bubbles: true }), {
          pointerType: 'mouse',
        }),
      );
      act(() => {
        jest.advanceTimersByTime(200);
      });

      expect(trigger).toHaveAttribute('aria-expanded', 'true');
      expect(screen.getByRole('listbox')).toBeVisible();
      expect(before).toHaveFocus();
      expect(screen.getByRole('option', { name: 'English' })).not.toHaveFocus();

      expect(screen.getByRole('listbox')).toBeVisible();
      fireEvent.keyDown(document, { key: 'Escape' });
      expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
      expect(before).toHaveFocus();

      // Focus movement is separate so it cannot dismiss the list before Escape.
      fireEvent(
        trigger,
        Object.assign(new MouseEvent('pointermove', { bubbles: true }), {
          pointerType: 'mouse',
        }),
      );
      act(() => {
        jest.advanceTimersByTime(200);
      });
      expect(screen.getByRole('listbox')).toBeVisible();
      act(() => {
        after.focus();
      });
      act(() => {
        jest.advanceTimersByTime(0);
      });
      expect(after).toHaveFocus();
    } finally {
      jest.useRealTimers();
    }
  });

  const openHoverLanguageList = () => {
    const trigger = screen.getByRole('combobox', {
      name: 'component.menus.navigationMenus.language',
    });
    fireEvent(
      trigger,
      Object.assign(new MouseEvent('pointermove', { bubbles: true }), {
        pointerType: 'mouse',
      }),
    );
    act(() => {
      jest.advanceTimersByTime(200);
    });
    return trigger;
  };

  const clickWithMouse = (target: Element) => {
    pointerDown(target, { pointerType: 'mouse' });
    fireEvent.mouseDown(target);
    fireEvent.click(target);
  };

  const renderClosableAccountMenu = () => {
    const onClose = jest.fn();
    const Harness = () => {
      const [menuOpen, setMenuOpen] = React.useState(true);
      return (
        <MainMenuModal
          open={menuOpen}
          onClose={event => {
            onClose(event);
            setMenuOpen(false);
          }}
          onPersonalInfoClick={jest.fn()}
          surface='learner'
        />
      );
    };
    render(<Harness />);
    return onClose;
  };

  test('changes the locale from a full mouse click on a hovered language', () => {
    jest.useFakeTimers();
    try {
      const onClose = renderClosableAccountMenu();
      openHoverLanguageList();
      const deutsch = screen.getByRole('option', { name: 'Deutsch' });

      clickWithMouse(deutsch);

      expect(onClose).not.toHaveBeenCalled();
      expect(
        screen.getByRole('combobox', {
          name: 'component.menus.navigationMenus.language',
        }),
      ).toBeVisible();
      expect(i18n.changeLanguage).toHaveBeenCalledWith('de-DE');
      expect(mockTrackEvent).toHaveBeenCalledWith('user_language_selected', {
        selected_locale: 'de-DE',
        surface: 'learner_menu',
        opened_by_hover: true,
      });
      expect(JSON.stringify(mockTrackEvent.mock.calls)).not.toMatch(
        /Deutsch|https?:|email|token|title|error/,
      );
    } finally {
      jest.useRealTimers();
    }
  });

  test.each([
    ['a guest', false, false],
    ['learner preview', true, true],
  ] as const)(
    'counts a hovered language change for %s through the account menu',
    (_audience, isLoggedIn, previewMode) => {
      jest.useFakeTimers();
      try {
        mockUserStoreState.isLoggedIn = isLoggedIn;
        mockSystemState.previewMode = previewMode;
        const onClose = renderClosableAccountMenu();

        expect(
          screen.getByText(
            isLoggedIn ? 'module.user.logout' : 'module.user.login',
          ),
        ).toBeInTheDocument();
        openHoverLanguageList();
        clickWithMouse(screen.getByRole('option', { name: 'Deutsch' }));

        expect(onClose).not.toHaveBeenCalled();
        expect(i18n.changeLanguage).toHaveBeenCalledWith('de-DE');
        expect(mockTrackEvent.mock.calls).toEqual([
          [
            'user_language_selected',
            {
              selected_locale: 'de-DE',
              surface: 'learner_menu',
              opened_by_hover: true,
            },
          ],
        ]);
        expect(JSON.stringify(mockTrackEvent.mock.calls)).not.toMatch(
          /Deutsch|https?:|email|token|title|error|preview/,
        );
      } finally {
        jest.useRealTimers();
      }
    },
  );

  test('a page press closes the hover list and the account menu', () => {
    jest.useFakeTimers();
    try {
      const onClose = renderClosableAccountMenu();
      openHoverLanguageList();
      expect(screen.getByRole('listbox')).toBeVisible();

      clickWithMouse(document.body);

      expect(onClose).toHaveBeenCalled();
      expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
      expect(
        screen.queryByRole('combobox', {
          name: 'component.menus.navigationMenus.language',
        }),
      ).not.toBeInTheDocument();
      expect(i18n.changeLanguage).not.toHaveBeenCalled();
      expect(mockTrackEvent).not.toHaveBeenCalled();
    } finally {
      jest.useRealTimers();
    }
  });

  // Line from the language row (80, 50) to the submenu (300, 240). The samples
  // cross the rows under Language, then the empty gap, then the submenu.
  const DIAGONAL_LANGUAGE_PATH = [
    [106.4, 72.8],
    [150.4, 110.8],
    [212, 164],
    [238.4, 186.8],
    [289, 230.5],
  ] as const;

  const rect = (
    left: number,
    top: number,
    width: number,
    height: number,
  ): DOMRect =>
    ({
      x: left,
      y: top,
      left,
      top,
      width,
      height,
      right: left + width,
      bottom: top + height,
      toJSON() {
        return this;
      },
    }) as DOMRect;

  const installHitTestedPointer = () => {
    const rects = new Map<Element, DOMRect>();
    const nativeGetBoundingClientRect =
      HTMLElement.prototype.getBoundingClientRect;
    const getBoundingClientRect = jest
      .spyOn(HTMLElement.prototype, 'getBoundingClientRect')
      .mockImplementation(function (this: HTMLElement) {
        return rects.get(this) ?? nativeGetBoundingClientRect.call(this);
      });
    const nativeElementFromPoint = document.elementFromPoint;
    document.elementFromPoint = (x: number, y: number) => {
      const matches: Element[] = [];
      [document.documentElement, document.body].forEach(element => {
        const region = element.getBoundingClientRect();
        if (
          region.width > 0 &&
          region.height > 0 &&
          x >= region.left &&
          x <= region.right &&
          y >= region.top &&
          y <= region.bottom
        ) {
          matches.push(element);
        }
      });
      document.body.querySelectorAll('*').forEach(element => {
        const region = element.getBoundingClientRect();
        if (
          region.width > 0 &&
          region.height > 0 &&
          x >= region.left &&
          x <= region.right &&
          y >= region.top &&
          y <= region.bottom
        ) {
          matches.push(element);
        }
      });
      return matches.at(-1) ?? null;
    };

    const place = (element: Element, region: DOMRect) => {
      rects.set(element, region);
    };
    const movePointerTo = (x: number, y: number) => {
      const target = document.elementFromPoint(x, y);
      if (!target) {
        throw new Error(`no element at ${x},${y}`);
      }
      fireEvent(
        target,
        Object.assign(
          new MouseEvent('pointermove', {
            bubbles: true,
            clientX: x,
            clientY: y,
          }),
          { pointerType: 'mouse' },
        ),
      );
      return target;
    };
    const restore = () => {
      getBoundingClientRect.mockRestore();
      document.elementFromPoint = nativeElementFromPoint;
    };

    place(document.documentElement, rect(0, 0, 1280, 800));
    place(document.body, rect(0, 0, 1280, 800));
    return { place, movePointerTo, restore };
  };

  const renderPointerTravelMenu = () => {
    const onClose = jest.fn();
    render(
      <MainMenuModal
        open
        onClose={onClose}
        onPersonalInfoClick={jest.fn()}
        surface='admin'
      />,
    );
    const pointer = installHitTestedPointer();
    const trigger = screen.getByRole('combobox', {
      name: 'component.menus.navigationMenus.language',
    });
    const setPassword = screen.getByRole('button', {
      name: 'module.settings.setPassword',
    });
    const about = screen.getByRole('button', { name: 'About' });
    const accountMenu = about.parentElement?.parentElement;
    if (!(accountMenu instanceof HTMLElement)) {
      throw new Error('account menu missing');
    }
    pointer.place(accountMenu, rect(20, 20, 210, 260));
    pointer.place(trigger, rect(40, 40, 180, 50));
    pointer.place(setPassword, rect(40, 94, 180, 56));
    pointer.place(about, rect(40, 154, 180, 66));
    return { onClose, trigger, setPassword, about, accountMenu, ...pointer };
  };

  const openLanguageListForPointerTravel = (
    trigger: HTMLElement,
    place: (element: Element, region: DOMRect) => void,
  ) => {
    fireEvent(
      trigger,
      Object.assign(new MouseEvent('pointermove', { bubbles: true }), {
        pointerType: 'mouse',
      }),
    );
    act(() => {
      jest.advanceTimersByTime(200);
    });
    const list = screen.getByRole('listbox');
    place(list, rect(280, 40, 180, 220));
    return list;
  };

  const advancePointer = (ms: number) => {
    act(() => {
      jest.advanceTimersByTime(ms);
    });
  };

  test('keeps the language list open while the pointer travels diagonally across the gap', () => {
    jest.useFakeTimers();
    let restore = () => {};
    try {
      const travel = renderPointerTravelMenu();
      restore = travel.restore;
      const list = openLanguageListForPointerTravel(
        travel.trigger,
        travel.place,
      );
      expect(travel.accountMenu.contains(travel.trigger)).toBe(true);
      expect(travel.accountMenu.contains(travel.about)).toBe(true);
      expect(travel.accountMenu.contains(list)).toBe(false);

      const hits = DIAGONAL_LANGUAGE_PATH.map(([x, y]) => {
        const target = travel.movePointerTo(x, y);
        advancePointer(150);
        expect(travel.trigger).toHaveAttribute('aria-expanded', 'true');
        return target;
      });

      expect(hits).toEqual([
        travel.trigger,
        travel.setPassword,
        travel.about,
        document.body,
        list,
      ]);
      advancePointer(400);
      expect(travel.trigger).toHaveAttribute('aria-expanded', 'true');
      expect(screen.getByRole('listbox')).toBe(list);
      expect(travel.onClose).not.toHaveBeenCalled();
      expect(mockTrackEvent).not.toHaveBeenCalled();
    } finally {
      restore();
      jest.useRealTimers();
    }
  });

  test('pausing on a sibling setting closes only the language list', () => {
    jest.useFakeTimers();
    let restore = () => {};
    try {
      const travel = renderPointerTravelMenu();
      restore = travel.restore;
      openLanguageListForPointerTravel(travel.trigger, travel.place);

      expect(travel.movePointerTo(150.4, 110.8)).toBe(travel.setPassword);
      advancePointer(150);
      expect(travel.movePointerTo(212, 164)).toBe(travel.about);
      advancePointer(100);
      expect(travel.trigger).toHaveAttribute('aria-expanded', 'true');

      expect(travel.movePointerTo(160, 190)).toBe(travel.about);
      expect(travel.trigger).toHaveAttribute('aria-expanded', 'true');
      advancePointer(150);
      expect(travel.trigger).toHaveAttribute('aria-expanded', 'false');
      expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
      expect(travel.about).toBeVisible();
      expect(travel.onClose).not.toHaveBeenCalled();
      expect(mockTrackEvent).not.toHaveBeenCalled();
    } finally {
      restore();
      jest.useRealTimers();
    }
  });

  test.each(['mouse', 'touch'])(
    'keeps the picker and account menu open on a second %s press on Language',
    async pointerType => {
      const onClose = jest.fn();
      render(
        <MainMenuModal
          open
          onClose={onClose}
          onPersonalInfoClick={jest.fn()}
          surface='admin'
        />,
      );
      const trigger = screen.getByRole('combobox', {
        name: 'component.menus.navigationMenus.language',
      });
      const label = within(trigger).getByText(
        'component.menus.navigationMenus.language',
      );
      // jsdom omits the pointer capture API used by the select trigger.
      label.hasPointerCapture = () => false;
      const pressLabel = () => {
        pointerDown(label, { pointerType });
        fireEvent.mouseDown(label);
        fireEvent.click(label);
      };

      pressLabel();
      expect(screen.getByRole('listbox')).toBeVisible();
      screen.getByRole('option', { name: 'English' }).scrollIntoView =
        jest.fn();
      // The select registers its outside-press listener on the next task.
      await act(() => new Promise<void>(resolve => setTimeout(resolve, 0)));
      pressLabel();
      expect(screen.getByRole('listbox')).toBeVisible();
      expect(onClose).not.toHaveBeenCalled();
      expect(mockTrackEvent).not.toHaveBeenCalled();

      pointerDown(document.body, { pointerType });
      fireEvent.click(document.body);
      expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
      expect(onClose).toHaveBeenCalledTimes(1);
    },
  );

  test('opens set password from the unified admin menu', () => {
    render(
      <MainMenuModal
        open
        onClose={jest.fn()}
        onPersonalInfoClick={jest.fn()}
        surface='admin'
      />,
    );

    expect(
      screen.queryByText('component.menus.navigationMenus.createCourse'),
    ).not.toBeInTheDocument();

    fireEvent.click(
      screen.getByRole('button', { name: 'module.settings.setPassword' }),
    );

    expect(screen.getByTestId('set-password-modal')).toBeInTheDocument();
    expect(mockTrackEvent).toHaveBeenCalledWith('USER_MENU_SET_PASSWORD', {});
  });

  test.each(['learner', 'admin'] as const)(
    'shows login instead of logout on the %s surface for guests',
    surface => {
      mockUserStoreState.isLoggedIn = false;

      render(
        <MainMenuModal
          open
          onClose={jest.fn()}
          onPersonalInfoClick={jest.fn()}
          surface={surface}
        />,
      );

      expect(screen.getByText('module.user.login')).toBeInTheDocument();
      expect(screen.queryByText('module.user.logout')).not.toBeInTheDocument();
      expect(
        screen.queryByText('module.settings.setPassword'),
      ).not.toBeInTheDocument();
      expect(
        screen.queryByText('module.settings.changePassword'),
      ).not.toBeInTheDocument();
    },
  );

  test('does not show an onboarding entry in the admin menu', () => {
    render(
      <MainMenuModal
        open
        onClose={jest.fn()}
        onPersonalInfoClick={jest.fn()}
        surface='admin'
      />,
    );

    expect(
      screen.queryByText('component.menus.navigationMenus.onboardingGuide'),
    ).not.toBeInTheDocument();
  });

  test('hides set password entry when password login is unavailable', () => {
    mockEnvState.loginMethodsEnabled = ['phone'];

    render(
      <MainMenuModal
        open
        onClose={jest.fn()}
        onPersonalInfoClick={jest.fn()}
        surface='admin'
      />,
    );

    expect(
      screen.queryByText('module.settings.setPassword'),
    ).not.toBeInTheDocument();
  });

  test('hides set password entry when contact methods only contain whitespace', () => {
    mockUserStoreState.userInfo = {
      mobile: '   ',
      email: '\t',
      is_creator: false,
      has_password: false,
    };

    render(
      <MainMenuModal
        open
        onClose={jest.fn()}
        onPersonalInfoClick={jest.fn()}
        surface='admin'
      />,
    );

    expect(
      screen.queryByText('module.settings.setPassword'),
    ).not.toBeInTheDocument();
  });

  test.each([
    ['a username-only account', '', ''],
    ['a contact account that already has a password', '13800000000', ''],
  ])(
    'offers change password instead of set password for %s',
    (_, mobile, email) => {
      mockUserStoreState.userInfo = {
        mobile,
        email,
        is_creator: false,
        has_password: true,
      };

      render(
        <MainMenuModal
          open
          onClose={jest.fn()}
          onPersonalInfoClick={jest.fn()}
          surface='learner'
        />,
      );

      expect(
        screen.queryByText('module.settings.setPassword'),
      ).not.toBeInTheDocument();
      fireEvent.click(
        screen.getByRole('button', { name: 'module.settings.changePassword' }),
      );

      expect(screen.getByTestId('change-password-modal')).toBeInTheDocument();
      expect(mockTrackEvent).toHaveBeenCalledWith(
        'USER_MENU_CHANGE_PASSWORD',
        {},
      );
    },
  );

  test('opens the admin password dialog even when tracking throws and closes it on logout', () => {
    mockUserStoreState.userInfo.has_password = true;
    mockTrackEvent.mockImplementationOnce(() => {
      throw new Error('offline');
    });
    const menu = (
      <MainMenuModal
        open
        onClose={jest.fn()}
        onPersonalInfoClick={jest.fn()}
        surface='admin'
      />
    );
    const { rerender } = render(menu);
    fireEvent.click(
      screen.getByRole('button', { name: 'module.settings.changePassword' }),
    );
    expect(screen.getByTestId('change-password-modal')).toBeInTheDocument();
    mockUserStoreState.isLoggedIn = false;
    rerender(React.cloneElement(menu, { open: false }));
    expect(
      screen.queryByTestId('change-password-modal'),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText('module.settings.changePassword'),
    ).not.toBeInTheDocument();
  });

  test('hides change password when password login is unavailable', () => {
    mockEnvState.loginMethodsEnabled = ['phone'];
    mockUserStoreState.userInfo = {
      mobile: '',
      email: '',
      is_creator: false,
      has_password: true,
    };

    render(
      <MainMenuModal
        open
        onClose={jest.fn()}
        onPersonalInfoClick={jest.fn()}
        surface='learner'
      />,
    );

    expect(
      screen.queryByText('module.settings.changePassword'),
    ).not.toBeInTheDocument();
  });

  test('closes the menu before opening personalization settings', () => {
    const calls: string[] = [];

    render(
      <MainMenuModal
        open
        onClose={() => calls.push('close-menu')}
        onPersonalInfoClick={() => calls.push('open-profile')}
        surface='admin'
      />,
    );

    fireEvent.click(
      screen.getByRole('button', {
        name: 'component.menus.navigationMenus.personalInfo',
      }),
    );

    expect(calls).toEqual(['close-menu', 'open-profile']);
    expect(mockTrackEvent).toHaveBeenCalledWith('USER_MENU_PERSONALIZED', {});
  });
});
