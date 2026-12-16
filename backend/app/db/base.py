from __future__ import annotations

from sqlalchemy import Integer
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class OwnedMixin:
    """个人数据归属列。

    user_id 为空表示"全局/管理员所有"：普通账号看不到（被自动作用域过滤），
    超级管理员可见全部。新记录由 before_flush 钩子自动填入当前账号 id。
    """

    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True, default=None)


class SharedMixin:
    """可共享内容归属列（题目 / 词书 / 单词 / 自定义模型）。

    owner_id 为空表示管理员导入的全局内容，所有账号可见；
    非空表示某账号自己导入的私有内容，仅本人可见。
    """

    owner_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True, default=None)
