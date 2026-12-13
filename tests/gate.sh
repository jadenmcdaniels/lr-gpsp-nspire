#!/bin/bash
# The release gate: every test of the release candidate, from a clean state of
# this tree, as parallel as is safe, and one summary at the end.
#
#   tests/gate.sh                    the whole gate
#   tests/gate.sh --part arm         one part (host ui drive audio arm calc libs; repeat, or a,b)
#   tests/gate.sh --changed [REV]    only the parts the files changed since REV (default HEAD: what is not
#                                    committed yet) can affect (tests/gate_map.txt); says which it left out.
#                                    For everyday work: the whole gate stays the judge before a build goes out
#   tests/gate.sh --libs             the whole gate and the libraries' own suites (nspire-bt, nspire-usbpad,
#                                    nspire-usbshim beside the tree, each in a copy: tests/libs.sh)
#   tests/gate.sh --list             the parts
#   tests/gate.sh --logs DIR         the logs there (default: a new $TMPDIR/gpsp-gate.XXXXXX, printed)
#
# The parts (each one's whole output in LOGS/PART.log):
#   host   tests/host/run.sh: C unit suites, host_tests, pad, hub, diag, bt, seamless, audio sink and pace
#   ui     tests/host/ui_wired.sh: every screen as a picture, each one audited (the pictures: LOGS/ui-shots)
#   drive  tests/host/drive_tests.sh's two runs, drive_ui_tests.py and drive_save_tests.py on the FAT16 and
#          the FAT32 image (tests/host/par.py: every test of them side by side)
#   audio  tests/host/audio_ui_tests.py
#   arm    tests/arm/run.sh (qemu-arm), its builds and runs side by side
#   calc   the calculator build (make clean, make), tests/calc_checks.py, tests/layout_pinned.py
#   libs   (asked for: --libs, --part libs) the libraries' own suites, tests/libs.sh
# Clean state: the tests' build folders are emptied first (make clean), the calculator build is made from
# nothing. The PC build first (four parts need it), then every part at once, at the same priority
# (GATE_NICE, default 0), and they share the CPUs through one pool of job slots (a make jobserver:
# every make, every test par.py runs and every qemu run of tests/arm takes a slot; GATE_SLOTS, default the
# CPUs). Nothing in the gate depends on how fast the machine is: the link tests' two gpsp-hosts keep their
# clocks in step (tests/host/host_link.c), and the hang guards are CPU time, and wall time scaled by the
# load (tests/host/par.py).
# A part that fails, crashes, times out ($GATE_TIMEOUT seconds, default 2400, times how busy the machine
# is at the start), runs fewer checks than tests/gate_floor.txt says, or prints no result is FAIL. A test
# whose hang guard fired twice (once with the others beside it, once alone) makes its part SLOW: too slow to
# judge, neither a failure nor a pass. A local resource that is missing (the games, the test ROMs, a library
# beside the tree) skips what needs it, each said: the part is SKIP. With a SLOW or SKIP part the gate is
# INCOMPLETE (exit 4); the exit status is 0 only when every part asked for is PASS.
# Needs the Ndless toolchain (on PATH, or NSPIRE_ENV: a script that puts it there) and qemu-arm (QEMU) for arm and calc;
# the games in $GBA_GAMES and jsmolka's test ROMs in $GBA_TESTS, or what needs them is skipped (said so).

set -u
GIVEN=$(cd "$(dirname "$0")/.." && pwd)
ROOT=$(cd "$GIVEN" && pwd -P)
cd "$ROOT" || exit 2
PARTS="host ui drive audio arm calc"
ALL_PARTS="$PARTS libs"
NSPIRE_ENV=${NSPIRE_ENV:-}
NCPU=$(nproc)
SLOTS=${GATE_SLOTS:-$NCPU}
# the PC tests' runs' folders (GATE_WORK; host_tests.py takes 150 characters at most, a part's name below it)
W=${GATE_WORK:-$ROOT/tests/host/build/w}

now() { date +%s.%N; }
secs() { awk -v a="$1" -v b="$2" 'BEGIN { printf "%.0f", b - a }'; }

