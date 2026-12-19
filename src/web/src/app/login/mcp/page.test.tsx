jest.unmock('i18next');

import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import i18next from 'i18next';
import ICU from 'i18next-icu';
import Page from './page';
import localeMetadata from '../../../../../i18n/locales.json';

const mockRouter = { replace: jest.fn() };
const mockParams = new URLSearchParams('request=private-ticket');
const mockState = {
  isInitialized: true,
  isLoggedIn: true,
};
const mockTrack = jest.fn();
const mockAssign = jest.fn();
const originalLocation = window.location;
let mockTracker: typeof mockTrack | undefined = mockTrack;
let mockTranslate: (
  key: string,
  options?: Record<string, string>,
) => string = key => key;
jest.mock('next/navigation', () => ({
  useRouter: () => mockRouter,
  useSearchParams: () => mockParams,
}));
jest.mock('@/store', () => ({
  useUserStore: (select: (s: typeof mockState) => unknown) => select(mockState),
}));
jest.mock('react-i18next', () => ({
  useTranslation: () => ({ t: mockTranslate }),
}));
jest.mock('@/hooks/use-tracking', () => ({
  useTracking: () => ({ trackEvent: mockTracker }),
  EVENT_NAMES: { MCP_CONSENT: 'mcp_consent' },
}));

const mockGet = jest.fn();
const mockPost = jest.fn();
jest.mock('@/lib/request', () => ({
  __esModule: true,
  default: {
    get: (...args: unknown[]) => mockGet(...args),
    post: (...args: unknown[]) => mockPost(...args),
  },
}));
beforeEach(() => {
  jest.clearAllMocks();
  mockState.isLoggedIn = true;
  mockTranslate = key => key;
  mockGet.mockReset();
  mockPost.mockReset();
  mockTracker = mockTrack;
  mockTrack.mockRejectedValue(new Error('analytics offline'));
  Object.defineProperty(window, 'location', {
    configurable: true,
    value: { ...originalLocation, assign: mockAssign },
  });
});
afterEach(() => {
  Object.defineProperty(window, 'location', {
    configurable: true,
    value: originalLocation,
  });
});

it.each(Object.keys(localeMetadata.locales))(
  'renders the requesting client in %s using the production ICU format',
  async locale => {
    const auth = jest.requireActual(
      `../../../../../i18n/${locale}/modules/auth.json`,
    );
    const i18n = i18next.createInstance().use(new ICU());
    await i18n.init({
      lng: locale,
      fallbackLng: false,
      resources: { [locale]: { translation: { module: { auth } } } },
    });
    mockTranslate = (key, options) => i18n.t(key, options);
    mockGet.mockResolvedValueOnce({
      client: 'WorkBuddy',
      scope: 'courses:read',
    });

    render(<Page />);

    expect(await screen.findByText(/WorkBuddy/)).toBeVisible();
    expect(screen.queryByText(/\{+client\}+/)).not.toBeInTheDocument();
  },
);

it('returns a signed-out user to this request after login', async () => {
  mockState.isLoggedIn = false;
  render(<Page />);
  await waitFor(() =>
    expect(mockRouter.replace).toHaveBeenCalledWith(
      '/login?redirect=%2Flogin%2Fmcp%3Frequest%3Dprivate-ticket',
    ),
  );
  expect(mockGet).not.toHaveBeenCalled();
  expect(mockTrack).not.toHaveBeenCalled();
});

it.each([
  [true, 'approved'],
  [false, 'denied'],
] as const)(
  'submits decision %s once and emits only the outcome',
  async (approve, phase) => {
    mockGet.mockResolvedValueOnce({
      client: 'client.example',
      scope: 'courses:read',
    });
    const redirectUri = approve
      ? window.location.origin + '/#granted'
      : window.location.origin + '/?error=access_denied';
    mockPost.mockResolvedValueOnce({ redirect_uri: redirectUri });
    render(<Page />);
    expect(await screen.findByText('module.auth.mcpRead')).toBeTruthy();
    const button = screen.getByRole('button', {
      name: approve
        ? 'module.auth.deviceAuthApprove'
        : 'module.auth.deviceAuthDeny',
    });
    fireEvent.click(button);
    fireEvent.click(button);
    await waitFor(() =>
      expect(mockTrack.mock.calls).toEqual([
        ['mcp_consent', { phase: 'shown' }],
        ['mcp_consent', { phase }],
      ]),
    );
    expect(mockPost).toHaveBeenCalledTimes(1);
    expect(mockAssign).toHaveBeenCalledWith(redirectUri);
    expect(mockPost).toHaveBeenCalledWith(
      window.location.origin + '/api/mcp/oauth/consent?request=private-ticket',
      { approve },
      { skipErrorToast: true },
    );
  },
);

it.each(['synchronous error', 'unavailable'])(
  'still redirects when tracking has a %s',
  async failure => {
    if (failure === 'unavailable') {
      mockTracker = undefined;
    } else {
      mockTrack.mockImplementation(() => {
        throw new Error('Tracking unavailable');
      });
    }
    mockGet.mockResolvedValueOnce({
      client: 'WorkBuddy',
      scope: 'courses:read',
    });
    const redirectUri = 'workbuddy://workbuddy/mcp/example/oauth/callback';
    mockPost.mockResolvedValueOnce({ redirect_uri: redirectUri });
    render(<Page />);
    fireEvent.click(
      await screen.findByRole('button', {
        name: 'module.auth.deviceAuthApprove',
      }),
    );
    await waitFor(() => expect(mockAssign).toHaveBeenCalledWith(redirectUri));
    expect(mockPost).toHaveBeenCalledTimes(1);
  },
);

it('clears the busy state and directs failed decisions to a fresh request', async () => {
  mockGet.mockResolvedValueOnce({ client: 'WorkBuddy', scope: 'courses:read' });
  mockPost.mockRejectedValueOnce(new Error('Authorization request expired'));
  render(<Page />);
  fireEvent.click(
    await screen.findByRole('button', {
      name: 'module.auth.deviceAuthApprove',
    }),
  );
  expect(await screen.findByRole('alert')).toHaveTextContent(
    'module.auth.mcpRestartAuthorization',
  );
  expect(screen.getByRole('main')).toHaveAttribute('aria-busy', 'false');
  expect(screen.queryByRole('button')).toBeNull();
  expect(mockAssign).not.toHaveBeenCalled();
});

it('withholds the decision controls for an expired request', async () => {
  mockGet.mockRejectedValueOnce(new Error('expired'));
  render(<Page />);
  expect(await screen.findByRole('alert')).toBeTruthy();
  expect(screen.queryByRole('button')).toBeNull();
  expect(mockTrack).not.toHaveBeenCalled();
});
