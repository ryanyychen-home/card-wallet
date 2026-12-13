from django.conf import settings
from django.core.files.storage import FileSystemStorage, storages
import os


class PrivateStatementStorage(FileSystemStorage):
    @property
    def base_location(self):
        return settings.PRIVATE_UPLOAD_ROOT

    @property
    def location(self):
        return os.path.abspath(self.base_location)

    def url(self, name):
        raise ValueError("Statement files do not have public URLs.")


def statement_storage():
    return storages["statements"]