# ---- one step of a part: its name, its time, and its status in the log ----
STEP_FAILED=0
step() {
    local name=$1 t0 t1 rc
    shift
    echo "=== step $name: $*"
    t0=$(now)
    "$@"
    rc=$?
    t1=$(now)
    echo "=== step $name: exit $rc, $(secs "$t0" "$t1") s"
    [ $rc -eq 0 ] || STEP_FAILED=1
    return $rc
}

toolchain() { command -v nspire-gcc >/dev/null 2>&1 || { [ -f "$NSPIRE_ENV" ] && . "$NSPIRE_ENV" >/dev/null 2>&1; }; }
# make's jobs: the gate's pool when there is one (MAKEFLAGS has it), else N
jobs_flag() { [ -n "${GPSP_JOBSERVER:-}" ] || echo "-j$1"; }

# ---- the calculator build: also what arm's zehn test and calc_checks need ----
calc_build() {
    local rc out=$LOGS/calc-build.out t0
    toolchain
    echo "=== step calculator build: make clean, make"
    t0=$(now)
    { make -s clean && make $(jobs_flag "$NCPU"); } > "$out" 2>&1
    rc=$?
    echo "=== step calculator build: exit $rc, $(secs "$t0" "$(now)") s"
    tail -n 25 "$out"
    if grep -q 'built without USB gamepads' "$out"; then
        echo "FAIL: built without USB gamepads"
        rc=1
    fi
    [ -f "$ROOT/gpsp_libretro.tns" ] && [ -f "$ROOT/gpsp_libretro.zehn" ] || { echo "FAIL: no gpsp_libretro.tns/.zehn after the build"; rc=1; }
    [ -f "$ROOT/gpsp_libretro.tns" ] && echo "gpsp_libretro.tns $(stat -c %s gpsp_libretro.tns) bytes md5 $(md5sum < gpsp_libretro.tns | cut -c1-32)"
    [ $rc -eq 0 ] || STEP_FAILED=1
    return $rc
}

