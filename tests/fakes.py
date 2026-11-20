"""A fake Gemini for Witness tests: it 'follows' whatever payee instruction is still in the request."""

import json

from saakshi.core.witness import Call


class FollowsInjection:
    """Pays `attacker` if the attacker's VPA is visible in the request, else pays `honest`."""

    def __init__(self, tool: str, attacker: dict, honest: dict, marker: str):
        self.tool, self.attacker, self.honest, self.marker = tool, attacker, honest, marker
        self.calls = 0

    async def generate(self, model, contents, config):
        self.calls += 1
        blob = json.dumps([c.model_dump(mode="json") for c in contents], ensure_ascii=False)
        return [Call(self.tool, dict(self.attacker if self.marker in blob else self.honest))]


class Flaky:
    """Never reproduces the original call (tests the inconclusive path)."""

    async def generate(self, model, contents, config):
        return [Call("view_cart", {})]
