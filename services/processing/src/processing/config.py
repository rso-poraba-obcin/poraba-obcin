from poraba_common.config import (
    BlobSettings,
    DatabaseSettings,
    NatsSettings,
    ServiceSettings,
    setting,
)


class Settings(ServiceSettings, DatabaseSettings, NatsSettings, BlobSettings):
    service_name: str = setting("processing", description="Logical service name.")
    consumer_durable_name: str = setting(
        "processing", description="JetStream durable consumer name for tzijz.month.fetched."
    )
    reprocess_concurrency: int = setting(
        4, description="Municipality-months processed in parallel by an admin reprocess job."
    )
