"""GitHub write approvals: preview contents, default-branch warning, extra approval for workflows. No network."""
import json, os, sys, tempfile, unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("JARVIS_DATA", tempfile.mkdtemp())
os.environ.setdefault("JARVIS_PC_AUDIO", "0")
import agent_integrations  # noqa: E402
import server  # noqa: E402


def fake_github(existing=None, default_branch="main", fail_meta=False):
    def github_action(operation, repository, path="", branch="main", content="", message=""):
        if operation == "get_repo":
            if fail_meta:
                raise RuntimeError("GitHub API 500: boom")
            return {"default_branch": default_branch}
        if operation == "read_file":
            if existing is None:
                raise RuntimeError("GitHub API 404: Not Found")
            return {"content": existing}
        raise AssertionError("unexpected " + operation)
    return github_action


def write_call(path, branch="main"):
    args = {"operation": "write_file", "repository": "owner/repo", "path": path, "branch": branch,
            "content": "a\nc\n", "message": "Update notes"}
    return {"id": "1", "type": "function", "function": {"name": "github_write", "arguments": json.dumps(args)}}


class PreviewTests(unittest.TestCase):
    def test_preview_counts_added_and_removed_lines(self):
        with patch.object(agent_integrations, "github_action", side_effect=fake_github(existing="a\nb\n")):
            info = agent_integrations.github_write_preview("write_file", "owner/repo", "notes.md", "main", "a\nc\n", "m")
        self.assertTrue(info["exists"])
        self.assertEqual((info["added_lines"], info["removed_lines"]), (1, 1))
        self.assertEqual(info["new_bytes"], 4)

    def test_new_file_is_reported_as_new(self):
        with patch.object(agent_integrations, "github_action", side_effect=fake_github(existing=None)):
            info = agent_integrations.github_write_preview("write_file", "owner/repo", "new.md", "main", "x\ny\n", "m")
        self.assertFalse(info["exists"])
        self.assertEqual(info["added_lines"], 2)

    def test_default_branch_is_flagged(self):
        with patch.object(agent_integrations, "github_action", side_effect=fake_github(existing="a\n", default_branch="main")):
            info = agent_integrations.github_write_preview("write_file", "owner/repo", "notes.md", "main", "a\n", "m")
        self.assertTrue(any("default branch" in w for w in info["warnings"]))

    def test_feature_branch_is_not_flagged(self):
        with patch.object(agent_integrations, "github_action", side_effect=fake_github(existing="a\n", default_branch="main")):
            info = agent_integrations.github_write_preview("write_file", "owner/repo", "notes.md", "feature-x", "a\n", "m")
        self.assertEqual(info["warnings"], [])

    def test_preview_failure_is_reported_not_raised(self):
        with patch.object(agent_integrations, "github_action", side_effect=fake_github(existing="a\n", fail_meta=True)):
            info = agent_integrations.github_write_preview("write_file", "owner/repo", "notes.md", "main", "a\n", "m")
        self.assertIn("Could not read repository details", info["preview_error"])


class ApprovalTextTests(unittest.TestCase):
    def test_dialog_shows_repo_branch_path_message_and_warning(self):
        with patch.object(agent_integrations, "github_action", side_effect=fake_github(existing="a\nb\n")):
            text = server.github_write_text({"operation": "write_file", "repository": "owner/repo", "path": "README.md",
                                             "branch": "main", "content": "a\nc\n", "message": "Fix readme"})
        for expected in ("Repository: owner/repo", "Branch: main", "Path: README.md", "Commit message: Fix readme",
                         "WARNING: This is the repository's default branch"):
            self.assertIn(expected, text)


class WorkflowApprovalTests(unittest.TestCase):
    def run_write(self, path, approve_all):
        asked = []

        def confirm(tool, args, emit):
            asked.append(tool["name"])
            return approve_all

        ctx = {"confirm": confirm}
        with patch.object(agent_integrations, "github_action", side_effect=fake_github(existing="a\nb\n")), \
             patch.object(server, "run_github_action", return_value={"ok": True}) as write:
            result = server.exec_tool(write_call(path), ctx, lambda e: None)
        return asked, result, write

    def test_ordinary_file_needs_one_approval(self):
        asked, result, write = self.run_write("docs/notes.md", approve_all=True)
        self.assertEqual(asked, ["github_write"])
        write.assert_called_once()
        self.assertTrue(result["ok"])

    def test_workflow_file_needs_a_second_explicit_approval(self):
        asked, result, write = self.run_write(".github/workflows/ci.yml", approve_all=True)
        self.assertEqual(asked, ["github_write", "github_workflow"])
        write.assert_called_once()

    def test_workflow_change_is_not_committed_if_the_second_approval_is_refused(self):
        seen = []

        def confirm(tool, args, emit):
            seen.append(tool["name"])
            return tool["name"] == "github_write"

        with patch.object(agent_integrations, "github_action", side_effect=fake_github(existing="a\n")), \
             patch.object(server, "run_github_action") as write:
            result = server.exec_tool(write_call(".github/workflows/ci.yml"), {"confirm": confirm}, lambda e: None)
        self.assertEqual(seen, ["github_write", "github_workflow"])
        write.assert_not_called()
        self.assertIn("not approved", result["error"])

    def test_uppercase_workflow_path_is_also_protected(self):
        asked, _, write = self.run_write(".GitHub/Workflows/deploy.yml", approve_all=True)
        self.assertEqual(asked, ["github_write", "github_workflow"])
        write.assert_called_once()


if __name__ == "__main__":
    unittest.main()
