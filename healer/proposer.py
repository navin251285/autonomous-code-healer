"""Turn evidence into a unified diff. The LLM is behind a tiny interface so tests can fake it."""
import re

SYSTEM_PROMPT = """You are a code repair agent for a running application.
You receive a task, evidence (logs or errors), and the current contents of relevant files.
Reply with exactly one unified diff inside a ```diff fenced block.
Rules:
- Use paths relative to the repository root with a/ and b/ prefixes.
- Make the smallest change that fixes the problem or implements the requirement.
- Never modify tests, test configuration, secrets, or .env files.
- Never add data migrations or change stored data formats.
- Do not add dependencies.
- Keep behaviour unchanged for inputs that already work."""


class ProposalError(RuntimeError):
    pass


def build_prompt(task, evidence, files, feedback=None, tests=None):
    parts = [f"## Task\n{task}", f"## Evidence\n{evidence.strip() or '(none)'}"]
    if feedback:
        parts.append(f"## Previous attempt failed\n{feedback}\nProduce a corrected diff.")
    if tests:
        parts.append("## Tests (read only)\nThese show the expected behaviour. Do not change them. "
                     "Where a test covers the problem, make your fix satisfy it exactly.")
        for path, text in tests.items():
            parts.append(f"### {path} (read only)\n```\n{text}\n```")
    parts.append("## Current files (you may change these)")
    for path, text in files.items():
        parts.append(f"### {path}\n```\n{text}\n```")
    return "\n\n".join(parts)


def normalize_diff(diff):
    """Fix a common model mistake: an empty line inside a hunk is a context line with one space."""
    lines = diff.split("\n")
    while lines and lines[-1].strip() == "":
        lines.pop()  # trailing blank lines are not part of any hunk
    out, in_hunk = [], False
    for line in lines:
        if line.startswith("@@"):
            in_hunk = True
        elif line.startswith(("--- ", "+++ ", "diff --git")):
            in_hunk = False
        elif in_hunk and line == "":
            line = " "
        out.append(line)
    return "\n".join(out) + "\n"


def extract_diff(text):
    m = re.search(r"```diff\n(.*?)```", text, re.S)
    if m:
        diff = m.group(1)
    else:
        idx = text.find("--- a/")
        if idx < 0:
            raise ProposalError("no unified diff found in model reply")
        diff = text[idx:]
    diff = normalize_diff(diff)
    if not diff.endswith("\n"):
        diff += "\n"
    return diff


class AnthropicProposer:
    def __init__(self, model, client=None, api_key=None, max_tokens=8000):
        if client is None:
            import anthropic

            client = anthropic.Anthropic(api_key=api_key)
        self.client = client
        self.model = model
        self.max_tokens = max_tokens

    def propose(self, task, evidence, files, feedback=None, tests=None):
        prompt = build_prompt(task, evidence, files, feedback, tests)
        resp = self.client.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": prompt}],
        )
        usage = getattr(resp, "usage", None)
        self.last_usage = {
            "model": self.model,
            "input_tokens": getattr(usage, "input_tokens", None),
            "output_tokens": getattr(usage, "output_tokens", None),
        }
        text = "".join(getattr(block, "text", "") for block in resp.content)
        return extract_diff(text)
