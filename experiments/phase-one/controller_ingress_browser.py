"""Stage or redact the browser probe with disposable fixture values."""

import json
import re
import sys
from pathlib import Path


def checked_values(origin, credentials):
    listener = re.fullmatch(r"http://127\.0\.0\.1:([1-9][0-9]{0,4})", origin)
    if not listener or int(listener[1]) > 65535:
        raise ValueError("Expected the verified loopback Core listener")
    fields = (
        ("path", "__INGRESS_PATH__", r"/api/hassio_ingress/[A-Za-z0-9_-]{43}/"),
        ("core_password", "__CORE_PASSWORD__", r"[A-Za-z0-9_-]{32}"),
        ("password", "__DASHBOARD_PASSWORD__", r"Hf1![A-Za-z0-9_-]{32}"),
    )
    result = {"__ORIGIN__": origin}
    for key, placeholder, pattern in fields:
        value = credentials.get(key, "")
        if not isinstance(value, str) or not re.fullmatch(pattern, value):
            raise ValueError("Unexpected generated browser fixture value")
        result[placeholder] = value
    return result


def render(template, values):
    for placeholder, value in values.items():
        template = template.replace(placeholder, value)
    return template


if __name__ == "__main__":
    action, browser_file, origin = sys.argv[1:]
    values = checked_values(origin, json.load(sys.stdin))
    source = Path(browser_file).read_text()
    if action == "stage":
        print(render(source, values))
    elif action == "redact":
        for field in (
            "__INGRESS_PATH__",
            "__CORE_PASSWORD__",
            "__DASHBOARD_PASSWORD__",
        ):
            source = source.replace(
                values[field].strip("/").rsplit("/", 1)[-1], "[redacted]"
            )
        print(source, end="")
    else:
        raise ValueError("Unknown browser fixture action")
