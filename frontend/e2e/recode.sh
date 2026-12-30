#!/usr/bin/env bash
# recode.sh WORKSPACE FILE SED: writes the demo's changelists anew, each with FILE changed by SED, so that a review of them runs on other code.
set -euo pipefail
cd "$1"
GIT_INDEX_FILE=$(mktemp -u); export GIT_INDEX_FILE GIT_AUTHOR_NAME=demo GIT_AUTHOR_EMAIL=demo@example.com GIT_COMMITTER_NAME=demo GIT_COMMITTER_EMAIL=demo@example.com
branch=$(git for-each-ref --format='%(refname)' refs/heads | head -1) parent=""
for c in $(git rev-list --reverse "$branch"); do
  if [ -z "$parent" ]; then parent=$c; continue; fi             # what the changelists are made on stays
  git read-tree "$c"
  blob=$(git show "$c:$2" | sed -E "$3" | git hash-object -w --stdin)
  git update-index --cacheinfo "100644,$blob,$2"
  parent=$(git log -1 --format=%B "$c" | git commit-tree "$(git write-tree)" -p "$parent")
done
git update-ref "$branch" "$parent"
rm -f "$GIT_INDEX_FILE"
