import { requestFailureCategory } from './toast-variant';

describe('request failure icons', () => {
  it.each([
    [{ code: 1010 }, 'verification'],
    [{ code: 401, status: 200 }, 'access'],
    [{ code: 401, status: 401 }, 'verification'],
    [{ code: 7101 }, 'balance'],
    [{ code: 7127 }, 'balance'],
    [{ code: 7125 }, 'billing'],
    [{ code: 4021 }, 'capacity'],
    [{ code: 11008 }, 'capacity'],
    [{ code: 3107 }, 'usage'],
    [{ status: 0 }, 'network'],
    [{ status: 503 }, 'unavailable'],
    [{ code: 1018 }, 'input'],
    [{ code: 4011 }, 'rate'],
    [{ status: 429 }, 'rate'],
    [{ code: 4018, status: 429 }, 'capacity'],
    [{ code: 4020 }, 'capacity'],
    [{ code: 7119 }, 'pending'],
    [{ code: 4023 }, 'unavailable'],
    [{ code: 9999 }, 'unknown'],
    [{ code: 98765 }, 'operation'],
  ] as const)(
    'classifies %j as %s independently of the message',
    (error, category) => {
      expect(requestFailureCategory({ ...error, message: 'Erreur' })).toBe(
        category,
      );
    },
  );

  it('distinguishes a browser network error from an unrelated type error', () => {
    expect(
      requestFailureCategory(
        new DOMException('Connexion interrompue', 'NetworkError'),
      ),
    ).toBe('network');
    expect(requestFailureCategory(new TypeError('Invalid arguments'))).toBe(
      'operation',
    );
  });

  it('gives a known business cause precedence over the HTTP fallback', () => {
    expect(requestFailureCategory({ code: 1039, status: 400 })).toBe('rate');
  });

  it('uses the caller context when the cause is unknown', () => {
    expect(requestFailureCategory(undefined, 'billing')).toBe('billing');
  });
});
