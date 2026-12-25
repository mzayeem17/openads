#!/usr/bin/env bash
# Build and smoke-test the package a release tag names (<package>-v<version>) into an empty dist/. publish.yml runs this.
set -euo pipefail
cd "$(dirname "$0")/.."
tag="${1:?usage: scripts/build_release.sh <package>-v<version>}"
package="${tag%-v*}"
version="${tag##*-v}"
project="packages/$package/pyproject.toml"
[[ "$package" =~ ^[a-z-]+$ && -f "$project" ]] || { echo "Tag $tag does not name a Python package here"; exit 1; }
actual="$(grep -m1 '^version' "$project" | cut -d'"' -f2)"
[[ "$version" == "$actual" ]] || { echo "Tag $tag does not match $package version $actual"; exit 1; }

uv build --package "$package" --clear --out-dir dist
# Outside the workspace, so the wheel gets its dependencies from PyPI like a user's install does.
run=(uv run --isolated --no-project --with dist/*.whl)
"${run[@]}" python -c "import ${package//-/_} as m; assert m.__version__ == '$version', m.__version__"
if grep -q '^\[project.scripts\]' "$project"; then "${run[@]}" "$package" --version; fi
if [[ -n "${GITHUB_OUTPUT:-}" ]]; then echo "package=$package" >> "$GITHUB_OUTPUT"; fi
