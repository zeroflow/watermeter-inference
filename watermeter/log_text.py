"""Text from a request in a log message."""


def one_line(text: str) -> str:
    """Escape line breaks and all other characters that are not printable, so nobody can add or hide log lines."""
    return "".join(c if c.isprintable() else c.encode("unicode_escape").decode("ascii") for c in text)
