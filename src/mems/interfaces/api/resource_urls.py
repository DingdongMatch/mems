"""Relative resource URLs that retain exact memory scope."""

from urllib.parse import urlencode

from mems.domain.identity import MemoryIdentity


def resource_url(path: str, identity: MemoryIdentity) -> str:
    params = [("agent_id", identity.agent_id)]
    for key, value in (("tenant_id", identity.tenant_id), ("user_id", identity.user_id)):
        if value is not None:
            params.append((key, value))
    params.extend(("namespace", value) for value in identity.namespace_segments)
    return f"{path}?{urlencode(params)}"
