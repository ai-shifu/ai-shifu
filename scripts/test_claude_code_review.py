# ruff: noqa: INP001 -- Standalone workflow tests run via unittest discovery.
"""Exercise the Claude review workflow with local GitHub API responses."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

WORKFLOW = (
    Path(__file__).resolve().parents[1] / ".github/workflows/claude-code-review.yml"
)


class ClaudeReviewTests(unittest.TestCase):
    """Check event routing and the gate before the credentialed review job."""

    def setUp(self) -> None:
        self.workflow = yaml.safe_load(WORKFLOW.read_text())
        self.gate = self.workflow["jobs"]["check-token"]
        self.review = self.workflow["jobs"]["review"]

    def test_only_internal_pr_events_and_new_pr_commands_are_eligible(self) -> None:
        events = self.workflow[True]  # PyYAML parses the unquoted on key as True.
        assert set(events) == {"pull_request", "issue_comment"}
        assert events["issue_comment"]["types"] == ["created"]
        assert events["pull_request"]["types"] == [
            "opened",
            "synchronize",
            "ready_for_review",
            "reopened",
            "converted_to_draft",
        ]
        condition = self.gate["if"]
        assert (
            "github.event.pull_request.head.repo.full_name == github.repository"
            in condition
        )
        assert "github.event.pull_request.draft == false" in condition
        assert "github.event.sender.type == 'User'" in condition
        assert "github.event.issue.pull_request" in condition
        assert "github.event.comment.body == '@claude review'" in condition
        assert (
            "github.event.pull_request.number || github.run_id"
            in self.workflow["concurrency"]["group"]
        )

    def test_review_uses_the_base_checkout_and_the_requested_pr(self) -> None:
        checkout, action = self.review["steps"][-2:]
        assert "ref" not in checkout["with"]
        inputs = action["with"]
        assert "allowed_non_write_users" not in inputs
        assert inputs["allow_fork_prs"] == "${{ github.event_name == 'issue_comment' }}"
        assert (
            "github.event.pull_request.number || github.event.issue.number"
            in inputs["prompt"]
        )
        assert "gh pr diff" in inputs["prompt"]
        assert self.review["permissions"]["contents"] == "read"
        assert self.review["if"] == "needs.check-token.outputs.available == 'true'"
        gate, token = self.gate["steps"]
        assert gate["if"] == "github.event_name == 'issue_comment'"
        assert (
            token["if"]
            == "github.event_name == 'pull_request' || steps.fork.outputs.allowed == 'true'"
        )

    def test_retry_cannot_reuse_a_previous_fork_authorization(self) -> None:
        # A retry of only the review job can reuse the original gate outputs.
        guard = self.review["steps"][0]
        assert (
            guard.get("if")
            == "github.event_name == 'issue_comment' && github.run_attempt != '1'"
        )
        assert "exit 1" in guard["run"]
        assert "@claude review" in guard["run"]

    def test_only_maintainers_can_request_an_open_fork_review(self) -> None:
        for role in ("admin", "maintain"):
            assert self.authorize(role) == "allowed=true"
        for role in ("write", "triage", "read", "none"):
            assert not self.authorize(role)
        assert not self.authorize("admin", user_id=999)
        assert not self.authorize("admin", body="@Claude Review")
        assert not self.authorize("admin", body="@claude review and merge")
        assert not self.authorize("admin", state="closed")
        assert not self.authorize("admin", draft=True)
        assert not self.authorize("admin", head={"repo": {"id": 1}})
        assert not self.authorize("admin", head={"repo": None})

    def authorize(
        self,
        role: str,
        *,
        user_id: int = 42,
        body: str = "@claude review",
        **changes: object,
    ) -> str:
        """Run the real shell step without credentials or a network connection."""
        pr = {
            "state": "open",
            "draft": False,
            "base": {"repo": {"id": 1}},
            "head": {"repo": {"id": 2}},
            **changes,
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            event = root / "event.json"
            event.write_text(
                json.dumps({"comment": {"body": body}, "issue": {"number": 7}})
            )
            output = root / "output"
            output.touch()
            mock = """
            gh() {
              case "$*" in
                "api repos/org/repo/collaborators/actor/permission") echo "$ACCESS" ;;
                "api repos/org/repo/pulls/7") echo "$PR" ;;
                *) exit 1 ;;
              esac
            }
            """
            subprocess.run(
                ["bash", "-euo", "pipefail", "-c", mock + self.gate["steps"][0]["run"]],
                env={
                    "PATH": os.environ["PATH"],
                    "GITHUB_REPOSITORY": "org/repo",
                    "GITHUB_ACTOR": "actor",
                    "GITHUB_ACTOR_ID": "42",
                    "GITHUB_EVENT_PATH": str(event),
                    "GITHUB_OUTPUT": str(output),
                    "ACCESS": json.dumps({"role_name": role, "user": {"id": user_id}}),
                    "PR": json.dumps(pr),
                },
                check=True,
            )
            return output.read_text().strip()
