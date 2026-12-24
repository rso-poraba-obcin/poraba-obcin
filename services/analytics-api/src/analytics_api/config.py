from poraba_common.config import DatabaseSettings, NatsSettings, ServiceSettings, setting


class Settings(ServiceSettings, DatabaseSettings, NatsSettings):
    service_name: str = setting("analytics-api", description="Logical service name.")
    consumer_durable_name: str = setting(
        "analytics", description="JetStream durable consumer name for transactions.month.replaced."
    )
    reference_grpc_address: str = setting(
        "reference-ingest:50051",
        description="gRPC address of reference-ingest, which knows where recipients are.",
    )
    reference_timeout_seconds: float = setting(
        2.0, gt=0, description="Timeout of one gRPC call to reference-ingest."
    )
    response_cache_seconds: float = setting(
        60.0,
        ge=0,
        le=86400,
        allow_inf_nan=False,
        dynamic=True,
        description="How long a finished response may be reused. New data clears the cache "
        "right away; this only limits the age if that message is lost. `0` turns the cache off.",
    )
