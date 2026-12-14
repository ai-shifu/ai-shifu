import { useUserStore } from './use-user-store';

const mockGetUserInfo = jest.fn();
const mockRegisterTmp = jest.fn();
const mockIdentifyUmamiUser = jest.fn();
const mockChangeLanguage = jest.fn();

let mockTokenState = {
  token: '',
  faked: false,
};

jest.mock('@/api/user', () => ({
  getUserInfo: (...args: unknown[]) => mockGetUserInfo(...args),
  registerTmp: (...args: unknown[]) => mockRegisterTmp(...args),
}));

jest.mock('@/lib/shifu/token-storage', () => ({
  tokenTool: {
    get: jest.fn(() => ({ ...mockTokenState })),
    set: jest.fn(({ token, faked }: { token: string; faked: boolean }) => {
      mockTokenState = { token, faked };
    }),
    remove: jest.fn(() => {
      mockTokenState = { token: '', faked: false };
    }),
  },
}));

jest.mock('@/lib/common', () => ({
  genUuid: jest.fn(() => 'guest-temp-id'),
}));

jest.mock('@/lib/debug-console', () => ({
  debugError: jest.fn(),
  debugInfo: jest.fn(),
  debugWarn: jest.fn(),
}));

jest.mock('@/lib/url-utils', () => ({
  removeParamFromUrl: jest.fn((url: string) => url),
}));

jest.mock('@/i18n', () => ({
  __esModule: true,
  default: {
    changeLanguage: (...args: unknown[]) => mockChangeLanguage(...args),
  },
}));

jest.mock('@/lib/google-oauth-session', () => ({
  clearGoogleOAuthSession: jest.fn(),
}));

jest.mock('@/lib/tracking', () => ({
  identifyUmamiUser: (...args: unknown[]) => mockIdentifyUmamiUser(...args),
}));

