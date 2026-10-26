# Copyright (c) All-Hands-AI. Licencia MIT.
# Modificado respecto al original (MAG): los almacenes de nube se cargan al pedirlos.
from openhands.automation.storage.factory import get_file_store
from openhands.automation.storage.file_store import (
    FileSizeLimitExceeded,
    FileStore,
    ObjectNotFoundError,
)
from openhands.automation.storage.local import LocalFileStore


# MAG (automatizaciones): `GoogleCloudFileStore` y `S3FileStore` importan
# `google.cloud.storage` y `boto3`, paquetes de nube que el producto no trae.
# El servicio solo los necesita con FILE_STORE=gcs o s3 (`factory.get_file_store`
# ya los importa entonces); aquí se resuelven al pedirlos, para que importar el
# paquete `storage` con el almacén local no los exija.
_DE_LA_NUBE = {
    "GoogleCloudFileStore": "openhands.automation.storage.google_cloud",
    "S3FileStore": "openhands.automation.storage.s3",
}


def __getattr__(name: str):
    if name in _DE_LA_NUBE:
        import importlib

        return getattr(importlib.import_module(_DE_LA_NUBE[name]), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "FileStore",
    "FileSizeLimitExceeded",
    "GoogleCloudFileStore",
    "LocalFileStore",
    "ObjectNotFoundError",
    "S3FileStore",
    "get_file_store",
]
