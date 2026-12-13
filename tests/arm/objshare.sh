#!/bin/bash
# objshare.sh COMPILER ARGS...: COMPILER ARGS (a compile: -c ... -o OBJ), but an object one of run.sh's other
# builds (builds.mk) has made already in this run from the same preprocessed source with the same flags is
# copied instead of compiled again. The check builds compile the same core with other switches (-D), and most
# files come out of the preprocessor the same: what a -D or -I changes is in the preprocessed text, so the key
# is that text (COMPILER -E with every flag) and every flag but -D, -U, -I and the output's names. The objects
# are kept in $OBJSHARE_DIR (builds.mk: build/objshare, emptied with the rest by make clean). The dependency
# file -MMD names is written either way (by the -E run).
set -u -o pipefail
dir=${OBJSHARE_DIR:?objshare.sh: OBJSHARE_DIR not set}
cc=$1
shift
args=() key=() out=
while [ $# -gt 0 ]; do
    case $1 in
    -o) out=$2; shift 2; continue ;;
    -c) shift; continue ;;
    -D*|-U*|-I*|-MMD|-MP|-MD) args+=("$1") ;;
    *) args+=("$1"); key+=("$1") ;;
    esac
    shift
done
[ -n "$out" ] || exec "$cc" "${args[@]}"
mkdir -p "$dir"
if pre=$("$cc" "${args[@]}" -E -o - -MF "${out%.o}.d" -MT "$out" | sha256sum); then
    k=$( { echo "$pre"; echo "$cc"; printf '%s\n' "${key[@]}"; "$cc" --version | head -1; } | sha256sum | cut -c1-40)
    if [ -f "$dir/$k.o" ] && cp "$dir/$k.o" "$out"; then
        exit 0
    fi
    "$cc" "${args[@]}" -c -o "$out" || exit $?
    cp "$out" "$dir/$k.o.$$" && mv "$dir/$k.o.$$" "$dir/$k.o"
    exit 0
fi
exec "$cc" "${args[@]}" -c -o "$out"