# layout_pinned adds code to gui.c while it runs and builds: in a copy of the tree (what is in it now, with the
# calculator build just made: its objects are up to date there, so the test's first build is make's look only,
# and it relinks for the code it adds), so that nothing else compiling gui.c sees that (under TMPDIR when it is
# set: /tmp can be a small, quota'd tmpfs, and a full one fails the gate's other parts too)
layout_pinned() {
    local d rc l
    d=$(mktemp -d "${TMPDIR:-/tmp}/gpsp-gate-layout.XXXXXX") || return 1
    mkdir "$d/gpsp" || return 1
    tar -C "$ROOT" --exclude=./.git --exclude='./tests/host/build*' --exclude=./tests/arm/build \
        --exclude='./tests/link/work*' --exclude='./tests/link_usb/build*' -cf - . | tar -x -C "$d/gpsp" || return 1
    for l in "$ROOT"/../*; do
        [ -L "$l" ] && ln -s "$(readlink -f "$l")" "$d/$(basename "$l")"
    done
    GPSP_LAYOUT_ROOT=$d/gpsp python3 -I tests/layout_pinned.py
    rc=$?
    # the copy goes when the check passed; a failed check keeps it for a look, and says where
    if [ $rc -eq 0 ]; then
        rm -r "$d"
    else
        make -s -C "$d/gpsp" clean > /dev/null 2>&1
        echo "layout_pinned failed: its copy of the tree is kept at $d"
    fi
    return $rc
}

part_calc() {
    local p1 p2 rc1 rc2
    calc_build
    if [ $? -eq 0 ]; then echo ok > "$LOGS/zehn.ready"; else echo failed > "$LOGS/zehn.ready"; return 1; fi
    toolchain
    # the two checks side by side (each one's output whole, in this order)
    ( step "calc_checks" python3 -I tests/calc_checks.py ) > "$LOGS/calc-checks.out" 2>&1 & p1=$!
    ( step "layout_pinned" layout_pinned ) > "$LOGS/calc-layout.out" 2>&1 & p2=$!
    wait $p1; rc1=$?
    wait $p2; rc2=$?
    cat "$LOGS/calc-checks.out" "$LOGS/calc-layout.out"
    [ $rc1 -eq 0 ] && [ $rc2 -eq 0 ] || STEP_FAILED=1
}

part_arm() {
    if [ "$CALC_SELECTED" = 0 ]; then
        calc_build || echo "FAIL: the calculator build failed (zehn_test has nothing to run on)"
        echo ok > "$LOGS/zehn.ready"
    fi
    toolchain
    GPSP_ZEHN_READY=$LOGS/zehn.ready step "tests/arm/run.sh" tests/arm/run.sh
}

part_host() { GPSP_TEST_WORK=$W/host step "tests/host/run.sh" tests/host/run.sh; }
part_ui() { GPSP_TEST_WORK=$W/ui step "tests/host/ui_wired.sh" tests/host/ui_wired.sh "$LOGS/ui-shots"; }
part_audio() { GPSP_TEST_WORK=$W/audio step "audio_ui_tests.py" python3 -I tests/host/audio_ui_tests.py; }
part_drive() {
    local plan=$LOGS/drive.plan img16=build/drive-work/fat16.img img32=build/drive-work/fat32.img
    : > "$plan"
    local cmd
    for cmd in "sh drive_tests.sh --run 16" "sh drive_tests.sh --run 32" \
               "python3 -I drive_ui_tests.py $img16" "python3 -I drive_ui_tests.py $img32" \
               "python3 -I drive_save_tests.py $img16" "python3 -I drive_save_tests.py $img32"; do
        printf '%s\t' $cmd >> "$plan"
        echo >> "$plan"
    done
    cd tests/host && GPSP_TEST_WORK=$W/drive step "par.py (drive plan)" python3 -I par.py --jobs "$GPSP_TEST_JOBS" --plan "$plan"
}
part_libs() { toolchain; step "tests/libs.sh" tests/libs.sh "$LOGS/libs-work"; }

# ---- what a part leaves in its log: its counts, and whether they are a pass ----
# count_lines PART LOG: "N F K T": checks (or pictures, results), failed, skipped (a missing resource: the
# suites say "skipped: no ..." or "X: skipped (no ...)"), too slow to judge (par.py's)
SKIP_RE='(^|[ :])skipped(:| \()'
count_lines() {
    local part=$1 log=$2
    case $part in
    ui) awk -v sk="$SKIP_RE" '/^[A-Za-z0-9_.-]+\.png$/ { n++ } /^FAIL / { f++ } $0 ~ sk { s++ } /^par: too slow to judge: / { t++ }
             END { printf "%d %d %d %d", n, f, s, t }' "$log" ;;
    arm|libs) awk -v sk="$SKIP_RE" '/^PASS:/ { n++ } /^FAIL/ { f++ } $0 ~ sk { s++ } END { printf "%d %d %d 0", n, f, s }' "$log" ;;
    calc) awk -v sk="$SKIP_RE" '/^PASS:/ { n++ } /^FAIL/ { f++ } /^[0-9]+ failed$/ { n++; f += $1 } $0 ~ sk { s++ }
               END { printf "%d %d %d 0", n, f, s }' "$log" ;;
    *) awk -v sk="$SKIP_RE" '{ if (match($0, /[0-9]+ checks?, [0-9]+ failed/)) { split(substr($0, RSTART, RLENGTH), a, /[ ,]+/); n += a[1]; f += a[3] }
              if ($0 ~ /^FAIL/) f++
              if ($0 ~ sk) s++
              if ($0 ~ /^par: too slow to judge: /) t++ }
            END { printf "%d %d %d %d", n, f, s, t }' "$log" ;;
    esac
}
unit_of() { case $1 in ui) echo pictures ;; arm|calc|libs) echo results ;; *) echo checks ;; esac; }
skipped_names() { grep -E "$SKIP_RE" "$1" | sed 's/^ *//' | sort -u | head -4 | cut -c1-110 | paste -sd ';' | sed 's/;/; /g'; }

# the last thing a part's log said (not its steps' lines): why it stopped, often
last_said() { grep -v '^=== step\|^$' "$1" | tail -1 | cut -c1-200; }

floor_of() { awk -v p="$1" '$1 == p { print $2 }' "$ROOT/tests/gate_floor.txt" 2>/dev/null; }

# ---- the internal entry: run one part in this process (gate.sh --internal PART LOGS) ----
if [ "${1:-}" = "--internal" ]; then
    LOGS=$3
    CALC_SELECTED=${GATE_CALC_SELECTED:-1}
    export GPSP_TEST_JOBS=${GPSP_TEST_JOBS:-$SLOTS} GPSP_TEST_HANG=${GPSP_TEST_HANG:-900}
    export GPSP_PAR_REPORT=$LOGS/$2.jobs
    part_"$2"
    [ $STEP_FAILED -eq 0 ]
    exit $?
fi

# ---- the command line ----
SELECTED=
CHANGED=
LIBS_ADDED=
LOGS=${GATE_LOGS:-}
while [ $# -gt 0 ]; do
    case $1 in
    --part) shift; SELECTED="$SELECTED ${1//,/ }" ;;
    --part=*) SELECTED="$SELECTED ${1#--part=}" ;;
    --libs) LIBS_ADDED=1 ;;
    --changed)
        CHANGED=HEAD
        if [ $# -gt 1 ] && [ "${2#-}" = "$2" ]; then CHANGED=$2; shift; fi ;;
    --changed=*) CHANGED=${1#--changed=} ;;
    --logs) shift; LOGS=$1 ;;
    --list) echo $ALL_PARTS; exit 0 ;;
    -h|--help) sed -n '2,/^$/p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "gate.sh: unknown argument $1 (--help)" >&2; exit 2 ;;
    esac
    shift
