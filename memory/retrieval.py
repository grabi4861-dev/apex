"""Context retrieval and conversation summarization for APEX memory."""

from __future__ import annotations

from core.ai_provider import AIProvider, ProviderMessage
from memory.conversations import ConversationStore
from memory.preferences import PersonalMemoryStore


class MemoryRetriever:
    """Retrieves relevant conversation context and generates concise summaries."""

    def __init__(
        self,
        conversations: ConversationStore,
        preferences: PersonalMemoryStore,
    ) -> None:
        self.conversations = conversations
        self.preferences = preferences

    def search_context(self, query: str, limit: int = 5) -> dict[str, object]:
        convs = self.conversations.list_conversations(search_query=query, limit=limit)
        prefs = [
            {"key": p.key, "value": p.value, "category": p.category}
            for p in self.preferences.list_memories()
            if not query or query.lower() in p.key.lower() or query.lower() in p.value.lower()
        ]
        return {
            "matching_conversations": [
                {"id": c.id, "title": c.title, "summary": c.summary, "updated_at": c.updated_at}
                for c in convs
            ],
            "matching_personal_memory": prefs,
        }

    def summarize_conversation(self, conversation_id: int, provider: AIProvider) -> str:
        msgs = self.conversations.get_messages(conversation_id, limit=60)
        if not msgs:
            return ""
        transcript = "\n".join(f"{m.role.upper()}: {m.content[:400]}" for m in msgs)
        resp = provider.generate(
            system_prompt="Summarize the conversation concisely in 2-3 bullet points.",
            messages=[ProviderMessage(role="user", text=transcript)],
            temperature=0.2,
        )
        summary = resp.text.strip()
        if summary and not resp.error:
            self.conversations.update_summary(conversation_id, summary)
        return summary
