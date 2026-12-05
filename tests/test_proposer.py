from types import SimpleNamespace

import pytest

from healer.proposer import AnthropicProposer, ProposalError, build_prompt, extract_diff

DIFF = "--- a/shop.py\n+++ b/shop.py\n@@ -1 +1 @@\n-x = 1\n+x = 2\n"


def test_extracts_fenced_diff():
    reply = f"Here is the fix:\n```diff\n{DIFF}```\nThat should do it."
    assert extract_diff(reply) == DIFF


def test_extracts_bare_diff():
    assert extract_diff("intro\n" + DIFF) == DIFF


def test_rejects_reply_without_a_diff():
    with pytest.raises(ProposalError):
        extract_diff("I cannot help with that.")


def test_prompt_contains_task_evidence_and_files():
    prompt = build_prompt("fix it", "Traceback ...", {"shop.py": "x = 1"}, feedback="tests failed")
    assert "fix it" in prompt and "Traceback" in prompt
    assert "### shop.py" in prompt and "tests failed" in prompt


class FakeClient:
    def __init__(self, text):
        self.text = text
        self.calls = []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=self.text)])


def test_anthropic_proposer_uses_the_client_and_parses_reply():
    client = FakeClient(f"```diff\n{DIFF}```")
    proposer = AnthropicProposer("claude-sonnet-5-5", client=client)
    assert proposer.propose("task", "evidence", {"shop.py": "x = 1"}) == DIFF
    assert client.calls[0]["model"] == "claude-sonnet-5-5"
    assert client.calls[0]["messages"][0]["role"] == "user"
