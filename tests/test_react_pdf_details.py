from io import BytesIO

import pandas as pd
import pytest
from pypdf import PdfReader

from src.report_builder import pdf_report_bytes


@pytest.mark.parametrize("title", ["Executive Summary", "Manager Roll-Up"])
def test_leadership_pdf_preserves_detail_across_pages_and_managers(title):
    records = pd.DataFrame({
        "Roll-Up Manager": ["North"] * 44 + ["South"] * 43,
        "Reference": [f"Ref{i}" for i in range(100, 187)],
        **{f"Field {j}": [j] * 87 for j in range(8)},
        "Outcome": [f"Done{i}" for i in range(100, 187)],
        "Notes": [None] * 86 + ["A&B <ok>\n" + "continued " * 500 + "\n" * 80 + "EndOfNote"],
    })
    result = pdf_report_bytes(dict(
        title=title, purpose="Review", scope="Area", generated_at="Today", generated_by="Fixture",
        date_range="This week", summary={"Active": 87}, insights=[], actions=[],
        tables={"Details": records, "Empty": records.iloc[:0]},
    ))
    pdf = PdfReader(BytesIO(result))
    assert len(pdf.pages) > 1
    contents = " ".join(page.extract_text() for page in pdf.pages)
    for i in range(100, 187):
        assert contents.count(f"Ref{i}") == contents.count(f"Done{i}") == 1
    assert "A&B <ok>" in contents and "EndOfNote" in contents
    if title == "Manager Roll-Up":
        assert "Details - North" in contents and "Details - South" in contents
