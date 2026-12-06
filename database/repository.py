"""Data access. EVERY method takes user_id and scopes its query to it."""
from datetime import date, datetime, timedelta
from typing import Optional, Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from database.models import (
    ROLE_ADMIN,
    STATUS_OPEN,
    STATUS_SOLVED,
    STATUSES,
    Conversation,
    LoginEvent,
    Message,
    SolutionReport,
    TokenUsage,
    User,
    utcnow,
)


class Repository:
    def __init__(self, session: Session) -> None:
        self.s = session

    # ---------------- users ----------------
    def create_user(self, full_name: str, email: str, password_hash: str) -> User:
        user = User(full_name=full_name.strip(), email=email.strip().lower(), password_hash=password_hash)
        self.s.add(user)
        self.s.flush()
        return user

    def get_user_by_email(self, email: str) -> Optional[User]:
        return self.s.scalar(select(User).where(User.email == email.strip().lower()))

    def get_user(self, user_id: int) -> Optional[User]:
        return self.s.scalar(select(User).where(User.id == user_id, User.is_active.is_(True)))

    def is_admin(self, user_id: int) -> bool:
        """Always checked against the database, never trusted from session state."""
        role = self.s.scalar(select(User.role).where(User.id == user_id, User.is_active.is_(True)))
        return role == ROLE_ADMIN

    def set_role(self, user_id: int, role: str) -> bool:
        if role not in ("user", ROLE_ADMIN):
            raise ValueError("Invalid role")
        user = self.s.scalar(select(User).where(User.id == user_id))
        if not user:
            return False
        user.role = role
        return True

    def record_login(self, user_id: int) -> None:
        self.s.add(LoginEvent(user_id=user_id))
        self.s.flush()

    def update_user_name(self, user_id: int, full_name: str) -> bool:
        user = self.get_user(user_id)
        if not user:
            return False
        user.full_name = full_name.strip()
        return True

    def update_password_hash(self, user_id: int, password_hash: str) -> bool:
        user = self.get_user(user_id)
        if not user:
            return False
        user.password_hash = password_hash
        return True

    # ---------------- conversations ----------------
    def create_conversation(self, user_id: int, title: str) -> Conversation:
        conv = Conversation(user_id=user_id, title=title[:255])
        self.s.add(conv)
        self.s.flush()
        return conv

    def get_conversation(self, user_id: int, conversation_id: int) -> Optional[Conversation]:
        return self.s.scalar(
            select(Conversation).where(Conversation.id == conversation_id, Conversation.user_id == user_id)
        )

    @staticmethod
    def _conv_filters(user_id, search, date_from: Optional[date], date_to: Optional[date]):
        conds = [Conversation.user_id == user_id]
        if search:
            esc = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            conds.append(Conversation.title.ilike(f"%{esc}%", escape="\\"))
        if date_from:
            conds.append(Conversation.updated_at >= datetime.combine(date_from, datetime.min.time()))
        if date_to:
            conds.append(Conversation.updated_at < datetime.combine(date_to + timedelta(days=1), datetime.min.time()))
        return conds

    def list_conversations(
        self, user_id: int, search: str = "", date_from=None, date_to=None, limit: int = 10, offset: int = 0
    ) -> Sequence[Conversation]:
        stmt = (
            select(Conversation)
            .where(*self._conv_filters(user_id, search, date_from, date_to))
            .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return self.s.scalars(stmt).all()

    def count_conversations(self, user_id: int, search: str = "", date_from=None, date_to=None) -> int:
        stmt = select(func.count(Conversation.id)).where(*self._conv_filters(user_id, search, date_from, date_to))
        return int(self.s.scalar(stmt) or 0)

    def set_conversation_status(self, user_id: int, conversation_id: int, status: str) -> bool:
        if status not in STATUSES:
            raise ValueError("Invalid status")
        conv = self.get_conversation(user_id, conversation_id)
        if not conv:
            return False
        conv.status = status
        return True

    def rename_conversation(self, user_id: int, conversation_id: int, title: str) -> bool:
        conv = self.get_conversation(user_id, conversation_id)
        if not conv:
            return False
        conv.title = title.strip()[:255]
        return True

    def delete_conversation(self, user_id: int, conversation_id: int) -> bool:
        conv = self.get_conversation(user_id, conversation_id)
        if not conv:
            return False
        self.s.delete(conv)
        self.s.flush()
        return True

    # ---------------- messages ----------------
    def add_message(self, user_id: int, conversation_id: int, role: str, content: str) -> Message:
        if role not in ("user", "assistant"):
            raise ValueError("Invalid role")
        conv = self.get_conversation(user_id, conversation_id)
        if conv is None:
            raise PermissionError("Conversation not found")
        msg = Message(conversation_id=conv.id, user_id=user_id, role=role, content=content)
        self.s.add(msg)
        if role == "user" and conv.status != STATUS_OPEN:
            conv.status = STATUS_OPEN  # a follow-up means the earlier verdict no longer stands
        conv.updated_at = utcnow()
        self.s.flush()
        return msg

    def list_messages(self, user_id: int, conversation_id: int) -> Sequence[Message]:
        stmt = (
            select(Message)
            .where(Message.conversation_id == conversation_id, Message.user_id == user_id)
            .order_by(Message.created_at, Message.id)
        )
        return self.s.scalars(stmt).all()

    def get_last_message(self, user_id: int, conversation_id: int) -> Optional[Message]:
        stmt = (
            select(Message)
            .where(Message.conversation_id == conversation_id, Message.user_id == user_id)
            .order_by(Message.id.desc())
            .limit(1)
        )
        return self.s.scalar(stmt)

    def delete_message(self, user_id: int, message_id: int) -> bool:
        msg = self.s.scalar(select(Message).where(Message.id == message_id, Message.user_id == user_id))
        if not msg:
            return False
        self.s.delete(msg)
        self.s.flush()
        return True

    # ---------------- token usage ----------------
    def record_token_usage(
        self, user_id: int, conversation_id: Optional[int], model: str, prompt_tokens: int, completion_tokens: int
    ) -> TokenUsage:
        p, c = max(0, int(prompt_tokens or 0)), max(0, int(completion_tokens or 0))
        row = TokenUsage(
            user_id=user_id,
            conversation_id=conversation_id,
            model=(model or "")[:100],
            prompt_tokens=p,
            completion_tokens=c,
            total_tokens=p + c,
        )
        self.s.add(row)
        self.s.flush()
        return row

    # ---------------- reports ----------------
    def create_report(self, user_id: int, conversation_id: int, title: str, content: str, file_name: str):
        report = SolutionReport(
            user_id=user_id,
            conversation_id=conversation_id,
            report_title=title[:255],
            report_content=content,
            file_name=file_name,
        )
        self.s.add(report)
        self.s.flush()
        return report

    def get_report(self, user_id: int, report_id: int) -> Optional[SolutionReport]:
        return self.s.scalar(
            select(SolutionReport).where(SolutionReport.id == report_id, SolutionReport.user_id == user_id)
        )

    def list_reports(self, user_id: int, limit: int = 10, offset: int = 0) -> Sequence[SolutionReport]:
        stmt = (
            select(SolutionReport)
            .where(SolutionReport.user_id == user_id)
            .order_by(SolutionReport.created_at.desc(), SolutionReport.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return self.s.scalars(stmt).all()

    def count_reports(self, user_id: int) -> int:
        return int(self.s.scalar(select(func.count(SolutionReport.id)).where(SolutionReport.user_id == user_id)) or 0)

    def delete_report(self, user_id: int, report_id: int) -> Optional[str]:
        """Delete the DB row; returns the file name so the caller can remove the file."""
        report = self.get_report(user_id, report_id)
        if not report:
            return None
        file_name = report.file_name
        self.s.delete(report)
        self.s.flush()
        return file_name

    # ---------------- stats ----------------
    def stats(self, user_id: int) -> dict:
        convs = self.count_conversations(user_id)
        msgs = int(self.s.scalar(select(func.count(Message.id)).where(Message.user_id == user_id)) or 0)
        solved = int(
            self.s.scalar(
                select(func.count(Conversation.id)).where(
                    Conversation.user_id == user_id, Conversation.status == STATUS_SOLVED
                )
            )
            or 0
        )
        return {"conversations": convs, "messages": msgs, "solved": solved, "reports": self.count_reports(user_id)}
