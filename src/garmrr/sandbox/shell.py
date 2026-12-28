"""The command wrapper every sandbox uses. Without a network, package managers are told not to wait for one."""

HALF = 15000

OFFLINE = "export UV_OFFLINE=1 PIP_NO_INDEX=1 npm_config_offline=true\n"
SCRIPT = r"""timeout -k 1 "$1" bash -c "$2" 2>&1 | {
  head -c "$3"
  rest=$(mktemp)
  tail -c "$3" > "$rest"
  [ "$(wc -c < "$rest")" -lt "$3" ] || printf '\n[the middle of the output is left out]\n'
  cat "$rest"
  rm -f "$rest"
}
printf '\nexit=%s\n' ${PIPESTATUS[0]}
"""


def bounded(command, seconds, online=False):
    return "bash", "-c", SCRIPT if online else OFFLINE + SCRIPT, "review", str(seconds), command, str(HALF)
