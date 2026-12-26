"""Сессии пользователей: user_id → {patient, post_id, channel_id}.

Как MemoryStorage в TG-версии: в RAM, рестарт бота = потеря
незавершённых диалогов. Одновременно одна сессия на пользователя.
"""


class SessionStore:
    def __init__(self):
        self._data: dict[str, dict] = {}

    def get(self, user_id: str) -> dict | None:
        return self._data.get(user_id)

    def start(self, user_id: str, channel_id: str, patient=None, post_id: str | None = None) -> dict:
        from oac.program_logic.patient import Patient

        s = {
            "patient": patient if patient is not None else Patient(),
            "channel_id": channel_id,
            "post_id": post_id,
        }
        self._data[user_id] = s
        return s

    def close(self, user_id: str) -> None:
        self._data.pop(user_id, None)
