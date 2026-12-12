"""phone-notify: Android notifications (and SMS) as a Hermes plugin.

Tools: phone_feed (any configured app), bank_operations (sources parsed with bank_ua). Slash command: /bank.
Phones, apps, SMS senders and parsers live in settings (plugins.entries.phone-notify.settings).
Collection runs from run.py (a no-agent cron job); the tools only read what was collected.
"""
import json
import logging

from . import core

logger = logging.getLogger(__name__)
_CTX = None


def _settings() -> dict:
    s = dict(core.DEFAULTS)
    if _CTX is not None:
        for k, v in core.DEFAULTS.items():
            try:
                val = _CTX.get_config(k, default=v)
            except Exception:
                val = v
            s[k] = v if val is None else val
    return s


def _store() -> core.Store:
    try:
        from plugins.plugin_storage import plugin_data_dir
        return core.Store(plugin_data_dir(core.PLUGIN_ID))
    except Exception:
        return core.Store(core.hermes_home() / "plugin-data" / core.PLUGIN_ID)


def _profile(args):
    return (args.get("person") or "").strip().lower() or None


def phone_feed(args: dict, **kwargs) -> str:
    try:
        return json.dumps(core.feed(_settings(), _store(), args.get("source"), _profile(args), args.get("days") or 7,
                                    args.get("query"), args.get("limit") or 30, args.get("bucket")), ensure_ascii=False)
    except Exception as e:
        logger.exception("phone_feed")
        return json.dumps({"error": f"phone_feed: {e}"}, ensure_ascii=False)


def bank_operations(args: dict, **kwargs) -> str:
    try:
        return json.dumps(core.operations(_settings(), _store(), args.get("bank"), _profile(args), args.get("month"),
                                          args.get("days"), args.get("query"), args.get("limit") or 50),
                          ensure_ascii=False)
    except Exception as e:
        logger.exception("bank_operations")
        return json.dumps({"error": f"bank_operations: {e}"}, ensure_ascii=False)


def phone_unread(args: dict, **kwargs) -> str:
    try:
        return json.dumps(core.unread(_settings(), _store(), args.get("reader") or "default", args.get("source"),
                                      _profile(args), args.get("limit") or 100, not args.get("peek")),
                          ensure_ascii=False)
    except Exception as e:
        logger.exception("phone_unread")
        return json.dumps({"error": f"phone_unread: {e}"}, ensure_ascii=False)


_PERSON = {"type": "string", "description": "Whose phones (a profile from settings, e.g. me). Empty = all."}
PHONE_FEED = {
    "name": "phone_feed",
    "description": ("Notifications collected from the user's Android phone(s): what an app said, when, and how the "
                    "triage filed it (bucket now = told the user at once, inbox = a card on the inbox board, log = kept "
                    "quietly). Use for 'what did the bank / delivery / app write', 'did X notify me', 'what came today'. "
                    "Codes and card numbers are masked before storing, so they cannot be read back."),
    "parameters": {"type": "object", "properties": {
        "source": {"type": "string", "description": "Source id or part of its label from settings. Empty = all."},
        "query": {"type": "string", "description": "Text to look for in the title or body."},
        "days": {"type": "integer", "description": "How many days back (default 7)."},
        "limit": {"type": "integer", "description": "Max items (default 30)."},
        "bucket": {"type": "string", "enum": ["now", "inbox", "log", "new"],
                   "description": "Only items the triage filed so (new = not triaged yet). Empty = all."},
        "person": _PERSON}},
}
PHONE_UNREAD = {
    "name": "phone_unread",
    "description": ("Phone notifications that arrived since this reader last looked, oldest first, and marks them read "
                    "for that reader. For a triage run: go through them, report only what needs the user. 'left' > 0 "
                    "means call again for the rest."),
    "parameters": {"type": "object", "properties": {
        "reader": {"type": "string", "description": "Who reads (each reader has its own cursor), e.g. triage."},
        "source": {"type": "string", "description": "Source id or part of its label. Empty = all."},
        "limit": {"type": "integer", "description": "Max items (default 100)."},
        "peek": {"type": "boolean", "description": "true = do not mark as read."},
        "person": _PERSON}},
}
BANK_OPERATIONS = {
    "name": "bank_operations",
    "description": ("Card operations taken from bank notifications and SMS on the phone: amount (negative = spent), "
                    "currency, merchant, card tail, balance, hold; with totals spent and received per currency. Use for "
                    "'how much did I spend this month', 'what did I pay at Silpo', 'balance on the card'. Only operations "
                    "whose notification reached the phone are here, so say so when totals matter."),
    "parameters": {"type": "object", "properties": {
        "bank": {"type": "string", "description": "Source id or part of its label (e.g. privat, mono). Empty = all banks."},
        "month": {"type": "string", "description": "YYYY-MM. Default: this month (ignored when days is given)."},
        "days": {"type": "integer", "description": "Last N days instead of a month."},
        "query": {"type": "string", "description": "Text to look for in the merchant or the message."},
        "limit": {"type": "integer", "description": "Max operations listed (default 50); totals count all."},
        "person": _PERSON}},
}


def _money(v, cur):
    return core.money(v, cur)


def _slash_bank(raw: str = "") -> str:
    try:
        d = json.loads(bank_operations({"bank": (raw or "").strip() or None, "limit": 10}))
        if d.get("error"):
            return d["error"]
        tot = ", ".join(f"−{t['spent']:,.2f} / +{t['received']:,.2f} {c}".replace(",", " ")
                        for c, t in d["totals"].items())
        lines = [f"{d['period']}: {tot or 'операций нет'}"]
        for o in d["operations"]:
            lines.append(f"{o['date'][5:]} {_money(o['amount'], o['currency'])} {o.get('merchant') or ''}"
                         + (" ⏳" if o.get("hold") else ""))
        return "\n".join(lines)
    except Exception as e:
        return f"/bank: {e}"


def register(ctx):
    global _CTX
    _CTX = ctx
    ctx.register_tool(name="phone_feed", toolset="phone-notify", schema=PHONE_FEED, handler=phone_feed)
    ctx.register_tool(name="phone_unread", toolset="phone-notify", schema=PHONE_UNREAD, handler=phone_unread)
    ctx.register_tool(name="bank_operations", toolset="phone-notify", schema=BANK_OPERATIONS, handler=bank_operations)
    try:
        ctx.register_command("bank", _slash_bank, description="Bank operations this month (no model)")
    except Exception:
        logger.debug("phone-notify: register_command unavailable", exc_info=True)
