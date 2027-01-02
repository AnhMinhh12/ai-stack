"""Reflow generated Word reports at section boundaries without rewriting content."""
from io import BytesIO


def section_breaks(data, groups):
    from docx import Document

    doc = Document(BytesIO(data))
    headings = [p for p in doc.paragraphs if p.style.name == "Heading 1" and p.text.strip()]
    if not 2 <= groups <= len(headings):
        return None
    for i in range(1, groups):
        headings[i * len(headings) // groups].paragraph_format.page_break_before = True
    stream = BytesIO()
    doc.save(stream)
    return stream.getvalue()


def fit_pages(data, pdf, expected, *, count, render):
    """Keep the original unless a measured candidate hits the exact target."""
    actual = count(pdf)
    if not expected or expected <= actual:
        return data, pdf, actual
    # One new section boundary can add at most one page. Do not add empty pages.
    for groups in range(expected - actual + 1, min(expected, expected - actual + 3) + 1):
        candidate = section_breaks(data, groups)
        if not candidate:
            break
        preview = render(candidate)
        if not preview:
            break
        if count(preview) == expected:
            return candidate, preview, expected
    return data, pdf, actual
