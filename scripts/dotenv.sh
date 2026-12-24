# shellcheck shell=bash
# Sourced by debug.sh. Reads single variables from a .env file without running it as shell code, so a password may
# contain $, # and spaces. Quoting follows docker compose: '...' is literal, "..." loses its quotes, and an unquoted
# value ends at " #". Unlike compose, $NAME is never replaced.

# dotenv_get <file> <name>: print the value of the last assignment; status 1 when there is none.
dotenv_get() {
  local line value="" found=1
  while IFS= read -r line || [ -n "$line" ]; do
    line="${line%$'\r'}"
    if [[ "$line" =~ ^[[:space:]]*(export[[:space:]]+)?"$2"[[:space:]]*=[[:space:]]*(.*)$ ]]; then
      value="${BASH_REMATCH[2]}"
      found=0
    fi
  done <"$1"
  [ "$found" -eq 0 ] || return 1
  if [[ "$value" =~ ^\'([^\']*)\' ]] || [[ "$value" =~ ^\"([^\"]*)\" ]]; then
    value="${BASH_REMATCH[1]}"
  else
    value="${value%%[[:space:]]#*}"
    [[ "$value" == "#"* ]] && value=""
    value="${value%"${value##*[![:space:]]}"}"
  fi
  printf '%s\n' "$value"
}

# dotenv_export <file> <name>...: export each variable that the file sets, unless the shell has a value already.
dotenv_export() {
  local file="$1" name value
  shift
  for name in "$@"; do
    if [ -z "${!name:-}" ] && value=$(dotenv_get "$file" "$name"); then
      export "$name=$value"
    fi
  done
}