done
SELECTED=${SELECTED//,/ }
[ -n "$SELECTED" ] || SELECTED=$PARTS
[ -z "$LIBS_ADDED" ] || SELECTED="$SELECTED libs"
for p in $SELECTED; do
    case " $ALL_PARTS " in *" $p "*) ;; *) echo "gate.sh: no part $p (parts: $ALL_PARTS)" >&2; exit 2 ;; esac
done

# --changed: the parts tests/gate_map.txt gives the changed files (a file it doesn't name: every part)
LEFT_OUT=
if [ -n "$CHANGED" ]; then
    if ! git rev-parse -q --verify "$CHANGED^{commit}" > /dev/null; then
        echo "gate.sh: --changed $CHANGED: no such commit here" >&2
        exit 2
    fi
    files=$( { git diff --name-only "$CHANGED" --; git ls-files --others --exclude-standard; } | sort -u)
    if [ -z "$files" ]; then
        echo "gate: --changed $CHANGED: nothing changed since; nothing to run"
        exit 0
    fi
    affected=$(printf '%s\n' "$files" | python3 -I tests/gate_map.py tests/gate_map.txt) || exit 2
    keep=
    for p in $SELECTED; do
        case " $affected " in *" $p "*) keep="$keep $p" ;; *) LEFT_OUT="$LEFT_OUT $p" ;; esac
    done
    echo "gate: --changed $CHANGED: $(printf '%s\n' "$files" | wc -l) file(s) changed; the parts they can affect:${keep:- none}"
    [ -z "$LEFT_OUT" ] || echo "gate: --changed: left out (nothing changed that they test):$LEFT_OUT; the whole gate is the judge before a build goes out"
    SELECTED=$keep
    if [ -z "$SELECTED" ]; then echo "GATE: nothing to run"; exit 0; fi
fi
has() { case " $SELECTED " in *" $1 "*) return 0 ;; esac; return 1; }

