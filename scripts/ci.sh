#!/bin/sh
# Runs the Python checks of the CI on this machine and applies the repairs that the
# tools can make. `ci.ps1` does the same from PowerShell; `--help` explains the use.
#
# POSIX sh only: on Linux this is dash. The shell of Git for Windows accepts the CRLF
# line ends of a Windows checkout.

set -u

forbidden='# type: ignore|# ty: ignore|from __future__ import annotations'

usage() {
    printf '%s\n' \
        'Usage: ci.sh [--only ID]... [--skip ID]... [--dry-run] [--help]' \
        '' \
        'Checks, in the order in which they run:' \
        '  suppressions  no comment or import that hides a typing problem (ADR-0008)' \
        '  ruff-format   formats the code; it rewrites files' \
        '  ruff-check    lints the code; it repairs what it can' \
        '  ty            types' \
        '  pytest        tests' \
        '' \
        'Options:' \
        '  --only ID     run this check; repeat it for several' \
        '  --skip ID     leave this check out, even if --only names it; repeatable' \
        '  --dry-run     print the commands without running them' \
        '  -h, --help    print this text' \
        '' \
        'The run stops at the first check that fails and exits with its code.' \
        'The canvas and dependencias gates of the CI are not here: see CLAUDE.md.'
}

complain() {
    printf 'ci.sh: %s\n' "$1" >&2
}

require_id() {
    case $1 in
        suppressions | ruff-format | ruff-check | ty | pytest) ;;
        *)
            complain "unknown check '$1'; use suppressions, ruff-format, ruff-check, ty or pytest"
            exit 2
            ;;
    esac
}

# Prints a command so that it can be pasted, and runs it unless this is a dry run.
# None of the arguments used below has a single quote, so quoting needs no escapes.
launch() {
    line=+
    for word in "$@"; do
        case $word in
            *[!A-Za-z0-9_./:=+-]*) line="$line '$word'" ;;
            *) line="$line $word" ;;
        esac
    done
    printf '%s\n' "$line"
    [ "$rehearsal" = yes ] || "$@"
}

search_suppressions() {
    launch git grep --untracked -nE "$forbidden" -- '*.py' ':(exclude)vendor'
    found=$?
    [ "$rehearsal" = no ] || return 0
    case $found in
        0)
            complain 'fix the type or the import on those lines instead of silencing it'
            return 1
            ;;
        1) return 0 ;; # `git grep` says 1 when nothing matches.
        *)
            complain "git could not search the repository (code $found)"
            return "$found"
            ;;
    esac
}

run_check() {
    case $1 in
        suppressions) search_suppressions ;;
        ruff-format) launch uv run ruff format ;;
        ruff-check) launch uv run ruff check --fix ;;
        ty) launch uv run ty check ;;
        pytest) launch uv run pytest -v --tb=short ;;
    esac
}

wanted=
unwanted=
rehearsal=no
while [ $# -gt 0 ]; do
    case $1 in
        --only | --skip)
            if [ $# -lt 2 ]; then
                complain "$1 needs the id of a check"
                exit 2
            fi
            require_id "$2"
            if [ "$1" = --only ]; then
                wanted="$wanted $2"
            else
                unwanted="$unwanted $2"
            fi
            shift 2
            ;;
        --dry-run)
            rehearsal=yes
            shift
            ;;
        -h | --help)
            usage
            exit 0
            ;;
        *)
            complain "unknown option '$1'"
            usage >&2
            exit 2
            ;;
    esac
done

plan=
needs_uv=no
for id in suppressions ruff-format ruff-check ty pytest; do
    case " ${wanted:-$id} " in
        *" $id "*) ;;
        *) continue ;;
    esac
    case "$unwanted " in
        *" $id "*) continue ;;
    esac
    plan="$plan $id"
    [ "$id" = suppressions ] || needs_uv=yes
done
if [ -z "$plan" ]; then
    complain 'the options leave no check to run'
    exit 2
fi

if [ "$rehearsal$needs_uv" = noyes ] && ! command -v uv >/dev/null; then
    complain 'uv is not on PATH; install it from https://docs.astral.sh/uv/getting-started/installation/'
    exit 1
fi

# From a Windows program, $0 may arrive with backslashes.
case $0 in
    *[/\\]*) here=${0%[/\\]*} ;;
    *) here=. ;;
esac
CDPATH= cd -- "$here/.." || exit 1

for id in $plan; do
    printf '== %s\n' "$id"
    run_check "$id" || {
        code=$?
        complain "$id failed (code $code)"
        exit "$code"
    }
done

if [ "$rehearsal" = yes ]; then
    printf 'Dry run: nothing was launched.\n'
else
    printf 'These checks passed:%s\n' "$plan"
fi
