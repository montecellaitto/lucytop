#!/usr/bin/env bash
# LucyTop installer bootstrap (macOS and Linux, bash 3.2+). Never runs sudo.
#
#   ./install.sh [--check] [--yes]     find Python 3.11+ and hand over to `lucytop.py --install` (which does the steps)
#   ./install.sh --user-tools [--yes]  only the user-space toolchain: micromamba (checksum verified) into
#                                      <data folder>/tools, then python, tmux and pyyaml from conda-forge into tools/env
#
# Without a Python 3.11+ it offers that toolchain (no root). Settings come from config/lucytop.yaml (paths.*,
# install.toolchain.*), read as text: keep those keys one per line. LUCYTOP_PY_DIRS, LUCYTOP_UNAME_S/M and the
# LUCYTOP_TOOLS_DIR / LUCYTOP_MICROMAMBA_URL / LUCYTOP_TOOL_PACKAGES / LUCYTOP_CHANNEL variables are for tests and
# for lucytop.py --install, which calls --user-tools with the values it read.
set -u

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
CONFIG="$HERE/config/lucytop.yaml"
PY_DIRS="${LUCYTOP_PY_DIRS-/opt/homebrew/bin /usr/local/bin}"
YES=0; CHECK=0; USER_TOOLS=0; PASS=()
for arg in "$@"; do
  case "$arg" in
    --yes) YES=1; PASS+=("$arg") ;;
    --check) CHECK=1; PASS+=("$arg") ;;
    --user-tools) USER_TOOLS=1 ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) PASS+=("$arg") ;;
  esac
done

say() { printf '%s\n' "$*"; }
fail() { printf '✗ %s\n' "$*" >&2; }

# cfg a.b.c: the value of that key in config/lucytop.yaml (block keys nested by two spaces; comment and quotes removed)
cfg() {
  awk -v want="$1" '
    /^[[:space:]]*(#|$)/ { next }
    {
      match($0, /^ */); depth = int(RLENGTH / 2); line = substr($0, RLENGTH + 1)
      if (index(line, ":") == 0) next
      key = line; sub(/:.*/, "", key); value = line; sub(/^[^:]*:[ ]*/, "", value)
      path[depth] = key; full = path[0]; for (i = 1; i <= depth; i++) full = full "." path[i]
      if (full == want) { sub(/[ ]+#.*$/, "", value); gsub(/^"|"$/, "", value); print value; exit }
    }' "$CONFIG"
}

# flow KEY "{a: b, c: d}" -> b ; list "[a, "b>=1", c]" -> a b>=1 c
flow() { printf '%s\n' "$2" | tr -d '{}' | tr ',' '\n' | sed -n "s/^ *$1: *//p" | tr -d '"' | head -1; }
words() { printf '%s\n' "$1" | tr -d '[]",'; }

UNAME_S="${LUCYTOP_UNAME_S:-$(uname -s)}"
UNAME_M="${LUCYTOP_UNAME_M:-$(uname -m)}"
case "$UNAME_S" in Darwin) PLATFORM=darwin ;; Linux) PLATFORM=linux ;; *) PLATFORM=other ;; esac
case "$PLATFORM-$UNAME_M" in
  darwin-aarch64) UNAME_M=arm64 ;;
  linux-arm64) UNAME_M=aarch64 ;;
  *-amd64) UNAME_M=x86_64 ;;
esac

