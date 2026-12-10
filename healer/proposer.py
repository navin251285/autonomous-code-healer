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


def build_prompt(task, evidence, files, feedback=None):
    parts = [f"## Task\n{task}", f"## Evidence\n{evidence.strip() or '(none)'}"]
    if feedback:
        parts.append(f"## Previous attempt failed\n{feedback}\nProduce a corrected diff.")
    parts.append("## Current files")
    for path, text in files.items():
        parts.append(f"### {path}\n```\n{text}\n```")
    return "\n\n".join(parts)


def extract_diff(text):
    m = re.search(r"```diff\n(.*?)```", text, re.S)
    if m:
        diff = m.group(1)
    else:
        idx = text.find("--- a/")
        if idx < 0:
            raise ProposalError("no unified diff found in model reply")
        diff = text[idx:]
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

    def propose(self, task, evidence, files, feedback=None):
        prompt = build_prompt(task, evidence, files, feedback)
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
