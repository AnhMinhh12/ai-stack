"""Render our own LibreOffice deck PDF in a separate PDFium process."""
import base64
from contextlib import closing
import io
import json
import sys


def render(pdf):
    import pypdfium2

    pages = []
    total = 0
    with closing(pypdfium2.PdfDocument(pdf)) as document:
        if not 1 <= len(document) <= 50:
            raise ValueError("Deck outside preview limits")
        for page in document:
            bitmap = page.render(scale=1440 / max(page.get_size()))
            stream = io.BytesIO()
            bitmap.to_pil().convert("RGB").save(stream, "JPEG", quality=89)
            bitmap.close()
            page.close()
            total += stream.tell()
            if total > 16 * 1024 * 1024:
                raise ValueError("Preview too large")
            pages.append(base64.b64encode(stream.getvalue()).decode("ascii"))
    return json.dumps(pages).encode()


if __name__ == "__main__":
    sys.stdout.buffer.write(render(sys.stdin.buffer.read()))
