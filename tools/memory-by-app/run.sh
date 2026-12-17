#!/bin/bash
# memory-by-app: show how much memory each app uses. Read-only.
set -u

usage() {
  cat <<'HELP'
Usage: run.sh [options]

Adds up the memory of every running process by app, largest first. Read-only.

Options:
  -t, --top N        Show the N largest (default: 15; 0 shows all)
  -p, --processes    List single processes instead of apps
  -h, --help         Show this help
HELP
}

fail() { echo "Error: $*" >&2; exit 1; }

top=15 mode=app
while [ $# -gt 0 ]; do
  case "$1" in
    -t|--top) [ $# -ge 2 ] || fail "$1 needs a number"; top="$2"; shift 2 ;;
    -p|--processes) mode=process; shift ;;
    -h|--help) usage; exit 0 ;;
    *) fail "unknown option: $1 (try --help)" ;;
  esac
done
[[ "$top" =~ ^[0-9]+$ ]] || fail "--top needs a whole number"

list=$(ps -axo pid=,rss=,comm=) && [ -n "$list" ] || fail "couldn't read the process list"
total=$(sysctl -n hw.memsize 2>/dev/null || echo 0)

# Sorted by KiB first, so rounding never changes the order.
rows=$(printf '%s\n' "$list" | awk -v mode="$mode" '
  { pid=$1; kb=$2; path=$0; sub(/^ *[0-9]+ +[0-9]+ +/, "", path)
    # The first ".app" in the path is the app itself; helpers sit inside it.
    if (match(path, /[^\/]+\.app\//)) name=substr(path, RSTART, RLENGTH-5)
    else { n=split(path, part, "/"); name=part[n] }
    if (name == "") name=path
    key=(mode == "process") ? pid : name
    mem[key]+=kb; count[key]++; label[key]=name }
  END { for (k in mem) printf "%d\t%s\t%s\n", mem[k], (mode == "process") ? k : count[k], label[k] }' | sort -t "$(printf '\t')" -k1,1nr)

printf '%s\n' "$rows" | awk -F '\t' -v top="$top" -v total="$total" -v mode="$mode" '
  BEGIN { printf "%10s  %6s  %9s  %s\n", "MEMORY", "OF RAM", (mode == "process") ? "PID" : "PROCESSES", (mode == "process") ? "PROCESS" : "APP" }
  { sum+=$1; shown=(top == 0 || NR <= top)
    if (shown) printf "%6.2f GiB  %5.1f%%  %9s  %s\n", $1/1048576, total ? $1*102400/total : 0, $2, $3
    else { rest+=$1; more++ } }
  END { if (more) printf "%6.2f GiB  %5.1f%%  %9s  %d more\n", rest/1048576, total ? rest*102400/total : 0, "", more
        printf "%6.2f GiB  %5.1f%%  %9s  total of %.0f GiB\n", sum/1048576, total ? sum*102400/total : 0, "", total/1073741824 }'
