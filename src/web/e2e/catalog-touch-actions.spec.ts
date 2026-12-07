import { execFileSync } from 'node:child_process';
import { createRequire } from 'node:module';
import { test } from '@playwright/test';

const require = createRequire(__filename);

test('shows catalog row actions on a touch screen and hides them until hover', () => {
  execFileSync(
    process.execPath,
    [
      require.resolve('jest/bin/jest'),
      'src/components/outline-tree/OutlineTree.touch-layout.test.tsx',
      '--ci',
      '--runInBand',
      '--watchman=false',
      '--testPathIgnorePatterns=/node_modules/',
      '--testPathIgnorePatterns=/.next/',
    ],
    { stdio: 'inherit' },
  );
});
