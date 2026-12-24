"""Writes the path of an installed model into config.yaml, before the app starts.

Usage: docker-set-model.py <digits_model|arrows_model> <model path> <config file>

Changes only this value: comments, owner and mode stay. config_store does the writing, as for every save of the app:
it also works if the file itself is a bind mount, and an interrupted write is undone at the next start.
Exit code 1 and a message if the file cannot be written; then it is unchanged.
"""

import logging
import re
import sys

sys.path.insert(0, "/app")

from watermeter import config_store  # noqa: E402


def main(key: str, model: str, path: str) -> int:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s: %(message)s")
    value = r"""(?:[ \t]*(?:"[^"\n]*"|'[^'\n]*'|[^\s#"'][^\n]*?))?(?=[ \t]+#|[ \t]*$)"""
    try:
        old = config_store.read_text(path)
        new, found = re.subn(
            rf"^([ \t]*{key}:){value}", lambda match: f'{match[1]} "{model}"', old, flags=re.MULTILINE
        )
        if new != old:
            config_store.write_text(path, new)
    except (OSError, UnicodeDecodeError) as e:
        print(
            f"ERROR: Cannot write the path of the default model into {path}: {e}\n"
            f"       Is the file mounted read-only, or the disk full? The app starts without this model.\n"
            f'       Make the file writable, or set {key}: "{model}" yourself, then restart the container.',
            file=sys.stderr,
        )
        return 1
    if not found:
        print(f"WARNING: {path} has no line with {key}, so the default model is not used", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
