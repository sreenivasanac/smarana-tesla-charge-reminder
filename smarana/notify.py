"""Push notifications through ntfy (the free ntfy.sh server by default)."""

import httpx

from .config import NTFY_SERVER


def send(topic: str, title: str, message: str, priority: str = "high") -> None:
    resp = httpx.post(
        f"{NTFY_SERVER}/{topic}",
        content=message.encode(),
        headers={"Title": title, "Priority": priority, "Tags": "electric_plug"},
        timeout=10,
    )
    resp.raise_for_status()
