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
    rec(2, "org.telegram.messenger", "Оля", "купи хлеб"),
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


def test_redact_self_test():
    from phone_notify import redact
    assert redact.self_test() == []


def test_ingest_masks_codes_and_applies_rules(store):
    s = {**S, "rules": [{"packages": ["com.anthropic.aibo"], "bucket": "log", "why": "own assistant"},
                        {"packages": ["org.telegram.messenger"], "title": "^Aidford$", "bucket": "log"},
                        {"packages": [r"com\.ads\..*"], "bucket": "drop"}]}
    items = [{"package": "org.telegram.messenger", "title": "Telegram", "text": "Код входа: 48291", "posted_at": NOW},
             {"package": "org.telegram.messenger", "title": "Aidford", "text": "свет выключат в 15:30", "posted_at": NOW},
             {"package": "com.anthropic.aibo", "title": "Claude", "text": "готово", "posted_at": NOW},
             {"package": "com.ads.spam", "title": "Скидки", "text": "-50%", "posted_at": NOW}]
    assert core.ingest(s, store, "p", items) == {"stored": 3, "dropped": 1}
    data = list(store.read("all").values())
    assert not any("48291" in o["text"] for o in data) and any(o.get("masked") for o in data)
    assert sorted(o.get("bucket", "") for o in data) == ["", "log", "log"]


def test_triage_buckets(store, monkeypatch):
    from datetime import datetime
    s = {**S, "rules": [{"packages": ["com.anthropic.aibo"], "bucket": "log"}],
         "triage": {"enabled": True, "who": "Ивана", "quiet_hours": "23-7"}}
    items = [{"package": "com.whatsapp", "title": "Петя", "text": "оформи заявку до пятницы", "posted_at": NOW},
             {"package": "org.telegram.messenger", "title": "Оля", "text": "ты где?", "posted_at": NOW + 1},
             {"package": "org.telegram.messenger", "title": "Оля", "text": "позвони срочно", "posted_at": NOW + 2},
             {"package": "com.google.android.youtube", "title": "Канал", "text": "новое видео", "posted_at": NOW + 3},
             {"package": "com.anthropic.aibo", "title": "Claude", "text": "готово", "posted_at": NOW + 4}]
    core.ingest(s, store, "p", items)
    noon, night = datetime(2026, 12, 12, 12, tzinfo=core.tz(s)), datetime(2026, 12, 12, 23, 30, tzinfo=core.tz(s))
    asked, cards = [], []
    card = lambda ti, bo, k: cards.append((ti, bo, k)) or True
    assert core.triage(s, store, ask=lambda p: asked.append(p) or "[]", now=night, make_card=card) == "" and not asked
    assert core.triage(s, store, ask=lambda p: None, now=noon, make_card=card) == ""          # model down: kept
    assert core.triage(s, store, ask=lambda p: "что-то не то", now=noon, make_card=card) == ""  # unreadable: kept
    ans = ('Вот: [{"n":0,"b":"inbox","t":"WhatsApp, Петя: оформить заявку до пятницы"},'
           '{"n":1,"b":"now","t":"Telegram, Оля: дважды просит срочно позвонить, код 123456","s":true},'
           '{"n":2,"b":"log","t":""}]')
    out = core.triage(s, store, ask=lambda p: asked.append(p) or ans, now=noon, make_card=card)
    prompt = asked[-1]
    assert "Claude" not in prompt.split("\n\n", 1)[1] and '"count": 2' in prompt   # rule kept it out; Оля grouped
    assert out == "Telegram, Оля: дважды просит срочно позвонить, код •••"
    assert len(cards) == 1 and cards[0][0].startswith("WhatsApp, Петя") and "оформи заявку" in cards[0][1]
    feed = core.feed(s, store, days=3, bucket="now")["items"]
    assert len(feed) == 1 and feed[0]["text"] == "позвони срочно"
    assert len(core.feed(s, store, days=3, bucket="log")["items"]) == 3                  # youtube, aibo, first Оля
    assert core.triage(s, store, ask=lambda p: asked.append(p) or "[]", now=noon, make_card=card) == ""
    assert len(asked) == 1                                                                # nothing new: no model call
    assert core.triage({**S, "triage": {}}, store, ask=lambda p: "x") == ""


def test_triage_rule_added_later(store):
    from datetime import datetime
    s = {**S, "triage": {"enabled": True}}
    core.ingest(s, store, "p", [{"package": "com.openai.chatgpt", "title": "Dot", "text": "готово", "posted_at": NOW}])
    s2 = {**s, "rules": [{"packages": ["com.openai.chatgpt"], "bucket": "log", "why": "свои"}]}
    noon, asked = datetime(2026, 12, 12, 12, tzinfo=core.tz(s)), []
    assert core.triage(s2, store, ask=lambda p: asked.append(p) or "[]", now=noon) == "" and not asked
    assert core.feed(s2, store, days=3, bucket="log")["items"][0]["app"] == "ChatGPT"


