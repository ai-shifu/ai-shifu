import { act, renderHook } from '@testing-library/react';
import {
  getLiveFollowUpOwner,
  getLiveFollowUpReadiness,
} from '@/lib/live-voice-follow-up';
import { useLiveFollowUpReadiness } from './use-live-follow-up-readiness';

jest.mock('@/lib/live-voice-follow-up', () => ({
  getLiveFollowUpReadiness: jest.fn(),
  getLiveFollowUpOwner: jest.fn(),
}));
const probe = jest.mocked(getLiveFollowUpReadiness);
const owner = jest.mocked(getLiveFollowUpOwner);
beforeEach(() => {
  jest.useFakeTimers();
  probe.mockReset();
  owner.mockReset();
});
afterEach(() => {
  jest.useRealTimers();
});

it('probes on prepare once, polls warming, and never renews after ready', async () => {
  probe
    .mockResolvedValueOnce({ status: 'warming', retry_after_ms: 30000 })
    .mockResolvedValue({ status: 'ready' });
  const { result } = renderHook(() => useLiveFollowUpReadiness('scope'));
  expect(probe).not.toHaveBeenCalled();
  await act(async () => {
    result.current.prepare();
    result.current.prepare();
  });
  expect(result.current.readiness).toBe('warming');
  expect(probe).toHaveBeenCalledTimes(1);
  await act(async () => jest.advanceTimersByTime(30000));
  expect(result.current.readiness).toBe('ready');
  await act(async () => jest.advanceTimersByTime(60000));
  expect(probe).toHaveBeenCalledTimes(2);
});

it.each(['openai', 'google'] as const)(
  'keeps %s gated while ownership is unknown and rechecks on the next refresh',
  async provider => {
    probe.mockResolvedValue({ status: 'ready' });
    const revision = { admission_revision: 'current', rotation_enabled: true };
    owner
      .mockRejectedValueOnce(new Error('owner probe failed'))
      .mockResolvedValueOnce({ ...revision, operation_status: 'issued' })
      .mockRejectedValueOnce(new Error('owner refresh failed'))
      .mockResolvedValueOnce({ ...revision, operation_status: 'rejected' })
      .mockResolvedValueOnce({ ...revision, operation_status: 'retired' });
    const { result } = renderHook(() =>
      useLiveFollowUpReadiness('scope', provider),
    );
    await act(async () => result.current.prepare());
    expect(owner).toHaveBeenCalledTimes(1);
    expect(result.current.readiness).toBe('checking');
    await act(async () => jest.advanceTimersByTime(30000));
    expect(result.current.readiness).toBe('busy');
    // A failed refresh cannot clear an already confirmed busy waveform.
    await act(async () => jest.advanceTimersByTime(30000));
    expect(result.current.readiness).toBe('busy');
    await act(async () => result.current.refresh());
    expect(result.current.readiness).toBe('busy');
    await act(async () => jest.advanceTimersByTime(30000));
    expect(result.current.readiness).toBe('ready');
  },
);

it('does not keep Start enabled after the owner lookup is rejected', async () => {
  probe.mockResolvedValue({ status: 'ready' });
  const empty = { admission_revision: null, rotation_enabled: false };
  owner
    .mockResolvedValueOnce({ ...empty, operation_status: 'missing' })
    .mockResolvedValueOnce({ ...empty, operation_status: 'rejected' });
  const { result } = renderHook(() =>
    useLiveFollowUpReadiness('scope', 'openai'),
  );
  await act(async () => result.current.prepare());
  expect(result.current.readiness).toBe('ready');
  await act(async () => jest.advanceTimersByTime(30000));
  expect(result.current.readiness).toBe('checking');
});

it('fails closed, recovers, and discards old scope responses', async () => {
  let resolve!: (value: { status: 'ready' }) => void;
  probe.mockImplementationOnce(
    () =>
      new Promise(next => {
        resolve = next;
      }),
  );
  const { result, rerender, unmount } = renderHook(
    ({ scope }) => useLiveFollowUpReadiness(scope),
    { initialProps: { scope: 'old' } },
  );
  await act(async () => result.current.prepare());
  const signal = probe.mock.calls[0][0];
  probe.mockRejectedValueOnce(new Error('offline'));
  await act(async () => rerender({ scope: 'new' }));
  expect(signal.aborted).toBe(true);
  expect(probe).toHaveBeenCalledTimes(1);
  await act(async () => result.current.prepare());
  await act(async () => resolve({ status: 'ready' }));
  expect(result.current.readiness).toBe('unavailable');
  probe.mockResolvedValue({ status: 'ready' });
  await act(async () => jest.advanceTimersByTime(30000));
  expect(result.current.readiness).toBe('ready');
  unmount();
  expect(jest.getTimerCount()).toBe(0);
});

it('aborts stalled requests after a bounded timeout and clears work on unmount', async () => {
  probe.mockImplementation(
    signal =>
      new Promise((_resolve, reject) => {
        signal.addEventListener('abort', () => reject(new Error('aborted')));
      }),
  );
  const { result, unmount } = renderHook(() =>
    useLiveFollowUpReadiness('scope'),
  );
  await act(async () => result.current.prepare());
  await act(async () => jest.advanceTimersByTime(5000));
  expect(result.current.readiness).toBe('unavailable');
  unmount();
  expect(jest.getTimerCount()).toBe(0);
});

it('aborts on backgrounding and rechecks on foreground without stale response races', async () => {
  probe.mockImplementation(
    signal =>
      new Promise((_resolve, reject) => {
        signal.addEventListener('abort', () => reject(new Error('aborted')));
      }),
  );
  const { result, unmount } = renderHook(() =>
    useLiveFollowUpReadiness('scope'),
  );
  await act(async () => result.current.prepare());
  await act(async () => {
    Object.defineProperty(document, 'hidden', {
      configurable: true,
      value: true,
    });
    document.dispatchEvent(new Event('visibilitychange'));
  });
  expect(probe.mock.calls[0][0].aborted).toBe(true);
  probe.mockResolvedValue({ status: 'ready' });
  await act(async () => {
    Object.defineProperty(document, 'hidden', {
      configurable: true,
      value: false,
    });
    document.dispatchEvent(new Event('visibilitychange'));
  });
  expect(result.current.readiness).toBe('ready');
  unmount();
  expect(jest.getTimerCount()).toBe(0);
});
