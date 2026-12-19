#!/usr/bin/env bash
# Tests scripts/image.sh (the modes that need no Docker) and scripts/changed-images.sh in a scratch repo.

set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
repo=$(mktemp -d)
trap 'rm -rf "$repo"' EXIT
failures=0

pass() { echo "ok   $1"; }
fail() { echo "FAIL $1" >&2; failures=$((failures + 1)); }

# expect <name> <want> <got>
expect() {
  if [ "$2" = "$3" ]; then pass "$1"; else fail "$1: want '$2', got '$3'"; fi
}

# expect_fail <name> <command...> -> passes when the command exits non-zero
expect_fail() {
  local name="$1"
  shift
  if "$@" >/dev/null 2>&1; then fail "$name: expected a failure"; else pass "$name"; fi
}

digest_a="sha256:$(printf 'a%.0s' {1..64})"
digest_b="sha256:$(printf 'b%.0s' {1..64})"

cd "$repo"
git init -q -b main
git config user.email test@example.com
git config user.name test
git config commit.gpgsign false
mkdir -p scripts .github/workflows kustomize src
cp "$root/scripts/image.sh" "$root/scripts/changed-images.sh" scripts/
touch .github/buildkit.yaml .github/workflows/image.yaml
echo "# placeholder" > kustomize/other.yaml
touch src/README.md
git add -A && git commit -q -m base
base=$(git rev-parse HEAD)

expect "no image in an empty src/" '[]' "$(scripts/changed-images.sh --all)"
expect "no image changed in an empty src/" '[]' "$(scripts/changed-images.sh "$base")"

mkdir -p src/demo src/notimage src/runner
echo "FROM scratch" > src/demo/Dockerfile
echo "0.1.0" > src/demo/VERSION
echo "FROM scratch" > src/runner/Dockerfile
echo "0.2.0" > src/runner/VERSION
echo "runner-python" > src/runner/IMAGE
echo "x" > src/notimage/file
cat > kustomize/demo.yaml <<EOF
image: ghcr.io/windsorcli/demo:0.1.0@${digest_a}
sidecar: ghcr.io/windsorcli/demo:0.1.0@${digest_a}
other: ghcr.io/windsorcli/demo-simulator:9.9.9
EOF
cat > kustomize/runner.yaml <<EOF
image: "ghcr.io/windsorcli/runner-python:0.2.0@${digest_a}"
EOF
git add -A && git commit -q -m "add images"
withimages=$(git rev-parse HEAD)

expect "src/<dir> with VERSION and Dockerfile is an image" '["demo","runner"]' "$(scripts/changed-images.sh --all)"
expect "a change in src/<dir> lists the image" '["demo","runner"]' "$(scripts/changed-images.sh "$base" "$withimages")"
expect "image name" "ghcr.io/windsorcli/demo" "$(scripts/image.sh demo --image)"
expect "image name from IMAGE" "ghcr.io/windsorcli/runner-python" "$(scripts/image.sh runner --image)"
expect "tag" "0.1.0" "$(scripts/image.sh demo --tag)"
expect "digest" "$digest_a" "$(scripts/image.sh demo --digest)"
expect "digest from a quoted reference" "$digest_a" "$(scripts/image.sh runner --digest)"
if scripts/image.sh demo --check >/dev/null; then pass "check passes"; else fail "check passes"; fi
expect_fail "a directory without a Dockerfile is no image" scripts/image.sh notimage --check

echo "x" >> src/demo/file
git add -A && git commit -q -m "change demo"
expect "only the changed image is listed" '["demo"]' "$(scripts/changed-images.sh "$withimages")"

sed -i.bak "s#demo:0.1.0@${digest_a}#demo:0.1.0@${digest_a} #" kustomize/demo.yaml && rm kustomize/demo.yaml.bak
git commit -q -am "touch the reference"
expect "a change to a file that names the image lists it" '["demo"]' "$(scripts/changed-images.sh HEAD~1)"

git commit -q --allow-empty -m "unrelated"
echo "# changed" > kustomize/other.yaml
git commit -q -am "other file"
expect "a change to an unrelated file lists no image" '[]' "$(scripts/changed-images.sh HEAD~1)"

echo "# changed" >> scripts/image.sh
git commit -q -am "image script"
expect "a change to scripts/image.sh lists each image" '["demo","runner"]' "$(scripts/changed-images.sh HEAD~1)"

echo "0.1.1" > src/demo/VERSION
expect_fail "a reference with another version fails the check" scripts/image.sh demo --check
echo "0.1.0" > src/demo/VERSION
sed -i.bak "s#sidecar: \(.*\)@${digest_a}#sidecar: \1@${digest_b}#" kustomize/demo.yaml && rm kustomize/demo.yaml.bak
expect_fail "two digests fail the check" scripts/image.sh demo --check
expect_fail "two digests fail --digest" scripts/image.sh demo --digest
git checkout -q kustomize/demo.yaml
sed -i.bak "s#demo:0.1.0@${digest_a}#demo:latest#" kustomize/demo.yaml && rm kustomize/demo.yaml.bak
expect_fail "a reference with no digest fails the check" scripts/image.sh demo --check
git checkout -q kustomize/demo.yaml
echo "v0.1.0" > src/demo/VERSION
expect_fail "a VERSION with a v fails" scripts/image.sh demo --tag

[ "$failures" -eq 0 ] || { echo "$failures test(s) failed" >&2; exit 1; }
echo "All image script tests passed"
