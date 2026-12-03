"""Canonical non-secret options for the isolated EMQX acceptance profile."""

import json
import sys

ALLOWED = {
    "EMQX_RETAINER__BACKEND__STORAGE_TYPE": "disc",
    "EMQX_LISTENERS__TCP__DEFAULT__BIND": "0.0.0.0:1883",
    "EMQX_DASHBOARD__PASSWORD_LOGIN": "both",
}


def options_json(values):
    if (
        not isinstance(values, dict)
        or set(values) != {"env_vars"}
        or not isinstance(values["env_vars"], list)
        or len(values["env_vars"]) > len(ALLOWED)
    ):
        raise ValueError("Invalid EMQX profile options")
    validated = {}
    for entry in values["env_vars"]:
        if not isinstance(entry, dict) or set(entry) != {"name", "value"}:
            raise ValueError("Invalid EMQX option entry")
        name, value = entry["name"], entry["value"]
        if (
            not isinstance(name, str)
            or not isinstance(value, str)
            or name in validated
            or ALLOWED.get(name) != value
        ):
            raise ValueError("Unsupported EMQX profile option")
        validated[name] = value
    return {
        "env_vars": [
            {"name": name, "value": value} for name, value in validated.items()
        ]
    }


if __name__ == "__main__":
    try:
        print(json.dumps(options_json(json.load(sys.stdin))))
    except ValueError:
        sys.exit("Invalid EMQX profile options")
