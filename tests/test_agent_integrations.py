"""Offline tests for the new agent tool registration and input validation."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import server
import agent_integrations


class AgentToolTests(unittest.TestCase):
    def test_agent_tools_are_registered(self):
        for name in ("computer_task", "tavily_search", "github_read", "github_write"):
            self.assertIn(name, server.TOOLS)

    def test_mutating_tools_require_approval(self):
        self.assertTrue(server.TOOLS["computer_task"]["confirm"])
        self.assertTrue(server.TOOLS["github_write"]["confirm"])
        self.assertFalse(server.TOOLS["github_read"]["confirm"])
        self.assertFalse(server.TOOLS["tavily_search"]["confirm"])

    def test_github_requires_owner_repo(self):
        with self.assertRaises(ValueError):
            agent_integrations.github_action("get_repo", "not-a-repository")

    def test_github_rejects_unknown_operation(self):
        with self.assertRaises(ValueError):
            agent_integrations.github_action("run_shell", "owner/repo")


if __name__ == "__main__":
    unittest.main()
