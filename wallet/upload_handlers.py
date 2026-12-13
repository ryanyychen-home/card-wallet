from django.core.files.uploadhandler import FileUploadHandler, StopUpload
from .upload_limits import MAX_BATCH_BYTES, MAX_BATCH_FILES, MAX_PDF_BYTES


class StatementSizeLimitHandler(FileUploadHandler):
    """Stop oversized uploads before Django spools their content to disk."""

    def __init__(self, request=None):
        super().__init__(request)
        self.total_received = 0
        self.file_count = 0

    def new_file(self, *args, **kwargs):
        super().new_file(*args, **kwargs)
        self.received = 0
        self.file_count += 1
        if self.file_count > MAX_BATCH_FILES:
            self.reject(f"Upload at most {MAX_BATCH_FILES} statements at a time.")

    def reject(self, message):
        self.request.statement_upload_too_large = True
        self.request.statement_upload_error = message
        raise StopUpload(connection_reset=False)

    def receive_data_chunk(self, raw_data, start):
        self.received += len(raw_data)
        self.total_received += len(raw_data)
        if self.received > MAX_PDF_BYTES:
            self.reject("PDFs must be 10 MB or smaller.")
        if self.total_received > MAX_BATCH_BYTES:
            self.reject("The combined upload must be 50 MB or smaller.")
        return raw_data

    def file_complete(self, file_size):
        return None
