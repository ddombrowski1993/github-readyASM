"""Hosted module availability and signed-in account preferences."""
import json
from uuid import uuid4

from sqlalchemy import text

KEY = "hybrid.modules"
FOLLOW = "Follow-Ups"
DEFERRED = "Deferred Work Orders"
PMT = "PMT Monthly Scheduler"
BET = "BET Scheduler"
MAPS = "Areas & Maps"
ATTENDANCE = "Call-Off & PTO"
ORDERS = "Work Order Analytics"
GPS = "GPS Activity & Store Visits"
MANAGER = "Manager tools"
FORMS = "Forms & Assessments"
TURNOVER = "New Site Turnover Survey"
REPORTS = "Report generation"
PUBLISHED = "Published schedules"
RECONCILE = "Schedule reconciliation"
CARRYOVER = "Carryover & Backlog"
SCENARIOS = "Territory scenarios"
ROUTES = "PMT draft route editing"
DEFAULT_OFF = {FOLLOW, DEFERRED}

# Keys are React destinations. Additional tools share their parent's location.
CATALOG = {
    "Workspace": {
        "dashboard": "Operational overview and drill-downs.",
        "Getting Started": "Optional guidance through authorized setup tasks. Each step also requires its own module.",
        "Undo last change": "Workspace recovery from the latest undo snapshot.",
    },
    "Set Up & Maintain": {
        "Stores": "Store directory, imports and details.",
        "Employees": "Employee directory, teams and profile changes.",
        MAPS: "Geographic assignments, territories and map exports.",
        SCENARIOS: "Plan, compare, publish and roll back assignment scenarios. Live assignments stay available.",
    },
    "Schedule Planning": {
        PMT: "Generate, review and manage monthly PMT routes.",
        ROUTES: "Reverse or customize a generated draft. Automatic planning remains available.",
        "PMT assignment import": "Load a PMT assignment workbook in planning.",
        "PMT schedule import": "Import an existing monthly plan.",
        PUBLISHED: "Saved schedules, history and downloads, including managed PMT run history.",
        RECONCILE: "Review and repair affected PMT stops.",
        CARRYOVER: "Prior PMT work and backlog review.",
        BET: "Plan and manage Brand Enhancement schedules.",
        "Calibration": "Plan and manage Calibration schedules.",
        "View Schedule": "Combined agendas and operational status, including managed BET and Calibration schedule views.",
    },
    "Daily Operations": {
        ATTENDANCE: "Availability, events and attendance reports.",
        "Weather": "Forecast and territory risk review.",
        "Brand Enhancement": "Service completion records and annual progress.",
    },
    "Reports & Analytics": {
        "equipment": "Equipment snapshots, completion and reporting.",
        ORDERS: "Work-order imports, analysis and history.",
        GPS: "Review imported vehicle activity, visits, coverage and schedule evidence.",
        REPORTS: "Report templates, weekly imports and downloads.",
    },
    "Additional Tools": {
        "Site Visits": "Plan visits, record outcomes and review coverage.",
        FORMS: "Build forms, complete assignments and review shared results.",
        TURNOVER: "Inspect new and changeover sites, resume drafts and export completed surveys.",
        "Landscaping": "Vendor areas, corrections and exports.",
        FOLLOW: "Follow-up register, attachments and reports.",
        DEFERRED: "Deferred orders, scheduling, attachments and reports.",
    },
    "Administration": {
        MANAGER: "Management rollups, managed PMT progress and account claims.",
        "Admin controls": "Account administration. Module management stays accessible.",
        "Settings": "Workspace settings, diagnostics and recovery.",
        "My profile": "Profile editing. Account security remains available.",
    },
    "Help": {
        "Help": "Field Planner instructions, including manager guidance.",
    },
}
MODULES = {key for entries in CATALOG.values() for key in entries}
PARENTS = {SCENARIOS: MAPS, ROUTES: PMT, "PMT assignment import": PMT, "PMT schedule import": PMT}
WORK_MODULES = {"PMT": PMT, "Brand Enhancement": BET, "Calibration": "Calibration", FOLLOW: FOLLOW,
                DEFERRED: DEFERRED, "Deferred Work Order": DEFERRED, "Follow-Up": FOLLOW}
REPORT_MODULES = {"Geographic Coverage Report": MAPS, "Workload / Store Assignment": MAPS,
                  "Schedule Completion": "View Schedule", "Follow-Up Report": FOLLOW, "Deferred Work Order Report": DEFERRED,
                  "Weather Impact": "Weather", "Manager Roll-Up": MANAGER}
