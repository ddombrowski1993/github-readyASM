"""Workspace-only employee labels shared by assignment menus and their reports."""
from sqlalchemy import text


# Rank the full directory before filtering inactive staff or joining work orders.
# Otherwise the label could change between a menu, a filtered queue and its export.
ASSIGNEES = """
    (select id, active,
            case when peers = 1 then full_name
                 else full_name || ' · ' || coalesce(nullif(trim(employee_number), ''),
                      coalesce(nullif(role, ''), 'Employee') || ' (' || ordinal || ' of ' || peers || ')')
            end as full_name
     from (select id, active, full_name, employee_number, role,
                  count(*) over names as peers, row_number() over (names order by id) as ordinal
           from employees window names as (partition by lower(trim(full_name)))) directory)
"""


def assignment_choices(session, retained=None):
    rows = session.execute(text(f"""
        select id, full_name as label from {ASSIGNEES} choices
        where active is true or id = :retained order by full_name, id
    """), {"retained": retained})
    return [dict(row) for row in rows.mappings()]
