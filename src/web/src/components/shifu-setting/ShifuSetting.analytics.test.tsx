import React from 'react';
import i18n from 'i18next';
import userEvent from '@testing-library/user-event';
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import ShifuSettingDialog from './ShifuSetting';
import { SSE } from 'sse.js';
import type { FollowUpModelCatalogItem } from '@/lib/live-voice-follow-up';
import { TITLE_MAX_LENGTH } from '@/constants/ui-constants';

const mockTtsConfig = jest.fn();
const mockListMinimaxTtsVoices = jest.fn();
const mockAskConfig = jest.fn();
const mockAskPreview = jest.fn();
const mockCreditToast = jest.fn();
const mockUserState = { userInfo: { user_id: 'owner-1' } };
const mockGetShifuDetail = jest.fn();
const mockSaveShifuDetail = jest.fn();
const mockTrackEvent = jest.fn();
const mockUploadFile = jest.fn();
const mockToast = jest.fn();
const mockGetFollowUpModelCatalog = jest.fn();
const mockGetCourseModelOptions = jest.fn();
const mockAskSettingsSection = jest.fn();
const mockMainModelSelector = jest.fn();
const mockBillingOverview = { debug_allowed: undefined as boolean | undefined };
const mockCurrentShifu = {
  bid: 'course-1',
  readonly: false,
  created_user_bid: 'owner-1',
};

const mockEnvState = {
  courseUploadMaxBytes: null as number | null,
  currencySymbol: '¥',
  minimumPaidCoursePrice: 0.5,
  billingEnabled: 'false',
};

jest.mock('sse.js', () => ({
  SSE: jest.fn(() => ({
    addEventListener: jest.fn(),
    stream: jest.fn(),
    close: jest.fn(),
  })),
}));
jest.mock('@/lib/file-upload', () => ({
  uploadFile: (...args: unknown[]) => mockUploadFile(...args),
}));
jest.mock('@/lib/request', () => ({
  ...jest.requireActual('@/lib/request'),
  attachSseBusinessResponseFallback: jest.fn(),
}));
jest.mock('@/lib/credit-insufficient-toast', () => ({
  ...jest.requireActual('@/lib/credit-insufficient-toast'),
  showCreditInsufficientToast: (...args: unknown[]) => mockCreditToast(...args),
}));

jest.mock('@/api', () => ({
  __esModule: true,
  default: {
    ttsConfig: (...args: unknown[]) => mockTtsConfig(...args),
    listMinimaxTtsVoices: (...args: unknown[]) =>
      mockListMinimaxTtsVoices(...args),
    askConfig: (...args: unknown[]) => mockAskConfig(...args),
    askPreview: (...args: unknown[]) => mockAskPreview(...args),
    getCourseModelOptions: (...args: unknown[]) =>
      mockGetCourseModelOptions(...args),
    getShifuDetail: (...args: unknown[]) => mockGetShifuDetail(...args),
    saveShifuDetail: (...args: unknown[]) => mockSaveShifuDetail(...args),
  },
}));

jest.mock('@/store', () => ({
  useShifu: () => ({
    currentShifu: mockCurrentShifu,
    models: [],
  }),
  useUserStore: Object.assign(
    (selector: (state: typeof mockUserState) => unknown) =>
      selector(mockUserState),
    {
      getState: () => ({ getToken: () => '' }),
    },
  ),
  useEnvStore: (selector: (state: typeof mockEnvState) => unknown) =>
    selector(mockEnvState),
}));

// The shared SSE client reads the token from the user store module directly.
jest.mock('@/store/use-user-store', () => ({
  useUserStore: { getState: () => ({ getToken: () => '' }) },
}));
jest.mock('@/lib/tracking', () => {
  const actual = jest.requireActual('@/lib/tracking');
  return {
    ...actual,
    tracking: (...args: unknown[]) => mockTrackEvent(...args),
  };
});

jest.mock('@/hooks/use-billing-data', () => ({
  useBillingOverview: () => ({ data: mockBillingOverview }),
}));

jest.mock('@/hooks/use-toast', () => ({
  useToast: () => ({ toast: mockToast }),
}));

jest.mock('@/hooks/use-exclusive-audio', () => ({
  __esModule: true,
  default: () => ({
    requestExclusive: jest.fn(),
    releaseExclusive: jest.fn(),
  }),
}));

jest.mock('@/lib/live-voice-follow-up', () => ({
  getFollowUpModelCatalog: (...args: unknown[]) =>
    mockGetFollowUpModelCatalog(...args),
}));

jest.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string, options?: { maxSize?: string }) =>
      options?.maxSize ? `${key} ${options.maxSize}` : key,
    i18n: jest.requireMock('i18next'),
  }),
}));

jest.mock('next/link', () => ({
  __esModule: true,
  default: ({
    children,
    href,
  }: {
    children: React.ReactNode;
    href: string;
  }) => <a href={href}>{children}</a>,
}));

jest.mock('@/components/model-list', () => () => null);
jest.mock('@/components/model-list/CourseModelSelect', () => ({
  __esModule: true,
  default: (props: Record<string, unknown>) => {
    mockMainModelSelector(props);
    return null;
  },
}));
jest.mock('@/components/shifu-setting/AskSettingsSection', () => ({
  __esModule: true,
  default: (props: Record<string, unknown>) => {
    return mockAskSettingsSection(props) ?? null;
  },
}));
jest.mock('@/components/ui/Sheet', () => ({
  Sheet: ({
    children,
    open,
    onOpenChange,
  }: {
    children: React.ReactNode;
    open: boolean;
    onOpenChange: (open: boolean) => void;
  }) => {
    const { Sheet } = jest.requireActual('@/components/ui/Sheet');
    return (
      <Sheet
        open={open}
        onOpenChange={onOpenChange}
      >
        {children}
        {open ? (
          <button
            type='button'
            aria-label='close-settings'
            onClick={() => onOpenChange(false)}
          />
        ) : null}
      </Sheet>
    );
  },
  SheetTrigger: jest.requireActual('@/components/ui/Sheet').SheetTrigger,
  SheetContent: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
  SheetHeader: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
  SheetTitle: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
}));

const createDeferred = <T,>() => {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((nextResolve, nextReject) => {
    resolve = nextResolve;
    reject = nextReject;
  });
  return { promise, resolve, reject };
};

const renderOpenSettings = (onSave = jest.fn()) => {
  const { unmount } = render(
    <ShifuSettingDialog
      shifuId='course-1'
      openSignal='analytics-test'
      onSave={onSave}
    />,
  );
  return { onSave, unmount };
};