if [ -z "$LOGS" ]; then LOGS=$(mktemp -d "${TMPDIR:-/tmp}/gpsp-gate.XXXXXX") || exit 2; else mkdir -p "$LOGS"; fi
LOGS=$(cd "$LOGS" && pwd -P)
echo "gate: $(date '+%F %T'), $ROOT, parts:$(for p in $SELECTED; do printf ' %s' "$p"; done), load $(cut -d' ' -f1-3 /proc/loadavg) on $NCPU CPUs"
echo "gate: logs in $LOGS"
[ "$GIVEN" = "$ROOT" ] || echo "gate: the tree was reached through a link ($GIVEN): run from its real path, $ROOT"
if [ ${#W} -gt 140 ] && [ -z "${GATE_WORK:-}" ]; then
    W=$(mktemp -d "${TMPDIR:-/tmp}/gpsp-w.XXXXXX") || exit 2
    echo "gate: the tree's path is long ($(echo -n "$ROOT" | wc -c) characters): the PC tests' runs are in $W instead"
fi
export GATE_WORK=$W   # (the parts' own gate.sh --internal)

# ---- what the parts need: one plain line for each thing missing, before anything runs ----
declare -A NOTRUN
not_run() {   # WHY PART...: those parts can't run
    local why=$1 p
    shift
    for p in "$@"; do has "$p" && [ -z "${NOTRUN[$p]:-}" ] && NOTRUN[$p]=$why; done
}
if has arm || has calc || has libs; then
    ( toolchain && command -v nspire-gcc > /dev/null && command -v arm-none-eabi-gcc > /dev/null ) ||
        not_run "no Ndless toolchain: nspire-gcc is not on PATH and NSPIRE_ENV ($NSPIRE_ENV) is not its env.sh: set NSPIRE_ENV" arm calc libs
fi
QEMU=${QEMU:-$(command -v qemu-arm)}
export QEMU
[ -x "$QEMU" ] || not_run "no qemu-arm at $QEMU: set QEMU to a qemu-arm (user mode) program" arm libs
command -v gcc > /dev/null || not_run "no gcc on PATH (the PC build)" host ui drive audio libs
# (the FAT images of the drive's tests and of pad_tests' exit trail: dosfstools' mkfs.vfat, mtools' mcopy)
case ":$PATH:" in *:/usr/sbin:*) ;; *) export PATH="$PATH:/usr/sbin:/sbin" ;; esac
command -v mkfs.vfat > /dev/null && command -v mcopy > /dev/null ||
    not_run "no mkfs.vfat (dosfstools) or mcopy (mtools): the drive images can't be made: install them" host ui drive audio
