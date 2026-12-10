import { createHash } from 'node:crypto';
import path from 'node:path';
import ts from 'typescript';
import { scanProject } from './project.mjs';
import {
  baselineFile,
  commitPattern,
  commitSha,
  continuity,
  hasSameWebInputs,
  readBaseline,
  readRevision,
  repository,
} from './revision.mjs';

const identityAttributes = new Set([
  'id',
  'name',
  'key',
  'type',
  'data-testid',
  'role',
  'href',
  'value',
  'action',
]);

function position(root, loc) {
  return { ...loc, file: path.relative(root, loc.file) };
}

function nodeAt(source, offset) {
  function descend(node) {
    const child = ts.forEachChild(node, candidate => {
      if (candidate.pos <= offset && offset < candidate.end)
        return descend(candidate);
    });
    return child ?? node;
  }
  return descend(source);
}

function anchor(source, loc) {
  const offset = source.getPositionOfLineAndCharacter(
    loc.line - 1,
    loc.column - 1,
  );
  const node = nodeAt(source, offset);
  const context = [node.getText(source).trim().replace(/\s+/g, ' ')];
  for (
    let parent = node, child;
    parent;
    child = parent, parent = parent.parent
  ) {
    const control = ts.isJsxElement(parent) ? parent.openingElement : parent;
    if (
      ts.isJsxOpeningElement(control) ||
      ts.isJsxSelfClosingElement(control)
    ) {
      const identities = control.attributes.properties
        .filter(
          prop =>
            ts.isJsxAttribute(prop) &&
            (identityAttributes.has(prop.name.getText(source)) ||
              /^on[A-Z]/.test(prop.name.getText(source))),
        )
        .map(prop => prop.getText(source))
        .sort();
      context.push(['jsx', control.tagName.getText(source), identities]);
    } else if (ts.isIfStatement(parent) && child !== parent.expression) {
      context.push([
        'if',
        child === parent.thenStatement,
        parent.expression.getText(source),
      ]);
    } else if (
      ts.isConditionalExpression(parent) &&
      child !== parent.condition
    ) {
      context.push([
        'conditional',
        child === parent.whenTrue,
        parent.condition.getText(source),
      ]);
    } else if (ts.isCaseClause(parent)) {
      context.push(['case', parent.expression.getText(source)]);
    } else if (ts.isDefaultClause(parent)) {
      context.push(['default']);
    } else if (
      ts.isVariableDeclaration(parent) ||
      ts.isPropertyAssignment(parent) ||
      ts.isFunctionDeclaration(parent) ||
      ts.isMethodDeclaration(parent) ||
      ts.isClassDeclaration(parent)
    ) {
      if (parent.name) context.push([parent.kind, parent.name.getText(source)]);
    }
  }
  return context;
}

function scanRevision(repo, revision) {
  return readRevision(repo, revision, (root, baseline, revision) => {
    let program;
    const project = scanProject(root, revision, {
      inspectProgram(checkerProgram) {
        program = checkerProgram;
      },
    });
    function sourceFor(file) {
      const source = program.getSourceFile(file);
      if (!source)
        throw new Error(file + ': could not recover scanner syntax tree');
      return source;
    }
    const findings = project.findings.map(finding => {
      const { kind, wording, role, usage, origin } = finding;
      const identity = [
        kind,
        role,
        wording,
        anchor(sourceFor(usage.file), usage),
        anchor(sourceFor(origin.file), origin),
      ];
      return {
        fingerprint: createHash('sha256')
          .update(JSON.stringify(identity))
          .digest('hex'),
        ...finding,
        usage: position(root, usage),
        origin: position(root, origin),
      };
    });
    return { ...project, findings, baseline };
  });
}

export function snapshot(web, revision) {
  const repo = repository(web);
  const sourceCommit = commitSha(repo.root, revision);
  const { findings } = scanRevision(repo, sourceCommit);
  const exemptions = findings.filter(finding => finding.kind === 'literal');
  return { version: 1, sourceCommit, exemptions };
}

