"""多租户自动作用域。

一个账号只能看到自己的个人数据 + 管理员导入的全局内容。实现方式是给 ORM 层
挂两个钩子，而不是改 123 个接口：

- SELECT（含 db.get / 关系懒加载 / 聚合子查询）：自动加归属条件；
- INSERT：自动给新记录盖上当前归属。

语义：
- 个人表 user_id：普通账号只匹配 == 自己（NULL 的历史数据是管理员的，看不到）；
- 共享表 owner_id：NULL=管理员全局内容 + == 自己。
- 超级管理员（current_uid=None）：不加任何过滤，看见全部；新记录保持 NULL（全局）。

所有钩子都放在 request 作用域的 ContextVar 里，天然线程/协程安全。
"""

from __future__ import annotations

import contextvars
from typing import Any

from sqlalchemy import event, or_
from sqlalchemy.orm import Session, with_loader_criteria

# None 表示"管理员 / 系统上下文"：可见全部、写入不带归属。
current_uid: contextvars.ContextVar[int | None] = contextvars.ContextVar(
    "zb_current_uid", default=None
)
current_role: contextvars.ContextVar[str] = contextvars.ContextVar("zb_current_role", default="admin")


def _owned_models() -> list[type]:
    from app.models import (
        AIMessage,
        AIThread,
        AIUsageLog,
        Attachment,
        CodeSubmission,
        Exam,
        ExamQuestion,
        Mistake,
        NodeProgress,
        Note,
        Plan,
        PlanTask,
        PracticeItem,
        PracticeSession,
        ReadingUserProgress,
        ReviewItem,
        ReviewLog,
        StudySession,
        VocabAiNote,
        VocabMistake,
        VocabProgress,
        VocabReviewLog,
    )

    return [
        AIMessage, AIThread, AIUsageLog, Attachment, CodeSubmission, Exam,
        ExamQuestion, Mistake, NodeProgress, Note, Plan, PlanTask, PracticeItem,
        PracticeSession, ReadingUserProgress, ReviewItem, ReviewLog, StudySession,
        VocabAiNote, VocabMistake, VocabProgress, VocabReviewLog,
    ]


def _shared_models() -> list[type]:
    from app.models import AICustomModel, Question, ReadingArticle, StudyMaterial, VocabBook, VocabWord

    return [AICustomModel, Question, ReadingArticle, StudyMaterial, VocabBook, VocabWord]


_installed = False


def install() -> None:
    """注册 ORM 事件；幂等，多次调用不会重复挂载。"""
    global _installed
    if _installed:
        return
    _installed = True
    owned = _owned_models()
    shared = _shared_models()

    @event.listens_for(Session, "do_orm_execute")
    def _scope_select(exec_state) -> None:  # noqa: ANN001
        if not exec_state.is_select or exec_state.execution_options.get("zb_no_scope"):
            return
        uid = current_uid.get()
        if uid is None:
            return
        # 注意：必须用闭包捕获 uid（lambda cls: ...uid），不能用默认参数 lambda cls, uid=uid。
        # SQLAlchemy 对 lambda 做缓存键分析时只提取闭包变量；默认参数会被当成常量固化，
        # 导致第二个账号复用第一个账号编译好的语句（看到别人的数据）。
        for model in owned:
            exec_state.statement = exec_state.statement.options(
                with_loader_criteria(
                    model,
                    lambda cls: cls.user_id == uid,
                    include_aliases=True,
                )
            )
        for model in shared:
            exec_state.statement = exec_state.statement.options(
                with_loader_criteria(
                    model,
                    lambda cls: or_(cls.owner_id.is_(None), cls.owner_id == uid),
                    include_aliases=True,
                )
            )

    @event.listens_for(Session, "before_flush")
    def _stamp(session: Session, _ctx, instances) -> None:  # noqa: ANN001
        uid = current_uid.get()
        if uid is None:
            return
        for obj in session.new:
            if isinstance(obj, tuple(owned)) and getattr(obj, "user_id", None) is None:
                setattr(obj, "user_id", uid)
            elif isinstance(obj, tuple(shared)) and getattr(obj, "owner_id", None) is None:
                setattr(obj, "owner_id", uid)


def as_admin() -> Any:
    """系统/管理员上下文，内部任务（迁移、统计、清理）用。"""
    class _Ctx:
        def __enter__(self):
            self.t1 = current_uid.set(None)
            self.t2 = current_role.set("admin")
            return self

        def __exit__(self, *args):
            current_uid.reset(self.t1)
            current_role.reset(self.t2)
            return False

    return _Ctx()


def as_user(uid: int, role: str = "user") -> Any:
    class _Ctx:
        def __enter__(self):
            self.t1 = current_uid.set(None if role == "admin" else uid)
            self.t2 = current_role.set(role)
            return self

        def __exit__(self, *args):
            current_uid.reset(self.t1)
            current_role.reset(self.t2)
            return False

    return _Ctx()


# ---------------- 写权限守卫 ----------------

from fastapi import HTTPException


def require_admin() -> None:
    """要求超级管理员；普通账号改全局内容时调用。"""
    if current_uid.get() is not None:
        raise HTTPException(403, "该项由管理员统一设置，普通账号无权修改")


def require_owner(obj, attr: str = "user_id") -> None:
    """要求对象是当前账号自己的记录（NULL=全局/管理员，普通账号不能改）。"""
    uid = current_uid.get()
    if uid is None:
        return
    if getattr(obj, attr, None) != uid:
        raise HTTPException(403, "无权修改此内容")


def require_shared_owner(obj) -> None:
    """共享内容（题目/词书/单词/模型）：全局的只有管理员能改，私有的只有本人能改。"""
    uid = current_uid.get()
    if uid is None:
        return  # 管理员
    owner = getattr(obj, "owner_id", None)
    if owner is not None and owner != uid:
        raise HTTPException(403, "无权修改他人内容")
    if owner is None:
        raise HTTPException(403, "这是管理员共享的内容，普通账号不能修改或删除")


def require_can_use_shared(obj) -> None:
    """使用（非修改）共享内容：管理员全局的可被所有账号用；私有的只有本人可用。"""
    uid = current_uid.get()
    if uid is None:
        return
    owner = getattr(obj, "owner_id", None)
    if owner is not None and owner != uid:
        raise HTTPException(403, "无权使用他人的私有内容")
