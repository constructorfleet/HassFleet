"""Acceptance assertions for observations at the Swarm and MQTT interfaces."""

import unittest

from verify import validate_observations


class MigrationTest(unittest.TestCase):
    def setUp(self):
        self.before = ("original-node", "original-task", "retained-marker")
        self.after = ("replacement-node", "replacement-task", "retained-marker")

    def test_retained_message_after_confirmed_stop_on_different_node(self):
        validate_observations(
            self.before, "original-task", 0, self.after, "retained-marker"
        )

    def test_same_node_does_not_prove_cross_node_migration(self):
        with self.assertRaisesRegex(ValueError, "different Swarm node"):
            validate_observations(
                self.before,
                "original-task",
                0,
                ("original-node", "replacement-task", "retained-marker"),
                "retained-marker",
            )

    def test_running_old_task_prevents_handoff(self):
        with self.assertRaisesRegex(ValueError, "previous task stopped"):
            validate_observations(
                self.before, "original-task", 1, self.after, "retained-marker"
            )

    def test_wrong_retained_value_fails(self):
        with self.assertRaisesRegex(ValueError, "retained message"):
            validate_observations(
                self.before,
                "original-task",
                0,
                ("replacement-node", "replacement-task", ""),
                "retained-marker",
            )


if __name__ == "__main__":
    unittest.main()
