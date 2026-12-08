import { waitFor } from '@testing-library/react';
import { registerTmp } from '@/api/user';
import { tokenTool } from '@/lib/shifu/token-storage';
import { useUserStore } from '@/store/use-user-store';
import { toast, toastOnce } from '@/hooks/use-toast';
import i18n from 'i18next';
import {
  Request,
  attachSseBusinessResponseFallback,
  getCurrentLanguageHeaders,
  getCurrentRequestLanguage,
  handleBusinessCode,
  parseBusinessResponsePayload,
} from './request';
import {
  clearPendingRequestLanguage,
  setPendingRequestLanguage,
} from './request-language';
import {
  buildTraceHeaders,
  TRACE_HARNESS_RUN_ID_HEADER,
  TRACE_REQUEST_ID_HEADER,
} from './request-trace';

jest.mock('@/hooks/use-toast', () => ({
  toast: jest.fn(),
  toastOnce: jest.fn(),
}));

jest.mock('@/api/user', () => ({ registerTmp: jest.fn() }));
jest.mock('@/i18n', () => ({ changeLanguage: jest.fn() }));
jest.mock('@/store', () => jest.requireActual('@/store/use-user-store'));

class MockXhr extends EventTarget {
  responseText = '';
}

describe('request SSE business fallback', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    clearPendingRequestLanguage();
    window.location.href = 'http://localhost:3000/';
    window.location.pathname = '/';
    window.location.search = '';
    tokenTool.remove();
    useUserStore.setState({
      userInfo: null,
      isGuest: false,
      isInitialized: false,
      isLoggedIn: false,
    });
    window.sessionStorage.clear();
    delete window.__HARNESS_RUN_ID__;
  });

  test('adds request and harness trace headers while preserving caller request ids', () => {
    window.sessionStorage.setItem('harness_run_id', 'harness-test-run');

    const traceHeaders = buildTraceHeaders({
      'Content-Type': 'application/json',
      'x-request-id': 'caller-request-id',
    });

    expect(traceHeaders.requestId).toBe('caller-request-id');
    expect(traceHeaders.harnessRunId).toBe('harness-test-run');
    expect(traceHeaders.headers['x-request-id']).toBe('caller-request-id');
    expect(traceHeaders.headers[TRACE_HARNESS_RUN_ID_HEADER]).toBe(
      'harness-test-run',
    );
  });

  test('generates a request id when the caller does not provide one', () => {
    const traceHeaders = buildTraceHeaders(undefined, () => 'generated-id');

    expect(traceHeaders.requestId).toBe('generated-id');
    expect(traceHeaders.headers[TRACE_REQUEST_ID_HEADER]).toBe('generated-id');
  });

  test('uses the pending language while i18next is still switching', () => {
    const originalLanguage = i18n.language;
    const originalResolvedLanguage = i18n.resolvedLanguage;

    try {
      i18n.language = 'zh-CN';
      i18n.resolvedLanguage = 'zh-CN';
      setPendingRequestLanguage('fr-FR');

      expect(getCurrentRequestLanguage()).toBe('fr-FR');
      expect(getCurrentLanguageHeaders()).toEqual({
        'Accept-Language': 'fr-FR',
      });
    } finally {
      i18n.language = originalLanguage;
      i18n.resolvedLanguage = originalResolvedLanguage;
      clearPendingRequestLanguage('fr-FR');
    }
  });

  test('parses a business response payload from JSON text', () => {
    expect(
      parseBusinessResponsePayload(
        JSON.stringify({
          code: 2301,
          message: '积分余额不足',
        }),
      ),
    ).toEqual({
      code: 2301,
      message: '积分余额不足',
    });
  });

  test('handles JSON business responses returned before SSE starts streaming', async () => {
    const xhr = new MockXhr();
    const onHandled = jest.fn();

    attachSseBusinessResponseFallback(
      { xhr: xhr as unknown as XMLHttpRequest },
      {
        meta: {
          requestId: 'fallback-request-id',
          harnessRunId: 'fallback-run-id',
        },
        onHandled,
      },
    );

    xhr.responseText = JSON.stringify({
      code: 2301,
      message: '积分余额不足，暂时无法继续调用，请先开通订阅或购买积分',
    });
    xhr.dispatchEvent(new Event('load'));

    await waitFor(() => {
      expect(toast).toHaveBeenCalledWith(
        expect.objectContaining({
          title: '积分余额不足，暂时无法继续调用，请先开通订阅或购买积分',
          variant: 'destructive',
        }),
      );
      expect(onHandled).toHaveBeenCalledTimes(1);
      expect(onHandled.mock.calls[0][0]).toMatchObject({
        code: 2301,
        message: '积分余额不足，暂时无法继续调用，请先开通订阅或购买积分',
        requestId: 'fallback-request-id',
        harnessRunId: 'fallback-run-id',
      });
    });
  });

  test('falls back to actionFailed for business errors without a message', async () => {
    await expect(
      handleBusinessCode({
        code: 2301,
      }),
    ).rejects.toMatchObject({
      code: 2301,
      message: 'common.core.actionFailed',
    });

    expect(toast).toHaveBeenCalledWith(
      expect.objectContaining({
        title: 'common.core.actionFailed',
        variant: 'destructive',
      }),
    );
  });

  test('ignores auth recovery for a credential cleared after sending the request', async () => {
    const startingUrl = window.location.href;
    await expect(
      handleBusinessCode({ code: 1005 }, 'former-session'),
    ).rejects.toMatchObject({ code: 1005 });
    expect(registerTmp).not.toHaveBeenCalled();
    expect(window.location.href).toBe(startingUrl);
  });

  test.each([1001, 1004, 1005])(
    'clears the cached admin session on auth error %i when the credential is gone',
    async code => {
      window.location.pathname = '/admin';
      await useUserStore
        .getState()
        .login({ user_id: 'teacher' }, 'former-session');
      localStorage.removeItem('token');

      await expect(
        handleBusinessCode({ code }, 'former-session'),
      ).rejects.toMatchObject({ code });

      expect(useUserStore.getState()).toMatchObject({
        userInfo: null,
        isGuest: false,
        isInitialized: true,
        isLoggedIn: false,
      });
      expect(registerTmp).not.toHaveBeenCalled();
    },
  );

  test('preserves a replacement session when a late auth error arrives', async () => {
    await useUserStore.getState().login({ user_id: 'teacher' }, 'new-session');
    const startingUrl = window.location.href;

    await expect(
      handleBusinessCode({ code: 1005 }, 'former-session'),
    ).rejects.toMatchObject({ code: 1005 });

    expect(useUserStore.getState()).toMatchObject({
      userInfo: { user_id: 'teacher' },
      isLoggedIn: true,
    });
    expect(useUserStore.getState().getToken()).toBe('new-session');
    expect(registerTmp).not.toHaveBeenCalled();
    expect(window.location.href).toBe(startingUrl);
  });

  test('routes credit errors through the explicit learner audience', async () => {
    await expect(
      handleBusinessCode(
        {
          code: 7101,
          message: 'server message',
        },
        '',
        { creditInsufficientAudience: 'learner' },
      ),
    ).rejects.toMatchObject({ code: 7101, toastHandled: true });

    expect(toastOnce).toHaveBeenCalledWith(
      expect.objectContaining({
        dedupeKey: 'credit-insufficient:learner:7101',
        duration: 0,
        action: undefined,
      }),
    );
    expect(toast).not.toHaveBeenCalled();
  });

  test('shows the network icon when fetch rejects before receiving a response', async () => {
    const request = new Request();
    const failure = new TypeError('Connexion interrompue');
    global.fetch = jest.fn().mockRejectedValue(failure) as jest.Mock;
    await expect(request.get('http://example.com/api/demo')).rejects.toBe(
      failure,
    );
    expect(toast).toHaveBeenCalledWith(
      expect.objectContaining({ 'data-failure-category': 'network' }),
    );
  });

  test('falls back to serviceUnavailable for server request failures', async () => {
    const request = new Request();
    global.fetch = jest.fn().mockResolvedValue({
      ok: false,
      status: 503,
      headers: new Headers(),
    }) as jest.Mock;

    await expect(
      request.get('http://example.com/api/demo'),
    ).rejects.toMatchObject({
      code: 503,
      message: 'common.core.serviceUnavailable',
      status: 503,
    });

    expect(toast).toHaveBeenCalledWith(
      expect.objectContaining({
        title: 'common.core.serviceUnavailable',
        'data-failure-category': 'unavailable',
        variant: 'destructive',
      }),
    );
  });

  test('keeps requestFailed for client-side HTTP request failures', async () => {
    const request = new Request();
    global.fetch = jest.fn().mockResolvedValue({
      ok: false,
      status: 404,
      headers: new Headers(),
    }) as jest.Mock;

    await expect(
      request.get('http://example.com/api/missing'),
    ).rejects.toMatchObject({
      code: 404,
      message: 'common.core.requestFailed',
      status: 404,
    });

    expect(toast).toHaveBeenCalledWith(
      expect.objectContaining({
        title: 'common.core.requestFailed',
        variant: 'destructive',
      }),
    );
  });

  test('ignores normal SSE transcript payloads', async () => {
    const xhr = new MockXhr();
    const onHandled = jest.fn();

    attachSseBusinessResponseFallback(
      { xhr: xhr as unknown as XMLHttpRequest },
      { onHandled },
    );

    xhr.responseText = 'data: {"type":"content","content":"hello"}\n\n';
    xhr.dispatchEvent(new Event('load'));

    await new Promise(resolve => setTimeout(resolve, 0));

    expect(toast).not.toHaveBeenCalled();
    expect(onHandled).not.toHaveBeenCalled();
  });
});
