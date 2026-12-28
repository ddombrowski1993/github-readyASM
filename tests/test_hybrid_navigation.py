"""Keep the React and Streamlit page names in sync for comparison links."""
from html import unescape
from pathlib import Path
import re
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

from src import utils


def test_legacy_comparison_links_return_to_source(monkeypatch):
    main = (Path(__file__).parents[1] / "prototype/src/main.jsx").read_text()
    routes = main.split("const legacyPaths = {", 1)[1].split("}", 1)[0]
    entries = re.findall(r"(?:'([^']+)'|(\w+)):\s*'(/[^']*)'", routes)
    assert len(entries) >= 24
    links = []

    def render(message, **kwargs):
        links.append(urlsplit(unescape(re.search(r'href="([^"]+)"', message)[1])))

    st = SimpleNamespace(session_state={"effective_user_id": 3, "user_id": 2},
                         sidebar=SimpleNamespace(markdown=render), markdown=render)
    monkeypatch.setattr(utils, "st", st)
    for quoted, bare, path in entries:
        page = quoted or bare
        st.context = SimpleNamespace(url="https://example.test/legacy" + path)
        st.query_params = {"fp_page": page, "fp_workspace": "4"}
        utils.hybrid_return_link()
        if path == "/PM_Work_Order_Analytics":
            utils.hybrid_return_link(analytics_page=page)
        assert len(links) == 1, page
        result = links.pop()
        assert not result.netloc and result.path == "/"
        assert parse_qs(result.query) == {"page": [page], "workspace": ["3"]}, page

    st.context = SimpleNamespace(url="https://example.test/legacy/View_Schedule")
    st.query_params = {"fp_page": "Admin controls"}
    utils.hybrid_return_link()
    assert parse_qs(links.pop().query)["page"] == ["View Schedule"]


def test_directory_comparison_only_allows_authorized_sections(monkeypatch):
    monkeypatch.setenv("FIELD_PLANNER_HYBRID", "true")
    state = {"effective_user_id":3, "user_id":2, "account_role":"User"}
    params = {"fp_page":"Employees", "fp_workspace":"3", "fp_view":"claims"}
    monkeypatch.setattr(utils, "st", SimpleNamespace(session_state=state, query_params=params))
    assert utils.directory_comparison("Employees") is None
    state["account_role"] = "Manager"
    assert utils.directory_comparison("Employees") == "User Accounts"
    for page, view, expected in (("Employees","import","Import Employees"), ("Employees","add","Add Employee"),
                                 ("Stores","add","Add Individual Store Manually"), ("Stores","import","Upload Stores")):
        params.update(fp_page=page, fp_view=view)
        assert utils.directory_comparison(page) == expected
        state["manager_rollup_active"] = True
        assert utils.directory_comparison(page) is None
        state["manager_rollup_active"] = False
        params["fp_workspace"] = "4"
        assert utils.directory_comparison(page) is None
        params["fp_workspace"] = "3"
    params["fp_view"] = "claims"
    assert utils.directory_comparison("Stores") is None


def test_managed_attendance_comparison_requires_own_rollup(monkeypatch):
    monkeypatch.setenv("FIELD_PLANNER_HYBRID", "true")
    state = dict(account_role="Manager", user_id=2, effective_user_id=2, manager_rollup_active=True,
                 _hybrid_manager_return=3)
    params = dict(fp_workspace="3", fp_page="Call-Off & PTO", fp_view="managed", fp_start="2024-02-28", fp_end="2024-02-29")
    monkeypatch.setattr(utils, "st", SimpleNamespace(session_state=state, query_params=params))
    assert utils.attendance_comparison_dates() == {"start":"2024-02-28", "end":"2024-02-29"}
    for key, value in (("account_role","User"), ("account_role","Admin"), ("effective_user_id",3),
                       ("manager_rollup_active",False), ("_hybrid_manager_return",4)):
        original = state[key]
        state[key] = value
        assert not utils.attendance_comparison_dates()
        state[key] = original
    params["fp_start"] = "2022-02-28"
    assert not utils.attendance_comparison_dates()
    for page in ("Weather", "Report generation", "Follow-Ups", "Deferred Work Orders",
                 "Site Visits", "Areas & Maps", "View Schedule"):
        params.update(fp_page=page)
        assert utils._managed_comparison(page)
        assert not utils._managed_comparison("Call-Off & PTO")
    params.update(fp_page="Admin controls")
    assert not utils._managed_comparison("Admin controls")


