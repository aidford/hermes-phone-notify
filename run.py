#!/usr/bin/env python3
"""Run phone-notify outside Hermes: for a no-agent Hermes cron job and for checks.

  run.py collect                 poll every phone once, store new items, rewrite monthly notes (prints nothing)
  run.py collect --dry           print what would be stored, store nothing
  run.py triage                  new items -> rules/model -> now: printed (cron delivers stdout), inbox: card, log: kept
  run.py mask-stored             mask codes and card numbers in items stored before 0.4.0 (once)
  run.py show [bank]             this month's operations (like /bank)
  run.py test                    parser self-test
  run.py import-legacy FILE [--source ID]  import an old ops.json once (by app, or all into ID)
Settings come from config.yaml (plugins.entries.phone-notify.settings).
"""
import importlib.util
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("phone_notify", HERE / "__init__.py",
                                              submodule_search_locations=[str(HERE)])
pn = importlib.util.module_from_spec(spec)
sys.modules["phone_notify"] = pn
spec.loader.exec_module(pn)
core = pn.core


def _unwrap(v):
    """Old collectors kept dumpsys values as 'String (text)'; keep the text."""
    import re
    v = str(v or "").strip()
    m = re.match(r"(?:[A-Za-z]*String|null) ?\(", v)
    if m:
        v = v[m.end():]
        if v.endswith(")") and v.count(")") > v.count("("):
            v = v[:-1]
    return v.strip()


def import_legacy(s, store, path, source_id=None):
    """Import an old ops.json once. Items go to --source, or to the source whose packages list the item's app."""
    old = json.loads(Path(path).read_text())
    old = old.get("ops", old) if isinstance(old, dict) else {}
    srcs = core.sources(s)
    if source_id and not any(x["id"] == source_id for x in srcs):
        print(f"no source {source_id!r} in settings", file=sys.stderr)
        return 2
    from datetime import datetime
    zone, per, skipped = core.tz(s), {}, 0
    for o in (old.values() if isinstance(old, dict) else []):
        if not isinstance(o, dict):
            continue
        ms = o.get("ms")
        if not ms and o.get("date"):
            try:
                ms = datetime.fromisoformat(str(o["date"]).replace(" ", "T")).replace(tzinfo=zone).timestamp() * 1000
            except ValueError:
                ms = None
        src = source_id or next((x["id"] for x in srcs if o.get("pkg") in (x.get("packages") or [])), None)
        if not ms or not src:
            skipped += 1
            continue
        sms = str(o.get("src") or o.get("via") or "").lower() == "sms"
        per.setdefault(src, []).append({"pkg": "sms:legacy" if sms else o.get("pkg") or "legacy",
                                        "via": "sms" if sms else "notification", "ms": int(ms),
                                        "title": _unwrap(o.get("title")), "text": _unwrap(o.get("text") or o.get("body"))})
    res = {"notes": []}
    with store.lock():
        for src_id, items in per.items():
            src = next(x for x in srcs if x["id"] == src_id)
            n = core._store_items(s, store, src, items, False, res)
            print(f"{src_id}: imported {n} of {len(items)}")
    print(f"skipped {skipped}; notes rewritten: {len(res['notes'])}")
    return 0


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    s = core.settings_from_file()
    pn._settings = lambda: s
    store = core.Store(core.hermes_home() / "plugin-data" / core.PLUGIN_ID)
    pn._store = lambda: store
    cmd, rest = argv[0], argv[1:]
    if cmd == "collect":
        res = core.collect(s, store, dry="--dry" in rest)
        if "--verbose" in rest or "--dry" in rest:
            print(json.dumps(res, ensure_ascii=False), file=sys.stderr)
        return 0
    if cmd == "triage":
        out = core.triage(s, store)
        if out:
            print(out)
        return 0
    if cmd == "mask-stored":
        n = 0
        with store.lock():
            for src in core.sources(s):
                data, changed = store.read(src["id"]), False
                for o in data.values():
                    t, x, m = core.redact.item(o.get("title") or "", o.get("text") or "")
                    if m:
                        o.update({"title": t, "text": x, "masked": True})
                        changed, n = True, n + 1
                if changed:
                    store.write(src["id"], data)
        print(f"masked {n} item(s)")
        return 0
    if cmd == "show":
        print(pn._slash_bank(" ".join(rest)))
        return 0
    if cmd == "test":
        from phone_notify.parsers import bank_ua
        return 1 if bank_ua.self_test() else 0
    if cmd == "import-legacy" and rest:
        return import_legacy(s, store, rest[0], rest[rest.index("--source") + 1] if "--source" in rest else None)
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
