"""License client — talks to the admin's online License server.

The tool is locked until the user pastes a valid access code. The code is bound to THIS computer on first use and is
re-checked with the server; if the admin disables it, the tool locks on the next check. All trust lives on the server —
this file keeps no secret and can't unlock itself, it only relays what the server says.

Turned on by server/license_config.json:
    {"serverUrl": "https://your-license-server", "required": true, "graceDays": 3}
Empty serverUrl → licensing is OFF (the tool runs open, e.g. while you build/test).
"""
from __future__ import annotations

import hashlib
import json
import platform
import time
import urllib.request
import uuid
from pathlib import Path

import store

CONFIG_PATH = Path(__file__).parent / "license_config.json"
STATE_PATH = store.DATA / "license.json"
MACHINE_PATH = store.DATA / "machine.json"
CHECK_EVERY = 6 * 3600                    # re-check with the server at most this often
APP_VERSION = "4.4.0"
_last_eval = {"at": 0, "result": None}


def _config() -> dict:
    try:
        c = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        c = {}
    c.setdefault("serverUrl", "")
    c.setdefault("required", True)
    c.setdefault("graceDays", 3)
    c["serverUrl"] = (c.get("serverUrl") or "").strip().rstrip("/")
    return c


def enabled() -> bool:
    c = _config()
    return bool(c["serverUrl"]) and bool(c.get("required", True))


def machine_id() -> str:
    try:
        return json.loads(MACHINE_PATH.read_text(encoding="utf-8"))["id"]
    except Exception:
        raw = f"{uuid.getnode()}|{platform.node()}|{platform.system()}|{platform.machine()}"
        mid = hashlib.sha256(raw.encode()).hexdigest()[:32]
        try:
            MACHINE_PATH.write_text(json.dumps({"id": mid, "name": platform.node()}), encoding="utf-8")
        except Exception:
            pass
        return mid


def machine_name() -> str:
    return platform.node() or "PC"


def _state() -> dict:
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _write_state(s: dict):
    try:
        STATE_PATH.write_text(json.dumps(s), encoding="utf-8")
    except Exception:
        pass


def _post(path: str, body: dict, timeout=8) -> tuple[int, dict]:
    url = _config()["serverUrl"] + path
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode())
        except Exception:
            return e.code, {"detail": f"Server error {e.code}"}
    except Exception as e:
        return 0, {"_offline": True, "detail": str(e)[:200]}


def activate(code: str) -> dict:
    """User submits a code. Binds this PC and stores the token on success."""
    code = (code or "").strip().upper()
    if not code:
        return {"ok": False, "reason": "Enter your access code."}
    st, body = _post("/api/activate", {"code": code, "machineId": machine_id(), "machineName": machine_name(), "appVersion": APP_VERSION})
    if st == 0:
        return {"ok": False, "reason": "Can't reach the license server. Check your internet connection and try again.", "offline": True}
    if st != 200 or not body.get("ok"):
        return {"ok": False, "reason": body.get("detail") or "That code could not be activated."}
    _write_state({"token": body["token"], "code": code, "expires": body.get("expires"), "label": body.get("label") or "", "lastGood": time.time()})
    _last_eval["at"] = 0
    return {"ok": True, "label": body.get("label") or ""}


def _evaluate(force=False) -> dict:
    c = _config()
    if not enabled():
        return {"enabled": False, "unlocked": True}
    s = _state()
    base = {"enabled": True, "serverUrl": c["serverUrl"], "label": s.get("label") or "", "expires": s.get("expires")}
    if not s.get("token"):
        return {**base, "unlocked": False, "reason": "Enter your access code to start."}
    grace = c.get("graceDays", 3) * 86400
    due = force or (time.time() - s.get("lastGood", 0) > CHECK_EVERY) or (s.get("expires") and time.time() > s["expires"])
    if due:
        st, body = _post("/api/check", {"token": s["token"], "machineId": machine_id(), "appVersion": APP_VERSION})
        if st == 0:                                   # server unreachable → allow a grace window, then lock
            if time.time() - s.get("lastGood", 0) <= grace and (not s.get("expires") or time.time() <= s["expires"]):
                return {**base, "unlocked": True, "offline": True}
            return {**base, "unlocked": False, "reason": "Can't reach the license server to confirm your access. Connect to the internet and reopen."}
        if not body.get("ok"):
            _write_state({})                          # revoked / wrong PC → forget it
            return {**base, "unlocked": False, "reason": body.get("reason") or "Your access was turned off.", "label": "", "expires": None}
        s.update({"token": body.get("token", s["token"]), "expires": body.get("expires"), "label": body.get("label") or "", "lastGood": time.time()})
        _write_state(s)
        return {"enabled": True, "serverUrl": c["serverUrl"], "unlocked": True, "label": s["label"], "expires": s["expires"]}
    return {**base, "unlocked": True}


def status(force=False) -> dict:
    if not enabled():
        return {"enabled": False, "unlocked": True}
    if not force and _last_eval["result"] and time.time() - _last_eval["at"] < 20:
        return _last_eval["result"]
    r = _evaluate(force)
    _last_eval.update(at=time.time(), result=r)
    return r


def unlocked() -> bool:
    return status().get("unlocked", True)


def logout():
    _write_state({})
    _last_eval["at"] = 0