describe('ShifuSettingDialog analytics producer', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    i18n.resolvedLanguage = 'en-US';
    i18n.language = 'en-US';
    mockAskSettingsSection.mockReset();
    mockTtsConfig.mockResolvedValue({ providers: [], model_options: [] });
    mockListMinimaxTtsVoices.mockResolvedValue({ voices: [] });
    mockCurrentShifu.readonly = false;
    mockAskConfig.mockResolvedValue({ providers: [] });
    mockSaveShifuDetail.mockResolvedValue(undefined);
    mockTrackEvent.mockImplementation(() => undefined);
    mockGetFollowUpModelCatalog.mockResolvedValue([]);
    mockEnvState.billingEnabled = 'false';
    mockEnvState.courseUploadMaxBytes = 3 * 1024 * 1024;
    mockUserState.userInfo.user_id = 'owner-1';
    mockAskPreview.mockResolvedValue({ answer: 'Preview answer' });
    mockBillingOverview.debug_allowed = undefined;
    mockGetShifuDetail.mockResolvedValue({
      bid: 'course-1',
      name: 'Private course name',
      description: 'Private course description',
      keywords: ['private keyword'],
      model: '',
      price: 1,
      avatar: '',
      system_prompt: 'Private system prompt',
      ask_model: '',
      ask_provider_config: {
        provider: 'llm',
        mode: 'provider_only',
        config: { api_key: 'private-provider-secret' },
      },
      tts_enabled: false,
      default_listen_mode_enabled: true,
      use_learner_language: true,
    });
  });

  it('checks the configured cover limit before upload and permits a retry without analytics', async () => {
    mockTrackEvent.mockImplementation(() => {
      throw new Error('Analytics unavailable');
    });
    mockUploadFile.mockResolvedValue({
      ok: true,
      json: async () => ({ code: 0, data: '/api/storage/courses/cover' }),
    });
    renderOpenSettings();
    await screen.findByDisplayValue('Private course name');
    expect(
      screen.getByText('module.shifuSetting.imageFormatHint 3 MiB'),
    ).toBeVisible();
    const input = document.getElementById('imageUpload') as HTMLInputElement;
    fireEvent.change(input, { target: { files: [] } });
    expect(mockTrackEvent).not.toHaveBeenCalled();

    const cover = (bytes: number) =>
      new File([new Uint8Array(bytes)], 'private.png', { type: 'image/png' });
    const atLimit = cover(3 * 1024 * 1024);
    fireEvent.change(input, { target: { files: [cover(atLimit.size + 1)] } });
    const error = 'module.shifuSetting.fileSizeLimit 3 MiB';
    expect(screen.getByText(error)).toBeVisible();
    expect(mockUploadFile).not.toHaveBeenCalled();
    fireEvent.change(input, { target: { files: [atLimit] } });
    await waitFor(() => expect(screen.queryByText(error)).toBeNull());
    expect(mockUploadFile).toHaveBeenCalledTimes(1);
    expect(mockUploadFile.mock.calls[0][0]).toBe(atLimit);
    expect(mockTrackEvent.mock.calls).toStrictEqual([
      [
        'creator_course_image_size_check',
        { surface: 'cover', result: 'too_large' },
      ],
      [
        'creator_course_image_size_check',
        { surface: 'cover', result: 'allowed' },
      ],
    ]);
  });

  it('defers an 11 MiB file to the API without reporting a local check when the limit is unknown', async () => {
    mockEnvState.courseUploadMaxBytes = null;
    mockUploadFile.mockResolvedValue({
      ok: true,
      json: async () => ({ code: 0, data: '/api/storage/courses/cover' }),
    });
    renderOpenSettings();
    await screen.findByDisplayValue('Private course name');
    expect(
      screen.getByText('module.shifuSetting.imageFormatHint'),
    ).toBeVisible();
    const file = new File([new Uint8Array(11 * 1024 * 1024)], 'cover.png', {
      type: 'image/png',
    });
    const input = document.getElementById('imageUpload') as HTMLInputElement;
    await userEvent.setup().upload(input, file);
    expect(mockUploadFile.mock.calls[0][0]).toBe(file);
    expect(mockTrackEvent).not.toHaveBeenCalled();
  });

  it('requests the size error in the selected language and allows a retry', async () => {
    const user = userEvent.setup();
    i18n.resolvedLanguage = 'fr-FR';
    i18n.language = 'fr-FR';
    expect(navigator.language).not.toBe('fr-FR');
    const message = 'Le fichier dépasse la taille maximale autorisée.';
    mockUploadFile
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({ code: 413, message }),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({ code: 0, data: '/api/storage/courses/cover' }),
      });
    renderOpenSettings();
    await screen.findByDisplayValue('Private course name');
    const input = document.getElementById('imageUpload') as HTMLInputElement;
    const file = new File(['image'], 'cover.png', { type: 'image/png' });
    await user.upload(input, file);
    expect(mockUploadFile.mock.calls[0][3]).toEqual({
      'Accept-Language': 'fr-FR',
    });
    expect(await screen.findByText(message)).toBeVisible();
    await user.upload(input, file);
    await waitFor(() => expect(screen.queryByText(message)).toBeNull());
    expect(mockUploadFile).toHaveBeenCalledTimes(2);
  });

  it.each(['pointer', 'keyboard'])(
    'opens settings by %s with tracking unavailable',
    async input => {
      const user = userEvent.setup();
      mockTrackEvent.mockImplementation(() => {
        throw new Error('Analytics unavailable');
      });
      render(
        <ShifuSettingDialog
          shifuId='course-1'
          onSave={jest.fn()}
        />,
      );
      const trigger = screen.getByRole('button', {
        name: 'module.shifuSetting.title',
      });
      expect(mockTrackEvent).not.toHaveBeenCalled();
      if (input === 'pointer') {
        await user.click(trigger);
      } else {
        trigger.focus();
        await user.keyboard('{Enter}');
      }
      expect(await screen.findByLabelText('close-settings')).toBeVisible();
      expect(mockTrackEvent.mock.calls).toEqual(
        input === 'pointer'
          ? []
          : [['creator_editor_control_activate', { control: 'settings_open' }]],
      );
    },
  );

  it.each([
    ['name', '', 'shifuNameEmpty', 'Valid course name'],
    [
      'name',
      'a'.repeat(TITLE_MAX_LENGTH + 1),
      'shifuNameMaxLength',
      'Valid course name',
    ],
    ['description', 'a'.repeat(501), 'shifuDescriptionMaxLength', ''],
    ['systemPrompt', 'a'.repeat(20001), 'shifuPromptMaxLength', ''],
    ['price', '', 'shifuPriceEmpty', '1.23'],
    ['price', 'not-a-price', 'shifuPriceFormat', '1.23'],
    ['price', '1.234', 'shifuPriceFormat', '1.23'],
  ])(
    'shows the %s validation error and saves after correction',
    async (fieldName, invalidValue, message, correctedValue) => {
      const { onSave } = renderOpenSettings();
      const name = await screen.findByDisplayValue('Private course name');
      const form = name.closest('form')!;
      const field = form.querySelector(`[name="${fieldName}"]`)!;

      // Bypass native input limits to exercise the resolver's own boundaries.
      fireEvent.change(field, { target: { value: invalidValue } });
      fireEvent.submit(form);
      expect(
        await screen.findByText(`module.shifuSetting.${message}`),
      ).toBeInTheDocument();
      expect(field).toHaveAttribute('aria-invalid', 'true');
      expect(mockSaveShifuDetail).not.toHaveBeenCalled();
      expect(onSave).not.toHaveBeenCalled();

      fireEvent.change(field, { target: { value: correctedValue } });
      fireEvent.submit(form);
      await waitFor(() => expect(mockSaveShifuDetail).toHaveBeenCalledTimes(1));
      await waitFor(() => expect(onSave).toHaveBeenCalledTimes(1));
    },
  );

  it('saves AIGC when the catalog and course details are unavailable', async () => {
    mockGetShifuDetail.mockRejectedValue(
      new Error('course details unavailable'),
    );
    renderOpenSettings();
    await waitFor(() =>
      expect(mockToast).toHaveBeenCalledWith(
        expect.objectContaining({ title: 'course details unavailable' }),
      ),
    );

    const name = screen.getByPlaceholderText(
      'module.shifuSetting.shifuNamePlaceholder',
    );
    const form = name.closest('form')!;
    fireEvent.change(name, { target: { value: 'Valid course name' } });
    fireEvent.change(form.querySelector('[name="price"]')!, {
      target: { value: '1.23' },
    });
    fireEvent.submit(form);

    await waitFor(() => expect(mockSaveShifuDetail).toHaveBeenCalledTimes(1));
    expect(mockSaveShifuDetail).toHaveBeenCalledWith(
      expect.objectContaining({ keywords: ['AIGC'] }),
    );
  });

  it.each(['close', 'submit'])(
    'hides temperature controls and omits them when saving through %s',
    async submission => {
      const ActualAskSettingsSection = jest.requireActual(
        './AskSettingsSection',
      ).default;
      mockAskSettingsSection.mockImplementation(props => (
        <ActualAskSettingsSection {...props} />
      ));
      try {
        const { onSave } = renderOpenSettings();
        const name = await screen.findByDisplayValue('Private course name');
        expect(
          screen.getByText('module.shifuSetting.askTitle'),
        ).toBeInTheDocument();
        expect(screen.queryByText(/temperature/i)).not.toBeInTheDocument();
        expect(
          name.closest('form')!.querySelector('input[name="temperature"]'),
        ).not.toBeInTheDocument();

        fireEvent.change(name, { target: { value: 'Updated course name' } });
        if (submission === 'close') {
          fireEvent.click(screen.getByLabelText('close-settings'));
        } else {
          fireEvent.submit(name.closest('form')!);
        }

        await waitFor(() =>
          expect(mockSaveShifuDetail).toHaveBeenCalledTimes(1),
        );
        const payload = mockSaveShifuDetail.mock.calls[0][0];
        expect(payload.name).toBe('Updated course name');
        expect(payload).not.toHaveProperty('temperature');
        expect(payload).not.toHaveProperty('ask_temperature');
        await waitFor(() => expect(onSave).toHaveBeenCalledTimes(1));
        expect(
          screen.queryByLabelText('close-settings'),
        ).not.toBeInTheDocument();
      } finally {
        mockAskSettingsSection.mockImplementation(() => null);
      }
    },
  );

  it.each([false, true])(
    'emits the exact allowlist only after the settings API succeeds (catalog pending=%s)',
    async pendingCatalog => {
      if (pendingCatalog) {
        mockGetFollowUpModelCatalog.mockReturnValue(new Promise(() => {}));
      }
      const save = createDeferred<void>();
      mockSaveShifuDetail.mockReturnValue(save.promise);
      const { onSave } = renderOpenSettings();

      await screen.findByDisplayValue('Private course name');
      fireEvent.click(screen.getByLabelText('close-settings'));

      await waitFor(() => expect(mockSaveShifuDetail).toHaveBeenCalledTimes(1));
      expect(mockTrackEvent).not.toHaveBeenCalled();
      expect(onSave).not.toHaveBeenCalled();

      await act(async () => {
        save.resolve();
        await save.promise;
      });

      await waitFor(() => {
        expect(mockTrackEvent).toHaveBeenCalledWith(
          'creator_shifu_setting_save',
          {
            shifu_bid: 'course-1',
            save_type: 'manual',
            tts_enabled: false,
            default_listen_mode_enabled: false,
            use_learner_language: true,
            follow_up_mode: 'text',
            price_tier: 'standard_paid',
            main_model_index: '1',
            main_model_fallback: false,
            follow_up_model_fallback: false,
            follow_up_model_index: '1',
          },
        );
      });
      expect(mockTrackEvent).toHaveBeenCalledTimes(1);
      expect(mockTrackEvent.mock.calls[0][1]).not.toHaveProperty('name');
      expect(mockTrackEvent.mock.calls[0][1]).not.toHaveProperty('description');
      expect(mockTrackEvent.mock.calls[0][1]).not.toHaveProperty(
        'system_prompt',
      );
      expect(mockTrackEvent.mock.calls[0][1]).not.toHaveProperty(
        'ask_provider_config',
      );
      expect(onSave).toHaveBeenCalledTimes(1);
    },
  );

  it.each([false, true])(
    'emits nothing when the settings API fails (catalog pending=%s)',
    async pendingCatalog => {
      if (pendingCatalog) {
        mockGetFollowUpModelCatalog.mockReturnValue(new Promise(() => {}));
      }
      mockSaveShifuDetail.mockRejectedValue(new Error('Private API failure'));
      const { onSave } = renderOpenSettings();

      await screen.findByDisplayValue('Private course name');
      fireEvent.click(screen.getByLabelText('close-settings'));

      await waitFor(() => expect(mockSaveShifuDetail).toHaveBeenCalledTimes(1));
      await act(async () => {
        await Promise.resolve();
      });

      expect(mockTrackEvent).not.toHaveBeenCalled();
      expect(onSave).not.toHaveBeenCalled();
      expect(screen.getByLabelText('close-settings')).toBeInTheDocument();
    },
  );

  it.each([false, true])(
    'completes the successful save flow when analytics throws (catalog pending=%s)',
    async pendingCatalog => {
      if (pendingCatalog) {
        mockGetFollowUpModelCatalog.mockReturnValue(new Promise(() => {}));
      }
      mockTrackEvent.mockImplementation(() => {
        throw new Error('analytics unavailable');
      });
      const { onSave } = renderOpenSettings();

      await screen.findByDisplayValue('Private course name');
      fireEvent.click(screen.getByLabelText('close-settings'));

      await waitFor(() => expect(mockSaveShifuDetail).toHaveBeenCalledTimes(1));
      await waitFor(() => expect(onSave).toHaveBeenCalledTimes(1));
      expect(screen.queryByLabelText('close-settings')).not.toBeInTheDocument();
    },
  );

  it.each(['owner-1', 'collaborator-1'])(
    'sends course ownership context for ask previews by %s',
    async userId => {
      mockUserState.userInfo.user_id = userId;
      mockEnvState.billingEnabled = 'true';
      mockBillingOverview.debug_allowed = userId === 'owner-1';
      renderOpenSettings();
      await screen.findByDisplayValue('Private course name');
      const latestProps = () =>
        mockAskSettingsSection.mock.calls.at(-1)?.[0] as {
          textDebugAllowed: boolean;
          setAskPreviewQuery: (query: string) => void;
          handleAskPreview: () => Promise<void>;
        };
      expect(latestProps().textDebugAllowed).toBe(true);
      act(() => latestProps().setAskPreviewQuery('Preview question'));
      await act(async () => latestProps().handleAskPreview());
      expect(mockAskPreview).toHaveBeenCalledWith(
        expect.objectContaining({
          shifu_bid: 'course-1',
          query: 'Preview question',
        }),
        {
          skipErrorToast: true,
          creditInsufficientAudience:
            userId === 'owner-1' ? 'teacher' : 'teacher-collaborator',
        },
      );
      expect(mockAskPreview.mock.calls[0][0]).not.toHaveProperty('creator_bid');
      expect(mockAskPreview.mock.calls[0][0]).not.toHaveProperty('temperature');
      expect(mockAskPreview.mock.calls[0][0]).not.toHaveProperty(
        'ask_temperature',
      );
    },
  );

  it('directs collaborators to the owner when preview credits are unavailable', async () => {
    mockUserState.userInfo.user_id = 'collaborator-1';
    mockEnvState.billingEnabled = 'true';
    mockBillingOverview.debug_allowed = false;
    mockAskPreview.mockRejectedValue(
      Object.assign(new Error('owner credits unavailable'), { code: 7101 }),
    );
    renderOpenSettings();
    await screen.findByDisplayValue('Private course name');
    const latestProps = () => mockAskSettingsSection.mock.calls.at(-1)?.[0];
    act(() => latestProps().setAskPreviewQuery('Preview question'));
    await act(async () => latestProps().handleAskPreview());
    expect(mockCreditToast).toHaveBeenCalledWith({
      audience: 'teacher-collaborator',
      code: 7101,
    });
  });

  it('sends course ownership context for TTS even when the collaborator has no debug credits', async () => {
    mockUserState.userInfo.user_id = 'collaborator-1';
    mockEnvState.billingEnabled = 'true';
    mockBillingOverview.debug_allowed = false;
    mockTtsConfig.mockResolvedValue({
      providers: [
        {
          name: 'fake',
          label: 'Fake',
          speed: { min: 0.5, max: 2, step: 0.1, default: 1 },
          voices: [{ value: 'voice-1', label: 'Voice' }],
          models: [{ value: 'tts-model', label: 'TTS' }],
        },
      ],
      model_options: [],
    });
    const detail = await mockGetShifuDetail();
    mockGetShifuDetail.mockResolvedValue({
      ...detail,
      tts_enabled: true,
      tts_provider: 'fake',
      tts_model: 'tts-model',
      tts_voice_id: 'voice-1',
      tts_speed: 1,
    });
    renderOpenSettings();
    await screen.findByDisplayValue('Private course name');
    const button = await screen.findByRole('button', {
      name: 'module.shifuSetting.ttsPreview',
    });
    expect(button).not.toBeDisabled();
    fireEvent.click(button);
    await waitFor(() => expect(SSE).toHaveBeenCalledTimes(1));
    expect(JSON.parse((SSE as jest.Mock).mock.calls[0][1].payload)).toEqual(
      expect.objectContaining({ shifu_bid: 'course-1' }),
    );
  });

  it('keeps text debug gated while exposing Live and the saved default model', async () => {
    mockEnvState.billingEnabled = 'true';
    mockGetFollowUpModelCatalog.mockResolvedValue([
      {
        model: '1',
        display_name: 'Text model',
        interaction_mode: 'text',
        allowed_roles: ['main', 'follow_up'],
        billing_mode: 'billable',
        voices: [],
        is_default: true,
      },
      {
        model: 'gemini-3.8-live',
        display_name: 'Gemini Live',
        interaction_mode: 'live_voice',
        allowed_roles: ['follow_up'],
        billing_mode: 'free_preview',
        voices: [{ voice_id: 'Kore', style: 'Firm' }],
      },
    ]);
    renderOpenSettings();

    await waitFor(() => {
      const latestProps = mockAskSettingsSection.mock.calls.at(-1)?.[0] as {
        readonly: boolean;
        textDebugAllowed: boolean;
        askModelOptions: Array<{ value: string; disabled?: boolean }>;
      };
      expect(latestProps).toEqual(
        expect.objectContaining({
          readonly: false,
          textDebugAllowed: false,
        }),
      );
      expect(latestProps.askModelOptions).toEqual([
        expect.objectContaining({ value: '1', disabled: false }),
        expect.objectContaining({
          value: 'gemini-3.8-live',
          disabled: false,
        }),
      ]);
    });
  });

  it.each(
    [false, undefined].flatMap(debugAllowed => [
      { debugAllowed, savedModel: '1', markedDefault: false },
      { debugAllowed, savedModel: '', markedDefault: true },
      { debugAllowed, savedModel: '', markedDefault: false },
    ]),
  )(
    'allows reverting to saved "$savedModel" (default=$markedDefault, debug=$debugAllowed)',
    async ({ debugAllowed, savedModel, markedDefault }) => {
      mockEnvState.billingEnabled = 'true';
      mockBillingOverview.debug_allowed = debugAllowed;
      const textModels = [
        {
          model: '1',
          display_name: 'Saved',
          interaction_mode: 'text',
          voices: [],
          is_default: markedDefault,
        },
        {
          model: '3',
          display_name: 'Other',
          interaction_mode: 'text',
          voices: [],
        },
      ];
      // A marked default takes precedence over the first catalog entry;
      // without a marker, ModelList uses that first entry for its Default alias.
      if (markedDefault) {
        textModels.reverse();
      }
      mockGetFollowUpModelCatalog.mockResolvedValue([
        ...textModels,
        {
          model: 'live-model',
          display_name: 'Live',
          interaction_mode: 'live_voice',
          voices: [{ voice_id: 'Kore', style: 'Firm' }],
        },
      ]);
      mockGetShifuDetail.mockResolvedValue({
        bid: 'course-1',
        name: 'Private course name',
        description: '',
        keywords: [],
        model: '',
        price: 1,
        avatar: '',
        system_prompt: '',
        ask_model: savedModel,
        ask_provider_config: {
          provider: 'llm',
          mode: 'provider_only',
          config: {},
        },
        tts_enabled: false,
        default_listen_mode_enabled: false,
        use_learner_language: false,
      });
      renderOpenSettings();
      const latestProps = () =>
        mockAskSettingsSection.mock.calls.at(-1)?.[0] as {
          askModel: string;
          askModelOptions: Array<{ value: string; disabled?: boolean }>;
          onAskModelChange: (model: string) => void;
          isLiveVoiceFollowUp: boolean;
          textDebugAllowed: boolean;
        };
      await waitFor(() => expect(latestProps().askModel).toBe(savedModel));
      const expectedOptions = [
        ...textModels.map(item =>
          expect.objectContaining({
            value: item.model,
            disabled: item.model !== '1',
          }),
        ),
        expect.objectContaining({ value: 'live-model', disabled: false }),
      ];
      expect(latestProps().askModelOptions).toEqual(expectedOptions);
      act(() => latestProps().onAskModelChange('live-model'));
      expect(latestProps().isLiveVoiceFollowUp).toBe(true);
      expect(latestProps().askModelOptions).toEqual(expectedOptions);
      expect(latestProps().textDebugAllowed).toBe(false);
      act(() => latestProps().onAskModelChange(savedModel));
      expect(latestProps().isLiveVoiceFollowUp).toBe(false);
      fireEvent.click(screen.getByLabelText('close-settings'));
      await waitFor(() => expect(mockSaveShifuDetail).toHaveBeenCalledTimes(1));
      expect(mockSaveShifuDetail.mock.calls[0][0]).toEqual(
        expect.objectContaining({
          ask_model: '1',
          ask_provider_config: {
            provider: 'llm',
            mode: 'provider_only',
            config: {},
          },
        }),
      );
      expect(mockTrackEvent).toHaveBeenCalledWith(
        'creator_shifu_setting_save',
        {
          shifu_bid: 'course-1',
          save_type: 'manual',
          tts_enabled: false,
          default_listen_mode_enabled: false,
          use_learner_language: false,
          follow_up_mode: 'text',
          price_tier: 'standard_paid',
          main_model_index: '1',
          main_model_fallback: false,
          follow_up_model_fallback: false,
          follow_up_model_index: '1',
        },
      );
      expect(mockTrackEvent).toHaveBeenCalledTimes(1);
    },
  );

  it.each([false, true])(
    'saves and closes before the catalog resolves (edited=%s)',
    async edited => {
      const catalog = createDeferred<unknown[]>();
      mockGetFollowUpModelCatalog.mockReturnValue(catalog.promise);
      const { onSave } = renderOpenSettings();
      const name = await screen.findByDisplayValue('Private course name');
      if (edited) {
        fireEvent.change(name, { target: { value: 'Updated course name' } });
      }

      fireEvent.click(screen.getByLabelText('close-settings'));

      await waitFor(() => expect(onSave).toHaveBeenCalledTimes(1));
      expect(screen.queryByLabelText('close-settings')).not.toBeInTheDocument();
      expect(mockSaveShifuDetail).toHaveBeenCalledTimes(1);
      expect(mockSaveShifuDetail.mock.calls[0][0]).toEqual(
        expect.objectContaining({
          name: edited ? 'Updated course name' : 'Private course name',
          ask_provider_config: {
            provider: 'llm',
            mode: 'provider_only',
            config: { api_key: 'private-provider-secret' },
          },
        }),
      );
      expect(mockTrackEvent).toHaveBeenCalledWith(
        'creator_shifu_setting_save',
        {
          shifu_bid: 'course-1',
          save_type: 'manual',
          tts_enabled: false,
          default_listen_mode_enabled: false,
          use_learner_language: true,
          follow_up_mode: 'text',
          price_tier: 'standard_paid',
          main_model_index: '1',
          main_model_fallback: false,
          follow_up_model_fallback: false,
          follow_up_model_index: '1',
        },
      );

      await act(async () => {
        catalog.resolve([
          { model: 'late-live-model', interaction_mode: 'live_voice' },
        ]);
        await catalog.promise;
      });
      expect(screen.queryByLabelText('close-settings')).not.toBeInTheDocument();
      expect(mockSaveShifuDetail).toHaveBeenCalledTimes(1);
      expect(mockTrackEvent).toHaveBeenCalledTimes(1);
    },
  );

  it.each(['unavailable', 'failed', 'loading'] as const)(
    'preserves an existing Live config when the catalog is %s',
    async catalogState => {
      if (catalogState === 'failed') {
        mockGetFollowUpModelCatalog.mockRejectedValue(
          new Error('catalog unavailable'),
        );
      } else if (catalogState === 'loading') {
        mockGetFollowUpModelCatalog.mockReturnValue(new Promise(() => {}));
      } else {
        mockGetFollowUpModelCatalog.mockResolvedValue([]);
      }
      mockGetShifuDetail.mockResolvedValue({
        bid: 'course-1',
        name: 'Private course name',
        description: 'Private course description',
        keywords: [],
        model: '',
        price: 1,
        avatar: '',
        system_prompt: '',
        ask_model: 'opaque-existing-model-id',
        ask_provider_config: {
          provider: 'llm',
          mode: 'provider_only',
          config: { live_voice: 'Puck' },
        },
        tts_enabled: false,
        default_listen_mode_enabled: false,
        use_learner_language: false,
      });
      renderOpenSettings();
      await screen.findByDisplayValue('Private course name');
      await waitFor(() => {
        expect(mockAskSettingsSection.mock.calls.at(-1)?.[0]).toEqual(
          expect.objectContaining({
            isLiveVoiceFollowUp: true,
            liveVoice: 'Puck',
          }),
        );
      });

      fireEvent.click(screen.getByLabelText('close-settings'));

      await waitFor(() => expect(mockSaveShifuDetail).toHaveBeenCalledTimes(1));
      expect(mockSaveShifuDetail.mock.calls[0][0]).toEqual(
        expect.objectContaining({
          ask_provider_config: {
            provider: 'llm',
            mode: 'provider_only',
            config: { live_voice: 'Puck' },
          },
        }),
      );
      await waitFor(() => {
        expect(mockTrackEvent).toHaveBeenCalledWith(
          'creator_shifu_setting_save',
          expect.objectContaining({ follow_up_mode: 'live_voice' }),
        );
      });
      expect(screen.queryByLabelText('close-settings')).not.toBeInTheDocument();
      expect(mockTrackEvent).toHaveBeenCalledTimes(1);
      expect(mockTrackEvent.mock.calls[0][1]).not.toHaveProperty(
        'live_provider',
      );
    },
  );

  it('lets explicit text mode override a stale persisted Live voice field', async () => {
    mockGetFollowUpModelCatalog.mockResolvedValue([]);
    mockGetShifuDetail.mockResolvedValue({
      bid: 'course-1',
      name: 'Private course name',
      description: 'Private course description',
      keywords: [],
      model: '',
      price: 1,
      avatar: '',
      system_prompt: '',
      ask_model: 'opaque-existing-model-id',
      follow_up_mode: 'text',
      ask_provider_config: {
        provider: 'llm',
        mode: 'provider_only',
        config: { live_voice: 'Puck' },
      },
      tts_enabled: false,
      default_listen_mode_enabled: false,
      use_learner_language: false,
    });
    renderOpenSettings();

    await waitFor(() => {
      expect(mockAskSettingsSection.mock.calls.at(-1)?.[0]).toEqual(
        expect.objectContaining({ isLiveVoiceFollowUp: false }),
      );
    });
    fireEvent.click(screen.getByLabelText('close-settings'));
    await waitFor(() => expect(mockSaveShifuDetail).toHaveBeenCalledTimes(1));
    await waitFor(() => {
      expect(mockTrackEvent).toHaveBeenCalledWith(
        'creator_shifu_setting_save',
        expect.objectContaining({ follow_up_mode: 'text' }),
      );
    });
  });

  describe('Live model selection', () => {
    const gemini: FollowUpModelCatalogItem = {
      model: 'gemini-3.8-live',
      display_name: 'Gemini Live',
      interaction_mode: 'live_voice',
      allowed_roles: ['follow_up'],
      billing_mode: 'free_preview',
      voices: [
        { voice_id: 'Kore', style: 'Firm' },
        { voice_id: 'Puck', style: 'Upbeat' },
      ],
    };
    const gpt: FollowUpModelCatalogItem = {
      ...gemini,
      model: 'gpt-live-1.1',
      display_name: 'GPT Live',
      voices: ['marin', 'cedar', 'stone', 'willow', 'pearl', 'meridian'].map(
        voice_id => ({ voice_id, style: '' }),
      ),
    };
    const liveConfig = (voice: string) => ({
      provider: 'llm',
      mode: 'provider_only',
      config: { live_voice: voice },
    });
    const course = {
      bid: 'course-1',
      name: 'Private voice course',
      description: 'Private description',
      system_prompt: 'Private prompt',
      model: '3',
      price: 1,
      follow_up_mode: 'live_voice',
      ask_model: gemini.model,
      ask_provider_config: liveConfig('Puck'),
    };
    const saveEvent = (provider: string, saveType = 'manual') => [
      'creator_shifu_setting_save',
      {
        shifu_bid: 'course-1',
        save_type: saveType,
        tts_enabled: false,
        default_listen_mode_enabled: false,
        use_learner_language: false,
        follow_up_mode: 'live_voice',
        live_provider: provider,
        price_tier: 'standard_paid',
        main_model_index: '3',
        main_model_fallback: false,
        follow_up_model_fallback: false,
        follow_up_model_index: 'not_applicable',
      },
    ];
    const modelPicker = () =>
      screen.getByRole('combobox', {
        name: 'module.shifuSetting.liveModelLabel',
      });
    const voicePicker = () =>
      screen.getByRole('combobox', {
        name: 'module.shifuSetting.liveVoiceLabel',
      });
    const openPicker = (picker: HTMLElement) => {
      fireEvent.keyDown(picker, { key: 'Enter' });
      return screen.getAllByRole('option');
    };
    const choose = (name: RegExp | string) => {
      fireEvent.click(screen.getByRole('option', { name }));
    };
    const originalScrollIntoView = Element.prototype.scrollIntoView;

    afterEach(() => {
      Element.prototype.scrollIntoView = originalScrollIntoView;
      mockAskSettingsSection.mockReset();
    });

    beforeEach(() => {
      Element.prototype.scrollIntoView = jest.fn();
      const AskSettingsSection = jest.requireActual(
        './AskSettingsSection',
      ).default;
      mockAskSettingsSection.mockImplementation(props => (
        <AskSettingsSection {...props} />
      ));
      mockGetFollowUpModelCatalog.mockResolvedValue([
        {
          model: '1',
          interaction_mode: 'text',
          display_name: 'Default',
          voices: [],
        },
        gemini,
        gpt,
      ]);
      mockGetShifuDetail.mockResolvedValue(course);
    });

    it('shows a saved voice missing from the current Live catalog until a replacement is chosen', async () => {
      mockGetShifuDetail.mockResolvedValue({
        ...course,
        ask_model: gpt.model,
        ask_provider_config: liveConfig('retired-voice'),
      });
      renderOpenSettings();
      await screen.findByDisplayValue(course.name);

      expect(voicePicker()).toHaveTextContent('retired-voice');
      openPicker(voicePicker());
      expect(
        screen.queryByRole('option', { name: 'retired-voice' }),
      ).toBeNull();
      choose('cedar');
      expect(voicePicker()).toHaveTextContent('cedar');
    });

    it('limits voices to the selected Live model and replaces incompatible selections', async () => {
      renderOpenSettings();
      await screen.findByDisplayValue(course.name);
      expect(modelPicker()).toHaveTextContent('Gemini Live');
      expect(voicePicker()).toHaveTextContent('Puck');
      expect(openPicker(modelPicker())).toHaveLength(2);
      choose(/GPT Live/);
      expect(voicePicker()).toHaveTextContent('marin');
      const voices = openPicker(voicePicker());
      expect(voices.map(option => option.textContent).sort()).toEqual([
        'cedar',
        'marin',
        'meridian',
        'pearl',
        'stone',
        'willow',
      ]);
      choose(/cedar/);
      expect(voicePicker()).toHaveTextContent('cedar');

      openPicker(modelPicker());
      choose(/Gemini Live/);
      expect(voicePicker()).toHaveTextContent(/Kore|Puck/);
      expect(openPicker(voicePicker())).toHaveLength(2);
      expect(screen.getByRole('option', { name: /Kore/ })).toBeEnabled();
      choose(/Puck/);
      expect(voicePicker()).toHaveTextContent('Puck');
      expect(mockTrackEvent).not.toHaveBeenCalled();
    });

    it.each([
      {
        provider: 'openai',
        model: gpt,
        initialVoice: 'marin',
        voice: 'willow',
      },
      {
        provider: 'google',
        model: gemini,
        initialVoice: 'Kore',
        voice: 'Puck',
      },
    ])(
      'saves and reopens $provider as the only available Live provider even when tracking fails',
      async ({ provider, model, initialVoice, voice }) => {
        mockGetFollowUpModelCatalog.mockResolvedValue([model]);
        mockGetShifuDetail.mockResolvedValue({
          ...course,
          follow_up_mode: 'text',
          ask_model: '1',
          ask_provider_config: {
            provider: 'llm',
            mode: 'provider_only',
            config: {},
          },
        });
        const save = createDeferred<void>();
        mockSaveShifuDetail.mockReturnValue(save.promise);
        if (provider === 'openai') {
          mockTrackEvent.mockImplementationOnce(() => {
            throw new Error('Analytics offline');
          });
        } else {
          mockTrackEvent.mockRejectedValueOnce(new Error('Analytics offline'));
        }

        const { onSave, unmount } = renderOpenSettings();
        await screen.findByDisplayValue(course.name);
        expect(
          screen.queryByRole('combobox', {
            name: 'module.shifuSetting.liveModelLabel',
          }),
        ).toBeNull();
        const mode = screen.getByRole('combobox', {
          name: 'module.shifuSetting.askModel',
        });
        expect(mode).toHaveTextContent('module.shifuSetting.modelOptions.text');
        expect(openPicker(mode)).toHaveLength(2);
        choose('module.shifuSetting.modelOptions.liveVoice');
        expect(modelPicker()).toHaveTextContent(model.display_name);
        expect(voicePicker()).toHaveTextContent(initialVoice);
        openPicker(voicePicker());
        choose(new RegExp(voice));
        fireEvent.click(screen.getByLabelText('close-settings'));
        await waitFor(() =>
          expect(mockSaveShifuDetail).toHaveBeenCalledTimes(1),
        );
        const payload = mockSaveShifuDetail.mock.calls[0][0];
        expect(payload).toMatchObject({
          ask_model: model.model,
          ask_provider_config: liveConfig(voice),
        });
        expect(payload).not.toHaveProperty('model');
        expect(mockTrackEvent).not.toHaveBeenCalled();
        expect(onSave).not.toHaveBeenCalled();
        await act(async () => {
          save.resolve();
          await save.promise;
        });
        expect(onSave).toHaveBeenCalledTimes(1);
        expect(screen.queryByLabelText('close-settings')).toBeNull();
        expect(mockTrackEvent.mock.calls).toStrictEqual([saveEvent(provider)]);
        expect(JSON.stringify(mockTrackEvent.mock.calls)).not.toMatch(
          /Private|system_prompt|ask_provider_config|willow|Puck|gpt-live|gemini-3.8/,
        );

        unmount();
        mockGetShifuDetail.mockResolvedValue({ ...course, ...payload });
        renderOpenSettings();
        await screen.findByDisplayValue(course.name);
        expect(modelPicker()).toHaveTextContent(model.display_name);
        expect(voicePicker()).toHaveTextContent(voice);
        expect(mockTrackEvent).toHaveBeenCalledTimes(1);
      },
    );

    it('autosaves a model switch with its default voice and then a voice-only edit', async () => {
      const { onSave } = renderOpenSettings();
      await screen.findByDisplayValue(course.name);
      const advance = (ms: number) =>
        act(async () => {
          jest.advanceTimersByTime(ms);
        });
      jest.useFakeTimers();
      try {
        openPicker(modelPicker());
        choose('GPT Live');
        await advance(3000);
        expect(mockSaveShifuDetail).toHaveBeenCalledTimes(1);
        expect(mockSaveShifuDetail.mock.calls[0][0]).toMatchObject({
          ask_model: gpt.model,
          ask_provider_config: liveConfig('marin'),
        });
        openPicker(voicePicker());
        choose('stone');
        await advance(1000);
        openPicker(voicePicker());
        choose('pearl');
        await advance(2000);
        expect(mockSaveShifuDetail).toHaveBeenCalledTimes(1);
        await advance(1000);
        expect(mockSaveShifuDetail).toHaveBeenCalledTimes(2);
        expect(
          mockSaveShifuDetail.mock.calls[1][0].ask_provider_config,
        ).toEqual(liveConfig('pearl'));
        await advance(3000);
        expect(onSave).toHaveBeenCalledTimes(2);
        expect(mockTrackEvent.mock.calls).toStrictEqual([
          saveEvent('openai', 'auto'),
          saveEvent('openai', 'auto'),
        ]);
        for (const [payload] of mockSaveShifuDetail.mock.calls) {
          expect(payload).not.toHaveProperty('model');
        }
        expect(voicePicker()).toHaveTextContent('pearl');
      } finally {
        jest.useRealTimers();
      }
    });

    it.each([
      { provider: 'openai', model: gpt, voice: 'meridian', other: gemini },
      { provider: 'google', model: gemini, voice: 'Puck', other: gpt },
    ])(
      'preserves an unavailable $provider selection on an unrelated edit',
      async ({ provider, model, voice, other }) => {
        mockGetShifuDetail.mockResolvedValue({
          ...course,
          ask_model: model.model,
          ask_provider_config: liveConfig(voice),
        });
        mockGetFollowUpModelCatalog.mockResolvedValue([other]);
        const { onSave } = renderOpenSettings();
        const title = await screen.findByDisplayValue(course.name);
        expect(modelPicker()).toHaveTextContent(
          'module.shifuSetting.modelOptions.unavailable',
        );
        expect(modelPicker()).not.toHaveTextContent(other.display_name);
        expect(voicePicker()).toHaveTextContent(voice);
        expect(voicePicker()).toBeDisabled();
        fireEvent.change(title, { target: { value: 'Edited title' } });
        fireEvent.click(screen.getByLabelText('close-settings'));
        await waitFor(() => expect(onSave).toHaveBeenCalledTimes(1));
        const payload = mockSaveShifuDetail.mock.calls[0][0];
        expect(payload).not.toHaveProperty('ask_model');
        expect(payload).not.toHaveProperty('model');
        expect(payload.ask_provider_config).toEqual(liveConfig(voice));
        expect(mockTrackEvent.mock.calls).toStrictEqual([saveEvent(provider)]);
      },
    );

    it('locks both Live pickers for a read-only collaborator and closes without saving', async () => {
      mockCurrentShifu.readonly = true;
      mockUserState.userInfo.user_id = 'collaborator-1';
      renderOpenSettings();
      await screen.findByDisplayValue(course.name);
      expect(modelPicker()).toBeDisabled();
      expect(voicePicker()).toBeDisabled();
      fireEvent.click(screen.getByLabelText('close-settings'));
      expect(screen.queryByLabelText('close-settings')).toBeNull();
      expect(mockSaveShifuDetail).not.toHaveBeenCalled();
      expect(mockTrackEvent).not.toHaveBeenCalled();
    });

    it('keeps the edited model and voice on a failed save and only counts the retry', async () => {
      mockSaveShifuDetail.mockRejectedValueOnce(
        new Error('Private API failure'),
      );
      const { onSave } = renderOpenSettings();
      await screen.findByDisplayValue(course.name);
      openPicker(modelPicker());
      choose('GPT Live');
      openPicker(voicePicker());
      choose('cedar');
      fireEvent.click(screen.getByLabelText('close-settings'));
      await waitFor(() =>
        expect(mockToast).toHaveBeenCalledWith(
          expect.objectContaining({ title: 'Private API failure' }),
        ),
      );
      expect(mockTrackEvent).not.toHaveBeenCalled();
      expect(onSave).not.toHaveBeenCalled();
      expect(modelPicker()).toHaveTextContent('GPT Live');
      expect(voicePicker()).toHaveTextContent('cedar');
      fireEvent.click(screen.getByLabelText('close-settings'));
      await waitFor(() => expect(onSave).toHaveBeenCalledTimes(1));
      expect(mockSaveShifuDetail.mock.calls[1][0]).toMatchObject({
        ask_model: gpt.model,
        ask_provider_config: liveConfig('cedar'),
      });
      expect(mockTrackEvent.mock.calls).toStrictEqual([saveEvent('openai')]);
      expect(JSON.stringify(mockTrackEvent.mock.calls)).not.toContain(
        'Private API failure',
      );
    });
  });

  it('forces Live to built-in provider-only configuration with the default voice', async () => {
    mockGetFollowUpModelCatalog.mockResolvedValue([
      {
        model: '1',
        display_name: 'Text model',
        interaction_mode: 'text',
        allowed_roles: ['main', 'follow_up'],
        billing_mode: 'billable',
        voices: [],
        is_default: true,
      },
      {
        model: 'gemini-3.8-live',
        display_name: 'Gemini Live',
        interaction_mode: 'live_voice',
        allowed_roles: ['follow_up'],
        billing_mode: 'free_preview',
        voices: [{ voice_id: 'Kore', style: 'Firm' }],
      },
    ]);
    mockGetShifuDetail.mockResolvedValue({
      bid: 'course-1',
      name: 'Private course name',
      description: 'Private course description',
      keywords: [],
      model: '',
      price: 1,
      avatar: '',
      system_prompt: '',
      ask_model: '1',
      ask_provider_config: {
        provider: 'dify',
        mode: 'provider_only',
        config: { api_key: 'must-not-survive' },
      },
      tts_enabled: false,
      default_listen_mode_enabled: false,
      use_learner_language: false,
    });
    renderOpenSettings();

    await waitFor(() => {
      const latestProps = mockAskSettingsSection.mock.calls.at(-1)?.[0] as {
        askModelOptions: unknown[];
      };
      expect(latestProps.askModelOptions).toHaveLength(2);
    });
    const selectLive = mockAskSettingsSection.mock.calls.at(-1)?.[0]
      .onAskModelChange as (model: string) => void;
    act(() => selectLive('gemini-3.8-live'));
    await waitFor(() => {
      expect(mockAskSettingsSection.mock.calls.at(-1)?.[0]).toEqual(
        expect.objectContaining({
          isLiveVoiceFollowUp: true,
          liveVoice: 'Kore',
          resolvedAskProvider: 'llm',
        }),
      );
    });

    fireEvent.click(screen.getByLabelText('close-settings'));

    await waitFor(() => expect(mockSaveShifuDetail).toHaveBeenCalledTimes(1));
    expect(mockSaveShifuDetail.mock.calls[0][0]).toEqual(
      expect.objectContaining({
        ask_model: 'gemini-3.8-live',
        ask_provider_config: {
          provider: 'llm',
          mode: 'provider_only',
          config: { live_voice: 'Kore' },
        },
      }),
    );
    await waitFor(() => {
      expect(mockTrackEvent).toHaveBeenCalledWith(
        'creator_shifu_setting_save',
        expect.objectContaining({ follow_up_mode: 'live_voice' }),
      );
    });
  });

  const configureModelProvider = (modelIndex: string, provider: string) => {
    mockGetFollowUpModelCatalog.mockResolvedValue([
      { model: modelIndex, interaction_mode: 'text', voices: [] },
    ]);
    mockAskConfig.mockResolvedValue({
      providers: [
        { provider: 'llm', json_schema: { properties: {} } },
        ...['dify', 'coze'].map(name => ({
          provider: name,
          default_config: { api_key: 'default-secret', inputs: {} },
          json_schema: {
            properties: {
              api_key: { type: 'string' },
              inputs: { type: 'object' },
            },
            required: ['api_key'],
          },
        })),
      ],
    });
    mockGetShifuDetail.mockResolvedValue({
      bid: 'course-1',
      name: 'Private numbered model course',
      description: '',
      keywords: [],
      model: modelIndex,
      price: 1,
      avatar: '',
      ask_model: modelIndex,
      follow_up_mode: 'text',
      ask_provider_config: {
        provider,
        mode: 'provider_only',
        config: { api_key: 'saved-secret', inputs: { lesson: 1 } },
      },
      tts_enabled: false,
      default_listen_mode_enabled: false,
      use_learner_language: false,
    });
    return () =>
      mockAskSettingsSection.mock.calls.at(-1)?.[0] as {
        resolvedAskProvider: string;
        onAskProviderChange: (provider: string) => void;
        setAskProviderConfig: React.Dispatch<
          React.SetStateAction<Record<string, unknown>>
        >;
        setAskProviderObjectInputs: React.Dispatch<
          React.SetStateAction<Record<string, string>>
        >;
      };
  };

  it.each([false, true])(
    'retains API-configured workflow context on an unrelated title save when tracking throws=%s',
    async trackingThrows => {
      const latestProps = configureModelProvider('1', 'coze_workflow');
      const persisted = {
        api_key: 'saved-secret',
        workflow_id: 'workflow-1',
        context_key: 'classroom_context',
        query_key: 'input',
        parameters: { tenant: 'private-tenant' },
        extra_body: { bot_id: 'private-bot' },
      };
      mockAskConfig.mockResolvedValue({
        providers: [
          {
            provider: 'coze_workflow',
            default_config: { api_key: '', workflow_id: '' },
            json_schema: {
              additionalProperties: true,
              properties: {
                api_key: { type: 'string' },
                workflow_id: { type: 'string' },
              },
              required: ['api_key', 'workflow_id'],
            },
          },
        ],
      });
      const detail = await mockGetShifuDetail();
      mockGetShifuDetail.mockResolvedValue({
        ...detail,
        ask_provider_config: {
          provider: 'coze_workflow',
          mode: 'provider_only',
          config: persisted,
        },
      });
      if (trackingThrows)
        mockTrackEvent.mockImplementation(() => {
          throw new Error('analytics unavailable');
        });
      const { onSave } = renderOpenSettings();
      const name = await screen.findByDisplayValue(
        'Private numbered model course',
      );
      await waitFor(() =>
        expect(latestProps().resolvedAskProvider).toBe('coze_workflow'),
      );
      fireEvent.change(name, { target: { value: 'Updated title' } });
      fireEvent.submit(name.closest('form')!);
      await waitFor(() => expect(mockSaveShifuDetail).toHaveBeenCalledTimes(1));
      expect(mockSaveShifuDetail.mock.calls[0][0].ask_provider_config).toEqual({
        provider: 'coze_workflow',
        mode: 'provider_only',
        config: persisted,
      });
      await waitFor(() => expect(onSave).toHaveBeenCalledTimes(1));
      expect(mockTrackEvent).toHaveBeenCalledWith(
        'creator_shifu_setting_save',
        expect.objectContaining({ shifu_bid: 'course-1', save_type: 'manual' }),
      );
      expect(JSON.stringify(mockTrackEvent.mock.calls)).not.toMatch(
        /context_key|classroom_context|query_key|private-tenant|private-bot|saved-secret|parameters|extra_body/,
      );
    },
  );

  it.each(
    ['1', '3', '7'].flatMap(modelIndex =>
      ['dify', 'coze'].flatMap(provider =>
        ['provider', 'scalar', 'object'].map(edit => ({
          modelIndex,
          provider,
          edit,
        })),
      ),
    ),
  )(
    'saves $edit edits for $provider with model index $modelIndex',
    async ({ modelIndex, provider, edit }) => {
      const initialProvider = edit === 'provider' ? 'llm' : provider;
      const latestProps = configureModelProvider(modelIndex, initialProvider);
      renderOpenSettings();
      await screen.findByDisplayValue('Private numbered model course');
      await waitFor(() =>
        expect(latestProps().resolvedAskProvider).toBe(initialProvider),
      );
      act(() => {
        if (edit === 'provider') latestProps().onAskProviderChange(provider);
        if (edit === 'scalar')
          latestProps().setAskProviderConfig(previous => ({
            ...previous,
            api_key: 'edited-secret',
          }));
        if (edit === 'object')
          latestProps().setAskProviderObjectInputs({ inputs: '{"lesson":2}' });
      });
      expect(mockTrackEvent).not.toHaveBeenCalled();
      fireEvent.click(screen.getByLabelText('close-settings'));
      await waitFor(() => expect(mockSaveShifuDetail).toHaveBeenCalledTimes(1));
      expect(mockSaveShifuDetail.mock.calls[0][0]).toEqual(
        expect.objectContaining({
          ask_provider_config: {
            provider,
            mode: 'provider_only',
            config: {
              api_key:
                edit === 'provider'
                  ? 'default-secret'
                  : edit === 'scalar'
                    ? 'edited-secret'
                    : 'saved-secret',
              inputs:
                edit === 'provider'
                  ? {}
                  : { lesson: edit === 'object' ? 2 : 1 },
            },
          },
        }),
      );
      await waitFor(() => expect(mockTrackEvent).toHaveBeenCalledTimes(1));
      expect(mockTrackEvent).toHaveBeenCalledWith(
        'creator_shifu_setting_save',
        {
          shifu_bid: 'course-1',
          save_type: 'manual',
          tts_enabled: false,
          default_listen_mode_enabled: false,
          use_learner_language: false,
          follow_up_mode: 'text',
          price_tier: 'standard_paid',
          main_model_index: modelIndex,
          main_model_fallback: false,
          follow_up_model_fallback: false,
          follow_up_model_index: modelIndex,
        },
      );
      expect(JSON.stringify(mockTrackEvent.mock.calls)).not.toMatch(
        /secret|api_key|inputs|dify|coze/,
      );
    },
  );

  it.each(['1', '3', '7'])(
    'preserves untouched %s provider settings when its provider metadata is missing',
    async modelIndex => {
      const latestProps = configureModelProvider(modelIndex, 'dify');
      mockAskConfig.mockResolvedValue({
        providers: [{ provider: 'llm', json_schema: { properties: {} } }],
      });
      renderOpenSettings();
      await screen.findByDisplayValue('Private numbered model course');
      await waitFor(() =>
        expect(latestProps().resolvedAskProvider).toBe('llm'),
      );
      fireEvent.click(screen.getByLabelText('close-settings'));
      await waitFor(() => expect(mockSaveShifuDetail).toHaveBeenCalledTimes(1));
      expect(mockSaveShifuDetail.mock.calls[0][0]).toEqual(
        expect.objectContaining({
          ask_provider_config: {
            provider: 'dify',
            mode: 'provider_only',
            config: { api_key: 'saved-secret', inputs: { lesson: 1 } },
          },
        }),
      );
    },
  );

  it.each(['required', 'invalid_json'])(
    'validates %s errors in edited model provider settings before saving',
    async error => {
      const latestProps = configureModelProvider('1', 'dify');
      renderOpenSettings();
      await screen.findByDisplayValue('Private numbered model course');
      await waitFor(() =>
        expect(latestProps().resolvedAskProvider).toBe('dify'),
      );
      act(() => {
        if (error === 'required')
          latestProps().setAskProviderConfig({ api_key: '' });
        else latestProps().setAskProviderObjectInputs({ inputs: '{' });
      });
      fireEvent.click(screen.getByLabelText('close-settings'));
      await waitFor(() => expect(mockToast).toHaveBeenCalled());
      expect(mockSaveShifuDetail).not.toHaveBeenCalled();
      expect(mockTrackEvent).not.toHaveBeenCalled();
      expect(screen.getByLabelText('close-settings')).toBeInTheDocument();
    },
  );

  it('preserves external provider and unsaved fields across a Live round trip', async () => {
    mockGetFollowUpModelCatalog.mockResolvedValue([
      {
        model: '1',
        display_name: 'Text',
        interaction_mode: 'text',
        voices: [],
      },
      {
        model: 'live-model',
        display_name: 'Live',
        interaction_mode: 'live_voice',
        voices: [
          { voice_id: 'Kore', style: 'Firm' },
          { voice_id: 'Puck', style: 'Upbeat' },
        ],
      },
    ]);
    mockAskConfig.mockResolvedValue({
      providers: [
        { provider: 'llm', json_schema: { properties: {} } },
        {
          provider: 'dify',
          json_schema: {
            properties: {
              api_key: { type: 'string' },
              inputs: { type: 'object' },
            },
            required: ['api_key'],
          },
        },
      ],
    });
    mockGetShifuDetail.mockResolvedValue({
      bid: 'course-1',
      name: 'Private course name',
      description: 'Private course description',
      keywords: [],
      model: '',
      price: 1,
      avatar: '',
      system_prompt: '',
      ask_model: '1',
      ask_provider_config: {
        provider: 'dify',
        mode: 'provider_only',
        config: { api_key: 'saved-secret' },
      },
      tts_enabled: false,
      default_listen_mode_enabled: false,
      use_learner_language: false,
    });
    renderOpenSettings();
    const latestProps = () =>
      mockAskSettingsSection.mock.calls.at(-1)?.[0] as {
        onAskModelChange: (model: string) => void;
        onLiveVoiceChange: (voice: string) => void;
        setAskProviderConfig: (config: Record<string, unknown>) => void;
        setAskProviderObjectInputs: (inputs: Record<string, string>) => void;
        resolvedAskProvider: string;
        liveVoice: string;
      };
    await waitFor(() => expect(latestProps().resolvedAskProvider).toBe('dify'));
    act(() => {
      latestProps().setAskProviderConfig({ api_key: 'edited-secret' });
      latestProps().setAskProviderObjectInputs({ inputs: '{"lesson":1}' });
    });
    act(() => latestProps().onAskModelChange('live-model'));
    expect(latestProps().resolvedAskProvider).toBe('llm');
    act(() => latestProps().onLiveVoiceChange('Puck'));
    act(() => latestProps().onAskModelChange('1'));
    expect(latestProps().resolvedAskProvider).toBe('dify');
    act(() => latestProps().onAskModelChange('live-model'));
    expect(latestProps().liveVoice).toBe('Puck');
    act(() => latestProps().onAskModelChange('1'));
    fireEvent.click(screen.getByLabelText('close-settings'));
    await waitFor(() => expect(mockSaveShifuDetail).toHaveBeenCalledTimes(1));
    expect(mockSaveShifuDetail.mock.calls[0][0]).toEqual(
      expect.objectContaining({
        ask_model: '1',
        ask_provider_config: {
          provider: 'dify',
          mode: 'provider_only',
          config: { api_key: 'edited-secret', inputs: { lesson: 1 } },
        },
      }),
    );
    expect(mockTrackEvent).toHaveBeenCalledWith(
      'creator_shifu_setting_save',
      expect.objectContaining({ follow_up_mode: 'text' }),
    );
    expect(JSON.stringify(mockTrackEvent.mock.calls)).not.toContain(
      'edited-secret',
    );
  });

  it('preserves the selected Live voice across a temporary text-model switch', async () => {
    mockGetFollowUpModelCatalog.mockResolvedValue([
      {
        model: '1',
        display_name: 'Text model',
        interaction_mode: 'text',
        allowed_roles: ['main', 'follow_up'],
        billing_mode: 'billable',
        voices: [],
        is_default: true,
      },
      {
        model: 'gemini-3.8-live',
        display_name: 'Gemini Live',
        interaction_mode: 'live_voice',
        allowed_roles: ['follow_up'],
        billing_mode: 'free_preview',
        voices: [
          { voice_id: 'Kore', style: 'Firm' },
          { voice_id: 'Puck', style: 'Upbeat' },
        ],
      },
    ]);
    mockGetShifuDetail.mockResolvedValue({
      bid: 'course-1',
      name: 'Private course name',
      description: 'Private course description',
      keywords: [],
      model: '',
      price: 1,
      avatar: '',
      system_prompt: '',
      ask_model: 'gemini-3.8-live',
      ask_provider_config: {
        provider: 'llm',
        mode: 'provider_only',
        config: { live_voice: 'Puck' },
      },
      tts_enabled: false,
      default_listen_mode_enabled: false,
      use_learner_language: false,
    });
    renderOpenSettings();

    await waitFor(() => {
      expect(mockAskSettingsSection.mock.calls.at(-1)?.[0]).toEqual(
        expect.objectContaining({
          isLiveVoiceFollowUp: true,
          liveVoice: 'Puck',
        }),
      );
    });

    const selectText = mockAskSettingsSection.mock.calls.at(-1)?.[0]
      .onAskModelChange as (model: string) => void;
    act(() => selectText('1'));
    await waitFor(() => {
      expect(mockAskSettingsSection.mock.calls.at(-1)?.[0]).toEqual(
        expect.objectContaining({ isLiveVoiceFollowUp: false }),
      );
    });

    const selectLive = mockAskSettingsSection.mock.calls.at(-1)?.[0]
      .onAskModelChange as (model: string) => void;
    act(() => selectLive('gemini-3.8-live'));
    await waitFor(() => {
      expect(mockAskSettingsSection.mock.calls.at(-1)?.[0]).toEqual(
        expect.objectContaining({
          isLiveVoiceFollowUp: true,
          liveVoice: 'Puck',
        }),
      );
    });

    const selectTextAgain = mockAskSettingsSection.mock.calls.at(-1)?.[0]
      .onAskModelChange as (model: string) => void;
    act(() => selectTextAgain('1'));
    await waitFor(() => {
      expect(mockAskSettingsSection.mock.calls.at(-1)?.[0]).toEqual(
        expect.objectContaining({ isLiveVoiceFollowUp: false }),
      );
    });

    fireEvent.click(screen.getByLabelText('close-settings'));

    await waitFor(() => expect(mockSaveShifuDetail).toHaveBeenCalledTimes(1));
    expect(mockSaveShifuDetail.mock.calls[0][0]).toEqual(
      expect.objectContaining({
        ask_model: '1',
        ask_provider_config: {
          provider: 'llm',
          mode: 'provider_only',
          config: { live_voice: 'Puck' },
        },
      }),
    );
  });
});

