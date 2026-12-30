#!/usr/bin/env bash
# Merges Dependabot minor and patch updates whose checks passed, one at a time,
# and publishes after each. Major versions and workflow-file changes are left open.
# DRY_RUN=1 only prints what it would do.
set -euo pipefail
: "${REPO:?}" "${PUBLISH_WORKFLOW:?}" "${REQUIRED_CHECKS:?}"
DRY_RUN=${DRY_RUN:-0}

publish_run() {
  gh run list --repo "$REPO" --workflow "$PUBLISH_WORKFLOW" --branch main --commit "$1" \
    --json databaseId,conclusion --jq '[.[] | select(.conclusion != "cancelled")][0].databaseId // empty'
}

# A merge made with the workflow token does not start the publish workflow,
# so start it here when main's newest commit has no run yet, then wait for it.
ensure_published() {
  local sha id
  sha=$(gh api "repos/$REPO/commits/main" --jq .sha)
  id=$(publish_run "$sha")
  if [ -z "$id" ]; then
    if [ "$DRY_RUN" = 1 ]; then echo "would publish $sha"; return 0; fi
    gh workflow run "$PUBLISH_WORKFLOW" --repo "$REPO" --ref main
    for _ in $(seq 1 30); do
      sleep 10
      id=$(publish_run "$sha")
      [ -n "$id" ] && break
    done
    [ -n "$id" ] || { echo "publish run did not start"; return 1; }
  fi
  gh run watch "$id" --repo "$REPO" --exit-status >/dev/null
}

# True only if every version change in the commit keeps its first number.
small_update() {
  local msg names pairs from to a b
  msg=$(gh api "repos/$REPO/commits/$1" --jq .commit.message | tr -d '\r')
  grep -q 'version-update:semver-major' <<<"$msg" && return 1
  names=$(grep -c '^- dependency-name:' <<<"$msg" || true)
  pairs=$(grep -E '^(Bumps|Updates) ' <<<"$msg" | grep -oE 'from [^ ]+ to [^ ]+' || true)
  [ "$names" -gt 0 ] && [ -n "$pairs" ] && [ "$(wc -l <<<"$pairs")" -ge "$names" ] || return 1
  while read -r _ from _ to; do
    from=${from#v}; to=${to#v}; to=${to%.}
    a=${from%%[.-]*}; b=${to%%[.-]*}
    [[ $a =~ ^[0-9]+$ && $a == "$b" ]] || return 1
  done <<<"$pairs"
}

ensure_published || { echo "::error::The last publish of main failed, so nothing was merged"; exit 1; }

for pr in $(gh pr list --repo "$REPO" --state open --base main --author "app/dependabot" --json number --jq '.[].number'); do
  head=$(gh pr view "$pr" --repo "$REPO" --json headRefOid --jq .headRefOid)

  authors=$(gh api "repos/$REPO/pulls/$pr/commits" --jq '[.[].author.login] | unique | join(",")')
  [ "$authors" = "dependabot[bot]" ] || { echo "#$pr skipped: has commits from someone else"; continue; }
  files=$(gh api "repos/$REPO/pulls/$pr/files" --paginate --jq '.[].filename')
  grep -q '^\.github/' <<<"$files" && { echo "#$pr skipped: changes workflow files"; continue; }
  small_update "$head" || { echo "#$pr left open: major or unreadable version change"; continue; }

  checks=$(gh pr view "$pr" --repo "$REPO" --json statusCheckRollup \
    --jq '.statusCheckRollup[] | [.name, (.conclusion // ""), (.detailsUrl // "")] | join("|")')
  bad=$(awk -F'|' 'NF && $2!="SUCCESS" && $2!="SKIPPED" && $2!="NEUTRAL"' <<<"$checks")
  missing=""
  for c in $REQUIRED_CHECKS; do grep -q "^$c|SUCCESS|" <<<"$checks" || missing="$missing $c"; done
  if [ -n "$bad$missing" ]; then
    # Retry a failed run once, in case the test failed by chance.
    for run in $(grep '|FAILURE|' <<<"$checks" | grep -oE 'runs/[0-9]+' | cut -d/ -f2 | sort -u || true); do
      attempt=$(gh api "repos/$REPO/actions/runs/$run" --jq .run_attempt)
      if [ "$attempt" = 1 ] && [ "$DRY_RUN" != 1 ]; then gh run rerun "$run" --repo "$REPO" --failed || true; fi
    done
    echo "#$pr not merged: checks not all passed"; continue
  fi

  state=UNKNOWN
  for _ in $(seq 1 12); do
    state=$(gh pr view "$pr" --repo "$REPO" --json mergeable --jq .mergeable)
    [ "$state" != UNKNOWN ] && break
    sleep 10
  done
  [ "$state" = MERGEABLE ] || { echo "#$pr not merged: $state"; continue; }

  if [ "$DRY_RUN" = 1 ]; then echo "#$pr would be merged"; continue; fi
  gh pr merge "$pr" --repo "$REPO" --squash --match-head-commit "$head"
  echo "#$pr merged"
  ensure_published || { echo "::error::Publish failed after merging #$pr"; exit 1; }
done
