"""Where each adapter sends the model's requests, to tell a lost network from an agent's own
error (T158)."""

from spoolhq.services.agents.agent_sdk import AgentSdkRunner
from spoolhq.services.agents.claude_cli import ClaudeCliRunner
from spoolhq.services.agents.codex_cli import CodexCliRunner
from spoolhq.services.agents.runner import AgentRunner

ANTHROPIC = "https://api.anthropic.com"
OPENAI = "https://api.openai.com"
CHATGPT = "https://chatgpt.com"
"""Codex with a ChatGPT login doesn't use the API's address."""


def provider_url(runner: AgentRunner) -> str | None:
    """The model provider's URL for ``runner``; None for one that has none (a fake)."""
    if isinstance(runner, ClaudeCliRunner | AgentSdkRunner):
        return runner.base_url or ANTHROPIC
    if isinstance(runner, CodexCliRunner):
        if runner.endpoint is not None:
            return runner.endpoint.base_url
        if runner.base_url is not None:
            return runner.base_url
        return CHATGPT if runner.detect().auth_method == "chatgpt" else OPENAI
    return None