function validPosition(position) {
  return (
    position &&
    typeof position.file === 'string' &&
    position.file.startsWith('src/') &&
    !position.file.split('/').includes('..') &&
    Number.isSafeInteger(position.line) &&
    position.line > 0 &&
    Number.isSafeInteger(position.column) &&
    position.column > 0
  );
}

function parseBaseline(baseline) {
  if (baseline === undefined) return;
  try {
    const record = JSON.parse(baseline);
    if (
      record.version !== 1 ||
      typeof record.sourceCommit !== 'string' ||
      !commitPattern.test(record.sourceCommit) ||
      !Array.isArray(record.exemptions)
    )
      throw new Error(
        'expected a version 1 exemption list and source commit SHA',
      );
    for (const entry of record.exemptions) {
      if (
        typeof entry.fingerprint !== 'string' ||
        !/^[0-9a-f]{64}$/.test(entry.fingerprint) ||
        entry.kind !== 'literal' ||
        typeof entry.role !== 'string' ||
        typeof entry.wording !== 'string' ||
        !validPosition(entry.usage) ||
        !validPosition(entry.origin)
      )
        throw new Error('invalid exemption entry');
    }
    return record;
  } catch (error) {
    throw new Error(baselineFile + ': ' + error.message);
  }
}

function byFingerprint(findings) {
  const groups = new Map();
  for (const finding of findings) {
    const group = groups.get(finding.fingerprint);
    if (group) group.push(finding);
    else groups.set(finding.fingerprint, [finding]);
  }
  return groups;
}

function sameOccurrence(left, right, samePosition) {
  return (
    samePosition(left.usage, right.usage) &&
    samePosition(left.origin, right.origin)
  );
}

// Match structurally unique occurrences within their file lineage. For
// indistinguishable copies, only a position on an unchanged line is evidence.
function matched(current, previous, { sameFile, samePosition }) {
  const matches = new Set();
  const follows = (old, item) =>
    sameFile(old.usage.file, item.usage.file) &&
    sameFile(old.origin.file, item.origin.file);
  for (const old of previous) {
    const candidates = current.filter(item => follows(old, item));
    if (
      candidates.length === 1 &&
      previous.filter(item => follows(item, candidates[0])).length === 1
    ) {
      matches.add(candidates[0]);
      continue;
    }
    const exact = candidates.find(
      item => !matches.has(item) && sameOccurrence(old, item, samePosition),
    );
    if (exact) matches.add(exact);
  }
  return matches;
}

export function compare(web, options) {
  const repo = repository(web);
  const baseCommit = commitSha(repo.root, options.base);
  const revision =
    options.head !== undefined
      ? commitSha(repo.root, options.head)
      : options.staged
        ? 'staged'
        : 'working';
  let base;
  let proposed;
  if (hasSameWebInputs(repo, baseCommit, revision)) {
    // These immutable trees feed the same checker. The trusted baseline is
    // still read from the target, independently of the proposed baseline.
    const baseline = readBaseline(repo, baseCommit);
    proposed = scanRevision(repo, revision);
    base = { ...proposed, baseline };
  } else {
    base = scanRevision(repo, baseCommit);
    proposed = scanRevision(repo, revision);
  }
  const trusted = parseBaseline(base.baseline);
  const exemptions = byFingerprint(trusted?.exemptions ?? []);
  const launch =
    !trusted && parseBaseline(proposed.baseline)?.exemptions.length === 0;
  const historical =
    exemptions.size > 0
      ? continuity(
          repo,
          commitSha(repo.root, trusted.sourceCommit),
          baseCommit,
          true,
        )
      : undefined;
  const changes = continuity(repo, baseCommit, revision);
  const previous = byFingerprint(base.findings);
  const unchanged = new Set();
  for (const [fingerprint, current] of byFingerprint(proposed.findings)) {
    const old = previous.get(fingerprint) ?? [];
    const approved = exemptions.get(fingerprint) ?? [];
    const active =
      current[0].kind === 'unresolved'
        ? old
        : [...matched(old, approved, historical ?? changes)];
    for (const finding of matched(current, active, changes))
      unchanged.add(finding);
  }
  return {
    files: proposed.files,
    findings: proposed.findings.filter(finding => !unchanged.has(finding)),
    baselineChanged: !launch && base.baseline !== proposed.baseline,
  };
}
