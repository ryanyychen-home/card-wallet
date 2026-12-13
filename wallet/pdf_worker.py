"""Short-lived PDF extraction process. Never logs statement contents."""

from io import BytesIO
import json
import logging
import sys

from pypdf import PdfReader

from .statement_parser import StatementParseError


def extract_pages(data, password=""):
    if not data.startswith(b"%PDF-"):
        raise StatementParseError("Choose a valid PDF statement.")
    reader = PdfReader(BytesIO(data))
    if reader.is_encrypted:
        # An encrypted PDF can open without a password: its open-password may
        # be empty even when it has editing/printing permissions restrictions.
        unlocked = reader.decrypt("")
        if not unlocked and password:
            unlocked = reader.decrypt(password)
        if not unlocked:
            if password:
                raise StatementParseError("The PDF password is incorrect. Re-upload this file with the password used to open it.")
            raise StatementParseError("This PDF needs an opening password. Enter it in the PDF password field and upload again.")
    if not 1 <= len(reader.pages) <= 50:
        raise StatementParseError("Upload a statement with between 1 and 50 pages.")
    pages = []
    content_size = 0
    for page in reader.pages:
        stream = page.get_contents()
        content_size += len(stream.get_data()) if stream else 0
        if content_size > 8 * 1024 * 1024:
            raise StatementParseError("This PDF is too complex to process. Try a smaller bank-downloaded statement.")
        pages.append(page.extract_text(extraction_mode="layout", layout_mode_space_vertically=False) or "")
        if sum(map(len, pages)) > 600_000:
            raise StatementParseError("This statement contains too much text to process.")
    if not any(page.strip() for page in pages):
        raise StatementParseError("This PDF has no usable text. Scanned statements need OCR and are not supported yet.")
    return pages


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    # Unix production workers also get a memory ceiling. Windows relies on the
    # input/stream/page limits and the parent process timeout.
    if sys.platform != "win32":
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (512 * 1024 * 1024, 512 * 1024 * 1024))
    try:
        control_size = int.from_bytes(sys.stdin.buffer.read(4), "big")
        if not 0 < control_size <= 8192:
            raise StatementParseError("The PDF request could not be read.")
        control = json.loads(sys.stdin.buffer.read(control_size))
        password = control.get("password", "")
        if not isinstance(password, str) or len(password) > 1024:
            raise StatementParseError("The PDF password is invalid.")
        data = sys.stdin.buffer.read(10 * 1024 * 1024 + 1)
        if len(data) > 10 * 1024 * 1024:
            raise StatementParseError("PDFs must be 10 MB or smaller.")
        result = {"pages": extract_pages(data, password)}
    except StatementParseError as error:
        result = {"error": str(error)}
    except Exception:
        result = {"error": "This PDF could not be read. Try a PDF downloaded directly from your bank and check its opening password if needed."}
    print(json.dumps(result))
