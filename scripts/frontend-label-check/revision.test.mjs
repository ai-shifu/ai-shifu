import assert from 'node:assert/strict';
import test from 'node:test';
import { acceptsWordingInput } from './revision.mjs';

test('a Windows relative frontend source remains a staged wording input', () => {
  assert.equal(acceptsWordingInput('src\\Page.tsx'), true);
  assert.equal(acceptsWordingInput('src\\components\\Button.tsx'), true);
  assert.equal(acceptsWordingInput('src\\copy.json'), true);
  assert.equal(acceptsWordingInput('src/Page.tsx'), true);
  assert.equal(acceptsWordingInput('src\\Page.test.tsx'), false);
  assert.equal(acceptsWordingInput('src\\__tests__\\Page.tsx'), false);
  assert.equal(acceptsWordingInput('tsconfig.json'), true);
  assert.equal(acceptsWordingInput('README.md'), false);
});
