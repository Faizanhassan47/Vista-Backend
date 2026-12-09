"""Response formatting helpers."""


def ok(data=None, message: str = "ok"):
    payload = {"ok": True, "message": message}
    if data is not None:
        payload["data"] = data
    return payload


def fail(message: str, **extra):
    return {"ok": False, "message": message, **extra}
