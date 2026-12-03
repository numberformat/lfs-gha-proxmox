#!/usr/bin/env bash
set -euo pipefail

# The recorded snapshot is updated only when an upstream review is merged.
base_file=.github/upstream-sync-base
baseline=$(tr -d '\n' < "$base_file")
[[ "$baseline" =~ ^[0-9a-f]{40}$ ]] || { echo "Invalid upstream baseline" >&2; exit 1; }

upstream_branch=$(gh api "repos/$UPSTREAM" --jq .default_branch)
git fetch --no-tags "${UPSTREAM_URL:-https://github.com/$UPSTREAM.git}" "refs/heads/$upstream_branch"
upstream_sha=$(git rev-parse FETCH_HEAD)
git cat-file -e "$baseline^{commit}" || {
  echo "Upstream baseline $baseline is unavailable in this repository." >&2
  exit 1
}

patch=$(mktemp)
trap 'rm -f "$patch"' EXIT
# Generated reports are build outputs, not upstream source changes.
git diff --binary "$baseline" "$upstream_sha" -- . ':(exclude,glob)**/*.report' > "$patch"
if [[ ! -s "$patch" ]]; then
  echo "No upstream source changes since $baseline."
  exit 0
fi

# Keep an open review stable; a later run will pick up newer upstream changes
# after that review is merged or closed.
open_pr=$(gh api "repos/$REPO/pulls" --method GET -f state=open -f base="$BASE" \
  -F per_page=100 --jq '.[] | select(.head.ref | startswith("upstream-sync/")) | .html_url' | head -n 1)
if [[ -n "$open_pr" ]]; then
  echo "An upstream review is already open: $open_pr"
  exit 0
fi

branch="upstream-sync/$upstream_sha"
closed_pr=$(gh api "repos/$REPO/pulls" --method GET -f state=closed -f base="$BASE" \
  -f head="${REPO%%/*}:$branch" -F per_page=1 --jq '.[0].html_url // empty')
if [[ -n "$closed_pr" ]]; then
  echo "This upstream snapshot was already reviewed: $closed_pr"
  exit 0
fi

if git ls-remote --exit-code --heads origin "refs/heads/$branch" > /dev/null; then
  echo "Resuming review creation for $branch."
else
  git switch -c "$branch"
  if ! git apply --3way --index "$patch"; then
    echo "Upstream changes conflict with local changes; resolve them manually before syncing." >&2
    exit 1
  fi
  printf '%s\n' "$upstream_sha" > "$base_file"
  git add "$base_file"
  git -c user.name='github-actions[bot]' \
    -c user.email='41898282+github-actions[bot]@users.noreply.github.com' \
    commit -m "Review upstream snapshot ${upstream_sha:0:12}"

  # Retain the exact upstream snapshot even after a force-push or squash merge.
  snapshot_tag="upstream-snapshots/$upstream_sha"
  if git show-ref --verify --quiet "refs/tags/$snapshot_tag"; then
    [[ "$(git rev-parse "refs/tags/$snapshot_tag^{commit}")" == "$upstream_sha" ]]
  else
    git tag "$snapshot_tag" "$upstream_sha"
  fi
  git push origin "HEAD:refs/heads/$branch" "refs/tags/$snapshot_tag"
fi

pr=$(gh api "repos/$REPO/pulls" --method POST \
  -f base="$BASE" -f head="$branch" \
  -f "title=Review upstream changes (${upstream_sha:0:12})" \
  -f "body=Source changes from $UPSTREAM at $upstream_sha, compared with $baseline. Generated .report files are excluded.")
number=$(jq -r .number <<< "$pr")
url=$(jq -r .html_url <<< "$pr")
gh api "repos/$REPO/pulls/$number/requested_reviewers" --method POST -f "reviewers[]=$REVIEWER" --silent
echo "$url"
