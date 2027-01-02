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
            bitmap = page.render(scale=1080 / max(page.get_size()))
            stream = io.BytesIO()
            bitmap.to_pil().convert("RGB").save(stream, "JPEG", quality=78, optimize=True)
            bitmap.close()
            page.close()
            total += stream.tell()
            if total > 16 * 1024 * 1024:
                raise ValueError("Preview too large")
            pages.append(base64.b64encode(stream.getvalue()).decode("ascii"))
    return json.dumps(pages).encode()


def render_webp_pages(pdf):
    """Render each page as a crisp full-size WebP plus a lightweight sidebar thumbnail WebP."""
    import pypdfium2

    pages = []
    total = 0
    with closing(pypdfium2.PdfDocument(pdf)) as document:
        if not 1 <= len(document) <= 50:
            raise ValueError("Deck outside preview limits")
        for page in document:
            max_dim = max(page.get_size())
            bitmap = page.render(scale=1280 / max_dim)
            pil_img = bitmap.to_pil().convert("RGB")
            bitmap.close()
            page.close()

            full_buf = io.BytesIO()
            pil_img.save(full_buf, "WEBP", quality=80, method=4)
            full_bytes = full_buf.getvalue()

            thumb_img = pil_img.copy()
            thumb_img.thumbnail((280, 280))
            thumb_buf = io.BytesIO()
            thumb_img.save(thumb_buf, "WEBP", quality=72, method=4)
            thumb_bytes = thumb_buf.getvalue()

            total += len(full_bytes) + len(thumb_bytes)
            if total > 16 * 1024 * 1024:
                raise ValueError("Preview too large")
            pages.append(
                {
                    "full": base64.b64encode(full_bytes).decode("ascii"),
                    "thumb": base64.b64encode(thumb_bytes).decode("ascii"),
                }
            )
    return json.dumps({"version": 2, "pages": pages}).encode()


if __name__ == "__main__":
    if sys.argv[1:] == ["--count"]:
        import pypdfium2
        with closing(pypdfium2.PdfDocument(sys.stdin.buffer.read())) as doc:
            print(len(doc))
    elif len(sys.argv) > 1 and sys.argv[1] == "--webp":
        sys.stdout.buffer.write(render_webp_pages(sys.stdin.buffer.read()))
    else:
        sys.stdout.buffer.write(render(sys.stdin.buffer.read()))