data_dir() {
  local explicit default xdg
  explicit="$(cfg paths.data_dir)"
  if [ -n "$explicit" ]; then default="$explicit"; else default="$(cfg "paths.data_dir_default.$PLATFORM")"; fi
  xdg="${XDG_DATA_HOME:-}"
  case "$xdg" in /*) ;; *) xdg="$HOME/.local/share" ;; esac
  default="${default//\$XDG_DATA_HOME/$xdg}"
  case "$default" in "~"*) default="$HOME${default#\~}" ;; esac
  printf '%s\n' "$default"
}

TOOLS="${LUCYTOP_TOOLS_DIR:-$(data_dir)/tools}"
CHANNEL="${LUCYTOP_CHANNEL:-$(cfg install.toolchain.channel)}"
PACKAGES="${LUCYTOP_TOOL_PACKAGES:-$(words "$(cfg install.toolchain.packages)")}"
mamba_url() {
  if [ -n "${LUCYTOP_MICROMAMBA_URL:-}" ]; then printf '%s\n' "$LUCYTOP_MICROMAMBA_URL"; return; fi
  local name
  name="$(flow "$PLATFORM-$UNAME_M" "$(cfg install.toolchain.platforms)")"
  [ -n "$name" ] || return 1
  cfg install.toolchain.url | sed "s/{platform}/$name/"
}

ask() {  # ask QUESTION: yes with --yes; no without a terminal; else the owner's answer (default yes)
  [ "$YES" = 1 ] && return 0
  [ -t 0 ] || return 1
  local reply
  printf '  %s [Y/n] ' "$1"
  read -r reply || return 1
  case "$reply" in ""|y|Y|yes|YES) return 0 ;; *) return 1 ;; esac
}

sha256() { if command -v shasum >/dev/null 2>&1; then shasum -a 256 "$1"; else sha256sum "$1"; fi | cut -d' ' -f1; }

user_tools() {  # the user-space toolchain; 0 when tools/env holds python3 and tmux
  local url want have
  if [ -x "$TOOLS/env/bin/tmux" ] && [ -x "$TOOLS/env/bin/python3" ]; then
    say "✓ user-space toolchain in $TOOLS/env"; return 0
  fi
  url="$(mamba_url)" || { fail "no user-space toolchain for $UNAME_S $UNAME_M"; return 1; }
  say "→ user-space toolchain (no root): micromamba from $url (checksum verified) into $TOOLS,"
  say "  then $PACKAGES from $CHANNEL into $TOOLS/env"
  if [ "$CHECK" = 1 ]; then return 1; fi
  ask "Download and install it?" || { say "  not installed (your choice)"; return 1; }
  command -v curl >/dev/null 2>&1 || { fail "curl is needed to download micromamba"; return 1; }
  mkdir -p "$TOOLS" && chmod 700 "$TOOLS" 2>/dev/null
  if [ ! -x "$TOOLS/micromamba" ]; then
    curl -fsSL "$url" -o "$TOOLS/micromamba.part" && curl -fsSL "$url.sha256" -o "$TOOLS/micromamba.sha256" \
      || { rm -f "$TOOLS/micromamba.part" "$TOOLS/micromamba.sha256"; fail "download failed: $url"; return 1; }
    want="$(cut -d' ' -f1 < "$TOOLS/micromamba.sha256" | tr -d '[:space:]')"
    have="$(sha256 "$TOOLS/micromamba.part")"
    rm -f "$TOOLS/micromamba.sha256"
    if [ -z "$want" ] || [ "$want" != "$have" ]; then
      rm -f "$TOOLS/micromamba.part"
      fail "checksum mismatch for $url (expected $want, got $have); nothing installed"
      return 1
    fi
    mv "$TOOLS/micromamba.part" "$TOOLS/micromamba" && chmod 755 "$TOOLS/micromamba"
  fi
  # shellcheck disable=SC2086  # PACKAGES is a list of package specs
  "$TOOLS/micromamba" create -y -q -r "$TOOLS/root" -p "$TOOLS/env" -c "$CHANNEL" $PACKAGES \
    || { fail "micromamba could not install $PACKAGES"; return 1; }
  say "→ user-space toolchain in $TOOLS/env"
}

if [ "$USER_TOOLS" = 1 ]; then
  user_tools; exit $?
fi

newer() { "$1" -c 'import sys; sys.exit(0 if sys.version_info[:2] >= (3, 11) else 1)' >/dev/null 2>&1; }

find_python() {
  local name dir c
  for name in python3.14 python3.13 python3.12 python3.11 python3; do
    c="$(command -v "$name" 2>/dev/null)" && newer "$c" && { printf '%s\n' "$c"; return 0; }
    for dir in $PY_DIRS; do
      c="$dir/$name"; [ -x "$c" ] && newer "$c" && { printf '%s\n' "$c"; return 0; }
    done
  done
  c="$TOOLS/env/bin/python3"; [ -x "$c" ] && newer "$c" && { printf '%s\n' "$c"; return 0; }
  return 1
}

PY="$(find_python)"
if [ -z "$PY" ]; then
  fail "No Python 3.11 or newer found."
  say "  Options (the installer never uses sudo):"
  if command -v brew >/dev/null 2>&1 && [ -w "$(brew --prefix 2>/dev/null)" ]; then
    say "    brew install python@3.12                     (Homebrew, then rerun ./install.sh)"
  fi
  for m in apt dnf pacman zypper; do
    if command -v "$m" >/dev/null 2>&1; then
      case "$m" in
        apt) say "    sudo apt install python3 python3-venv tmux   (run it yourself, then rerun ./install.sh)" ;;
        dnf) say "    sudo dnf install python3 tmux                (run it yourself, then rerun ./install.sh)" ;;
        pacman) say "    sudo pacman -S python tmux                   (run it yourself, then rerun ./install.sh)" ;;
        zypper) say "    sudo zypper install python3 tmux             (run it yourself, then rerun ./install.sh)" ;;
      esac
    fi
  done
  say "    the user-space toolchain below (no root):"
  user_tools || exit 2
  PY="$TOOLS/env/bin/python3"
fi

# PyYAML is needed to read the settings; without it, a throwaway environment provides it for this run only.
BOOT=""
if ! "$PY" -c 'import yaml' >/dev/null 2>&1; then
  if [ "$CHECK" = 1 ]; then
    say "→ $PY has no PyYAML: the install would use a temporary environment with it for this run"
    exit 0
  fi
  BOOT="$(mktemp -d "${TMPDIR:-/tmp}/lucytop-boot.XXXXXX")"
  say "→ $PY has no PyYAML: a temporary environment provides it for this run ($BOOT)"
  "$PY" -m venv "$BOOT/env" && "$BOOT/env/bin/python3" -m pip install -q --disable-pip-version-check PyYAML \
    || { rm -rf "$BOOT"; fail "could not prepare PyYAML (pip needs the network)"; exit 2; }
  PY="$BOOT/env/bin/python3"
fi

"$PY" "$HERE/lucytop.py" --install ${PASS[@]+"${PASS[@]}"}
code=$?
[ -n "$BOOT" ] && rm -rf "$BOOT"
exit $code
