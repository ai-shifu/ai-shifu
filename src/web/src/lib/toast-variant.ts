export type ToastVariant = 'default' | 'destructive' | 'validation';

export const isFailureToast = (variant?: ToastVariant | null) =>
  variant === 'destructive' || variant === 'validation';

export type FailureCategory =
  | 'verification'
  | 'access'
  | 'input'
  | 'billing'
  | 'unavailable'
  | 'rate'
  | 'capacity'
  | 'usage'
  | 'balance'
  | 'network'
  | 'pending'
  | 'unknown'
  | 'operation';

// The API uses the numeric business codes registered in src/api/error_codes.json.
// Some groups (for example, throttled sign-ins) span several API domains.
const businessCodes: Partial<Record<FailureCategory, readonly number[]>> = {
  unknown: [9999],
  rate: [1012, 1030, 1033, 1039, 4011],
  capacity: [4018, 4020, 4021, 11008],
  usage: [3107],
  balance: [7101, 7127],
  pending: [1023, 4013, 4017, 7119, 7120],
  access: [401, 4016, 7104, 7110, 9002, 10002, 10003, 11001],
  input: [
    1002, 1018, 1019, 1020, 1022, 1040, 1042, 1043, 1045, 1046, 1047, 1049,
    2001, 2002, 3010, 4022, 6002, 6003, 6004, 6007, 11002, 11003, 11004, 11005,
    11006, 11007,
  ],
  verification: [
    1001, 1004, 1005, 1009, 1010, 1013, 1014, 1015, 1016, 1017, 1028, 1029,
    1031, 1041, 1044, 1048, 10001,
  ],
  unavailable: [
    1024, 1025, 1027, 1038, 4001, 4003, 4004, 4006, 4008, 4009, 4019, 4023,
    6005, 6006, 7001, 7106, 7118, 8001, 8002, 8003, 8004, 8005, 9001,
  ],
  billing: [4005, 5001, 5002],
};

const categoryByCode = new Map<number, FailureCategory>();
for (const category of Object.keys(businessCodes) as FailureCategory[]) {
  for (const code of businessCodes[category] ?? [])
    categoryByCode.set(code, category);
}

export function requestFailureCategory(
  error: unknown,
  fallback: FailureCategory = 'operation',
): FailureCategory {
  const cause = error && typeof error === 'object' ? error : {};
  const code = 'code' in cause ? cause.code : undefined;
  const status = 'status' in cause ? cause.status : undefined;
  if (typeof code === 'number' && code !== status) {
    const category = categoryByCode.get(code);
    if (category) return category;
    if (
      (code >= 3001 && code <= 3009) ||
      (code >= 3101 && code <= 3110) ||
      (code >= 7101 && code <= 7128)
    )
      return 'billing';
  }
  if (status === 401) return 'verification';
  if (status === 403) return 'access';
  if (status === 400 || status === 422) return 'input';
  if (status === 429) return 'rate';
  if (
    status === 404 ||
    status === 408 ||
    (typeof status === 'number' && status >= 500)
  )
    return 'unavailable';
  if (
    status === 0 ||
    (typeof navigator !== 'undefined' && navigator.onLine === false) ||
    (error instanceof Error && error.name === 'NetworkError')
  )
    return 'network';
  return fallback;
}
