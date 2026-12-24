#!/bin/bash
# Usage: docker-set-model.sh <digits_model|arrows_model> <model path> <config file>
#
# Writes the path of a model into the config file and keeps the other lines, the owner and the mode.
# Normally the file is replaced in one step. That is impossible if the file itself is a bind mount: then the content
# is written into the existing file. On an error the file keeps its old content and the exit code is not 0.
set -e
key=$1 model=$2 file=$3

new=$(mktemp)
old=$(mktemp)
trap 'rm -f "$new" "$old"' EXIT
cat "$file" > "$old"
sed "s|${key}:.*|${key}: \"${model}\"|" "$old" > "$new"
if cmp -s "$old" "$new"; then exit 0; fi

if sed -i "s|${key}:.*|${key}: \"${model}\"|" "$file" 2>/dev/null; then exit 0; fi

fail() {
    echo "ERROR: Cannot write $file (disk full or read-only?). $1" >&2
    exit 1
}
old_size=$(stat -c %s "$old")
new_size=$(stat -c %s "$new")
# Get the space for a longer text first, by adding empty lines at the end. If the disk is full, they are removed again.
if [ "$new_size" -gt "$old_size" ]; then
    if ! { head -c $((new_size - old_size)) /dev/zero | tr '\0' '\n' >> "$file"; } 2>/dev/null; then
        truncate -s "$old_size" "$file" 2>/dev/null || true
        fail "It is unchanged."
    fi
fi
# "1<>" overwrites without emptying the file first, so the space it has stays reserved.
if ! { cat "$new" 1<> "$file" && truncate -s "$new_size" "$file"; } 2>/dev/null; then
    if { cat "$old" 1<> "$file" && truncate -s "$old_size" "$file"; } 2>/dev/null; then fail "It is unchanged."; fi
    fail "Check its content."
fi
