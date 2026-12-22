#!/usr/bin/env bash
# Reproducibly install the pinned Sculta release binary.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck disable=SC1091
source "$ROOT/third_party/SCULTA_VERSION"

VERSION="${VERSION:?}"
PREFIX="${SCULTA_PREFIX:-$ROOT/.tools/sculta}"
BIN_DIR="$PREFIX/bin"
mkdir -p "$BIN_DIR"

if [[ -x "$BIN_DIR/sculta" ]]; then
  cur="$("$BIN_DIR/sculta" --version 2>/dev/null || true)"
  if [[ "$cur" == *" $VERSION"* ]] || [[ "$cur" == "sculta $VERSION" ]]; then
    echo "Sculta $VERSION already installed at $BIN_DIR/sculta"
    echo "$BIN_DIR"
    exit 0
  fi
fi

OS="$(uname -s)"
ARCH="$(uname -m)"
case "$OS/$ARCH" in
  Linux/x86_64) ASSET="sculta-linux-x86_64-musl.tar.gz" ;;
  Linux/aarch64|Linux/arm64) ASSET="sculta-linux-aarch64-musl.tar.gz" ;;
  Darwin/arm64) ASSET="sculta-macos-aarch64.tar.gz" ;;
  Darwin/x86_64) ASSET="sculta-macos-x86_64.tar.gz" ;;
  *)
    echo "Unsupported platform: $OS/$ARCH" >&2
    exit 1
    ;;
esac

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
BASE="https://github.com/wrong-nebula/sculta/releases/download/v${VERSION}"
# Checksum asset is sibling-named: foo.tar.gz -> foo.sha256 (not foo.tar.gz.sha256).
SHA_ASSET="${ASSET%.tar.gz}.sha256"
echo "Downloading $ASSET (Sculta v${VERSION}, commit ${GIT_COMMIT})..."
curl -fsSL -o "$TMP/$ASSET" "$BASE/$ASSET"
curl -fsSL -o "$TMP/$SHA_ASSET" "$BASE/$SHA_ASSET"
(
  cd "$TMP"
  expected="$(awk -v name="$ASSET" '$2 == name { print $1 }' "$SHA_ASSET")"
  if [[ -z "$expected" ]]; then
    expected="$(tr -d '[:space:]' <"$SHA_ASSET")"
  fi
  actual="$(sha256sum "$ASSET" | awk '{print $1}')"
  if [[ "$expected" != "$actual" ]]; then
    echo "SHA-256 mismatch for $ASSET" >&2
    echo "expected=$expected actual=$actual" >&2
    exit 1
  fi
  tar -xzf "$ASSET"
)
install -m 0755 "$TMP/sculta" "$BIN_DIR/sculta"
if [[ -f "$TMP/sculta-mcp" ]]; then
  install -m 0755 "$TMP/sculta-mcp" "$BIN_DIR/sculta-mcp"
fi

"$BIN_DIR/sculta" --version
echo "Installed to $BIN_DIR"
echo "$BIN_DIR"
