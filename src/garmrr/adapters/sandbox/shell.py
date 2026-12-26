"""The command wrapper every sandbox uses. There is no network, so package managers are told not to wait for one."""

HALF = 15000

SCRIPT = r"""export UV_OFFLINE=1 PIP_NO_INDEX=1 npm_config_offline=true
timeout -k 1 "$1" bash -c "$2" 2>&1 | {
  head -c "$3"
  rest=$(mktemp)
  tail -c "$3" > "$rest"
  [ "$(wc -c < "$rest")" -lt "$3" ] || printf '\n[the middle of the output is left out]\n'
  cat "$rest"
  rm -f "$rest"
}
printf '\nexit=%s\n' ${PIPESTATUS[0]}
"""


def bounded(command, seconds):
    return "bash", "-c", SCRIPT, "review", str(seconds), command, str(HALF)
