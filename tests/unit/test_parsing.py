import io
import zlib

import pytest
from docx import Document as new_docx

from aletheia.ingestion.parsing import (
    ParseError,
    UnsupportedFormatError,
    mime_type_for,
    parse,
)

HUGO_MD = b"""---
title: "Travel Expenses"
description: Policy page
---

<!-- internal note -->
{{% alert title="Note" color="info" %}}
Meals are reimbursable up to the [daily limit](/handbook/finance/#limits).
{{% /alert %}}

![diagram](/images/flow.png)

## Lodging <a id="lodging"></a>

Book through the travel tool.
"""


def test_markdown_front_matter_shortcodes_links_and_tags_are_cleaned() -> None:
    doc = parse(HUGO_MD, filename="content/handbook/finance/expenses.md")

    assert doc.title == "Travel Expenses"
    assert doc.text == (
        "Meals are reimbursable up to the daily limit.\n\n"
        "## Lodging\n\n"
        "Book through the travel tool."
    )


def test_markdown_title_falls_back_to_first_heading_then_filename() -> None:
    assert parse(b"# Onboarding\n\nWelcome.", filename="x.md").title == "Onboarding"
    assert parse(b"Just text.", filename="notes.md").title == "notes"


def test_html_keeps_headings_lists_and_paragraphs_drops_scripts() -> None:
    html = b"""<html><head><title>Leave policy</title><script>evil()</script></head>
    <body><nav>menu</nav><h1>Leave</h1><p>Take time off.</p>
    <h2>Parental</h2><ul><li>16 weeks</li><li>Paid</li></ul></body></html>"""

    doc = parse(html, filename="leave.html")

    assert doc.title == "Leave policy"
    assert doc.text == "# Leave\n\nTake time off.\n\n## Parental\n\n- 16 weeks\n- Paid"
    assert "evil" not in doc.text and "menu" not in doc.text


def test_csv_rows_become_self_describing_lines() -> None:
    data = b"country,leave_weeks,notes\nBrazil,16,\nIreland,26,statutory\n"
    doc = parse(data, filename="leave.csv")

    assert doc.text == (
        "# leave\n\ncountry: Brazil; leave_weeks: 16\n"
        "country: Ireland; leave_weeks: 26; notes: statutory"
    )


def test_docx_headings_paragraphs_and_tables() -> None:
    document = new_docx()
    document.core_properties.title = "Security handbook"
    document.add_heading("Access requests", level=1)
    document.add_paragraph("Open an access request issue.")
    table = document.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "SLA"
    table.rows[0].cells[1].text = "2 days"
    buffer = io.BytesIO()
    document.save(buffer)

    doc = parse(buffer.getvalue(), filename="security.docx")

    assert doc.title == "Security handbook"
    assert doc.text == "# Access requests\n\nOpen an access request issue.\n\nSLA | 2 days"


def _minimal_pdf(text: str) -> bytes:
    """A one-page PDF with a single line of text, built by hand (no PDF writer dependency)."""
    stream = zlib.compress(f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode())
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d /Filter /FlateDecode >>stream\n" % len(stream) + stream + b"\nendstream",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % i + body + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    for off in offsets:
        out.write(b"%010d 00000 n \n" % off)
    out.write(
        b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    )
    return out.getvalue()


def test_pdf_text_is_extracted() -> None:
    doc = parse(_minimal_pdf("Expense reports are due within 30 days"), filename="policy.pdf")

    assert doc.title == "policy"
    assert "Expense reports are due within 30 days" in doc.text


def test_unsupported_and_broken_inputs_fail_clearly() -> None:
    with pytest.raises(UnsupportedFormatError):
        parse(b"MZ...", filename="setup.exe")
    with pytest.raises(UnsupportedFormatError):
        mime_type_for("archive.zip")
    with pytest.raises(ParseError, match="pdf"):
        parse(b"%PDF-1.4 garbage", filename="broken.pdf")
    with pytest.raises(ParseError, match="no extractable text"):
        parse(b"<!-- only a comment -->", filename="empty.md")
