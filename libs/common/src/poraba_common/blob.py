"""Azure Blob Storage wrapper (Azurite locally)."""

from __future__ import annotations

import contextlib

from azure.core.exceptions import ResourceExistsError
from azure.storage.blob.aio import BlobServiceClient, ExponentialRetry


class BlobStore:
    def __init__(self, connection_string: str, container: str) -> None:
        # The defaults keep trying for minutes. That hides an outage and is longer than NATS
        # waits for an event handler, so a second delivery would start during the first one.
        # Longer outages are covered by the retries of the event or of the caller.
        self.client = BlobServiceClient.from_connection_string(
            connection_string,
            retry_policy=ExponentialRetry(initial_backoff=1, increment_base=2, retry_total=2),
            connection_timeout=5,
            read_timeout=20,
        )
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
