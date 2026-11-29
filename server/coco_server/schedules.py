"""Schedules: storage, and the scheduler thread that starts runs when they are due."""
from __future__ import annotations

import datetime as dt
import logging
import threading
from typing import Any

from . import cron, store
from .db import Database, dumps, loads, new_id, now_iso
from .errors import ApiError, not_found

log = logging.getLogger("coco.scheduler")

OVERLAP = ("skip", "allow")      # a run is due while the previous one from this schedule is still active
MISFIRE = ("run_once", "skip")   # a run was missed (engine stopped or busy)
UTC = dt.timezone.utc


def iso(t: dt.datetime | None) -> str | None:
    if t is None:
        return None
    return t.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_iso(s: str | None) -> dt.datetime | None:
    if not s:
        return None
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def utcnow() -> dt.datetime:
    return dt.datetime.now(UTC)


# ---------------------------------------------------------------- storage
SELECT = ("SELECT s.*, w.name AS workflow_name, e.name AS env_name, r.status AS last_run_status "
          "FROM schedule s JOIN workflow w ON w.id = s.workflow_id "
          "LEFT JOIN environment e ON e.id = s.env_id "
          "LEFT JOIN run r ON r.id = s.last_run_id")


def _out(r: dict[str, Any]) -> dict[str, Any]:
    env_id = r["env_id"]
    try:
        summary = cron.describe(r["cron"])
    except cron.TriggerError as e:
        summary = f"invalid trigger: {e}"
    return {
        "id": r["id"],
        "name": r["name"],
        "description": r.get("description") or "",
        "workflow_id": r["workflow_id"],
        "workflow": r["workflow_name"],
        "flow": r["flow_name"],
        "trigger": r["cron"],
        "summary": summary,
        "timezone": r["timezone"],
        "input": loads(r["input"]) or {},
        # null: the default environment; "": no environment; otherwise its name (or id if it was deleted)
        "env": None if env_id is None else "" if env_id == "" else (r.get("env_name") or env_id),
        "env_missing": bool(env_id) and not r.get("env_name"),
        "enabled": bool(r["enabled"]),
        "overlap": r["overlap"],
        "misfire": r["misfire"],
        "next_run_at": r["next_run_at"],
        "last_run_at": r["last_run_at"],
        "last_run_id": r["last_run_id"],
        "last_run_status": r.get("last_run_status"),
        "last_message": r.get("last_message"),
        "created_at": r["created_at"],
        "updated_at": r["updated_at"],
    }


def list_schedules(db: Database, workflow: str | None = None) -> list[dict[str, Any]]:
    if workflow:
        w = store.get_workflow_row(db, workflow)
        rows = db.all(SELECT + " WHERE s.workflow_id = ? ORDER BY s.name COLLATE NOCASE", (w["id"],))
    else:
        rows = db.all(SELECT + " ORDER BY s.name COLLATE NOCASE")
    return [_out(r) for r in rows]


def get_row(db: Database, ident: str) -> dict[str, Any]:
    r = db.one(SELECT + " WHERE s.id = ?", (ident,)) or db.one(SELECT + " WHERE s.name = ?", (ident,))
    if not r:
        raise not_found("schedule", ident)
    return r


def get_schedule(db: Database, ident: str) -> dict[str, Any]:
    return _out(get_row(db, ident))


def _bad(msg: str, code: str = "invalid_schedule") -> ApiError:
    return ApiError(422, code, msg)


def _check_trigger(trigger: str, tz: str) -> cron.Trigger:
    try:
        cron.zone(tz)
        return cron.parse(trigger)
    except cron.TriggerError as e:
        raise _bad(str(e), "invalid_trigger") from None


def _resolve_env(db: Database, env: str | None) -> str | None:
    if env is None or env == "":
        return env
    r = db.one("SELECT id FROM environment WHERE id = ? OR name = ?", (env, env))
    if not r:
        raise ApiError(404, "env_not_found", f"no environment named `{env}`")
    return r["id"]


def _check_flow(db: Database, workflow_id: str, flow: str) -> None:
    w = store.get_workflow_row(db, workflow_id)
    v = db.one("SELECT flows FROM workflow_version WHERE id = ?", (w["current_version_id"],))
    flows = [f["name"] for f in loads(v["flows"])] if v else []
    if flow not in flows:
        raise ApiError(422, "unknown_flow", f"`{w['name']}` has no flow `{flow}`", details={"flows": flows})


def first_run(trigger: cron.Trigger, tz: str, now: dt.datetime, anchor: dt.datetime | None) -> dt.datetime | None:
    return cron.next_run(trigger, tz, now, anchor=anchor if trigger.kind == "every" else None)


