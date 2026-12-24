#!/bin/bash
# remote.sh - a dgk game's long correctness suite run on another machine (devserver by default): the owner's rule of
# 2026-12-22, long correctness suites there unless they need this PC's benches, serial or a quiet machine. Shared by
# the dgk games (Echoes of the Void, Fifth Wheel, Pilot Islands). After GLOS's tools/merge-gate.sh (its sync list, its
# private emulator) and RetroGPU's tools/regress-remote.sh (devserver's rules).
#
#   $DGK/tools/remote.sh [options] -- COMMAND...          from the game's checkout
#
# Sent there (to ~/dgk-remote/ on the other machine; never its own ~/GLOS, ~/dgk or ~/RetroGPU, which others use):
#   the game         a checkout of its HEAD (pushed to ~/dgk-remote/<game>.git there), its uncommitted changes laid on
#                    top (its .gitignore followed: build/ and out/ aren't sent; the copy there keeps its own
#                    build/ between runs)                                                   -> ~/dgk-remote/<game>
#   dgk              its files, from $DGK (~/dgk)       -> ~/dgk-remote/deps-<game>/dgk, DGK= (each game its own)
#   GLOS             the same, from $GLOS (~/GLOS): dgk's music and network libraries build from its sources;
#                    with --glos-build its build/ too (GLOS PCs in Loop A boot what it built)
#                                                                     -> ~/dgk-remote/deps-<game>/glos, GLOS=
#   RetroGPU         one built snapshot, /srv/bulk/rgpu-snap/current or --rgpu DIR, held (flock -s on its .inuse)
#                    while the run lasts; once a commit, the last two kept there   -> ~/dgk-remote/rgpu-snap/<sha>,
#                                                                                           RETROGPU=
#   what Loop A reads, at the same paths under the home: the toolchains RetroGPU's config.mk names (Watcom, DJGPP
#   with CWSDPMI), the emulator RetroGPU's commit keys and its ROMs, ~/.cache/mga-glide/{loopa,dl,games,glos} and
#   fixtures/games; with --with NAME=PATH, another tree too -> ~/dgk-remote/deps-<game>/with/NAME, NAME=
# Run there: in ~/dgk-remote/<game>, one remote run at a time (a lock; the wait is said), detached (setsid: a dropped
# connection doesn't stop it), niced, with the other machine's limits (LOOPA_MAX_VMS 8, LOOPA_MIN_FREE_MB 8192,
# LOOPA_OOM_FIRST 1: the owner's of 2026-11-17), its own emulator directory (BOX86_DIR: a run there never relinks
# anyone's), MGA_EXTRA_DIR its home (the dev container sees all of it). COMMAND runs in the shell, as here: a game's
# make and scripts call RetroGPU's tools/dev themselves.
# Back: the game's out/ into out/remote-<host>-<date>/ here; the exit is COMMAND's. (devserver's own gcc is 11.4, not
# this PC's 13.3: tests that compare exact results of the host's compiler belong here or in the dev container.)
# Docker only there, nothing on devserver's own system; clear of its G200eR2 and GPU jobs (GLOS and DOS-GL, 2026-12-22).
#
# Options: --host USER@HOST (REMOTE_HOST; retro@devserver), --rgpu DIR, --glos-build, --with NAME=PATH, --no-glos.
# Limits: REMOTE_SSH_TIMEOUT (120 s an ssh), REMOTE_IO_TIMEOUT (600 s of a transfer silent), REMOTE_LOST_MIN (30 min
# unreachable while it runs, then given up).
set -euo pipefail

host=${REMOTE_HOST:-retro@devserver}
rgpu= glos_build=0 glos=1
withs=()
while [ $# -gt 0 ]; do
    case $1 in
        --host) host=$2; shift 2;;
        --rgpu) rgpu=$2; shift 2;;
        --glos-build) glos_build=1; shift;;
        --no-glos) glos=0; shift;;
        --with) withs+=("$2"); shift 2;;
        --) shift; break;;
        -h|--help) sed -n '2,/^set -e/p' "$0" | sed '$d'; exit 0;;
        *) echo "remote: unknown option $1 (COMMAND goes after --)" >&2; exit 2;;
    esac