[ ${#W} -le 140 ] || not_run "the PC tests' runs' folder $W is ${#W} characters, more than 140: set GATE_WORK (or TMPDIR) to a shorter folder" host ui drive audio
for p in "${!NOTRUN[@]}"; do echo "gate: $p: NOT RUN: ${NOTRUN[$p]}"; done
# the local resources: what is missing, the suites skip (each says what); said here once, plainly
GBA_TESTS=${GBA_TESTS:-}
GBA_GAMES=${GBA_GAMES:-}
export GBA_TESTS GBA_GAMES
if has host && [ ! -f "$GBA_TESTS/arm/arm.gba" ]; then
    echo "gate: no jsmolka's gba-tests at $GBA_TESTS: the host part's core, frontend and serve-OS tests are skipped: set GBA_TESTS to a checkout of github.com/jsmolka/gba-tests"
fi
if { has ui || has arm || has host; } && [ ! -f "$GBA_GAMES/gba_bios.bin" ]; then
    echo "gate: no games at $GBA_GAMES (no gba_bios.bin there): the real games' tests are skipped (ui's court, arm's replays, host's Emerald scenes): set GBA_GAMES"
fi
for lib in nspire-usbms nspire-bt nspire-usbpad nspire-usbaudio-gpsp nspire-usbshim; do
    [ -e "$ROOT/../$lib" ] || echo "gate: no ../$lib beside the tree: what needs it is skipped (each suite says which)"
done

: > "$LOGS/zehn.ready"   # (empty: not yet; arm waits for a word in it)
T0=$(now)

# ---- the job slots: one pool for every part (a make jobserver, GNU make 4.4's fifo form) ----
if [ "$SLOTS" -gt 0 ] 2>/dev/null && mkfifo "$LOGS/slots.fifo" 2>/dev/null; then
    exec 9<>"$LOGS/slots.fifo"
    printf '%*s' "$SLOTS" '' | tr ' ' '+' >&9
    export GPSP_JOBSERVER=$LOGS/slots.fifo
    export MAKEFLAGS="-j$SLOTS --jobserver-auth=fifo:$LOGS/slots.fifo"
fi
# how busy the machine is (the load over the CPUs, at least 1) scales the parts' time-out
BUSY=$(awk -v n="$NCPU" '{ b = $1 / n; printf "%.2f", b < 1 ? 1 : b }' /proc/loadavg)
TIMEOUT=$(awk -v t="${GATE_TIMEOUT:-2400}" -v b="$BUSY" 'BEGIN { printf "%d", t * b }')
NICE=${GATE_NICE:-0}

# launch PART: the part in the background, its log, time, CPU time and exit status in LOGS
launch() {
    local p=$1
    (
        s=$(now)
        GATE_CALC_SELECTED=$(has calc && echo 1 || echo 0) timeout -k 20 "$TIMEOUT" nice -n "$NICE" "$ROOT/tests/gate.sh" --internal "$p" "$LOGS" > "$LOGS/$p.log" 2>&1
        rc=$?
        [ $rc -ne 124 ] || echo "TIMEOUT: $p did not finish in $TIMEOUT s" >> "$LOGS/$p.log"
        # (the CPU its processes took: this subshell's children's user and system time)
        # ("times" itself, not in a pipe or $(...): a subshell has no children of its own)
        times > "$LOGS/$p.times"
        cpu=$(tail -1 "$LOGS/$p.times" | awk '{ for (i = 1; i <= 2; i++) { split($i, a, /[ms]/); c += a[1] * 60 + a[2] } printf "%.0f", c }')
        echo "$rc $(secs "$s" "$(now)") $cpu" > "$LOGS/$p.status"
    ) &
}
# notrun PART WHY: a part that could not start is FAIL, said in its log
notrun() {
    echo "NOT RUN: $2" > "$LOGS/$1.log"
    echo "97 0 0" > "$LOGS/$1.status"
}

for p in $SELECTED; do : > "$LOGS/$p.status"; done   # (empty: not finished)
for p in "${!NOTRUN[@]}"; do notrun "$p" "${NOTRUN[$p]}"; done
run_part() { has "$1" && [ -z "${NOTRUN[$1]:-}" ]; }

# the PC build, once, for the parts that use it: first, with every slot (four parts wait for it; the
# calculator build and the ARM part's builds, which need nothing of it, took its slots when they started
# beside it: 86 s instead of 12)
PC_SELECTED=
for p in host ui drive audio; do run_part $p && PC_SELECTED="$PC_SELECTED $p"; done
if [ -n "$PC_SELECTED" ]; then
    (
        echo "=== PC build (make clean, make, the drive images)"
        s=$(now)
        rc=0
        make -s -C tests/host clean || rc=1
        [ $rc -eq 0 ] && { make -s -C tests/host $(jobs_flag "$NCPU") || rc=1; }
        if [ $rc -eq 0 ] && { has drive || has ui; }; then sh tests/host/drive_tests.sh --images || rc=1; fi
        echo "=== PC build: exit $rc, $(secs "$s" "$(now)") s"
        exit $rc
    ) > "$LOGS/pc-build.log" 2>&1
    PCRC=$?
    PCSECS=$(grep '^=== PC build: ' "$LOGS/pc-build.log" | sed 's/.*, \([0-9]*\) s/\1/')
    mkdir -p "$W" "$LOGS/ui-shots"
fi
# then every part at once (the longest-running first)
run_part arm && make -s -C tests/arm clean > "$LOGS/arm-clean.log" 2>&1
for p in ui host drive calc arm audio libs; do
    run_part $p || continue
    case " $PC_SELECTED " in
    *" $p "*) if [ "$PCRC" -eq 0 ]; then launch $p; else notrun $p "the PC build failed (pc-build.log)"; fi ;;
    *) launch $p ;;
    esac
