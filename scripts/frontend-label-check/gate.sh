#!/usr/bin/env bash
# Run the same immutable comparison in both the staged hook and Frontend Tests.
set -euo pipefail

fail() {
  printf 'Frontend label check incomplete: %s\n' "$1" >&2
  exit 1
}

is_sha() {
  [[ "$1" =~ ^([0-9a-f]{40}|[0-9a-f]{64})$ ]]
}

case "${1:-}" in
  --staged)
    [[ $# -le 2 ]] || fail 'usage: gate.sh --staged [trusted base SHA]'
    # Git can export GIT_DIR to hooks in linked worktrees. Pin the worktree
    # root so Git commands from the nested Web path keep reading the same index.
    worktree=$(git rev-parse --show-toplevel)
    export GIT_WORK_TREE="$worktree"
    base=${2:-$(git rev-parse HEAD)}
    changed=(--cached "$base")
    proposed=(--staged)
    ;;
  --pull-request | --push)
    mode=$1
    base=${2:-}
    head=${3:-}
    is_sha "$head" || fail 'expected a full Git proposed commit SHA'
    [[ $(git rev-parse HEAD) == "$head" ]] || fail 'checkout does not match the event commit'
    if [[ "$mode" == --pull-request ]]; then
      contributor=${4:-}
      is_sha "$contributor" || fail 'expected a full Git pull request head SHA'
      # Read the commit header because shallow history hides its parents.
      parents=$(git cat-file commit "$head" | sed -n '/^$/,$d; s/^parent //p')
      [[ "$parents" == "$base"$'\n'"$contributor" ]] ||
        fail 'merge preview does not match the pull request base and head'
    fi
    changed=("$base" "$head")
    proposed=(--head "$head")
    ;;
  *)
    fail 'usage: gate.sh --staged [base SHA] | --pull-request base merge head | --push before head'
    ;;
esac

is_sha "$base" || fail 'expected a full Git base commit SHA'
if [[ $1 != --staged ]] && ! git cat-file -e "$base^{commit}" 2>/dev/null; then
  git fetch --no-tags --depth=1 origin "$base" || fail "could not fetch base commit $base"
fi
[[ "$(git cat-file -t "$base")" == commit ]] || fail "expected a Git commit for base $base"

# Keep deletions and renames that cross this boundary in scope.
relevant=(src/web/src src/web/package.json src/web/tsconfig.json src/i18n
  scripts/frontend-label-check lefthook.yml .github/workflows/frontend-tests.yml)
if git diff --quiet --no-renames --no-ext-diff --no-textconv "${changed[@]}" -- "${relevant[@]}"; then
  exit 0
else
  status=$?
  [[ $status == 1 ]] || fail "could not compare changed paths against $base"
fi

checker=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
if [[ $1 != --staged ]]; then
  npm_config_engine_strict=true npm ci --prefix "$checker" --ignore-scripts --prefer-offline --no-audit --no-fund
elif [[ ! -f "$checker/node_modules/typescript/package.json" || ! -f "$checker/node_modules/parse5/package.json" ]]; then
  fail 'install the checker with npm ci --prefix scripts/frontend-label-check --ignore-scripts'
fi
exec node "$checker/cli.mjs" --root src/web --base "$base" "${proposed[@]}" --enforce