def create_schedule(db: Database, data: dict[str, Any], now: dt.datetime | None = None) -> dict[str, Any]:
    now = now or utcnow()
    name = (data.get("name") or "").strip()
    if not name:
        raise _bad("a schedule needs a name", "missing_name")
    if db.one("SELECT id FROM schedule WHERE name = ?", (name,)):
        raise ApiError(409, "duplicate_name", f"a schedule named `{name}` already exists")
    w = store.get_workflow_row(db, data["workflow"])
    flow = data.get("flow") or ""
    _check_flow(db, w["id"], flow)
    tz = data.get("timezone") or cron.local_zone_name()
    trig = _check_trigger(data.get("trigger") or "", tz)
    overlap, misfire = data.get("overlap") or "skip", data.get("misfire") or "run_once"
    if overlap not in OVERLAP:
        raise _bad(f"overlap must be one of {', '.join(OVERLAP)}")
    if misfire not in MISFIRE:
        raise _bad(f"misfire must be one of {', '.join(MISFIRE)}")
    inputs = data.get("input") or {}
    if not isinstance(inputs, dict):
        raise _bad("input must be a JSON object", "invalid_input")
    env_id = _resolve_env(db, data.get("env"))
    enabled = bool(data.get("enabled", True))
    nxt = first_run(trig, tz, now, now) if enabled else None
    if enabled and nxt is None:
        raise _bad("this @once time is in the past", "invalid_trigger")
    sid, ts = new_id("sch"), now_iso()
    with db.tx() as c:
        c.execute("INSERT INTO schedule (id, name, description, workflow_id, flow_name, cron, timezone, input, enabled, "
                  "overlap, misfire, next_run_at, env_id, anchor_at, created_at, updated_at) "
                  "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (sid, name, data.get("description") or "", w["id"], flow, trig.text, tz, dumps(inputs),
                   int(enabled), overlap, misfire, iso(nxt), env_id, iso(now), ts, ts))
    return get_schedule(db, sid)


def update_schedule(db: Database, ident: str, data: dict[str, Any], now: dt.datetime | None = None) -> dict[str, Any]:
    """Change any fields; the next run time is recomputed when the trigger, time zone or enabled flag changes."""
    now = now or utcnow()
    r = get_row(db, ident)
    sets: dict[str, Any] = {}
    if data.get("name") is not None:
        name = data["name"].strip()
        if not name:
            raise _bad("a schedule needs a name", "missing_name")
        if name != r["name"] and db.one("SELECT id FROM schedule WHERE name = ? AND id != ?", (name, r["id"])):
            raise ApiError(409, "duplicate_name", f"a schedule named `{name}` already exists")
        sets["name"] = name
    if data.get("description") is not None:
        sets["description"] = data["description"]
    wf_id = r["workflow_id"]
    if data.get("workflow") is not None:
        wf_id = store.get_workflow_row(db, data["workflow"])["id"]
        sets["workflow_id"] = wf_id
    flow = data.get("flow") if data.get("flow") is not None else r["flow_name"]
    if "workflow_id" in sets or data.get("flow") is not None:
        _check_flow(db, wf_id, flow)
        sets["flow_name"] = flow
    tz = data.get("timezone") or r["timezone"]
    trigger_text = data.get("trigger") if data.get("trigger") is not None else r["cron"]
    timing_changed = trigger_text != r["cron"] or tz != r["timezone"]
    trig = _check_trigger(trigger_text, tz)
    sets["cron"], sets["timezone"] = trig.text, tz
    for key, allowed in (("overlap", OVERLAP), ("misfire", MISFIRE)):
        if data.get(key) is not None:
            if data[key] not in allowed:
                raise _bad(f"{key} must be one of {', '.join(allowed)}")
            sets[key] = data[key]
    if data.get("input") is not None:
        if not isinstance(data["input"], dict):
            raise _bad("input must be a JSON object", "invalid_input")
        sets["input"] = dumps(data["input"])
    if "env" in data:
        sets["env_id"] = _resolve_env(db, data["env"])
    enabled = bool(r["enabled"]) if data.get("enabled") is None else bool(data["enabled"])
    sets["enabled"] = int(enabled)
    if timing_changed or enabled != bool(r["enabled"]) or (enabled and not r["next_run_at"]):
        anchor = now
        sets["anchor_at"] = iso(anchor)
        sets["next_run_at"] = iso(first_run(trig, tz, now, anchor)) if enabled else None
        if enabled and sets["next_run_at"] is None and trig.kind == "once":
            raise _bad("this @once time is in the past", "invalid_trigger")
    sets["updated_at"] = now_iso()
    with db.tx() as c:
        c.execute(f"UPDATE schedule SET {', '.join(f'{k} = ?' for k in sets)} WHERE id = ?",
                  (*sets.values(), r["id"]))
    return get_schedule(db, r["id"])


def delete_schedule(db: Database, ident: str) -> None:
    r = get_row(db, ident)
    with db.tx() as c:
        c.execute("DELETE FROM schedule WHERE id = ?", (r["id"],))


def preview(trigger: str, tz: str | None, count: int = 5, now: dt.datetime | None = None) -> dict[str, Any]:
    """Check a trigger and list its next run times, for the editor."""
    tz = tz or cron.local_zone_name()
    try:
        times = cron.upcoming(trigger, tz, count, after=now or utcnow())
        return {"valid": True, "summary": cron.describe(trigger), "timezone": tz, "next": [iso(t) for t in times]}
    except cron.TriggerError as e:
        return {"valid": False, "error": str(e), "timezone": tz, "next": []}


