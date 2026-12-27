#!/bin/bash
# Releases a new version: tests, version bump, commit, tag, push and GitHub release.
# Usage: ./release.sh [patch|minor|major]    (default: patch)
set -euo pipefail
cd "$(dirname "$0")"

BUMP_TYPE=${1:-patch}
VERSION_FILE=xito/__init__.codon
fail() { echo "❌ $1" >&2; exit 1; }

CURRENT=$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' "$VERSION_FILE")
[[ $CURRENT =~ ^([0-9]+)\.([0-9]+)\.([0-9]+)$ ]] || fail "No valid __version__ in $VERSION_FILE"
major=${BASH_REMATCH[1]} minor=${BASH_REMATCH[2]} patch=${BASH_REMATCH[3]}
case "$BUMP_TYPE" in
  patch) VERSION=$major.$minor.$((patch + 1)) ;;
  minor) VERSION=$major.$((minor + 1)).0 ;;
  major) VERSION=$((major + 1)).0.0 ;;
  *) fail "Usage: ./release.sh [patch|minor|major]" ;;
esac

echo "🚀 Releasing v$VERSION (now v$CURRENT)..."
[ "$(git branch --show-current)" = main ] || fail "Switch to main first"
[ -z "$(git status --porcelain)" ] || fail "Commit or remove your local changes first"
gh auth status >/dev/null 2>&1 || fail "Log in to GitHub first: gh auth login"
git fetch -q --tags origin main
[ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ] || fail "main differs from origin/main. Pull or push first"
! git rev-parse -q --verify "refs/tags/v$VERSION" >/dev/null || fail "The tag v$VERSION already exists"

echo "🧪 Running the tests..."
scripts/setup.sh
scripts/test.sh

PREV_TAG=$(git describe --tags --abbrev=0 2>/dev/null || true)
NOTES=$(git log --no-merges --pretty=format:"- %s" ${PREV_TAG:+"$PREV_TAG..HEAD"})

echo "📌 Committing and tagging..."
sed -i.bak "s/^__version__ = .*/__version__ = \"$VERSION\"/" "$VERSION_FILE"
rm "$VERSION_FILE.bak"
git add "$VERSION_FILE"
git commit -q -m "chore: release v$VERSION"
git tag "v$VERSION"

echo "⬆️  Pushing..."
# Both or neither. If the push fails, undo the commit and tag so that you can run this again.
if ! git push -q --atomic origin main "v$VERSION"; then
  git tag -d "v$VERSION" >/dev/null
  git reset -q --hard HEAD~1
  fail "The push failed. Nothing was released"
fi

echo "📦 Creating the GitHub release..."
gh release create "v$VERSION" --title "v$VERSION" --notes "$NOTES" ||
  fail "v$VERSION is pushed, but has no GitHub release. Run: gh release create v$VERSION --title v$VERSION --generate-notes"

echo "✅ Released v$VERSION"
