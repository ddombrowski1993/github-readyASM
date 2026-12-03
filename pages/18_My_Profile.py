import streamlit as st

st.set_page_config(page_title="My Profile", layout="wide")

from src.auth import authenticated_user_id, effective_user_id, get_user_by_id, update_user_profile
from src.utils import apply_theme, page_header, require_login, require_page_access, section_header, sidebar_nav


apply_theme()
if not require_login():
    st.stop()
sidebar_nav()
require_page_access("My Profile")

page_header("My Profile", "Keep your employee information, S Number, and home base address up to date.")

signed_in_id = authenticated_user_id()
workspace_user_id = effective_user_id()
profile_user_id = workspace_user_id
if st.session_state.get("account_role") == "Admin" and signed_in_id != workspace_user_id:
    profile_user_id = st.radio(
        "Profile to edit",
        [workspace_user_id, signed_in_id],
        format_func=lambda user_id: "My profile" if user_id == signed_in_id else "Current workspace profile",
        horizontal=True,
    )
profile = get_user_by_id(profile_user_id)
if not profile:
    st.warning("Your profile could not be loaded. Sign out and sign back in, then try again.")
    st.stop()

required_profile_fields = [
    "first_name",
    "last_name",
    "position_title",
    "s_number",
    "street_address",
    "city",
    "state",
    "zip_code",
]
missing_profile_fields = [field for field in required_profile_fields if not str(profile.get(field) or "").strip()]
if missing_profile_fields:
    st.info("Please complete your profile information so managers and admins can identify your account correctly.")

section_header("Employee Information", "Your name, company position, and S Number.", "blue")
with st.form(f"my_profile_form_{profile_user_id}"):
    c1, c2 = st.columns(2)
    first_name = c1.text_input("First Name", value=profile.get("first_name", ""), key=f"profile_first_name_{profile_user_id}")
    last_name = c2.text_input("Last Name", value=profile.get("last_name", ""), key=f"profile_last_name_{profile_user_id}")
    c3, c4 = st.columns(2)
    position_title = c3.text_input("Position / Job Title", value=profile.get("position_title", ""), key=f"profile_position_title_{profile_user_id}")
    s_number = c4.text_input("S Number / Employee Number", value=profile.get("s_number", ""), key=f"profile_s_number_{profile_user_id}")

    st.markdown("#### Address / Home Base")
    street_address = st.text_input("Street Address", value=profile.get("street_address", ""), key=f"profile_street_address_{profile_user_id}")
    a1, a2, a3 = st.columns([2, 1, 1])
    city = a1.text_input("City", value=profile.get("city", ""), key=f"profile_city_{profile_user_id}")
    state = a2.text_input("State", value=profile.get("state", ""), max_chars=2, key=f"profile_state_{profile_user_id}")
    zip_code = a3.text_input("ZIP Code", value=profile.get("zip_code", ""), key=f"profile_zip_code_{profile_user_id}")

    st.markdown("#### Login Information")
    st.text_input("Email", value=profile.get("email", ""), disabled=True)
    st.text_input("Username", value=profile.get("username", ""), disabled=True)
    st.caption("Email, username, password, and role changes are handled separately so login access stays protected.")
    submitted = st.form_submit_button("Save Profile", type="primary")

if submitted:
    ok, message = update_user_profile(
        profile["id"],
        first_name,
        last_name,
        position_title,
        s_number,
        street_address,
        city,
        state,
        zip_code,
    )
    if ok:
        profile_label = f"{first_name.strip()} {last_name.strip()}".strip() or profile.get("email", "")
        if profile_user_id == signed_in_id:
            st.session_state["first_name"] = first_name.strip()
            st.session_state["last_name"] = last_name.strip()
            st.session_state["position_title"] = position_title.strip()
            st.session_state["s_number"] = s_number.strip().upper().replace(" ", "")
            st.session_state["street_address"] = street_address.strip()
            st.session_state["city"] = city.strip()
            st.session_state["state"] = state.strip().upper()[:2]
            st.session_state["zip_code"] = zip_code.strip()
        if profile_user_id == workspace_user_id:
            st.session_state["active_account_label"] = profile_label
            st.session_state["effective_account_label"] = profile_label
        st.success(message)
        st.rerun()
    st.error(message)