def test_operations_comparison_rejects_unknown_tabs_and_unrelated_dates(monkeypatch):
    monkeypatch.setenv("FIELD_PLANNER_HYBRID", "true")
    state = {"effective_user_id":3, "user_id":2, "account_role":"Manager"}
    params = {"fp_workspace":"3","fp_year":"2025","fp_start":"2024-02-01","fp_end":"2024-02-29"}
    monkeypatch.setattr(utils, "st", SimpleNamespace(session_state=state, query_params=params))
    for page, view, title in (("Site Visits","complete","Complete Visit"),
                              ("Landscaping","unassigned-OH-1011","unassigned-OH-1011"),
                              ("Areas & Maps","calibration","Calibration"),
                              ("Areas & Maps","overview","All Stores Overview"),
                              ("Deferred Work Orders","import","Upload WOs"),
                              ("Brand Enhancement","map","Service Map"),
                              ("Call-Off & PTO","calendar","Calendar/List")):
        params.update(fp_page=page,fp_view=view)
        assert utils.directory_comparison(page) == title
        assert utils.bet_comparison_year() == (2025 if view=="map" else None)
        assert bool(utils.attendance_comparison_dates()) == (view=="calendar")
        params["fp_workspace"]="4"
        assert utils.directory_comparison(page) is None
        assert utils.bet_comparison_year() is None
        assert not utils.attendance_comparison_dates()
        params.update(fp_workspace="3",fp_view="unknown")
        assert utils.directory_comparison(page) is None
    params.update(fp_page="Brand Enhancement",fp_view="map",fp_year="2300")
    assert utils.bet_comparison_year() is None
    params.update(fp_page="Call-Off & PTO",fp_view="calendar",fp_end="2024-02-30")
    assert not utils.attendance_comparison_dates()


def test_equipment_comparison_is_workspace_scoped(monkeypatch):
    monkeypatch.setenv("FIELD_PLANNER_HYBRID", "true")
    state = {"effective_user_id":3, "user_id":2, "account_role":"Manager"}
    params = {"fp_workspace":"3","fp_page":"equipment","fp_snapshot":"17","fp_view":"team"}
    monkeypatch.setattr(utils, "st", SimpleNamespace(session_state=state, query_params=params))
    assert utils.equipment_comparison_snapshot() == 17
    for field, value in (("fp_snapshot","2147483648"), ("fp_snapshot","0"), ("fp_snapshot","-1"),
                         ("fp_page","Work Order Analytics"), ("fp_workspace","2"), ("fp_view","unknown")):
        old = params[field]
        params[field] = value
        assert utils.equipment_comparison_snapshot() is None
        params[field] = old
    state["manager_rollup_active"] = True
    assert utils.equipment_comparison_snapshot() is None


def test_pmt_comparison_uses_scoped_options_and_preserves_user_selection(monkeypatch):
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("FIELD_PLANNER_HYBRID", "true")
    for page, key in utils._PMT_COMPARISON_KEYS.items():
        app = AppTest.from_string(f"""
import streamlit as st
from src.utils import apply_comparison_run
st.session_state["effective_user_id"] = 3
apply_comparison_run({page!r}, [1, 3])
st.selectbox("Plan", [1, 3], key={key!r})
""")
        app.query_params.update(fp_page=page, fp_workspace="3", fp_run="3", fp_technician="3")
        app.run()
        assert not app.exception and app.selectbox[0].value == 3
        app.selectbox[0].select(1).run()
        assert not app.exception and app.selectbox[0].value == 1


def test_pmt_management_hints_validate_plan_technician_and_month(monkeypatch):
    monkeypatch.setenv("FIELD_PLANNER_HYBRID", "true")
    state = {"effective_user_id": 3, "user_id": 2}
    params = {"fp_workspace":"3","fp_page":"PMT Monthly Scheduler","fp_run":"7","fp_technician":"2","fp_month":"2027-01"}
    monkeypatch.setattr(utils,"st",SimpleNamespace(session_state=state,query_params=params))
    assert utils.pmt_management_hint(7) == {"technician":"2","month":"2027-01"}
    assert not utils.pmt_management_hint(8)
    for key,value in (("fp_workspace","2"),("fp_page","Published schedules"),("fp_month","2027-13"),
                      ("fp_month","202701"),("fp_technician","-1"),("fp_technician","2147483648")):
        old=params[key]
        params[key]=value
        assert not utils.pmt_management_hint(7)
        params[key]=old
    params["fp_month"]="all"
    assert utils.pmt_management_hint(7)["month"]=="all"
    state["manager_rollup_active"]=True
    assert not utils.pmt_management_hint(7)