describe('ShifuSetting numbered model persistence', () => {
  it('saves a text model index over a retained Live model without exposing or overwriting it', async () => {
    jest.clearAllMocks();
    mockEnvState.billingEnabled = 'false';
    mockGetFollowUpModelCatalog.mockResolvedValue([
      { model: 'gemini-3.8-live', interaction_mode: 'live_voice', voices: [] },
    ]);
    mockTtsConfig.mockResolvedValue({ providers: [], model_options: [] });
    mockAskConfig.mockResolvedValue({ providers: [] });
    mockSaveShifuDetail.mockResolvedValue(undefined);
    mockTrackEvent.mockImplementation(() => undefined);
    mockGetShifuDetail.mockResolvedValue({
      bid: 'course-1',
      name: 'Numbered model course',
      description: '',
      model: '7',
      ask_model: '1',
      follow_up_mode: 'text',
      price: 1,
      ask_provider_config: {
        provider: 'llm',
        mode: 'provider_only',
        config: {},
      },
    });
    renderOpenSettings();
    await screen.findByDisplayValue('Numbered model course');
    await waitFor(() =>
      expect(mockAskSettingsSection.mock.calls.at(-1)?.[0]).toEqual(
        expect.objectContaining({
          isLiveVoiceFollowUp: false,
          askModelIndex: '1',
        }),
      ),
    );
    act(() =>
      mockAskSettingsSection.mock.calls.at(-1)?.[0].onAskModelIndexChange('3'),
    );
    fireEvent.click(screen.getByLabelText('close-settings'));
    await waitFor(() => expect(mockSaveShifuDetail).toHaveBeenCalledTimes(1));
    expect(mockSaveShifuDetail.mock.calls[0][0]).toEqual(
      expect.objectContaining({
        ask_model: '3',
      }),
    );
    const modelFields = Object.keys(
      mockSaveShifuDetail.mock.calls[0][0],
    ).filter(
      key => key === 'model' || key === 'ask_model' || key.includes('llm'),
    );
    expect(modelFields).toEqual(['ask_model']);
    expect(mockTrackEvent).toHaveBeenCalledWith(
      'creator_shifu_setting_save',
      expect.objectContaining({
        main_model_index: '7',
        main_model_fallback: false,
        follow_up_model_fallback: false,
        follow_up_model_index: '3',
        follow_up_mode: 'text',
      }),
    );
  });
});

