import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Config:
    mm_url: str            # адрес Mattermost API изнутри docker-сети
    bot_token: str         # personal access token бота
    port: int
    action_url: str        # URL, куда MM постит колбэки кнопок/select'ов
    dialog_url: str        # URL сабмитов модалок
    slash_token: str = ""  # верификационный токен slash-команды (опционально)
    ws_url: str = ""       # WebSocket для приёма сообщений из лички


def from_env() -> Config:
    mm_url = os.environ.get("MM_URL", "http://mattermost:8065")
    base = os.environ.get("MM_BOT_BASE_URL", "http://oa-bot:8000")
    return Config(
        mm_url=mm_url,
        bot_token=os.environ.get("MM_BOT_TOKEN", ""),
        port=int(os.environ.get("PORT", "8000")),
        action_url=os.environ.get("MM_BOT_ACTION_URL", f"{base}/action"),
        dialog_url=os.environ.get("MM_BOT_DIALOG_URL", f"{base}/dialog"),
        slash_token=os.environ.get("MM_SLASH_TOKEN", ""),
        ws_url=os.environ.get("MM_WS_URL", mm_url.replace("http", "ws", 1)
                              + "/api/v4/websocket"),
    )
