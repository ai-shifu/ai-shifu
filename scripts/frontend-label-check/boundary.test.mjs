import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

const entry = fileURLToPath(new URL('./cli.mjs', import.meta.url));
const courseEndpoint = 'GET /order/admin/orders/shifus';
const requeueEndpoint =
  'POST /shifu/admin/operations/credit-notifications/{notification_bid}/requeue';

function project(t, route = 'endpoints[key]') {
  const root = mkdtempSync(path.join(tmpdir(), 'label-boundary-'));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  function write(file, content) {
    const target = path.join(root, file);
    mkdirSync(path.dirname(target), { recursive: true });
    writeFileSync(target, content);
  }
  write(
    'package.json',
    JSON.stringify({ dependencies: { 'react-i18next': '*' } }),
  );
  write(
    'tsconfig.json',
    JSON.stringify({
      compilerOptions: {
        jsx: 'preserve',
        moduleResolution: 'bundler',
        module: 'esnext',
        paths: { '@/*': ['./src/*'] },
      },
    }),
  );
  write(
    'src/api/index.ts',
    [
      "import { gen } from '../lib/api';",
      "import endpoints from './endpoint-definitions';",
      'const api = {} as Record<keyof typeof endpoints, ReturnType<typeof gen>>;',
      `for (const key in endpoints) api[key] = gen(${route});`,
      'export default api;',
    ].join('\n'),
  );
  write(
    'src/lib/api.ts',
    'export declare function gen(route: string): () => Promise<any>;',
  );
  write(
    'src/api/endpoint-definitions.ts',
    [
      'export default {',
      `  getAdminOrderShifus: '${courseEndpoint}',`,
      `  requeueAdminOperationCreditNotification: '${requeueEndpoint}',`,
      "  getProviderInfo: 'GET /provider/info',",
      '};',
    ].join('\n'),
  );
  write('src/hooks/use-toast.tsx', 'export function toast(options) {}');
  return {
    write,
    scan() {
      const result = spawnSync(process.execPath, [entry, '--root', root], {
        encoding: 'utf8',
        timeout: 10_000,
      });
      assert.ifError(result.error);
      assert.equal(result.status, 0, result.stderr);
      return result.stdout.trim();
    },
  };
}

test('a course picker accepts the author title and checks its display fallback', t => {
  const { write, scan } = project(t);
  const hook = value =>
    [
      "import orders from '@/api';",
      "import { useMemo, useState } from 'react';",
      'export function useCourseOptions() {',
      '  const [courses, setCourses] = useState([]);',
      '  async function load() {',
      '    const response = await orders.getAdminOrderShifus({ published: true });',
      '    const page = response.items || [];',
      '    const options = [];',
      `    page.forEach(course => options.push(${value}));`,
      '    setCourses(options);',
      '  }',
      '  void load();',
      '  return { courseOptions: useMemo(() => courses.filter(course => course.bid), [courses]) };',
      '}',
    ].join('\n');
  const render = name =>
    [
      "import { useCourseOptions } from './use-course-options';",
      'export function CoursePicker() {',
      '  const { courseOptions } = useCourseOptions();',
      `  return <select>{courseOptions.map(course => <option>{${name}}</option>)}</select>;`,
      '}',
    ].join('\n');
  write('src/use-course-options.ts', hook('course'));
  write('src/CoursePicker.tsx', render('course.name || course.bid'));
  assert.equal(scan(), '');
  write('src/CoursePicker.tsx', render("course.name || 'Untitled'"));
  assert.equal(
    scan(),
    'src/CoursePicker.tsx:4:56 visible text literal "Untitled" from src/CoursePicker.tsx:4:71',
  );
  write('src/CoursePicker.tsx', render('course.name'));
  write(
    'src/use-course-options.ts',
    hook("{ bid: course.bid, name: 'Fixed title' }"),
  );
  assert.equal(
    scan(),
    'src/CoursePicker.tsx:4:56 visible text literal "Fixed title" from src/use-course-options.ts:9:66',
  );
});

test('a request notification accepts the localized requeue message and checks the client fallback', t => {
  const { write, scan } = project(t);
  const render = wording =>
    [
      "import api from '@/api';",
      "import { useTranslation } from 'react-i18next';",
      "import { toast } from './hooks/use-toast';",
      'export async function Requeue() {',
      '  const { t } = useTranslation();',
      '  const response = await api.requeueAdminOperationCreditNotification({});',
      '  if (!response.enqueued) {',
      `    toast({ description: ${wording} });`,
      '  }',
      '}',
    ].join('\n');
  write(
    'src/Requeue.tsx',
    render("response.message || t('common.core.unknownError')"),
  );
  assert.equal(scan(), '');
  write('src/Requeue.tsx', render("response.message || 'Try again'"));
  assert.equal(
    scan(),
    'src/Requeue.tsx:8:26 toast description literal "Try again" from src/Requeue.tsx:8:46',
  );
});

test('an arbitrary API message and a lookalike client remain unresolved', t => {
  const { write, scan } = project(t);
  write(
    'src/other/api/index.ts',
    'export default { requeueAdminOperationCreditNotification: getRemote };',
  );
  write(
    'src/Unknown.tsx',
    [
      "import api from '@/api';",
      "import other from './other/api';",
      "import { toast } from './hooks/use-toast';",
      'export async function UnknownSources() {',
      '  const info = await api.getProviderInfo();',
      '  const copy = await other.requeueAdminOperationCreditNotification();',
      '  toast({ title: info.message, description: copy.message });',
      '}',
    ].join('\n'),
  );
  assert.equal(
    scan(),
    [
      'src/Unknown.tsx:7:18 toast title unresolved "api.getProviderInfo().message" from src/Unknown.tsx:5:22',
      'src/Unknown.tsx:7:45 toast description unresolved "other.requeueAdminOperationCreditNotification()" from src/Unknown.tsx:6:22',
    ].join('\n'),
  );
});

test('an API binding must register the route for the same key', t => {
  const { write, scan } = project(t, "endpoints['getProviderInfo']");
  write(
    'src/Requeue.tsx',
    [
      "import api from '@/api';",
      "import { toast } from './hooks/use-toast';",
      'export async function Requeue() {',
      '  const result = await api.requeueAdminOperationCreditNotification();',
      '  toast({ description: result.message });',
      '}',
    ].join('\n'),
  );
  assert.match(scan(), /toast description unresolved/);
});
