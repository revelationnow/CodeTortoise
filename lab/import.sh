#!/usr/bin/env bash
# Imports libgit2 into the local p4d: base snapshot, then each first-parent upstream commit as a submitted CL.
set -euo pipefail
LAB=${LAB:?set LAB to the lab directory}
source "$LAB/env.sh"
BASE=36b887915
UP=$LAB/upstream
WS=$LAB/ws
mkdir -p $WS
p4 client -o lab-ws | sed "s#^Root:.*#Root:\t$WS#" | sed '/^View:/,$d' > $LAB/client.spec
printf 'View:\n\t//depot/libgit2/... //lab-ws/...\n' >> $LAB/client.spec
p4 client -i < $LAB/client.spec
keep() { grep -v '^tests/resources/' ; }

# What a changelist says of commit $1: its title, then the messages of the commits it merged (its own when it is no merge),
# which tell why. Without the trailers that hold addresses, but for who reported it, whose address goes.
describe() {
  local to=$1
  if git rev-parse -q --verify "$1^2" >/dev/null; then to=$1^2; fi
  printf '%s (upstream %s)\n\n' "$(git log -1 --format=%s "$1")" "${1:0:9}"
  git log --reverse --no-merges --format='%an: %s%n%n%b' "$1^1..$to" | tr -d '\r' \
    | sed -E -e '/^reported[a-z-]*-by:/I{s/ *[<(]?[^ <>()]+@[^ <>()]+[>)]?//g;/: *$/d}' \
      -e '/^((signed-off|co-authored)-by:|[a-z-]+:.*<[^<> ]+@[^<> ]+>|cc:.*@)/Id' | cat -s
}
# The form of a new changelist that says what file $1 holds. A tab before each line keeps it from being read as a field.
form() {
  p4 change -o | TEXT=$1 awk '
    /^Description:/ { print; while ((getline row < ENVIRON["TEXT"]) > 0) print "\t" row; print ""; skip = 1; next }
    /^[^\t]/ { skip = 0 }
    !skip { print }'
}

# base snapshot
(cd $UP && git archive $BASE) | tar -x -C $WS --exclude='tests/resources'
cd $WS
find . -type f | sed 's#^\./##' | p4 -x - add >/dev/null
p4 submit -d "libgit2 import at upstream $BASE" | tail -1

echo -e "cl\tsha\tsubject" > $LAB/cls.tsv
for C in $(cd $UP && git rev-list --first-parent --reverse $BASE..main | head -25); do
  cd $UP
  subject=$(git log -1 --format=%s $C)
  changes=$(git diff --no-renames --name-status $C^1 $C | awk '{print $1"\t"$2}' | grep -v $'\ttests/resources/' || true)
  [ -z "$changes" ] && continue
  cd $WS
  while IFS=$'\t' read -r st path; do
    case $st in
      M) p4 edit "$path" >/dev/null; (cd $UP && git show "$C:$path") > "$path" ;;
      A) mkdir -p "$(dirname "$path")"; (cd $UP && git show "$C:$path") > "$path"; p4 add "$path" >/dev/null ;;
      D) p4 delete "$path" >/dev/null ;;
    esac
  done <<< "$changes"
  (cd $UP && describe $C) > $LAB/description.txt
  cl=$(form $LAB/description.txt | p4 submit -i | grep -oE 'Change [0-9]+ submitted' | grep -oE '[0-9]+')
  echo -e "$cl\t${C:0:9}\t$subject" >> $LAB/cls.tsv
done
p4 changes -m 3 //depot/...
