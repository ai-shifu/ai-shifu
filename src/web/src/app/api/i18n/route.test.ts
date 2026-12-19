import { GET } from './route';

jest.mock('next/server', () => ({
  NextResponse: { json: (payload: unknown) => ({ json: () => payload }) },
}));

test('serves the same Ask labels to current and older browser bundles', async () => {
  const response = await GET({
    url: 'https://example.test/api/i18n?lng=en-US&meta=false&ns=module.chat,module.dashboard,module.operationsCourse,server.learn',
  } as Request);
  const result = await response.json();

  expect(result['module.chat'].lessonPdfFollowUpInProgress).toEqual(
    expect.any(String),
  );
  expect(result['module.chat'].lessonPdfFollowUpInProgress).toBe(
    result['module.chat'].lessonPdfAskInProgress,
  );
  expect(result['server.learn'].liveFollowUpCapacityExceeded).toBe(
    result['server.learn'].liveAskCapacityExceeded,
  );
  for (const namespace of ['module.dashboard', 'module.operationsCourse']) {
    const { detail, messages } = result[namespace];
    expect(detail.followUps.drawer.fields.currentFollowUp).toBe(
      detail.asks.drawer.fields.currentAsk,
    );
    expect(detail.followUps.filters.followUpTime).toBe('Time Asked');
    expect(detail.followUps.summary.followUpCount).toBe('Questions Asked');
    expect(detail.followUps.summary.latestFollowUpAt).toBe(
      detail.asks.summary.latestAskAt,
    );
    expect(messages.loadFollowUpDetailFailed).toBe(
      messages.loadAskDetailFailed,
    );
    expect(messages.loadFollowUpsFailed).toBe(messages.loadAsksFailed);
  }
  expect(
    result['module.dashboard'].detail.learners.viewFollowUpsForLearner,
  ).toContain('{learner}');
  expect(
    result['module.operationsCourse'].detail.metricsLabels.followUpCount,
  ).toBe('Questions Asked');
});