def test_triage_sends_only_added_meaning(store):
    from datetime import datetime
    s = {**S, "rules": [{"packages": ["ua.bank"], "bucket": "now"}], "triage": {"enabled": True}}
    core.ingest(s, store, "p", [
        {"package": "com.google.android.gm", "title": "Google", "text": "Подозрительный вход", "posted_at": NOW},
        {"package": "org.telegram.messenger", "title": "Оля", "text": "перезвони", "posted_at": NOW + 1},
        {"package": "ua.bank", "title": "Банк", "text": "Списание 500 грн", "posted_at": NOW + 2}])
    noon = datetime(2026, 12, 12, 12, tzinfo=core.tz(s))
    ans = ('[{"n":0,"b":"now","t":"Gmail: подозрительный вход — проверить аккаунт"},'
           '{"n":1,"b":"now","t":"Telegram, Оля: перезвонить, срок сегодня до 18:00","s":true}]')
    out = core.triage(s, store, ask=lambda p: ans, now=noon)
    assert out == "Telegram, Оля: перезвонить, срок сегодня до 18:00"                    # Gmail only repeats it
    feed = core.feed(s, store, days=3, bucket="now")["items"]
    assert len(feed) == 3                                                                  # all three still marked
    assert core._state(store)["last_counts"]["sent"] == 1
    assert core._parse_answer('[{"n":0,"b":"log","t":"x","s":true}]', 1) == {0: ("log", "x", False)}


def test_triage_alerts_mode_digest_and_money_dedupe(store):
    from datetime import datetime
    d = tempfile.mkdtemp()
    s = {**S, "triage": {"enabled": True, "who": "Ивана", "digest_dir": d}}
    core.ingest(s, store, "p", [
        {"package": "ua.bank", "title": "O.Bank", "text": "Списание 1240 UAH, MAGA", "posted_at": NOW},
        {"package": "com.wallet", "title": "Wallet", "text": "1 240 грн MAGA", "posted_at": NOW + 1},
        {"package": "com.whatsapp", "title": "Петя", "text": "заявку до пятницы", "posted_at": NOW + 2}])
    noon, asked = datetime(2026, 12, 12, 12, tzinfo=core.tz(s)), []
    ans = ('[{"n":0,"b":"now","t":"O.Bank: два списания 1240 UAH подряд в MAGA","s":true},'
           '{"n":1,"b":"now","t":"Wallet: списание 1 240 UAH в MAGA","s":true},'
           '{"n":2,"b":"inbox","t":"WhatsApp, Петя: заявка до пятницы"}]')
    out = core.triage(s, store, ask=lambda p: asked.append(p) or ans, now=noon, make_card=lambda *a: True)
    assert out == "O.Bank: два списания 1240 UAH подряд в MAGA"                          # one purchase, one message
    assert "нештатного" in asked[0] and "Обычные покупки" in asked[0]                     # default prompt: alerts only
    note = (Path(d) / "2026-12-12.md").read_text()
    assert note.startswith("# Уведомления 12.12.2026") and note.count("\n- ") == 3
    assert "сделать · WhatsApp, Петя" in note and "отправлено сообщением" in note
    core.ingest(s, store, "p", [{"package": "x.y", "title": "Y", "text": "z", "posted_at": NOW + 5}])
    off = {**s, "triage": {**s["triage"], "send": "off"}}
    out2 = core.triage(off, store, ask=lambda p: asked.append(p) or '[{"n":0,"b":"now","t":"Y: z","s":true}]',
                       now=noon, make_card=lambda *a: True)
    assert out2 == "" and "s всегда false" in asked[-1]
    assert (Path(d) / "2026-12-12.md").read_text().count("# Уведомления") == 1              # appended, one header
    assert "добавляет смысл" in core.TRIAGE_PROMPT.format(who="x", send_rule=core.SEND_RULES["meaning"])


def test_triage_card_retry(store):
    from datetime import datetime
    s = {**S, "triage": {"enabled": True}}
    core.ingest(s, store, "p", [{"package": "ua.novaposhtaa", "title": "Посилка", "text": "прибула", "posted_at": NOW}])
    noon = datetime(2026, 12, 12, 12, tzinfo=core.tz(s))
    tries = []
    core.triage(s, store, ask=lambda p: '[{"n":0,"b":"inbox","t":"Нова пошта: забрать посылку"}]', now=noon,
                make_card=lambda *a: tries.append(a) and False)
    assert len(tries) == 1 and core._state(store)["inbox_queue"][0]["tries"] == 1
    core.ingest(s, store, "p", [{"package": "x.y", "title": "Y", "text": "z", "posted_at": NOW + 5}])
    core.triage(s, store, ask=lambda p: "[]", now=noon, make_card=lambda *a: tries.append(a) or True)
    assert len(tries) == 2 and core._state(store)["inbox_queue"] == []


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