describe('useUserStore.initUser', () => {
  beforeEach(() => {
    mockTokenState = {
      token: '',
      faked: false,
    };
    mockGetUserInfo.mockReset();
    mockRegisterTmp.mockReset();
    mockIdentifyUmamiUser.mockReset();
    mockChangeLanguage.mockReset();
    window.localStorage.clear();
    window.sessionStorage.clear();
    useUserStore.setState({
      userInfo: null,
      isGuest: false,
      isLoggedIn: false,
      isInitialized: false,
      _initializingPromise: null,
    });
  });

  test('falls back to guest state when guest bootstrap fails before any token exists', async () => {
    mockRegisterTmp.mockRejectedValueOnce(new Error('guest bootstrap failed'));

    await useUserStore.getState().initUser();

    expect(mockRegisterTmp).toHaveBeenCalledWith({ temp_id: 'guest-temp-id' });
    expect(useUserStore.getState()).toMatchObject({
      userInfo: null,
      isGuest: true,
      isLoggedIn: false,
      isInitialized: true,
      _initializingPromise: null,
    });
    expect(mockTokenState).toEqual({
      token: '',
      faked: false,
    });
    expect(mockIdentifyUmamiUser).not.toHaveBeenCalled();
    expect(mockChangeLanguage).not.toHaveBeenCalled();
  });

  test.each([false, true])(
    'restores a username-only account with a stored guest flag of %s',
    async faked => {
      mockTokenState = { token: 'username-token', faked };
      const account = {
        user_id: 'username-user',
        username: 'classroom-learner',
        mobile: '',
        email: '',
        has_password: true,
      };
      mockGetUserInfo.mockResolvedValueOnce(account);

      await useUserStore.getState().initUser();

      expect(mockTokenState).toEqual({ token: 'username-token', faked: false });
      expect(useUserStore.getState()).toMatchObject({
        userInfo: account,
        isInitialized: true,
        isLoggedIn: true,
        isGuest: false,
      });
      expect(mockRegisterTmp).not.toHaveBeenCalled();
    },
  );

  test('keeps a guest with a generated username signed out', async () => {
    mockTokenState = { token: 'guest-token', faked: true };
    mockGetUserInfo.mockResolvedValueOnce({
      user_id: 'guest-user',
      username: 'guest-user',
      mobile: '',
      email: '',
      has_password: false,
    });

    await useUserStore.getState().initUser();

    expect(mockTokenState).toEqual({ token: 'guest-token', faked: true });
    expect(useUserStore.getState()).toMatchObject({
      isInitialized: true,
      isLoggedIn: false,
      isGuest: true,
    });
  });

  test('clears revoked credentials before navigation without waiting for guest registration', () => {
    mockTokenState = { token: 'revoked', faked: false };
    useUserStore.setState({
      userInfo: { user_id: 'member' },
      isLoggedIn: true,
      isInitialized: true,
    });
    window.localStorage.setItem('guest_temp_id', 'old-device');
    mockRegisterTmp.mockImplementation(() => new Promise(() => {}));

    expect(useUserStore.getState().clearRevokedSession('revoked')).toBe(true);

    expect(mockRegisterTmp).not.toHaveBeenCalled();
    expect(mockTokenState).toEqual({ token: '', faked: false });
    expect(window.localStorage.getItem('guest_temp_id')).toBe('guest-temp-id');
    expect(useUserStore.getState()).toMatchObject({
      userInfo: null,
      isGuest: false,
      isLoggedIn: false,
    });
  });

  test.each([
    { token: '', faked: false },
    { token: 'guest', faked: true },
  ])(
    'finishes sign-out when another tab has already recovered as "$token"',
    stored => {
      mockTokenState = stored;
      useUserStore.setState({
        userInfo: { user_id: 'member' },
        isLoggedIn: true,
        isGuest: false,
      });
      expect(useUserStore.getState().clearRevokedSession('revoked')).toBe(true);
      expect(useUserStore.getState()).toMatchObject({
        userInfo: null,
        isLoggedIn: false,
      });
      expect(mockRegisterTmp).not.toHaveBeenCalled();
    },
  );

  test('preserves a new signed-in session when a revoked request finishes late', () => {
    mockTokenState = { token: 'new-login', faked: false };
    const userInfo = { user_id: 'another-member' };
    useUserStore.setState({ userInfo, isLoggedIn: true });
    window.localStorage.setItem('guest_temp_id', 'another-device');

    expect(useUserStore.getState().clearRevokedSession('revoked')).toBe(false);
    expect(mockTokenState).toEqual({ token: 'new-login', faked: false });
    expect(window.localStorage.getItem('guest_temp_id')).toBe('another-device');
    expect(useUserStore.getState()).toMatchObject({
      userInfo,
      isLoggedIn: true,
    });
  });

  test('passes exclusion from restored user info and restores guest eligibility on logout', async () => {
    mockTokenState = { token: 'excluded-token', faked: false };
    const excludedUser = {
      user_id: 'excluded-user',
      email: 'excluded@example.com',
      analytics_enabled: false,
    };
    mockGetUserInfo.mockResolvedValueOnce(excludedUser);

    await useUserStore.getState().initUser();

    expect(mockIdentifyUmamiUser).toHaveBeenLastCalledWith(excludedUser);
    expect(useUserStore.getState().userInfo?.analytics_enabled).toBe(false);

    const guestUser = { user_id: 'guest-user', analytics_enabled: true };
    mockRegisterTmp.mockResolvedValueOnce({
      token: 'guest-token',
      userInfo: guestUser,
    });

    await useUserStore.getState().logout(false);

    expect(mockIdentifyUmamiUser).toHaveBeenLastCalledWith(guestUser);
    expect(mockTokenState).toEqual({ token: 'guest-token', faked: true });
    expect(useUserStore.getState()).toMatchObject({
      userInfo: null,
      isGuest: true,
      isLoggedIn: false,
    });
  });

  test('preserves exclusion through login and profile edits and accepts refreshed eligibility', async () => {
    await useUserStore.getState().login(
      {
        user_id: 'same-user',
        name: 'Account',
        analytics_enabled: false,
      },
      'user-token',
    );
    expect(mockIdentifyUmamiUser).toHaveBeenLastCalledWith(
      expect.objectContaining({
        user_id: 'same-user',
        analytics_enabled: false,
      }),
    );

    useUserStore.getState().updateUserInfo({ name: 'Updated account' });
    expect(mockIdentifyUmamiUser).toHaveBeenLastCalledWith(
      expect.objectContaining({
        user_id: 'same-user',
        analytics_enabled: false,
      }),
    );

    mockGetUserInfo.mockResolvedValueOnce({
      user_id: 'same-user',
      language: 'zh-CN',
      analytics_enabled: true,
    });
    await useUserStore.getState().refreshUserInfo();
    expect(mockIdentifyUmamiUser).toHaveBeenLastCalledWith(
      expect.objectContaining({
        user_id: 'same-user',
        analytics_enabled: true,
      }),
    );
  });

  test('recovers a missing profile quietly after initialization preserves a signed-in session', async () => {
    mockTokenState = { token: 'owner-token', faked: false };
    mockGetUserInfo.mockRejectedValueOnce(new Error('Temporary failure'));
    const warnSpy = jest.spyOn(console, 'warn').mockImplementation(() => {});

    try {
      await useUserStore.getState().initUser();
    } finally {
      warnSpy.mockRestore();
    }

    expect(useUserStore.getState()).toMatchObject({
      userInfo: null,
      isInitialized: true,
      isLoggedIn: true,
      isGuest: false,
    });
    const profile = {
      user_id: 'owner-id',
      user_bid: 'owner-id',
      email: 'owner@example.com',
      language: 'zh-CN',
    };
    mockGetUserInfo.mockResolvedValueOnce(profile);

    await useUserStore.getState().refreshUserInfo({ skipErrorToast: true });

    expect(mockGetUserInfo).toHaveBeenLastCalledWith({ skipErrorToast: true });
    expect(useUserStore.getState().userInfo).toEqual(profile);
    expect(mockTokenState).toEqual({ token: 'owner-token', faked: false });
    expect(mockRegisterTmp).not.toHaveBeenCalled();
  });

  test('ignores a refresh response after the signed-in account changes', async () => {
    let resolveRefresh: (value: {
      user_id: string;
      name: string;
      language: string;
    }) => void = () => undefined;
    mockTokenState = {
      token: 'token-a',
      faked: false,
    };
    useUserStore.setState({
      userInfo: {
        user_id: 'user-a',
        name: 'Account A',
        language: 'zh-CN',
      },
    });
    mockGetUserInfo.mockReturnValueOnce(
      new Promise(resolve => {
        resolveRefresh = resolve;
      }),
    );

    const pendingRefresh = useUserStore.getState().refreshUserInfo();
    mockTokenState = {
      token: 'token-b',
      faked: false,
    };
    useUserStore.setState({
      userInfo: {
        user_id: 'user-b',
        name: 'Account B',
        language: 'en-US',
      },
    });
    resolveRefresh({
      user_id: 'user-a',
      name: 'Late Account A',
      language: 'zh-CN',
    });
    await pendingRefresh;

    expect(useUserStore.getState().userInfo).toMatchObject({
      user_id: 'user-b',
      name: 'Account B',
    });
    expect(mockIdentifyUmamiUser).not.toHaveBeenCalled();
    expect(mockChangeLanguage).not.toHaveBeenCalled();
  });

  test('ignores a refresh failure after the signed-in account changes', async () => {
    let rejectRefresh: (reason: Error) => void = () => undefined;
    mockTokenState = {
      token: 'token-a',
      faked: false,
    };
    mockGetUserInfo.mockReturnValueOnce(
      new Promise((_resolve, reject) => {
        rejectRefresh = reject;
      }),
    );

    const pendingRefresh = useUserStore.getState().refreshUserInfo();
    mockTokenState = {
      token: 'token-b',
      faked: false,
    };
    rejectRefresh(new Error('Late Account A refresh failed'));

    await expect(pendingRefresh).resolves.toBeUndefined();
  });

  test('ignores a refresh response after user identity changes with the same token', async () => {
    let resolveRefresh: (value: {
      user_id: string;
      name: string;
      language: string;
    }) => void = () => undefined;
    mockTokenState = {
      token: 'shared-token',
      faked: false,
    };
    useUserStore.setState({
      userInfo: {
        user_id: 'user-a',
        name: 'Account A',
        language: 'zh-CN',
      },
    });
    mockGetUserInfo.mockReturnValueOnce(
      new Promise(resolve => {
        resolveRefresh = resolve;
      }),
    );

    const pendingRefresh = useUserStore.getState().refreshUserInfo();
    useUserStore.setState({
      userInfo: {
        user_id: 'user-b',
        name: 'Account B',
        language: 'en-US',
      },
    });
    resolveRefresh({
      user_id: 'user-a',
      name: 'Late Account A',
      language: 'zh-CN',
    });
    await pendingRefresh;

    expect(useUserStore.getState().userInfo).toMatchObject({
      user_id: 'user-b',
      name: 'Account B',
    });
    expect(mockIdentifyUmamiUser).not.toHaveBeenCalled();
    expect(mockChangeLanguage).not.toHaveBeenCalled();
  });
});

test('clears private assistant drafts when logging out even if guest bootstrap fails', async () => {
  window.sessionStorage.setItem(
    'profile-onboarding-paste-draft:active-user:profile-v2',
    'profile-onboarding-paste-draft:profile-v2:account',
  );
  window.sessionStorage.setItem(
    'profile-onboarding-paste-draft:profile-v2:account',
    'Private pasted profile',
  );
  mockRegisterTmp.mockRejectedValue(new Error('Guest unavailable'));
  await useUserStore
    .getState()
    .logout(false)
    .catch(() => undefined);
  expect(
    window.sessionStorage.getItem(
      'profile-onboarding-paste-draft:profile-v2:account',
    ),
  ).toBeNull();
  expect(
    window.sessionStorage.getItem(
      'profile-onboarding-paste-draft:active-user:profile-v2',
    ),
  ).toBeNull();
});
