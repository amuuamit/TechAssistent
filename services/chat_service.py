"""Conversation orchestration: persistence + AI calls. All operations are user-scoped."""
import re
from datetime import datetime, timedelta
from typing import List, Optional, Tuple

from database.connection import session_scope
from database.repository import Repository
from database.models import Conversation, Message, utcnow
from services.ai_service import AIService, AIServiceError, ChatMessage
from utils.logger import get_logger
from utils.validators import clean_user_text

log = get_logger("chat")


def make_title(text: str, max_len: int = 60) -> str:
    """Concise title without spending an LLM call."""
    first = text.strip().splitlines()[0] if text.strip() else "New conversation"
    first = re.sub(r"^\[[^\]]{1,30}\]\s*", "", first)  # drop "[Category]" prefix
    first = re.sub(r"\s+", " ", first).strip(" .:-")
    if not first:
        return "New conversation"
    if len(first) > max_len:
        first = first[:max_len].rsplit(" ", 1)[0] + "…"
    return first[0].upper() + first[1:]


class ChatService:
    def __init__(self, ai: Optional[AIService] = None) -> None:
        self.ai = ai or AIService()

    # ---- reads ----
    def get_conversation(self, user_id: int, conversation_id: int) -> Optional[Conversation]:
        with session_scope() as s:
            return Repository(s).get_conversation(user_id, conversation_id)

    def list_messages(self, user_id: int, conversation_id: int) -> List[Message]:
        with session_scope() as s:
            return list(Repository(s).list_messages(user_id, conversation_id))

    # ---- writes ----
    def start_conversation(self, user_id: int, first_message: str) -> int:
        text = clean_user_text(first_message)
        if not text:
            raise ValueError("Please describe your problem first.")
        with session_scope() as s:
            repo = Repository(s)
            conv = repo.create_conversation(user_id, make_title(text))
            repo.add_message(user_id, conv.id, "user", text)
            return conv.id

    def add_user_message(self, user_id: int, conversation_id: int, content: str) -> bool:
        """Persist the user's message BEFORE any LLM call. Returns False for ignored duplicates."""
        text = clean_user_text(content)
        if not text:
            return False
        with session_scope() as s:
            repo = Repository(s)
            last = repo.get_last_message(user_id, conversation_id)
            if (
                last is not None
                and last.role == "user"
                and last.content == text
                and utcnow() - last.created_at < timedelta(seconds=10)
            ):
                return False  # Streamlit rerun / double click
            repo.add_message(user_id, conversation_id, "user", text)
            return True

    def rename(self, user_id: int, conversation_id: int, title: str) -> bool:
        title = clean_user_text(title, 255)
        if not title:
            return False
        with session_scope() as s:
            return Repository(s).rename_conversation(user_id, conversation_id, title)

    def delete(self, user_id: int, conversation_id: int) -> bool:
        with session_scope() as s:
            return Repository(s).delete_conversation(user_id, conversation_id)

    # ---- AI ----
    def generate_reply(
        self, user_id: int, conversation_id: int, skill_level: str = "Intermediate", regenerate: bool = False
    ) -> Tuple[bool, str]:
        """Generate and store an assistant reply. The DB session is NOT held during the LLM call."""
        with session_scope() as s:
            repo = Repository(s)
            if repo.get_conversation(user_id, conversation_id) is None:
                return False, "Conversation not found."
            msgs = list(repo.list_messages(user_id, conversation_id))
        old_assistant_id = None
        if regenerate:
            if not msgs or msgs[-1].role != "assistant":
                return False, "Nothing to regenerate."  # also blocks duplicate regenerate clicks
            old_assistant_id = msgs[-1].id
            msgs = msgs[:-1]
        if not msgs or msgs[-1].role != "user":
            return False, "Nothing to answer."
        history = [ChatMessage(role=m.role, content=m.content) for m in msgs]
        try:
            result = self.ai.generate(history, skill_level)
        except AIServiceError as exc:
            return False, exc.user_message
        except Exception:  # noqa: BLE001
            log.exception("Unexpected AI failure")
            return False, "Something went wrong while contacting the AI. Please try again."
        with session_scope() as s:
            repo = Repository(s)
            if old_assistant_id is not None:
                repo.delete_message(user_id, old_assistant_id)
            repo.add_message(user_id, conversation_id, "assistant", result.content)
            # Recorded for every successful call (incl. regenerate) - that is real spend.
            repo.record_token_usage(
                user_id, conversation_id, result.model, result.prompt_tokens, result.completion_tokens
            )
        return True, ""

    def set_status(self, user_id: int, conversation_id: int, status: str) -> bool:
        """Mark a conversation solved / unsolved / open (user-scoped)."""
        with session_scope() as s:
            return Repository(s).set_conversation_status(user_id, conversation_id, status)
