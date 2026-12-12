"""Routes under /api/plugins/phone-notify/, behind the dashboard's own sign-in.

A phone app (one app per device) forwards the notifications and SMS that settings name:

    GET  /devices/{device_id}/setup           which packages and SMS senders to forward
    POST /devices/{device_id}/notifications   {"items": [{package, title, text, posted_at (ms), sms_from?}]}
    GET  /feed?bucket=now|inbox|log|new&days=&limit=   what came and how the triage filed it

Both routes sit behind the dashboard's sign-in, so a native app's Bearer token is enough. An app
paired through hermes-mobile-app-connector may also send its pairing token in the
X-Hermes-Mobile-Device-Token header; when it does, the token must match that device.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from fastapi import APIRouter, Body, Header, HTTPException, Query
from starlette.concurrency import run_in_threadpool

HERE = Path(__file__).resolve().parents[1]


def _load(name, path, package_dir=None):
    spec = importlib.util.spec_from_file_location(name, path, submodule_search_locations=package_dir)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


_pn = sys.modules.get("phone_notify_dashboard") or _load("phone_notify_dashboard", HERE / "__init__.py", [str(HERE)])
core = _pn.core
router = APIRouter()


def _bridge():
    path = HERE.parent / "hermes-mobile-app-connector" / "device" / "bridge.py"
    if not path.is_file():
        return None
    return sys.modules.get("phone_notify_mobile_bridge") or _load("phone_notify_mobile_bridge", path)


def _check_device(device_id: str, token: str) -> None:
    if not token:
        return  # the dashboard sign-in (cookie or native Bearer) already admitted the caller
    bridge = _bridge()
    if bridge is None:
        return
    if len(token) < 32:
        raise HTTPException(401, "Device pairing token is malformed")
    try:
        store = bridge.open_store(core.hermes_home())
        with store.db() as db:
            store._authorized(db, device_id, token)
    except bridge.DeviceUnauthorized as error:
        raise HTTPException(403, str(error)) from None


def _settings():
    return core.settings_from_file()


def _store():
    return core.Store(core.hermes_home() / "plugin-data" / core.PLUGIN_ID)


@router.get("/devices/{device_id}/setup")
async def setup(device_id: str, x_hermes_mobile_device_token: str = Header(default="")):
    await run_in_threadpool(_check_device, device_id, x_hermes_mobile_device_token)
    return await run_in_threadpool(lambda: core.app_setup(_settings(), device_id))


@router.post("/devices/{device_id}/notifications")
async def notifications(device_id: str, body: dict = Body(...),
                        x_hermes_mobile_device_token: str = Header(default="")):
    await run_in_threadpool(_check_device, device_id, x_hermes_mobile_device_token)
    items = body.get("items") if isinstance(body, dict) else None
    if not isinstance(items, list):
        raise HTTPException(400, "items must be a list")
    return await run_in_threadpool(lambda: core.ingest(_settings(), _store(), device_id, items))


@router.get("/feed")
async def feed(bucket: str = Query(default=""), days: int = Query(default=2, ge=1, le=60),
               limit: int = Query(default=100, ge=1, le=500), query: str = Query(default="")):
    if bucket and bucket not in ("now", "inbox", "log", "new"):
        raise HTTPException(400, "bucket must be now, inbox, log or new")
    out = await run_in_threadpool(lambda: core.feed(_settings(), _store(), None, None, days, query or None, limit,
                                                     bucket or None))
    st = await run_in_threadpool(lambda: core._state(_store()))
    return {**out, "triage": {"last_run": st.get("last_run"), "last_counts": st.get("last_counts") or {},
                              "cards_waiting": len(st.get("inbox_queue") or [])}}
