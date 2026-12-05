import { spawnSync } from 'node:child_process';
import { lstatSync, readFileSync, realpathSync } from 'node:fs';
import path from 'node:path';
import { isSource } from './project.mjs';

export const baselineFile = 'scripts/frontend-label-check/baseline.json';
const blobMode = /^(?:100644|100755)$/;
export const commitPattern = /^(?:[0-9a-f]{40}|[0-9a-f]{64})$/;

function git(cwd, args, input) {
  const result = spawnSync('git', ['--literal-pathspecs', ...args], {
    cwd,
    input,
    maxBuffer: 64 * 1024 * 1024,
  });
  if (result.error) throw result.error;
  if (result.status !== 0)
    throw new Error('git ' + args[0] + ': ' + result.stderr.toString().trim());
  return result.stdout;
}

export function commitSha(root, source) {
  if (!commitPattern.test(source))
    throw new Error('Expected a full Git commit SHA, received ' + source);
  if (git(root, ['cat-file', '-t', source]).toString().trim() !== 'commit')
    throw new Error('Expected a Git commit, received ' + source);
  return source;
}

export function repository(web) {
  const root = git(web, ['rev-parse', '--show-toplevel']).toString().trimEnd();
  return { root, webPath: path.relative(root, realpathSync(web)) };
}

function records(raw) {
  return raw.toString().split('\0').filter(Boolean);
}

export function acceptsWordingInput(local) {
  // Git paths use '/', while path.relative on Windows keeps '\'.
  const normalized = local.replaceAll('\\', '/');
  if (normalized === 'tsconfig.json' || normalized === 'package.json')
    return true;
  return (
    normalized.startsWith('src/') &&
    (isSource(normalized) || /(?:\.d\.ts|\.json)$/.test(normalized))
  );
}

function relevant(webPath, file) {
  if (file === baselineFile) return true;
  return acceptsWordingInput(path.relative(webPath, file));
}

function webInputPaths(webPath) {
  return [
    path.join(webPath, 'src'),
    path.join(webPath, 'package.json'),
    path.join(webPath, 'tsconfig.json'),
  ];
}

function descriptors(
  repo,
  revision,
  paths = [...webInputPaths(repo.webPath), baselineFile],
) {
  const { root } = repo;
  if (revision === 'working') {
    return [
      ...new Set(
        records(
          git(root, [
            'ls-files',
            '-z',
            '--cached',
            '--others',
            '--exclude-standard',
            '--',
            ...paths,
          ]),
        ),
      ),
    ].map(file => ({ file }));
  }
  const staged = revision === 'staged';
  const args = staged
    ? ['ls-files', '--stage', '-z']
    : ['ls-tree', '-rz', revision];
  return records(git(root, [...args, '--', ...paths])).map(entry => {
    const separator = entry.indexOf('\t');
    const fields = entry.slice(0, separator).split(' ');
    return {
      file: entry.slice(separator + 1),
      mode: fields[0],
      oid: staged ? fields[1] : fields[2],
      stage: staged ? fields[2] : '0',
    };
  });
}

function readBlobs(root, entries) {
  if (!entries.length) return [];
  const output = git(
    root,
    ['cat-file', '--batch'],
    entries.map(entry => entry.oid + '\n').join(''),
  );
  let offset = 0;
  return entries.map(({ file, oid }) => {
    const end = output.indexOf(10, offset);
    const [name, kind, sizeText] = output
      .toString('ascii', offset, end)
      .split(' ');
    const size = Number(sizeText);
    if (
      end < 0 ||
      name !== oid ||
      kind !== 'blob' ||
      !Number.isSafeInteger(size)
    )
      throw new Error('Could not read Git source ' + file + ' (' + oid + ')');
    offset = end + 1 + size + 1;
    return output.subarray(end + 1, offset - 1);
  });
}

function regularBlob(entry) {
  if (entry.stage !== '0' || !blobMode.test(entry.mode))
    throw new Error(
      entry.file + ': expected a regular file with no merge conflicts',
    );
  return entry;
}

export function readBaseline(repo, revision) {
  const entry = descriptors(repo, revision, [baselineFile]).find(
    ({ file }) => file === baselineFile,
  );
  if (entry)
    return readBlobs(repo.root, [regularBlob(entry)])[0].toString('utf8');
}

export function readRevision(repo, revision, inspect) {
  const entries = descriptors(repo, revision).filter(({ file }) =>
    relevant(repo.webPath, file),
  );
  const contents =
    revision === 'working'
      ? entries.map(({ file }) => {
          const absolute = path.join(repo.root, file);
          const stats = lstatSync(absolute);
          if (!stats.isFile() || realpathSync(absolute) !== absolute)
            throw new Error(
              file + ': expected a regular file inside the project',
            );
          if ((stats.mode & 0o444) === 0)
            throw new Error(file + ': source is unreadable');
          return readFileSync(absolute);
        })
      : readBlobs(repo.root, entries.map(regularBlob));
  // Expose only this revision's input blobs to TypeScript. A stable logical
  // path preserves project-relative module resolution without writing the tree.
  const root = path.join(repo.root, repo.webPath);
  const files = new Map();
  let baseline;
  for (const [index, { file }] of entries.entries()) {
    if (file === baselineFile) baseline = contents[index].toString('utf8');
    else files.set(path.join(repo.root, file), contents[index]);
  }
  const directories = new Map([[root, new Set(['src'])]]);
  directories.set(path.join(root, 'src'), new Set());
  for (const file of files.keys()) {
    let directory = path.dirname(file);
    while (!directories.has(directory)) {
      directories.set(directory, new Set());
      directory = path.dirname(directory);
    }
    for (directory = path.dirname(file); directory !== root; ) {
      const parent = path.dirname(directory);
      directories.get(parent).add(path.basename(directory));
      directory = parent;
    }
  }
  const sourceRoot = path.join(root, 'src') + path.sep;
  const inputs = {
    files: [...files.keys()].filter(
      file => file.startsWith(sourceRoot) && isSource(file),
    ),
    host: {
      readFile: file => {
        const contents = files.get(path.resolve(file));
        if (!contents) return;
        if (contents[0] === 0xff && contents[1] === 0xfe)
          return new TextDecoder('utf-16le').decode(contents);
        if (contents[0] === 0xfe && contents[1] === 0xff)
          return new TextDecoder('utf-16be').decode(contents);
        return new TextDecoder().decode(contents);
      },
      fileExists: file => files.has(path.resolve(file)),
      directoryExists: directory => directories.has(path.resolve(directory)),
      getDirectories: directory => [
        ...(directories.get(path.resolve(directory)) ?? []),
      ],
      realpath: file => path.resolve(file),
    },
  };
  try {
    return inspect(root, baseline, inputs);
  } catch (error) {
    throw new Error(error.message.replaceAll(repo.root + path.sep, ''));
  }
}

