import request from '@/lib/request';
import { getCourseInfo } from './course';

jest.mock('@/lib/request', () => ({
  __esModule: true,
  default: {
    get: jest.fn(),
  },
}));

jest.mock('@/constants/ui-constants', () => ({
  inWechat: jest.fn(() => false),
}));

jest.mock('@/lib/tracking', () => ({
  tracking: jest.fn(),
}));

jest.mock('@/i18n', () => ({
  __esModule: true,
  default: {
    language: 'en-US',
    resolvedLanguage: 'en-US',
    t: (key: string) => key,
  },
}));

const mockGet = request.get as jest.Mock;

describe('getCourseInfo owner context', () => {
  beforeEach(() => {
    mockGet.mockReset();
  });

  test.each([true, false, undefined, 'true'])(
    'only selects compressed uploads for an explicit API capability (%s)',
    async capability => {
      mockGet.mockResolvedValue({
        bid: 'course-1',
        dictation_enabled: true,
        dictation_opus: capability,
      });
      const course = await getCourseInfo('course-1', false);
      expect(course.course_dictation_enabled).toBe(true);
      expect(course.course_dictation_opus).toBe(capability === true);
    },
  );

  test.each([
    [true, true],
    [false, false],
    [undefined, false],
  ] as const)('maps API is_owner=%s to %s', async (isOwner, expected) => {
    mockGet.mockResolvedValue({
      bid: 'course-1',
      title: 'Course',
      description: 'Description',
      keywords: ['test'],
      price: '0',
      avatar: '',
      tts_enabled: true,
      is_owner: isOwner,
    });

    const result = await getCourseInfo('course-1', true);

    expect(result.course_is_owner).toBe(expected);
  });
});