# ---------------------------------------------------------------- the scheduler
class Scheduler:
    """Checks for due schedules every `tick_s` seconds on its own thread and starts their runs.

    `tick(now)` does one check and can be called directly (tests do).
    """

    def __init__(self, db: Database, runs: Any, tick_s: float = 1.0, grace_s: float = 60.0):
        self.db = db
        self.runs = runs  # RunManager
        self.tick_s = tick_s
        self.grace = dt.timedelta(seconds=grace_s)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def start(self) -> None:
        self.plan_missing()
        self._thread = threading.Thread(target=self._loop, name="coco-scheduler", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout)

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def _loop(self) -> None:
        while not self._stop.wait(self.tick_s):
            try:
                self.tick()
            except Exception:  # keep the scheduler alive whatever happens
                log.exception("scheduler tick failed")

    def plan_missing(self, now: dt.datetime | None = None) -> None:
        """Give enabled schedules without a next run time one (e.g. after an upgrade)."""
        now = now or utcnow()
        for r in self.db.all("SELECT * FROM schedule WHERE enabled = 1 AND next_run_at IS NULL"):
            try:
                trig = cron.parse(r["cron"])
                nxt = first_run(trig, r["timezone"], now, parse_iso(r["anchor_at"]) or now)
            except cron.TriggerError as e:
                self._note(r["id"], f"Not scheduled: {e}")
                continue
            with self.db.tx() as c:
                c.execute("UPDATE schedule SET next_run_at = ? WHERE id = ? AND next_run_at IS NULL", (iso(nxt), r["id"]))

    def tick(self, now: dt.datetime | None = None) -> list[str]:
        """Start every due schedule. Returns the ids of the runs it started."""
        now = now or utcnow()
        started: list[str] = []
        with self._lock:
            due = self.db.all("SELECT * FROM schedule WHERE enabled = 1 AND next_run_at IS NOT NULL "
                              "AND next_run_at <= ? ORDER BY next_run_at", (iso(now),))
            for r in due:
                run_id = self._fire(r, now)
                if run_id:
                    started.append(run_id)
        return started

    def _note(self, sid: str, message: str | None, **cols: Any) -> None:
        sets = {"last_message": message, **cols}
        with self.db.tx() as c:
            c.execute(f"UPDATE schedule SET {', '.join(f'{k} = ?' for k in sets)} WHERE id = ?", (*sets.values(), sid))

    def _fire(self, r: dict[str, Any], now: dt.datetime) -> str | None:
        planned = parse_iso(r["next_run_at"])
        assert planned is not None
        try:
            trig = cron.parse(r["cron"])
            nxt = cron.next_run(trig, r["timezone"], max(now, planned), anchor=planned if trig.kind == "every" else None)
        except cron.TriggerError as e:
            self._note(r["id"], f"Stopped: {e}", next_run_at=None, enabled=0)
            return None
        # claim this occurrence (compare-and-set, so it fires once even if two checks overlap)
        with self.db.tx() as c:
            cur = c.execute("UPDATE schedule SET next_run_at = ?, enabled = ? WHERE id = ? AND next_run_at = ?",
                            (iso(nxt), 0 if (trig.kind == "once") else 1, r["id"], r["next_run_at"]))
            if cur.rowcount == 0:
                return None
        local = planned.astimezone(cron.zone(r["timezone"])).strftime("%Y-%m-%d %H:%M")
        late = now - planned > self.grace
        if late and r["misfire"] == "skip":
            self._note(r["id"], f"Skipped the run planned for {local}: the engine was not running then")
            return None
        if r["overlap"] == "skip" and r["last_run_id"]:
            prev = self.db.one("SELECT status FROM run WHERE id = ?", (r["last_run_id"],))
            if prev and prev["status"] in ("queued", "running"):
                self._note(r["id"], f"Skipped the run planned for {local}: the previous run was still active")
                return None
        env = r["env_id"]  # None = default, "" = none, else id
        try:
            run_id = self.runs.start(r["workflow_id"], r["flow_name"], loads(r["input"]) or {}, trigger="schedule",
                                     schedule_id=r["id"], env=env)
        except ApiError as e:
            self._note(r["id"], f"Could not start the run planned for {local}: {e.message}", last_run_at=now_iso())
            return None
        msg = f"Caught up the missed run planned for {local}" if late else None
        self._note(r["id"], msg, last_run_at=now_iso(), last_run_id=run_id)
        log.info("schedule %s started run %s", r["name"], run_id)
        return run_id

    def run_now(self, ident: str) -> str:
        """Start a schedule's run right away (it keeps its own timing)."""
        r = get_row(self.db, ident)
        run_id = self.runs.start(r["workflow_id"], r["flow_name"], loads(r["input"]) or {}, trigger="manual",
                                 schedule_id=r["id"], env=r["env_id"])
        self._note(r["id"], None, last_run_at=now_iso(), last_run_id=run_id)
        return run_id