PATHS = {
    "forms": FORMS,
    "turnover": TURNOVER,
    "turnover-template": TURNOVER,
    "setup": "Getting Started", "profile": "My profile", "dashboard": "dashboard", "undo": "Undo last change",
    "employee-claims": MANAGER, "managed-dashboard": MANAGER,
    "support": "Employees",
    "employee-homes": "Employees", "employee-import": "Employees", "employee-profile": "Employees",
    "employee-register": "Employees", "employee-teams": "Employees", "employees": "Employees",
    "store-import": "Stores", "store-register": "Stores", "stores": "Stores", "map": MAPS,
    "followups": FOLLOW, "deferred": DEFERRED, "visits": "Site Visits", "site-visits": "Site Visits",
    "attendance": ATTENDANCE, "weather": "Weather", "equipment": "equipment", "work-orders": ORDERS,
    "gps": GPS, "reports": REPORTS, "schedule-view": "View Schedule", "schedules": "View Schedule",
    "published-schedules": PUBLISHED, "bet-services": "Brand Enhancement",
    "bet-planning": BET, "bet-published": BET, "calibration-planning": "Calibration",
    "calibration-published": "Calibration", "landscaping": "Landscaping", "admin": "Admin controls",
    "settings": "Settings", "pmt-planning": PMT, "pmt-manage": PMT, "pmt-runs": PMT,
    "pmt-assignment-import": "PMT assignment import", "pmt-schedule-import": "PMT schedule import",
    "pmt-history": PUBLISHED, "pmt-reconciliation": RECONCILE, "pmt-carryover": CARRYOVER,
}


def required(path, params):
    parts = path.removeprefix("/api/").strip("/").split("/")
    if parts[0] == "workspaces":
        parts = parts[2:]
    if not parts:
        return set()
    if parts[0] in {"operations", "directory"} and len(parts) > 1:
        parts = parts[1:]
    root = parts[0]
    service = PATHS.get(root, PATHS.get(root.removeprefix("managed-")))
    if root == "stores" and parts[1:] == ["coordinates"]:
        return set()  # Shared with employee home lookup.
    modules = {service, PARENTS.get(service)}
    if root == "managed-turnover":
        modules.add(MANAGER)
    if root == "turnover-template":
        modules.add("Admin controls")
    if root == "turnover" and "lookup" in params:
        modules.add("Stores")
    if root == "weather" and params.get("view") == "snow":
        modules.add("Stores")
    if root == "gps" and parts[-1] in {"addresses", "lookup", "approve", "chains"}:
        modules.add("Stores")
    if ((root == "bet-published" and params.get("export") == "deferred")
            or (root == "bet-planning" and parts[1:2] == ["area"] and params.get("nearby") == "1")):
        modules.add(DEFERRED)
    if root == "pmt-carryover" and "equipment" in parts:
        modules.update({"equipment", PUBLISHED})
        if parts[-1] == "revision":
            modules.update({RECONCILE, PMT})
    if root == "pmt-reconciliation" and parts[-1] == "departure":
        modules.update({"equipment", PUBLISHED})
    if root == "published-schedules" and parts[-1] == "progress":
        modules.add("equipment")
    if root == "managed-pmt-runs":
        modules.add(PUBLISHED)
    if root == "map" and parts[1:2] == ["scenarios"]:
        modules.add(SCENARIOS)
    if root == "pmt-planning" and parts[1:2] in (["save-route"], ["discard-route"]):
        modules.add(ROUTES)
    if root in {"dashboard", "managed-dashboard"} and len(parts) > 1:
        # Recorded travel comes entirely from the latest work order upload.
        # Readiness can serve the weekly report independently of PMT planning.
        pmt = ORDERS if root == "dashboard" and "travel" in params else PMT
        modules.add({"equipment": "equipment", "pmt": pmt,
                     "open_followups": FOLLOW, "followups": FOLLOW, "deferred_available": DEFERRED,
                     "active_stores": "Stores", "active_employees": "Employees",
                     "active_off_today": ATTENDANCE}.get(parts[-1]))
        if parts[-1] in {"active_runs", "pmts_missing_home", "pmt_stores_missing_coordinates", "unscheduled_pmt_stores"}:
            modules.add(PMT)
        if parts[-1] in {"scheduled_today", "completed_week", "needs_rescheduled", "stop-removal"}:
            modules.add("View Schedule")
        if parts[1] == "details":
            default = {"today": "stops", "health": "weekend", "progress": "deferred", "followups": "open"}
            modules.add(DASHBOARD_TABLES.get(params.get("table", default.get(parts[-1]))))
    if root == "pmt-planning" and len(parts) > 1 and (parts[1].startswith("rotation") or parts[1] in {"priority", "apply-priority"}):
        modules.add(CARRYOVER)
    if root == "stores" and parts[1:2] == ["territory"]:
        modules.add(MAPS)
    if root == "stores" and "related" in parts:
        modules.add("View Schedule" if parts[-1] == "schedule" else PATHS.get(parts[-1]))
    return modules - {None}


