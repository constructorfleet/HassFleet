"""Verify application data and task identity at the migration acceptance boundary."""

import argparse


def validate_observations(before, stopped_task, old_count, after, expected):
    old_node, old_task, old_payload = before
    new_node, new_task, new_payload = after
    if not old_node or not new_node or old_node == new_node:
        raise ValueError("replacement must run on a different Swarm node")
    if not old_task or not new_task or old_task == new_task:
        raise ValueError("replacement must have a different task identity")
    if stopped_task != old_task or old_count != 0:
        raise ValueError(
            "verify the previous task stopped before starting its successor"
        )
    if not expected or old_payload != expected or new_payload != expected:
        raise ValueError("retained message must match before and after the move")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", nargs=3, required=True)
    parser.add_argument("--stopped-task", required=True)
    parser.add_argument("--old-count", type=int, required=True)
    parser.add_argument("--after", nargs=3, required=True)
    parser.add_argument("--expected", required=True)
    args = parser.parse_args()
    validate_observations(
        args.before, args.stopped_task, args.old_count, args.after, args.expected
    )
