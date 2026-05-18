"""RAG / retrieval — stub for vector DB integration."""

from typing import Any, Dict, List


class RAGService:
    async def query(self, collection: str, query: str, top_k: int = 5) -> List[Dict[str, Any]]:
        return []