def read(connection):
    raw = connection.scalar(text("select metadata_value from public.app_metadata where metadata_key=:key"), {"key": KEY})
    saved = json.loads(raw) if raw else {}
    return {key: saved.get(key, key not in DEFAULT_OFF) for key in sorted(MODULES)}


def personal_key(user_id):
    return f"hybrid.modules.user.{int(user_id)}"


def account_choices(connection, user_id):
    """Read both layers in one snapshot. Missing preferences inherit global choices."""
    key = personal_key(user_id)
    rows = dict(connection.execute(text("""
        select metadata_key, metadata_value from public.app_metadata
        where metadata_key in (:global_key, :personal_key)
    """), {"global_key": KEY, "personal_key": key}).all())
    saved = json.loads(rows.get(KEY) or "{}")
    global_choices = {name: saved.get(name, name not in DEFAULT_OFF) for name in sorted(MODULES)}
    hidden = set(json.loads(rows.get(key) or "[]")) & MODULES
    return global_choices, hidden


def effective(global_choices, hidden):
    choices = {name: enabled and name not in hidden for name, enabled in global_choices.items()}
    for child, parent in PARENTS.items():
        choices[child] = choices[child] and choices[parent]
    return choices


def personal_controls(connection, actor, data=None):
    user_id = actor["id"]
    role = actor["account_role"]
    permitted = MODULES.copy()
    if role != "Admin":
        permitted -= {"Settings", "Admin controls"}
    if role not in {"Admin", "Manager"}:
        permitted.discard(MANAGER)
    if data is not None:
        connection.execute(text("select pg_advisory_xact_lock(hashtext(:key))"), {"key": personal_key(user_id)})
    global_choices, hidden = account_choices(connection, user_id)
    if data is not None:
        key = data.get("module")
        if set(data) != {"module", "enabled", "previous"} or not isinstance(data["enabled"], bool):
            raise ValueError("Choose a module for your signed-in account.")
        if data["previous"] != sorted(hidden & permitted):
            raise ValueError("Your choices changed. Refresh before making another change.")
        if key == "*" and data["enabled"]:
            hidden -= permitted
        elif not isinstance(key, str) or key not in permitted:
            raise ValueError("This module is unavailable for your role.")
        elif not global_choices[key] or not global_choices.get(PARENTS.get(key), True):
            raise ValueError("An administrator disabled this module or its parent. Refresh your settings.")
        elif data["enabled"]:
            hidden.discard(key)
        else:
            hidden.add(key)
        connection.execute(text("""
            insert into public.app_metadata(metadata_key, metadata_value, updated_at)
            values (:key, :value, now())
            on conflict (metadata_key) do update set metadata_value=excluded.metadata_value, updated_at=now()
        """), {"key": personal_key(user_id), "value": json.dumps(sorted(hidden))})
    catalog = {group: {k: v for k, v in entries.items() if k in permitted}
               for group, entries in CATALOG.items()}
    return {"catalog": catalog, "parents": PARENTS, "hidden": sorted(hidden & permitted),
            "locked": sorted(k for k in permitted if not global_choices[k]),
            "choices": effective(global_choices, hidden)}


def history(connection):
    rows = connection.scalars(text("""
        select metadata_value from public.app_metadata where metadata_key like 'hybrid.modules.event.%'
        order by updated_at desc, metadata_key desc limit 200
    """))
    return [json.loads(row) for row in rows]