def test_pmt_comparison_scope_guards_and_return(monkeypatch):
    monkeypatch.setenv("FIELD_PLANNER_HYBRID", "true")
    links, warnings = [], []
    page = "PMT Monthly Scheduler"
    st = SimpleNamespace(session_state={"effective_user_id": 3, "user_id": 2},
                         context=SimpleNamespace(url="https://example.test/legacy/PMT_Monthly_Scheduler"),
                         markdown=lambda message, **kwargs: links.append(unescape(message)),
                         warning=warnings.append)
    monkeypatch.setattr(utils, "st", st)
    for workspace, value in [("4", "3"), ("3", "1e2"), ("3", "2147483648"), ("3", "999")]:
        st.query_params = {"fp_page": page, "fp_workspace": workspace, "fp_run": value}
        utils.apply_comparison_run(page, [1, 3])
        assert "pmt_manage_selected_run" not in st.session_state
    assert len(warnings) == 1
    st.query_params.update(fp_run="3")
    utils.hybrid_return_link()
    assert "workspace=3&run=3" in links.pop()
    st.session_state["pmt_manage_selected_run"] = 1
    utils.hybrid_return_link()
    assert "workspace=3&run=1" in links.pop()
    st.session_state["manager_rollup_active"] = True
    utils.hybrid_return_link()
    assert "&run=" not in links.pop()


def test_hosted_modules_cover_legacy_scripts_and_preserve_independent_access(monkeypatch):
    from src import hybrid_modules as modules

    pages = Path(__file__).parents[1] / "pages"
    assert set(modules.LEGACY) == {"app.py"} | {f.name for f in pages.glob("*.py") if f.name[0].isdigit()}
    choices = {name: False for name in modules.MODULES}
    for filename in modules.LEGACY:
        assert not modules.legacy_enabled(filename, choices)
    monkeypatch.setattr(utils, "st", SimpleNamespace(session_state={"_render_modules": choices}))
    monkeypatch.delenv("FIELD_PLANNER_HYBRID", raising=False)
    assert utils.module_available(modules.FOLLOW)
    assert utils.legacy_page_available("pages/7_Follow_Ups.py")
    monkeypatch.setenv("FIELD_PLANNER_HYBRID", "true")
    monkeypatch.setattr(utils, "is_all_managed_view", lambda: False)
    assert not utils.legacy_page_available("pages/7_Follow_Ups.py")
    choices["equipment"] = True
    assert utils.legacy_page_available("pages/19_PM_Work_Order_Analytics.py")
    assert not utils.module_available(modules.ORDERS)
    assert modules.required("/api/workspaces/3/stores/1/related/followups", {}) == {"Stores", modules.FOLLOW}
    assert modules.required("/api/workspaces/3/dashboard/details/today", {"table": "off"}) == {"dashboard", modules.ATTENDANCE}
    assert modules.required("/api/workspaces/3/pmt-planning/priority", {}) == {modules.PMT, modules.CARRYOVER}
    assert modules.required("/api/workspaces/3/pmt-planning/draft", {}) == {modules.PMT}
    assert not modules.required("/api/modules", {})


def test_module_registry_covers_operational_api_routes():
    """A new API destination must declare its module or justify shared access."""
    import ast
    from src import hybrid_modules as modules
    from src.react_api import DIRECTORIES
    from src.react_workflows import OPERATION_REGISTERS

    tree = ast.parse((Path(__file__).parents[1] / "src/react_api.py").read_text())
    shared = {"/api/" + name for name in ("health", "login", "register", "recover", "logout", "session",
                                          "modules", "{path:path}", "workspaces/{workspace}/stores/coordinates")}
    # Shared downloads depend on every requested section's origin, checked in section_exports.generate.
    from src.section_exports import MODULES as export_modules
    assert export_modules["gps"] == modules.GPS and set(export_modules.values()) <= modules.MODULES
    shared.add("/api/workspaces/{workspace}/section-export")
    # Search checks each result's module inside react_search.search. My Settings
    # must stay available to restore hidden modules. Both require sign-in, and
    # test_field_search and test_personal_modules exercise the access checks.
    shared.update({"/api/workspaces/{workspace}/search", "/api/my-modules"})
    paths = {node.args[0].value for node in ast.walk(tree)
             if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "Route"
             and isinstance(node.args[0], ast.Constant) and node.args[0].value.startswith("/api/")}
    assert len(paths) > 140
    for path in paths - shared:
        for directory in DIRECTORIES:
            for register in OPERATION_REGISTERS:
                url = path.replace("{directory}", directory).replace("{register}", register)
                required = modules.required(url, {})
                assert required and required <= modules.MODULES, url
    assert modules.required("/api/workspaces/3/map/scenarios", {}) == {modules.MAPS, modules.SCENARIOS}
    assert modules.required("/api/workspaces/3/pmt-planning/save-route", {}) == {modules.PMT, modules.ROUTES}