done
[ $# -gt 0 ] || { echo "remote: no COMMAND (tools/remote.sh [options] -- COMMAND...)" >&2; exit 2; }

game=$(git rev-parse --show-toplevel)
name=$(basename "$game")
dgk=$(cd "${DGK:-$HOME/dgk}" && pwd -P)
glosdir=$(cd "${GLOS:-$HOME/GLOS}" 2>/dev/null && pwd -P || true)
rgpu=$(readlink -e "${rgpu:-/srv/bulk/rgpu-snap/current}") || { echo "remote: no RetroGPU snapshot" >&2; exit 1; }
[ -e "$rgpu/.ready" ] || { echo "remote: $rgpu is not a built snapshot (no .ready)" >&2; exit 1; }
sha=$(basename "$rgpu")
exec 8<"$rgpu/.inuse"
flock -s 8                                      # (held until this script ends: the snapshot isn't pruned meanwhile)
case $glos in 1) [ -n "$glosdir" ] || { echo "remote: no GLOS checkout (GLOS=, or --no-glos)" >&2; exit 1; };; esac

# The emulator RetroGPU's commit keys: its own `make -s box86-key` (RetroGPU cb59bce on: writes and builds nothing);
# for a snapshot older than that, its recipe (tools/86box/build.sh's, as GLOS's merge-gate.sh had it).
if ! key=$(make -s -C "$rgpu" box86-key 2>/dev/null) || [ -z "$key" ]; then
    box86_commit=$(sed -n 's/^BOX86_COMMIT *:= *//p' "$rgpu/tools/setup/versions.mk")
    key=$( { echo "$box86_commit"; cat "$rgpu/tools/86box/series";
             grep -v '^#' "$rgpu/tools/86box/series" | while read -r p; do
                 [ -n "$p" ] && cat "$rgpu/tools/86box/patches/$p"; done; } | sha256sum | cut -c1-16)
fi
box=.cache/mga-glide/86box/bin/86Box-$key
[ -x "$HOME/$box" ] || { echo "remote: no emulator built for RetroGPU $sha here ($box)" >&2; exit 1; }
optdir() { sed -n "s|^$1 *?= *\$(HOME)/||p" "$rgpu/config.mk"; }
paths=("$(optdir WATCOM)" "$(optdir DJGPP_PREFIX)" "$box" .cache/mga-glide/86box/roms .cache/mga-glide/loopa
       .cache/mga-glide/dl .cache/mga-glide/games .cache/mga-glide/glos .cache/mga-glide/fixtures/games)
present=()
for p in "${paths[@]}"; do [ -n "$p" ] && [ -e "$HOME/$p" ] && present+=("$p"); done

tree() {  # SRC DEST: a checkout's files as git sees them (its .gitignore followed; what it ignores kept there)
    rs -a --delete --filter=':- .gitignore' --exclude=/.git "$1/" "$host:$2/"   # (.git: a worktree's is a file)
}
t0=$(date +%s)
changes=$([ -z "$(git -C "$game" status --porcelain)" ] || echo ', with changes')
glos_at=$([ $glos = 1 ] && echo ", GLOS $(git -C "$glosdir" log -1 --format=%h)" || true)
echo "remote: $name ($(git -C "$game" log -1 --format=%h)$changes), dgk $(git -C "$dgk" log -1 --format=%h)," \
     "RetroGPU $sha$glos_at to $host"
# (Every short ssh bounded: a machine short of memory can take the connection and never send sshd's banner, which
# ConnectTimeout doesn't cover (FifthWheel, 2026-12-24). The long transfers have rsync's I/O timeout instead.)
ssh_() { timeout "${REMOTE_SSH_TIMEOUT:-120}" ssh -o BatchMode=yes -o ConnectTimeout=20 -o ServerAliveInterval=30 \
             -o ServerAliveCountMax=4 "$host" "$@"; }
rs() { rsync --timeout="${REMOTE_IO_TIMEOUT:-600}" "$@"; }
st=0
ssh_ "mkdir -p dgk-remote && flock -n dgk-remote/$name.busy true" || st=$?
case $st in
    0) ;;
    1) echo "remote: busy: another run of this checkout ($name) is going on $host" >&2; exit 1;;
    *) echo "remote: $host not answering (ssh: $st); nothing sent" >&2; exit 1;;
esac
# (A step that stops answering below ends the script by set -e: say so, not silently. 124 is timeout's.)
trap 'e=$?; if [ $e = 124 ]; then echo "remote: $host stopped answering (line $LINENO)" >&2
              else echo "remote: a step failed (exit $e, line $LINENO)" >&2; fi' ERR
deps=dgk-remote/deps-$name                          # (each game its own dgk and GLOS there: one game's sync never
                                                #  changes them under another's run; the lock is the run's only)
