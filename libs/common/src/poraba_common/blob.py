"""Azure Blob Storage wrapper (Azurite locally)."""

from __future__ import annotations

import contextlib

from azure.core.exceptions import ResourceExistsError
from azure.storage.blob.aio import BlobServiceClient


class BlobStore:
    def __init__(self, connection_string: str, container: str) -> None:
        self.client = BlobServiceClient.from_connection_string(connection_string)
        self.container = self.client.get_container_client(container)

    async def ensure_container(self) -> None:
        with contextlib.suppress(ResourceExistsError):
            await self.container.create_container()

    async def put(
        self, path: str, data: bytes, content_type: str = "application/octet-stream"
    ) -> None:
        from azure.storage.blob import ContentSettings

        await self.container.upload_blob(
            path, data, overwrite=True, content_settings=ContentSettings(content_type=content_type)
        )

    async def get(self, path: str) -> bytes:
        stream = await self.container.download_blob(path)
        return await stream.readall()

    async def check(self) -> None:
        """Readiness check."""
        await self.container.get_container_properties()

    async def close(self) -> None:
        await self.client.close()