def change(connection, actor, data):
    connection.execute(text("select pg_advisory_xact_lock(hashtext('hybrid.modules'))"))
    choices = read(connection)
    key = data.get("module")
    if key == "*" and data.get("confirm") is True and data.get("enabled") is True:
        keys = sorted(MODULES)
    elif isinstance(key, str) and key in MODULES and isinstance(data.get("enabled"), bool):
        keys = [key]
    else:
        raise ValueError("Choose a module or confirm enabling all modules.")
    if data.get("previous") != choices:
        raise ValueError("Module choices changed. Refresh and review the current settings.")
    timestamp = connection.scalar(text("select clock_timestamp()")).isoformat()
    for name in keys:
        if choices[name] == data["enabled"]:
            continue
        event = dict(actor=actor["username"], actor_id=actor["id"], module=name,
                     previous=choices[name], enabled=data["enabled"], time=timestamp)
        connection.execute(text("""
            insert into public.app_metadata(metadata_key, metadata_value, updated_at)
            values (:key, :value, now())
        """), {"key": KEY + ".event." + uuid4().hex, "value": json.dumps(event)})
        choices[name] = data["enabled"]
    connection.execute(text("""
        insert into public.app_metadata(metadata_key, metadata_value, updated_at) values (:key, :value, now())
        on conflict (metadata_key) do update set metadata_value=excluded.metadata_value, updated_at=now()
    """), {"key": KEY, "value": json.dumps(choices)})
    return choices


# The hosted legacy guard uses the executing script, never a comparison URL hint.
LEGACY = {
    "app.py": "dashboard",
    "2_Employees.py": "Employees",
    "3_Stores.py": "Stores",
    "4_Map_Center.py": MAPS,
    "5_Scheduler.py": BET,
    "6_Call_Off_PTO.py": ATTENDANCE,
    "7_Follow_Ups.py": FOLLOW,
    "8_Deferred_Work_Orders.py": DEFERRED,
    "9_Reports.py": REPORTS,
    "10_Settings.py": "Settings",
    "11_Site_Visits.py": "Site Visits",
    "12_View_Schedule.py": "View Schedule",
    "13_PMT_Monthly_Scheduler.py": PMT,
    "14_Calibration_Scheduler.py": "Calibration",
    "15_Help_How_It_Works.py": "Help",
    "16_Weather.py": "Weather",
    "17_Admin_Controls.py": "Admin controls",
    "18_My_Profile.py": "My profile",
    "19_PM_Work_Order_Analytics.py": ORDERS,
    "20_Landscaping_Map.py": "Landscaping",
    "21_BET_Service_Tracker.py": "Brand Enhancement",
}


def legacy_enabled(filename, choices, managed=False):
    from pathlib import Path

    key = LEGACY.get(Path(filename).name)
    if key == "dashboard" and managed:
        key = MANAGER
    if key == ORDERS:
        return choices[ORDERS] or choices["equipment"]
    return choices.get(key, False)

DASHBOARD_TABLES = {
    "weekend": BET, "duplicates": "View Schedule", "inactive": "View Schedule", "coordinates": "Stores",
    "unassigned": MAPS, "balance": MAPS, "stops": "View Schedule", "week": "View Schedule",
    "deferred_week": DEFERRED, "off": ATTENDANCE, "open": FOLLOW, "overdue": FOLLOW,
    "reschedule": "View Schedule", "deferred": DEFERRED,
}


def metric_module(name):
    if name.startswith(("PMT Carryover", "PMT Backlog", "PMT Stores Not Scheduled", "PMT Overdue Stores")):
        return CARRYOVER
    if name.startswith("Geographic Coverage"):
        return MAPS
    if "Follow-Up" in name:
        return FOLLOW
    if "Deferred" in name:
        return DEFERRED
    if name in {"Employees Off Today", "Active employees off"}:
        return ATTENDANCE
    if name.startswith("PMT"):
        return PMT
    if name.startswith("Brand "):
        return BET
    if name.startswith("Calibration"):
        return "Calibration"
    if name in {"Missing Coordinates", "Unassigned Stores"}:
        return MAPS
    if name in {"Schedule Problems", "Needs Rescheduled", "Duplicate Open Schedule Items",
                "Inactive Stores Scheduled", "Paused Schedules"}:
        return "View Schedule"
    if name in {"Active Employees", "Employees Missing Home Coordinates"}:
        return "Employees"
    if name in {"Active Stores", "Stores By Manager"}:
        return "Stores"
    return None


def filter_rollup(summary, choices):
    for item in [*summary["rows"], summary["totals"] or {}]:
        for key in list(item):
            if not choices.get(metric_module(key), True):
                del item[key]
    for key, module in (("deferred", DEFERRED), ("employees", "Employees"), ("stores", "Stores"),
                        ("missing", MAPS), ("unassigned", MAPS), ("off", ATTENDANCE)):
        if not choices[module]:
            summary["distinct"].pop(key, None)
            summary["unnumbered"].pop(key, None)
    return summary
