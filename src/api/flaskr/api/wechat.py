"""Integrate WeChat APIs and OAuth flows."""

import requests
from flask import Flask

from flaskr.service.config import get_config


class WeChatAPIError(RuntimeError):
    """Report a WeChat transport failure without exposing request secrets."""

    def __init__(self) -> None:
        """Create a stable exception whose text contains no request data."""
        super().__init__("WeChat OAuth request failed")


def get_wechat_access_token(
    app: Flask, code: str, *, credentials: tuple[str, str] | None = None
) -> dict[str, object] | None:
    """Exchange a code with one selected app ID and secret pair."""
    app.logger.info("get_wechat_access_token")
    if credentials is None:
        app_id = get_config("WECHAT_APP_ID", "") or app.config.get("WECHAT_APP_ID", "")
        app_secret = get_config("WECHAT_APP_SECRET", "") or app.config.get(
            "WECHAT_APP_SECRET", ""
        )
    else:
        app_id, app_secret = credentials
    url = f"https://api.weixin.qq.com/sns/oauth2/access_token?appid={app_id}&secret={app_secret}&code={code}&grant_type=authorization_code"
    try:
        response = requests.get(url, timeout=10)
    except requests.RequestException:
        raise WeChatAPIError from None
    if response.status_code == 200:
        app.logger.info("auth_event=wechat_access_token_exchange_succeeded")
        return response.json()
    app.logger.warning(
        "auth_event=wechat_access_token_exchange_rejected status_code=%s",
        response.status_code,
    )
    return None