function diff(repo, base, revision, flags, files) {
  const args = ['diff', '--no-ext-diff', '--no-textconv', ...flags];
  if (revision === 'staged') args.push('--cached', base);
  else if (revision === 'working') args.push(base);
  else args.push(base, revision);
  return git(repo.root, [...args, '--', ...files]);
}

export function hasSameWebInputs(repo, base, revision) {
  return (
    commitPattern.test(revision) &&
    diff(
      repo,
      base,
      revision,
      ['--name-only', '-z', '--no-renames'],
      webInputPaths(repo.webPath),
    ).length === 0
  );
}

function renamedFiles(repo, base, revision) {
  const flags = [
    '--name-status',
    '-z',
    '--find-renames=100%',
    '--diff-filter=R',
  ];
  const changes = records(
    diff(repo, base, revision, flags, [path.join(repo.webPath, 'src')]),
  );
  const renames = new Map();
  for (let index = 0; index < changes.length; index += 3) {
    const previous = path.relative(repo.webPath, changes[index + 1]);
    const proposed = path.relative(repo.webPath, changes[index + 2]);
    renames.set(previous, proposed);
  }
  return renames;
}

export function continuity(repo, base, revision, historical = false) {
  const renames = renamedFiles(repo, base, revision);
  const changed = commitPattern.test(revision)
    ? new Set(
        records(
          diff(
            repo,
            base,
            revision,
            ['--name-only', '-z', '--no-renames'],
            [path.join(repo.webPath, 'src')],
          ),
        ),
      )
    : undefined;
  const hunks = new Map();
  const originalFiles = new Map();

  function originalFile(current) {
    if (!originalFiles.has(current)) {
      const fullPath = path.join(repo.webPath, current);
      const changes = records(
        git(repo.root, [
          'log',
          '--first-parent',
          '--follow',
          '--find-renames=100%',
          '--name-status',
          '-z',
          '--format=',
          '--diff-filter=AR',
          base + '..' + revision,
          '--',
          fullPath,
        ]),
      );
      let original = fullPath;
      for (let index = 0; index < changes.length; ) {
        const status = changes[index++];
        const previous = changes[index++];
        if (status === 'A' && previous === original) {
          original = undefined;
          break;
        }
        if (status === 'R100' && changes[index++] === original)
          original = previous;
      }
      originalFiles.set(
        current,
        original && path.relative(repo.webPath, original),
      );
    }
    return originalFiles.get(current);
  }

  function sameFile(old, current) {
    return (
      old === current ||
      renames.get(old) === current ||
      (historical && originalFile(current) === old)
    );
  }

  function samePosition(old, current) {
    if (!sameFile(old.file, current.file) || old.column !== current.column)
      return false;
    if (
      (old.file !== current.file && renames.get(old.file) === current.file) ||
      (old.file === current.file &&
        changed &&
        !changed.has(path.join(repo.webPath, current.file)))
    )
      return old.line === current.line;
    const key = JSON.stringify([old.file, current.file]);
    if (!hunks.has(key)) {
      const flags = [
        '--no-renames',
        '--no-color',
        '--text',
        '--unified=0',
        '--inter-hunk-context=0',
      ];
      const original = path.join(repo.webPath, old.file);
      const patch =
        old.file === current.file
          ? diff(repo, base, revision, flags, [original])
          : git(repo.root, [
              'diff',
              '--no-ext-diff',
              '--no-textconv',
              ...flags,
              base + ':' + original,
              revision + ':' + path.join(repo.webPath, current.file),
            ]);
      const headers = patch
        .toString()
        .matchAll(/^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@/gm);
      hunks.set(
        key,
        Array.from(headers, ([, start, size = '1', next, nextSize = '1']) => ({
          start: +start,
          size: +size,
          next: +next,
          nextSize: +nextSize,
        })),
      );
    }

    let shift = 0;
    for (const { start, size, next, nextSize } of hunks.get(key)) {
      if (old.line < start || (size === 0 && old.line === start)) break;
      if (old.line < start + size) return false;
      // A zero-length range marks the line before an insertion or deletion.
      const oldEnd = start + (size || 1);
      const newEnd = next + (nextSize || 1);
      shift = newEnd - oldEnd;
    }
    return old.line + shift === current.line;
  }

  return { sameFile, samePosition };
}
