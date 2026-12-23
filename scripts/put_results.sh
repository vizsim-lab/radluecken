#!/usr/bin/env bash
# Bring files to the branch "results", for the workflows:  scripts/put_results.sh FOLDER MESSAGE
#
# What is in FOLDER replaces the files of the same name there, the others stay: every workflow writes only its
# own. The branch is always one commit without history, because the files are large.
set -euo pipefail

remote="https://x-access-token:$GH_TOKEN@github.com/$GITHUB_REPOSITORY"
branch=$(mktemp -d)
answer=0
git ls-remote --exit-code --heads "$remote" results > /dev/null || answer=$?
case $answer in
  0) git clone -q --depth 1 --branch results "$remote" "$branch" ;;
  2) ;; # not there before the first run
  *) exit "$answer" ;;
esac
cp -r "$1/." "$branch/"
cp resources/results-README.md "$branch/README.md"

cd "$branch"
rm -rf .git
git init -q -b results
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git add .
git commit -q -m "$2"
git push -q --force "$remote" results
