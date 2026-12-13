import json
import subprocess
import sys

from django.conf import settings
from django.views.decorators.debug import sensitive_variables

from .statement_parser import StatementParseError, parse_statement

from .upload_limits import MAX_PDF_BYTES


@sensitive_variables("password", "control", "packet", "data")
def parse_pdf(data, issuer, closing_hint=None, *, password=""):
    if len(data) > MAX_PDF_BYTES or not data.startswith(b"%PDF-"):
        raise StatementParseError("Choose a valid PDF statement, 10 MB or smaller.")
    try:
        if len(password) > 1024:
            raise StatementParseError("The PDF password is too long.")
        # A private stdin pipe keeps the password out of process arguments,
        # environment variables, files, and extraction output.
        control = json.dumps({"password": password}, ensure_ascii=False).encode("utf-8")
        packet = len(control).to_bytes(4, "big") + control + data
        result = subprocess.run(
            [sys.executable, "-m", "wallet.pdf_worker"], input=packet,
            capture_output=True, timeout=25, cwd=settings.BASE_DIR,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        )
        output = json.loads(result.stdout)
        if "error" in output:
            raise StatementParseError(output["error"])
        return parse_statement(output["pages"], issuer, closing_hint)
    except (subprocess.TimeoutExpired, json.JSONDecodeError, KeyError, OSError, ValueError) as error:
        if isinstance(error, StatementParseError):
            raise
        raise StatementParseError("This PDF could not be processed safely. Try a smaller bank-downloaded statement or check its layout.") from None
