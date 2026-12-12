"""Fast, isolated tests (well under a second): `python3 tests/test_core.py`.
No pytest needed: the plugin folder is itself a package, which pytest's collector trips over."""
import importlib.util
import json
import sys
from pathlib import Path

import tempfile
import time

HERE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("phone_notify", HERE / "__init__.py", submodule_search_locations=[str(HERE)])
pn = importlib.util.module_from_spec(spec)
sys.modules["phone_notify"] = pn
spec.loader.exec_module(pn)
core = pn.core


NOW = int(time.time() * 1000) - 60000


def rec(i, pkg, title, text, flags="0x10", when=NOW):
    return (f"\n    NotificationRecord(0x{i}: pkg={pkg} user=UserHandle{{0}} id={i})\n      flags={flags}\n"
            f"      when={when + i}\n      extras={{\n        android.title=String ({title})\n"
            f"        android.text=String ({text})\n      }}")


DUMP = "  Notification List:" + "".join([
    rec(1, "ua.privatbank.ap24", "Приват24", "12.50UAH 5*67 Продукти: ATB Бал. 1 234.56UAH"),
    rec(2, "org.telegram.messenger", "Настя", "купи хлеб"),
    rec(3, "com.spotify.music", "Song", "Artist", flags="0x62"),       # ONGOING_EVENT|FOREGROUND_SERVICE
    rec(4, "com.android.systemui", "USB", "debugging"),
    rec(5, "com.samsung.android.lool", "Care", "optimised"),
    rec(6, "ua.novaposhtaa", "Посилка", "прибула"),
]) + "\n  Snoozed notifications:"

S = {**core.DEFAULTS, "devices": [{"id": "p", "adb": "x"}], "sources": [
    {"id": "banks", "device": "*", "packages": ["ua.privatbank.ap24"], "parser": "bank_ua"},
    {"id": "all", "device": "*", "packages": ["*"], "keep_days": 60,
     "exclude_packages": ["com.android.systemui", r"com\.samsung\.android\..*"]}]}


class MonkeyPatch:
    def __init__(self):
        self.undo = []

    def setattr(self, obj, name, value):
        self.undo.append((obj, name, getattr(obj, name)))
        setattr(obj, name, value)

    def close(self):
        for obj, name, old in reversed(self.undo):
            setattr(obj, name, old)


def test_wildcard_skips_claimed_excluded_ongoing():
    claimed = core.claimed_packages(S["sources"])
    got = {x["pkg"] for x in core.parse_dumpsys(DUMP, S["sources"][1], claimed)}
    assert got == {"org.telegram.messenger", "ua.novaposhtaa"}
    assert {x["pkg"] for x in core.parse_dumpsys(DUMP, {"ua.privatbank.ap24"})} == {"ua.privatbank.ap24"}


def test_collect_and_unread(store, monkeypatch):
    monkeypatch.setattr(core, "adb_shell", lambda s, d, *a, **k: DUMP)
    res = core.collect(S, store)
    assert res["new"] == {"banks": 1, "all": 2}
    assert core.collect(S, store)["new"] == {"banks": 0, "all": 0}
    peek = core.unread(S, store, "t", mark=False)
    assert peek["returned"] == 3 and not peek["marked_read"]
    first = core.unread(S, store, "t", limit=2)
    assert first["returned"] == 2 and first["left"] == 1
    assert core.unread(S, store, "t")["returned"] == 1
    assert core.unread(S, store, "t")["returned"] == 0
    assert core.unread(S, store, "other")["returned"] == 3
    ops = [i for i in core.unread(S, store, "x", source="banks")["items"]]
    assert ops[0]["operation"]["amount"] == -12.5


def test_ingest_wildcard(store):
    items = [{"package": "com.whatsapp", "title": "A", "text": "hi", "posted_at": NOW},
             {"package": "com.spotify.music", "title": "S", "text": "x", "posted_at": NOW, "ongoing": True},
             {"package": "com.android.systemui", "title": "U", "text": "x", "posted_at": NOW},
             {"package": "ua.privatbank.ap24", "title": "P", "text": "1.00UAH", "posted_at": NOW}]
    assert core.ingest(S, store, "p", items) == {"stored": 2, "dropped": 2}
    setup = core.app_setup(S, "p")
    assert "*" in setup["packages"] and setup["skip_ongoing"] and "com.android.systemui" in setup["exclude_packages"]


def test_tool_json(store, monkeypatch):
    monkeypatch.setattr(pn, "_settings", lambda: S)
    monkeypatch.setattr(pn, "_store", lambda: store)
    assert json.loads(pn.phone_unread({"reader": "t"}))["returned"] == 0


def test_bank_parser():
    from phone_notify.parsers import bank_ua
    assert not bank_ua.self_test()


def test_triage(store, monkeypatch):
    from datetime import datetime
    monkeypatch.setattr(core, "adb_shell", lambda s, d, *a, **k: DUMP)
    s = {**S, "triage": {"enabled": True, "who": "Влада", "quiet_hours": "23-7"}}
    core.collect(s, store)
    asked = []
    noon, night = datetime(2026, 12, 12, 12, tzinfo=core.tz(s)), datetime(2026, 12, 12, 23, 30, tzinfo=core.tz(s))
    assert core.triage(s, store, ask=lambda p: asked.append(p) or "x", now=night) == "" and not asked
    assert core.triage(s, store, ask=lambda p: None, now=noon) == ""          # model down: items kept
    out = core.triage(s, store, ask=lambda p: asked.append(p) or "Telegram: Настя просит купить хлеб\nКод 123456 от банка",
                      now=noon)
    assert "хлеб" in asked[0] and out.splitlines()[0].startswith("Telegram") and "123456" not in out
    assert core.triage(s, store, ask=lambda p: asked.append(p) or "-", now=noon) == "" and len(asked) == 1
    assert core.triage({**S, "triage": {}}, store, ask=lambda p: "x") == ""


def main():
    import inspect
    failed = 0
    for name, fn in sorted(globals().items()):
        if not name.startswith("test_") or not callable(fn):
            continue
        mp, tmp = MonkeyPatch(), tempfile.TemporaryDirectory()
        kw = {"store": core.Store(Path(tmp.name)), "monkeypatch": mp}
        try:
            fn(**{k: kw[k] for k in inspect.signature(fn).parameters})
            print("ok  ", name)
        except Exception as e:
            failed += 1
            print("FAIL", name, repr(e))
        finally:
            mp.close()
            tmp.cleanup()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
