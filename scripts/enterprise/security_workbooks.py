"""Offline preflight for three React workbook readers. No external files or database."""
import argparse
from io import BytesIO
from time import perf_counter

from openpyxl import Workbook


def xlsx(header, rows):
    book = Workbook(write_only=True)
    notes = book.create_sheet("Instructions")
    notes.append(["Fictional field directory"])
    sheet = book.create_sheet("Operations")
    sheet.append(header)
    for row in rows:
        sheet.append(row)
    target = BytesIO()
    book.save(target)
    book.close()
    return target.getvalue()


def verify(size):
    from src import react_pmt_assignments, store_import_mapping
    numbers = [str(10000 + i) for i in range(size)]
    names = [f"Fixture Employee {n:04}" for n in range(780)]
    assigned = [names[i % 390] for i in range(size)]
    for kind in ("employees", "stores", "assignments"):
        if kind == "employees":
            content = xlsx(["Role", "Full Name", "Employee Number"],
                           (["PMT" if i < 390 else "Brand Enhancement" if i < 630 else "Calibration",
                             name, f"E{i:05}"] for i, name in enumerate(names)))
        else:
            content = xlsx(["Assigned PMT", "Store Number", "City", "State"],
                           ([name, number, "Mentor", "OH"] for name, number in zip(assigned, numbers)))
        start = perf_counter()
        if kind == "assignments":
            selection = dict(technician_name="Assigned PMT", store_number="Store Number")
            preview, mapped = react_pmt_assignments.scan(
                "coverage.xlsx", content, {"sheet": "Operations", "mapping": selection})
            assert mapped is not None and mapped["technician_name"].tolist() == assigned
            assert preview["total"] == size
        else:
            preview, review, mapped = store_import_mapping.inspect_workbook(
                "directory.xlsx", content, "Operations", {}, kind)
            assert preview["identity_mapped"]
            if kind == "employees":
                assert mapped["full_name"].tolist() == names
                assert list(mapped["employee_number"]) == [f"E{i:05}" for i in range(len(names))]
            else:
                assert mapped["assigned_pmt"].tolist() == assigned
        assert preview["sheet"] == "Operations"
        if kind != "employees":
            assert mapped["store_number"].astype(str).tolist() == numbers
        print(kind, len(mapped), "rows verified in", round(perf_counter() - start, 3), "seconds", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stores", type=int, default=15000)
    args = parser.parse_args()
    if not __debug__ or not 10 <= args.stores <= 15000:
        parser.error("Enable assertions and choose 10 to 15,000 stores")
    from .lab import isolate
    isolate()
    verify(args.stores)
