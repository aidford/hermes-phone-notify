"""raw: keep the notification as it is."""


def parse(title: str, text: str):
    return {"text": f"{title}\n{text}".strip()}