describe('ShifuSetting Live-to-text availability', () => {
  const liveCourse = {
    bid: 'course-1',
    name: 'Private Live course',
    description: '',
    model: '1',
    ask_model: 'gemini-3.8-live',
    follow_up_mode: 'live_voice',
    price: 1,
    ask_provider_config: {
      provider: 'llm',
      mode: 'provider_only',
      config: { live_voice: 'Puck' },
    },
  };
  const latest = () => mockAskSettingsSection.mock.calls.at(-1)?.[0];
  const openLive = async () => {
    renderOpenSettings();
    await screen.findByDisplayValue('Private Live course');
    await waitFor(() => expect(latest().isLiveVoiceFollowUp).toBe(true));
  };
  beforeEach(() => {
    jest.clearAllMocks();
    mockGetCourseModelOptions.mockReset();
    mockEnvState.billingEnabled = 'false';
    mockTtsConfig.mockResolvedValue({ providers: [], model_options: [] });
    mockAskConfig.mockResolvedValue({ providers: [] });
    mockSaveShifuDetail.mockResolvedValue(undefined);
    mockTrackEvent.mockImplementation(() => undefined);
    mockGetShifuDetail.mockResolvedValue(liveCourse);
    mockGetFollowUpModelCatalog.mockResolvedValue([
      { model: 'gemini-3.8-live', interaction_mode: 'live_voice', voices: [] },
    ]);
  });
  it.each(['unavailable', 'missing', 'failure'])(
    'keeps Live when default model availability is %s',
    async status => {
      if (status === 'failure')
        mockGetCourseModelOptions.mockRejectedValue(
          new Error('private provider error'),
        );
      else
        mockGetCourseModelOptions.mockResolvedValue(
          status === 'missing' ? [] : [{ index: '1', available: false }],
        );
      await openLive();
      await act(async () => latest().onFollowUpModeChange('text'));
      expect(latest()).toEqual(
        expect.objectContaining({
          isLiveVoiceFollowUp: true,
          askModelIndex: null,
          checkingTextMode: false,
        }),
      );
      expect(mockToast).toHaveBeenCalledWith({
        'data-failure-category': 'unavailable',
        title: 'module.shifuSetting.modelOptions.unavailable',
        variant: 'destructive',
      });
      expect(mockSaveShifuDetail).not.toHaveBeenCalled();
      expect(mockTrackEvent).not.toHaveBeenCalled();
      fireEvent.click(screen.getByLabelText('close-settings'));
      await waitFor(() => expect(mockSaveShifuDetail).toHaveBeenCalledTimes(1));
      expect(mockSaveShifuDetail.mock.calls[0][0]).not.toHaveProperty(
        'ask_model',
      );
      expect(mockTrackEvent).toHaveBeenCalledWith(
        'creator_shifu_setting_save',
        expect.objectContaining({
          follow_up_mode: 'live_voice',
          follow_up_model_index: 'not_applicable',
        }),
      );
      expect(JSON.stringify(mockTrackEvent.mock.calls)).not.toMatch(
        /gemini|private provider error|Private Live course/,
      );
    },
  );
  it.each([false, true])(
    'saves the available default model even if tracking fails=%s',
    async trackingFails => {
      mockGetCourseModelOptions.mockResolvedValue([
        { index: '1', available: true },
      ]);
      if (trackingFails)
        mockTrackEvent.mockImplementation(() => {
          throw new Error('analytics unavailable');
        });
      await openLive();
      await act(async () => latest().onFollowUpModeChange('text'));
      expect(latest()).toEqual(
        expect.objectContaining({
          isLiveVoiceFollowUp: false,
          askModelIndex: '1',
        }),
      );
      expect(mockTrackEvent).not.toHaveBeenCalled();
      fireEvent.click(screen.getByLabelText('close-settings'));
      await waitFor(() => expect(mockSaveShifuDetail).toHaveBeenCalledTimes(1));
      expect(mockSaveShifuDetail.mock.calls[0][0].ask_model).toBe('1');
      expect(mockTrackEvent).toHaveBeenCalledTimes(1);
      expect(mockTrackEvent).toHaveBeenCalledWith(
        'creator_shifu_setting_save',
        expect.objectContaining({
          follow_up_mode: 'text',
          follow_up_model_index: '1',
        }),
      );
      expect(JSON.stringify(mockTrackEvent.mock.calls)).not.toMatch(
        /gemini|Private Live course|live_voice/,
      );
    },
  );
  it('ignores an availability response after the dialog closes', async () => {
    let resolveOptions!: (options: unknown[]) => void;
    mockGetCourseModelOptions.mockReturnValue(
      new Promise(resolve => {
        resolveOptions = resolve;
      }),
    );
    await openLive();
    let switching!: Promise<void>;
    act(() => {
      switching = latest().onFollowUpModeChange('text');
    });
    expect(latest().checkingTextMode).toBe(true);
    expect(latest().isLiveVoiceFollowUp).toBe(true);
    fireEvent.click(screen.getByLabelText('close-settings'));
    await waitFor(() => expect(mockSaveShifuDetail).toHaveBeenCalledTimes(1));
    await act(async () => {
      resolveOptions([{ index: '1', available: true }]);
      await switching;
    });
    expect(mockSaveShifuDetail.mock.calls[0][0]).not.toHaveProperty(
      'ask_model',
    );
    expect(latest().isLiveVoiceFollowUp).toBe(true);
    expect(mockTrackEvent).toHaveBeenCalledTimes(1);
  });
  it('rechecks the remembered model index instead of silently replacing it with the default', async () => {
    mockGetShifuDetail.mockResolvedValue({
      ...liveCourse,
      ask_model: '3',
      follow_up_mode: 'text',
    });
    mockGetCourseModelOptions.mockResolvedValue([
      { index: '1', available: true },
      { index: '3', available: false },
    ]);
    renderOpenSettings();
    await screen.findByDisplayValue('Private Live course');
    await act(async () => latest().onFollowUpModeChange('live_voice'));
    expect(latest().isLiveVoiceFollowUp).toBe(true);
    await act(async () => latest().onFollowUpModeChange('text'));
    expect(latest().isLiveVoiceFollowUp).toBe(true);
    expect(mockToast).toHaveBeenCalledTimes(1);
    expect(mockTrackEvent).not.toHaveBeenCalled();
  });
});

