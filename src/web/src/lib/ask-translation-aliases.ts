// Browsers and /api/i18n can be on different releases during a rollout.
// Only bridge the renamed Ask keys. Other uses of "ask" keep their meaning.
const legacyKeys = [
  'followUps',
  'currentFollowUp',
  'followUpTime',
  'followUpCount',
  'latestFollowUpAt',
  'viewFollowUps',
  'viewFollowUpsForLearner',
  'loadFollowUpDetailFailed',
  'loadFollowUpsFailed',
  'lessonPdfFollowUpInProgress',
  'liveFollowUpCapacityExceeded',
];

const aliases = new Map<string, string>();
for (const legacy of legacyKeys) {
  const current = legacy.replace('followUp', 'ask').replace('FollowUp', 'Ask');
  aliases.set(current, legacy);
  aliases.set(legacy, current);
}

const addAliases = (resource: unknown) => {
  if (!resource || typeof resource !== 'object' || Array.isArray(resource)) {
    return;
  }

  for (const [key, value] of Object.entries(resource)) {
    addAliases(value);
    const alias = aliases.get(key);
    if (alias && !(alias in resource)) {
      (resource as Record<string, unknown>)[alias] = value;
    }
  }
};

export const addAskTranslationAliases = (
  translations: Record<string, unknown>,
) => {
  for (const namespace of [
    'module.chat',
    'module.dashboard',
    'module.operationsCourse',
    'server.learn',
  ]) {
    addAliases(translations[namespace]);
  }
};
