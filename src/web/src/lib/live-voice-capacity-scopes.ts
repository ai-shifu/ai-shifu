export const LIVE_ASK_CAPACITY_SCOPES = [
  'global_credentials',
  'worker_credentials',
  'user_credentials',
  'active_sessions',
  'user_mint_rate',
  'global_mint_rate',
  'legacy_user_credential',
] as const;
export type LiveAskCapacityScope = (typeof LIVE_ASK_CAPACITY_SCOPES)[number];

export const normalizeLiveAskCapacityScopes = (
  value: unknown,
): LiveAskCapacityScope[] =>
  Array.isArray(value)
    ? LIVE_ASK_CAPACITY_SCOPES.filter(scope => value.includes(scope))
    : [];