describe('ShifuSetting compatibility fallback and explicit selection', () => {
  const main = () => mockMainModelSelector.mock.calls.at(-1)?.[0];
  const followUp = () => mockAskSettingsSection.mock.calls.at(-1)?.[0];
  const submitSettings = (submission: string) => {
    if (submission === 'close') {
      fireEvent.click(screen.getByLabelText('close-settings'));
      return;
    }
    fireEvent.submit(
      screen.getByDisplayValue('Compatibility course').closest('form')!,
    );
  };
  const detail = {
    bid: 'course-1',
    name: 'Compatibility course',
    description: '',
    keywords: [],
    model: '1',
    model_fallback: true,
    model_display_name: 'Default label',
    ask_model: '1',
    ask_model_fallback: true,
    ask_model_display_name: 'Default label',
    follow_up_mode: 'text',
    price: 0,
    ask_provider_config: { provider: 'llm', mode: 'provider_only', config: {} },
  };
  const open = async () => {
    const result = renderOpenSettings();
    await screen.findByDisplayValue('Compatibility course');
    await waitFor(() => expect(main().value).toBe('1'));
    return result;
  };
  beforeEach(() => {
    jest.clearAllMocks();
    mockCurrentShifu.readonly = false;
    mockEnvState.billingEnabled = 'false';
    mockTtsConfig.mockResolvedValue({ providers: [], model_options: [] });
    mockAskConfig.mockResolvedValue({ providers: [] });
    mockTrackEvent.mockImplementation(() => undefined);
    mockGetShifuDetail.mockResolvedValue(detail);
    mockSaveShifuDetail.mockResolvedValue(detail);
    mockGetFollowUpModelCatalog.mockResolvedValue([
      {
        model: '1',
        interaction_mode: 'text',
        display_name: 'Default label',
        voices: [],
      },
    ]);
  });
  it('shows effective fallback selections and omits untouched model fields on unrelated saves', async () => {
    await open();
    expect(main()).toEqual(
      expect.objectContaining({
        value: '1',
        displayName: 'Default label',
      }),
    );
    expect(followUp()).toEqual(expect.objectContaining({ askModelIndex: '1' }));
    expect(mockSaveShifuDetail).not.toHaveBeenCalled();
    fireEvent.change(screen.getByDisplayValue('Compatibility course'), {
      target: { value: 'Renamed course' },
    });
    fireEvent.click(screen.getByLabelText('close-settings'));
    await waitFor(() => expect(mockSaveShifuDetail).toHaveBeenCalledTimes(1));
    expect(mockSaveShifuDetail.mock.calls[0][0]).not.toHaveProperty('model');
    expect(mockSaveShifuDetail.mock.calls[0][0]).not.toHaveProperty(
      'ask_model',
    );
    expect(mockTrackEvent).toHaveBeenCalledWith(
      'creator_shifu_setting_save',
      expect.objectContaining({
        main_model_index: '1',
        follow_up_model_index: '1',
        main_model_fallback: true,
        follow_up_model_fallback: true,
      }),
    );
    expect(JSON.stringify(mockTrackEvent.mock.calls)).not.toMatch(
      /Default label|Renamed course|Compatibility course/,
    );
  });
  it.each(['main', 'followUp'])(
    'writes only the explicitly re-selected default for %s',
    async field => {
      mockSaveShifuDetail.mockResolvedValue({
        ...detail,
        ...(field === 'main'
          ? { model_fallback: false }
          : { ask_model_fallback: false }),
      });
      await open();
      act(() =>
        field === 'main'
          ? main().onChange('1')
          : followUp().onAskModelIndexChange('1'),
      );
      fireEvent.click(screen.getByLabelText('close-settings'));
      await waitFor(() => expect(mockSaveShifuDetail).toHaveBeenCalledTimes(1));
      const payload = mockSaveShifuDetail.mock.calls[0][0];
      expect(payload[field === 'main' ? 'model' : 'ask_model']).toBe('1');
      expect(payload).not.toHaveProperty(
        field === 'main' ? 'ask_model' : 'model',
      );
      expect(mockTrackEvent).toHaveBeenCalledWith(
        'creator_shifu_setting_save',
        expect.objectContaining({
          main_model_fallback: field !== 'main',
          follow_up_model_fallback: field !== 'followUp',
        }),
      );
    },
  );
  it.each(['main', 'followUp'])(
    'preserves a newer %s selection while an earlier save completes',
    async field => {
      const saving = createDeferred<typeof detail>();
      mockSaveShifuDetail.mockReturnValueOnce(saving.promise);
      await open();
      const choose = (index: string) =>
        field === 'main'
          ? main().onChange(index)
          : followUp().onAskModelIndexChange(index);
      act(() => choose('3'));
      fireEvent.click(screen.getByLabelText('close-settings'));
      await waitFor(() => expect(mockSaveShifuDetail).toHaveBeenCalledTimes(1));
      act(() => choose('7'));
      await act(async () => {
        saving.resolve({
          ...detail,
          ...(field === 'main'
            ? { model: '3', model_fallback: false }
            : { ask_model: '3', ask_model_fallback: false }),
        });
        await saving.promise;
      });
      expect(field === 'main' ? main().value : followUp().askModelIndex).toBe(
        '7',
      );
      expect(screen.getByLabelText('close-settings')).toBeInTheDocument();
      expect(mockTrackEvent).toHaveBeenCalledWith(
        'creator_shifu_setting_save',
        expect.objectContaining({
          [field === 'main' ? 'main_model_index' : 'follow_up_model_index']:
            '3',
        }),
      );
      mockSaveShifuDetail.mockResolvedValue({
        ...detail,
        ...(field === 'main'
          ? { model: '7', model_fallback: false }
          : { ask_model: '7', ask_model_fallback: false }),
      });
      fireEvent.click(screen.getByLabelText('close-settings'));
      await waitFor(() => expect(mockSaveShifuDetail).toHaveBeenCalledTimes(2));
      expect(
        mockSaveShifuDetail.mock.calls[1][0][
          field === 'main' ? 'model' : 'ask_model'
        ],
      ).toBe('7');
    },
  );
  it('retains an explicit model selection after a rejected save for retry', async () => {
    mockSaveShifuDetail.mockRejectedValueOnce(new Error('save rejected'));
    await open();
    act(() => main().onChange('3'));
    fireEvent.click(screen.getByLabelText('close-settings'));
    await waitFor(() => expect(mockToast).toHaveBeenCalled());
    expect(mockTrackEvent).not.toHaveBeenCalled();
    fireEvent.click(screen.getByLabelText('close-settings'));
    await waitFor(() => expect(mockSaveShifuDetail).toHaveBeenCalledTimes(2));
    expect(mockSaveShifuDetail.mock.calls[1][0].model).toBe('3');
  });
  it('reports the effective server result if a numbered configuration disappeared before saving', async () => {
    await open();
    act(() => main().onChange('3'));
    fireEvent.click(screen.getByLabelText('close-settings'));
    await waitFor(() => expect(mockTrackEvent).toHaveBeenCalledTimes(1));
    expect(mockSaveShifuDetail.mock.calls[0][0].model).toBe('3');
    expect(mockTrackEvent).toHaveBeenCalledWith(
      'creator_shifu_setting_save',
      expect.objectContaining({
        main_model_index: '1',
        main_model_fallback: true,
      }),
    );
  });
  it('uses model 1 when a remembered text number was removed before switching from Live', async () => {
    mockGetShifuDetail.mockResolvedValue({
      ...detail,
      ask_model: '3',
      ask_model_fallback: false,
    });
    mockGetFollowUpModelCatalog.mockResolvedValue([
      { model: 'gemini-3.8-live', interaction_mode: 'live_voice', voices: [] },
    ]);
    mockGetCourseModelOptions.mockResolvedValue([
      { index: '1', display_name: 'Default label', available: true },
    ]);
    await open();
    await act(async () => followUp().onFollowUpModeChange('live_voice'));
    expect(followUp().isLiveVoiceFollowUp).toBe(true);
    await act(async () => followUp().onFollowUpModeChange('text'));
    expect(followUp().askModelIndex).toBe('1');
    fireEvent.click(screen.getByLabelText('close-settings'));
    await waitFor(() => expect(mockSaveShifuDetail).toHaveBeenCalledTimes(1));
    expect(mockSaveShifuDetail.mock.calls[0][0].ask_model).toBe('1');
  });
  it('omits unchanged choices on autosave without changing the fallback flags', async () => {
    await open();
    jest.useFakeTimers();
    try {
      fireEvent.change(screen.getByDisplayValue('Compatibility course'), {
        target: { value: 'Autosaved course' },
      });
      await act(async () => {
        jest.advanceTimersByTime(3000);
      });
      expect(mockSaveShifuDetail).toHaveBeenCalledTimes(1);
      expect(mockSaveShifuDetail.mock.calls[0][0]).not.toHaveProperty('model');
      expect(mockSaveShifuDetail.mock.calls[0][0]).not.toHaveProperty(
        'ask_model',
      );
      expect(mockTrackEvent).toHaveBeenCalledWith(
        'creator_shifu_setting_save',
        expect.objectContaining({
          save_type: 'auto',
          main_model_fallback: true,
          follow_up_model_fallback: true,
        }),
      );
    } finally {
      jest.useRealTimers();
    }
  });
  it.each([false, true])(
    'previews the saved raw selection unless the follow-up selection was edited=%s',
    async edited => {
      mockAskPreview.mockResolvedValue({
        answer: 'Private answer',
        provider: 'llm',
      });
      await open();
      act(() => {
        followUp().setAskPreviewQuery('Private question');
        if (edited) followUp().onAskModelIndexChange('3');
      });
      await act(async () => followUp().handleAskPreview());
      expect(mockAskPreview).toHaveBeenCalledTimes(1);
      if (edited) expect(mockAskPreview.mock.calls[0][0].ask_model).toBe('3');
      else
        expect(mockAskPreview.mock.calls[0][0]).not.toHaveProperty('ask_model');
      expect(mockSaveShifuDetail).not.toHaveBeenCalled();
      expect(mockTrackEvent).not.toHaveBeenCalled();
    },
  );
  it.each(['main', 'followUp'])(
    'serializes overlapping %s saves so older writes cannot win',
    async field => {
      const firstSave = createDeferred<typeof detail>();
      const secondSave = createDeferred<typeof detail>();
      mockSaveShifuDetail
        .mockReturnValueOnce(firstSave.promise)
        .mockReturnValueOnce(secondSave.promise);
      await open();
      const choose = (index: string) =>
        field === 'main'
          ? main().onChange(index)
          : followUp().onAskModelIndexChange(index);
      act(() => choose('3'));
      fireEvent.click(screen.getByLabelText('close-settings'));
      await waitFor(() => expect(mockSaveShifuDetail).toHaveBeenCalledTimes(1));
      act(() => choose('7'));
      fireEvent.click(screen.getByLabelText('close-settings'));
      await act(async () => {});
      // Request B waits even if its response could otherwise finish first.
      expect(mockSaveShifuDetail).toHaveBeenCalledTimes(1);
      await act(async () => {
        firstSave.resolve({
          ...detail,
          ...(field === 'main'
            ? { model: '3', model_fallback: false }
            : { ask_model: '3', ask_model_fallback: false }),
        });
        await firstSave.promise;
      });
      await waitFor(() => expect(mockSaveShifuDetail).toHaveBeenCalledTimes(2));
      expect(
        mockSaveShifuDetail.mock.calls[1][0][
          field === 'main' ? 'model' : 'ask_model'
        ],
      ).toBe('7');
      expect(field === 'main' ? main().value : followUp().askModelIndex).toBe(
        '7',
      );
      await act(async () => {
        secondSave.resolve({
          ...detail,
          ...(field === 'main'
            ? { model: '7', model_fallback: false }
            : { ask_model: '7', ask_model_fallback: false }),
        });
        await secondSave.promise;
      });
      expect(
        mockTrackEvent.mock.calls.map(
          call =>
            call[1][
              field === 'main' ? 'main_model_index' : 'follow_up_model_index'
            ],
        ),
      ).toEqual(['3', '7']);
    },
  );
  it('does not resend an acknowledged model choice from a queued unrelated save', async () => {
    const firstSave = createDeferred<typeof detail>();
    mockSaveShifuDetail.mockReturnValueOnce(firstSave.promise);
    await open();
    act(() => main().onChange('3'));
    fireEvent.click(screen.getByLabelText('close-settings'));
    await waitFor(() => expect(mockSaveShifuDetail).toHaveBeenCalledTimes(1));
    fireEvent.change(screen.getByDisplayValue('Compatibility course'), {
      target: { value: 'Queued title' },
    });
    fireEvent.click(screen.getByLabelText('close-settings'));
    await act(async () => {});
    expect(mockSaveShifuDetail).toHaveBeenCalledTimes(1);
    await act(async () => {
      firstSave.resolve({ ...detail, model: '3', model_fallback: false });
      await firstSave.promise;
    });
    await waitFor(() => expect(mockSaveShifuDetail).toHaveBeenCalledTimes(2));
    expect(mockSaveShifuDetail.mock.calls[1][0]).not.toHaveProperty('model');
    expect(mockSaveShifuDetail.mock.calls[1][0]).not.toHaveProperty(
      'ask_model',
    );
    expect(mockSaveShifuDetail.mock.calls[1][0].name).toBe('Queued title');
  });
  it.each([
    ['main', 'close'],
    ['followUp', 'close'],
    ['main', 'submit'],
    ['followUp', 'submit'],
  ])(
    'captures the latest %s choice when it changes during async %s validation',
    async (field, submission) => {
      await open();
      submitSettings(submission);
      // Both submit paths await validation before their success callbacks.
      expect(mockSaveShifuDetail).not.toHaveBeenCalled();
      act(() =>
        field === 'main'
          ? main().onChange('3')
          : followUp().onAskModelIndexChange('3'),
      );
      await waitFor(() => expect(mockSaveShifuDetail).toHaveBeenCalledTimes(1));
      expect(
        mockSaveShifuDetail.mock.calls[0][0][
          field === 'main' ? 'model' : 'ask_model'
        ],
      ).toBe('3');
    },
  );
  it.each([
    ['close', 'before'],
    ['submit', 'before'],
    ['submit', 'after'],
  ])(
    'cancels %s started %s a different course begins loading',
    async (submission, timing) => {
      const nextDetail = createDeferred<typeof detail>();
      const onSave = jest.fn();
      const { rerender } = render(
        <ShifuSettingDialog
          shifuId='course-1'
          openSignal='course-context-test'
          onSave={onSave}
        />,
      );
      await screen.findByDisplayValue('Compatibility course');
      act(() => main().onChange('3'));
      if (timing === 'before') submitSettings(submission);
      expect(mockSaveShifuDetail).not.toHaveBeenCalled();

      mockGetShifuDetail.mockReturnValueOnce(nextDetail.promise);
      rerender(
        <ShifuSettingDialog
          shifuId='course-2'
          openSignal='course-context-test'
          onSave={onSave}
        />,
      );
      if (timing === 'after') submitSettings(submission);
      await act(async () => {});

      expect(mockGetShifuDetail).toHaveBeenLastCalledWith({
        shifu_bid: 'course-2',
      });
      expect(mockSaveShifuDetail).not.toHaveBeenCalled();
      expect(mockTrackEvent).not.toHaveBeenCalled();
      expect(onSave).not.toHaveBeenCalled();
      await act(async () => {
        nextDetail.resolve({ ...detail, bid: 'course-2', name: 'Next course' });
        await nextDetail.promise;
      });
      expect(screen.getByDisplayValue('Next course')).toBeInTheDocument();
      expect(screen.getByLabelText('close-settings')).toBeInTheDocument();
    },
  );
});
