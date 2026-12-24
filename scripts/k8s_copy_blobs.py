"""Copy every blob from the docker compose Azurite into the cluster's Azurite.

Runs inside a Python service pod (it has the Azure SDK), started by copy-compose-to-k8s.ps1:
the source is the compose Azurite on the host (host.docker.internal:10000), the target is the
service's own BLOB_CONNECTION_STRING. Blobs that are already in the target with the same
content are skipped.
"""

import contextlib
import os
import sys
from concurrent.futures import ThreadPoolExecutor

from azure.core.exceptions import ResourceExistsError
from azure.storage.blob import BlobServiceClient

# Azurite's documented, public development key (not a secret).
DEV_KEY = "Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1OUzFT50uSRZ6IFsuFq2UVErCz4I6tq/K1SZFPTOtr/KBHBeksoGMGw=="
SOURCE = (
    "DefaultEndpointsProtocol=http;AccountName=devstoreaccount1;"
    f"AccountKey={DEV_KEY};BlobEndpoint=http://host.docker.internal:10000/devstoreaccount1;"
)


def main() -> None:
    target = os.environ.get("BLOB_CONNECTION_STRING")
    if not target:
        sys.exit("BLOB_CONNECTION_STRING is not set: run this inside tzijz-ingest or processing")
    src = BlobServiceClient.from_connection_string(SOURCE)
    dst = BlobServiceClient.from_connection_string(target)
    total = 0
    for container in src.list_containers():
        with contextlib.suppress(ResourceExistsError):
            dst.create_container(container.name)
        src_c = src.get_container_client(container.name)
        dst_c = dst.get_container_client(container.name)
        present = {b.name: b.content_settings.content_md5 for b in dst_c.list_blobs()}
        missing = [
            b
            for b in src_c.list_blobs(include=["metadata"])
            if not b.content_settings.content_md5
            or present.get(b.name) != b.content_settings.content_md5
        ]

        def copy(blob, src_c=src_c, dst_c=dst_c) -> None:
            data = src_c.download_blob(blob.name).readall()
            dst_c.upload_blob(
                blob.name,
                data,
                overwrite=True,
                metadata=blob.metadata,
                content_settings=blob.content_settings,
            )

        with ThreadPoolExecutor(4) as pool:
            count = sum(1 for _ in pool.map(copy, missing))
        print(f"{container.name}: {count} blobs copied, {len(present)} were there before")
        total += count
    print(f"copied {total} blobs")


if __name__ == "__main__":
    main()