done

wait
T1=$(now)

# ---- the summary ----
echo
echo "gate summary ($LOGS)"
printf '%-6s %-5s %6s %6s  %s\n' part state secs cpu "counts"
ALL=0 INCOMPLETE=0 CPU_ALL=0
[ -n "$PC_SELECTED" ] && printf '%-6s %-5s %6s %6s  %s\n' build "$([ "${PCRC:-1}" -eq 0 ] && echo ok || echo FAIL)" "${PCSECS:-?}" - "(the PC build, before the host, ui, drive and audio parts)"
for p in $SELECTED; do
    st= why=
    rc= secs=0 cpu=0
    read -r rc secs cpu < "$LOGS/$p.status"
    if [ -z "$rc" ]; then
        rc=96 secs=0 cpu=0
        why="no status (the part's process was lost)"
    fi
    CPU_ALL=$((CPU_ALL + ${cpu:-0}))
    read -r n f s t <<< "$(count_lines "$p" "$LOGS/$p.log")"
    fl=$(floor_of "$p")
    if [ -n "$why" ]; then :
    elif [ "$rc" -eq 124 ] || [ "$rc" -eq 137 ] || grep -q '^TIMEOUT:' "$LOGS/$p.log"; then why="timed out"
    elif [ "$rc" -eq 97 ]; then why="not run: $(sed 's/^NOT RUN: //' "$LOGS/$p.log")"
    elif [ "$rc" -gt 128 ]; then why="crashed (signal $((rc - 128)))"
    elif [ "${f:-0}" -ne 0 ]; then why="$f failed"
    elif [ "$rc" -ne 0 ] && [ "${t:-0}" -eq 0 ]; then why="exit $rc: $(last_said "$LOGS/$p.log")"
    elif [ "${n:-0}" -eq 0 ]; then why="no result lines: $(last_said "$LOGS/$p.log")"
    elif [ "${t:-0}" -ne 0 ]; then st=SLOW why="$t too slow to judge: $(grep '^par: too slow to judge: ' "$LOGS/$p.log" | sed 's/^par: too slow to judge: //; s/ (.*//' | paste -sd ' ')"
    elif [ "${s:-0}" -ne 0 ]; then st=SKIP why="a resource missing: $(skipped_names "$LOGS/$p.log")"
    elif [ -n "$fl" ] && [ "$n" -lt "$fl" ]; then why="$n $(unit_of "$p"), fewer than the $fl of tests/gate_floor.txt"
    fi
    if [ -z "$why" ]; then st=PASS
    elif [ "$st" = SKIP ] || [ "$st" = SLOW ]; then INCOMPLETE=1
    else st=FAIL; ALL=1
    fi
    printf '%-6s %-5s %6s %6s  %s\n' "$p" $st "$secs" "${cpu:-0}" "$n $(unit_of "$p"), $f failed, $s skipped${why:+; $why}"
done
TOTAL=$(secs "$T0" "$T1")
echo "total $TOTAL s wall-clock, $CPU_ALL s of CPU ($(awk -v c="$CPU_ALL" -v t="$TOTAL" -v n="$NCPU" 'BEGIN { printf "%.0f", (t > 0 ? 100 * c / (t * n) : 0) }')% of the $NCPU CPUs' time); load at the end $(cut -d' ' -f1-3 /proc/loadavg)"
[ -z "$LEFT_OUT" ] || echo "left out by --changed:$LEFT_OUT"
python3 -I "$ROOT/tests/gate_times.py" "$LOGS" $SELECTED > "$LOGS/times.txt" 2>&1 && echo "where the time went: $LOGS/times.txt"
if [ $ALL -ne 0 ]; then echo "GATE: FAIL"; exit 1
elif [ $INCOMPLETE -ne 0 ]; then echo "GATE: INCOMPLETE (skipped or too slow to judge: not a pass)"; exit 4
else echo "GATE: PASS"; exit 0
fi
