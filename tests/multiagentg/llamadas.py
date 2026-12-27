"""A call of a stored LLM as it leaves towards its own address."""

from types import SimpleNamespace

from multiagentg.infrastructure.agent_server import request_overlay


def as_it_leaves(fields: dict, body: object = None, **call: object) -> dict:
    """What `carried` makes of a call with these LLM fields, the address left out."""
    llm = SimpleNamespace(model=fields["model"], base_url=fields.get("base_url"))
    arguments = {
        "api_base": llm.base_url,
        "extra_body": body or fields["litellm_extra_body"],
        **call,
    }
    sent = request_overlay.carried(llm, arguments)
    del sent["api_base"]
    return sent