ssh_ "mkdir -p dgk-remote/$name $deps/dgk $deps/glos $deps/with dgk-remote/rgpu-snap
      [ -d dgk-remote/$name.git ] || git init -q --bare dgk-remote/$name.git
      [ -f dgk-remote/$name/.git ] && rm -f dgk-remote/$name/.git
      [ -d dgk-remote/$name/.git ] ||
          { git -C dgk-remote/$name init -q && git -C dgk-remote/$name remote add origin \$HOME/dgk-remote/$name.git; }"
# The game's copy a checkout of its HEAD (RetroGPU's tools/dev mounts a caller's repository by git; the games' build
# IDs are git describe's), its uncommitted changes laid on top (so the ID says -dirty, as here).
GIT_SSH_COMMAND="ssh -o BatchMode=yes -o ConnectTimeout=20 -o ServerAliveInterval=30 -o ServerAliveCountMax=4" \
    timeout "${REMOTE_SSH_TIMEOUT:-120}" git -C "$game" push -q --force "$host:dgk-remote/$name.git" \
    "HEAD:refs/heads/remote"
ssh_ "git -C dgk-remote/$name fetch -q origin remote && git -C dgk-remote/$name checkout -q -f --detach FETCH_HEAD"
tree "$game" "dgk-remote/$name"
tree "$dgk" "$deps/dgk"
if [ $glos = 1 ]; then
    tree "$glosdir" "$deps/glos"
    [ $glos_build = 0 ] || rs -a --delete "$glosdir/build/" "$host:$deps/glos/build/"
fi
st=0
ssh_ "test -e dgk-remote/rgpu-snap/$sha/.ready" || st=$?
[ $st -le 1 ] || { echo "remote: $host stopped answering (ssh: $st)" >&2; exit 1; }
if [ $st = 1 ]; then
    echo "remote: RetroGPU $sha ($(du -sh "$rgpu" | cut -f1)) sent once"
    rs -a --chmod=Du+w,Fu+w "$rgpu/" "$host:dgk-remote/rgpu-snap/$sha.part/"
    ssh_ "mv dgk-remote/rgpu-snap/$sha.part dgk-remote/rgpu-snap/$sha && chmod -R a-w dgk-remote/rgpu-snap/$sha"
