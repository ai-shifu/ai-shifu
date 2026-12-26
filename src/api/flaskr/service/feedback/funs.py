"""Implement business operations for user feedback."""

from flask import Flask
from flaskr.api.doc.feishu import send_notify
from flaskr.dao import db, uow
from flaskr.dao.uow import app_context_scope, unit_of_work
from flaskr.service.common.models import raise_param_error
from flaskr.service.user.repository import load_user_aggregate

from .models import FEEDBACK_MAX_LENGTH, FeedBack


def submit_feedback(app: Flask, user_id: str, feedback: str, mail: str) -> int:
    """Submit feedback."""
    if not isinstance(feedback, str) or len(feedback) > FEEDBACK_MAX_LENGTH:
        raise_param_error("feedback")

    with app_context_scope(app), unit_of_work():
        feedback_item = FeedBack(user_id=user_id, feedback=feedback)
        user = load_user_aggregate(user_id)
        if user:
            title = "有用户提交反馈,注意跟进"
            lines = [
                f"用户ID：{user_id}",  # noqa: RUF001 - intentional fullwidth Chinese punctuation
                f"用户昵称：{user.name}",  # noqa: RUF001 - intentional fullwidth Chinese punctuation
                f"用户手机：{user.mobile}",  # noqa: RUF001 - intentional fullwidth Chinese punctuation
                f"用户反馈：{feedback}",  # noqa: RUF001 - intentional fullwidth Chinese punctuation
            ]
        else:
            title = "有用户提交登录反馈,注意跟进"
            lines = [f"E-mail：{mail}", f"反馈：{feedback}"]  # noqa: RUF001 - intentional fullwidth Chinese punctuation
        db.session.add(feedback_item)
        db.session.flush()
        # Notify operators only once the feedback row is durable.
        uow.on_commit(lambda: send_notify(app, title, lines))
        return feedback_item.id
