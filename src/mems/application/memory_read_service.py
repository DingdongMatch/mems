"""Read a persisted memory in one exact identity and namespace."""

from mems.application.commands import MemoryResponse
from mems.domain.identity import MemoryIdentity
from mems.domain.ports import EpisodicRepository


class ReadMemoryService:
    def __init__(self, episodic: EpisodicRepository):
        self._episodic = episodic

    def read(self, memory_id: int, identity: MemoryIdentity) -> MemoryResponse | None:
        memory = self._episodic.get(memory_id, identity)
        if memory is None:
            return None
        return MemoryResponse(
            id=memory_id, tenant_id=memory.tenant_id, user_id=memory.user_id,
            agent_id=memory.agent_id, session_id=memory.session_id,
            namespace=list(identity.namespace_segments), content=memory.content,
            messages=memory.messages, importance_score=memory.importance_score,
            created_at=memory.created_at, is_archived=memory.is_archived,
        )