fi
# (Read-only there as here: a build that writes into RetroGPU fails in both. Kept: the one sent, one more, any used in
# the last 3 hours (its .used, touched by each run) and any a run holds (its .inuse); the rest pruned. Each is first
# renamed out of use under its lock (.del-*, which ls doesn't list), so a prune killed mid-way (a stalling machine,
# the 120 s limit) never leaves a half-deleted snapshot with its .ready; the next prune finishes what's left.)
ssh_ "cd dgk-remote/rgpu-snap && touch $sha.used &&
      for x in .del-*; do [ -e \"\$x\" ] || continue; chmod -R u+w \"\$x\" 2>/dev/null; rm -rf \"\$x\"; done
      ls -1t | grep -v -e '\\.part\$' -e '\\.used\$' | grep -vx $sha | tail -n +2 | while read -r d; do
          [ -n \"\$(find \"\$d.used\" -mmin -180 2>/dev/null)\" ] && continue
          flock -n -x \"\$d/.inuse\" mv \"\$d\" \".del-\$d\" || continue
          rm -f \"\$d.used\"; chmod -R u+w \".del-\$d\"; rm -rf \".del-\$d\"; done; true" ||
    echo "remote: (the old snapshots' prune there didn't finish; the next run's finishes it)" >&2
envs="RETROGPU=\$HOME/dgk-remote/rgpu-snap/$sha DGK=\$HOME/$deps/dgk"
[ $glos = 0 ] || envs="$envs GLOS=\$HOME/$deps/glos"
for w in "${withs[@]}"; do
    wn=${w%%=*} wp=${w#*=}
    rs -a --delete "$(cd "$wp" && pwd -P)/" "$host:$deps/with/$wn/"
    envs="$envs $wn=\$HOME/$deps/with/$wn"
done
# (Added to and updated, never deleted from: these paths there are shared with GLOS's and RetroGPU's runners, whose
# jobs may be using what this home doesn't have. Lock files never sent: one renamed over another's held lock would
# split it. The keyed emulator never replaced: its key is its build. As RetroGPU's regress-remote.sh, 096fcfb.)
shared=()
for p in "${present[@]}"; do [ "$p" = "$box" ] || shared+=("$p"); done
( cd "$HOME" && rs -aR --no-implied-dirs --exclude __pycache__ --exclude '*.lock' \
      --exclude '/.cache/mga-glide/glos/bin-*' --exclude /.cache/mga-glide/glos/trace \
      "${shared[@]}" "$host:" )
( cd "$HOME" && rs -aR --no-implied-dirs --ignore-existing "$box" "$host:" )

# There: one run at a time (a lock), detached; its log and its exit in the game's out/remote/.
cmd=$(printf '%q ' "$@")
ssh_ "bash -s" <<EOF
set -e
mkdir -p "\$HOME/.cache/mga-glide/86box-remote-$name/bin" "\$HOME/dgk-remote/$name/out/remote"
ln -sfn ../../86box/bin/86Box-$key "\$HOME/.cache/mga-glide/86box-remote-$name/bin/86Box"
ln -sfn ../86box/roms "\$HOME/.cache/mga-glide/86box-remote-$name/roms"
cd "\$HOME/dgk-remote/$name"
rm -f out/remote/done out/remote/log out/remote/pid
cat > out/remote/run.sh <<'RUN'
cd "\$HOME/dgk-remote/$name"
echo \$\$ > out/remote/pid
exec 7>"\$HOME/dgk-remote/$name.busy"; flock -n 7 ||
    { echo "remote: busy: another run of this checkout" > out/remote/log; echo 99 > out/remote/done; exit; }
exec 9<"\$HOME/dgk-remote/rgpu-snap/$sha/.inuse"; flock -s 9      # (the snapshot held while this run lasts)
find out -mindepth 1 -maxdepth 1 ! -name remote -exec rm -rf {} +  # (only this run's out/ comes back)
flock -n "\$HOME/dgk-remote/.lock" true ||
    echo "remote: queued: another remote run holds \$HOME/dgk-remote/.lock" > out/remote/log
flock "\$HOME/dgk-remote/.lock" env $envs BOX86_DIR=\$HOME/.cache/mga-glide/86box-remote-$name \
    MGA_NICE=10 LOOPA_MAX_VMS=8 LOOPA_MIN_FREE_MB=8192 LOOPA_OOM_FIRST=1 MGA_EXTRA_DIR=\$HOME \
    nice -n 10 $cmd >> out/remote/log 2>&1
echo \$? > out/remote/done
RUN
setsid nohup bash out/remote/run.sh > /dev/null 2>&1 < /dev/null &
EOF
echo "remote: running there: $cmd(log: ~/dgk-remote/$name/out/remote/log on $host)"

# Waited on (a dropped connection is asked again), then its out/ brought back.
# (A run gone without its result, killed or the machine restarted, is said, twice seen 30 s apart, not waited on.)
said_queue=0 gone=0 rc= lost_t=
o=dgk-remote/$name/out/remote
while :; do
    st=$(ssh_ "if [ -f $o/done ]; then echo done
               elif p=\$(cat $o/pid 2>/dev/null) && kill -0 \$p 2>/dev/null && grep -q run.sh /proc/\$p/cmdline; then
                   grep -q '^remote: queued' $o/log 2>/dev/null && echo queued || echo running
               else echo gone; fi" 2>/dev/null || echo unreachable)
    case $st in
        done) if rc=$(ssh_ "cat $o/done"); then break; fi; st=unreachable;;
        queued) [ $said_queue = 1 ] || { echo "remote: queued behind another remote run on $host"; said_queue=1; };;
        gone) gone=$((gone + 1))
              [ $gone -lt 2 ] || { echo "remote: the run there ended without a result" >&2; rc=1; break; };;
    esac
    [ "$st" = gone ] || gone=0
    if [ "$st" = unreachable ]; then           # (by the clock: an unreachable poll is the ssh's limit, not 30 s)
        [ -n "$lost_t" ] || lost_t=$(date +%s)
        [ $(( $(date +%s) - lost_t )) -lt $(( ${REMOTE_LOST_MIN:-30} * 60 )) ] ||
            { echo "remote: lost contact with $host for ${REMOTE_LOST_MIN:-30} min; its run may go on there" >&2
              rc=1; break; }
    else
        lost_t=
    fi
    sleep 30
done
dest=$game/out/remote-${host#*@}-$(date +%Y%m%d-%H%M%S)
mkdir -p "$dest"
rs -a "$host:dgk-remote/$name/out/" "$dest/" ||
    { e=$?; echo "remote: the run ended (exit $rc), but out/ wasn't brought back (rsync $e)" >&2; exit "$rc"; }
echo "remote: done in $(( ($(date +%s) - t0) / 60 )) min, exit $rc; out/ in ${dest#$game/}/ (log: remote/log)"
tail -5 "$dest/remote/log" 2>/dev/null | sed 's/^/  /'
exit "$rc"
