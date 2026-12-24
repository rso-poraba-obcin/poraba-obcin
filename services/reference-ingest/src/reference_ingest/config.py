from poraba_common.config import (
    BlobSettings,
    DatabaseSettings,
    NatsSettings,
    ServiceSettings,
    setting,
)


class Settings(ServiceSettings, DatabaseSettings, NatsSettings, BlobSettings):
    service_name: str = setting("reference-ingest", description="Logical service name.")
    blob_container: str = setting(
        "reference-raw", description="Container with the address registers that were loaded."
    )
    grpc_port: int = setting(50051, description="Port of the gRPC server.")
    consumer_durable_name: str = setting(
        "reference", description="JetStream durable consumer name for transactions.month.replaced."
    )
    analytics_api_url: str = setting(
        "http://analytics-api:8000",
        description="Base URL of analytics-api, for the import of older months.",
    )
    geoapify_base_url: str = setting(
        "https://api.geoapify.com", description="Base URL of the Geoapify API."
    )
    geoapify_api_key: str = setting(
        "",
        secret=True,
        description="API key of Geoapify. Empty = addresses missing in the register wait.",
    )
    geoapify_enabled: bool = setting(
        True, dynamic=True, description="Feature switch for questions to Geoapify."
    )
    geoapify_daily_limit: int = setting(
        2500,
        ge=0,
        dynamic=True,
        description="Most addresses to ask Geoapify about per day (UTC). One costs one credit; "
        "the free plan has 3000 a day.",
    )
    geoapify_min_interval_seconds: float = setting(
        0.25,
        ge=0,
        le=3600,
        allow_inf_nan=False,
        description="Minimum pause between two Geoapify requests. The free plan allows 5 a second.",
    )
    geoapify_min_confidence: float = setting(
        0.9, ge=0, le=1, description="Results Geoapify is less sure about count as not found."
    )
    geoapify_timeout_seconds: float = setting(10.0, description="HTTP timeout of one request.")
    geoapify_retry_attempts: int = setting(4, description="Attempts on transient errors.")
    geoapify_breaker_failure_threshold: int = setting(
        5, description="Consecutive Geoapify failures that open the circuit breaker."
    )
    geoapify_breaker_reset_seconds: float = setting(
        60.0, description="How long the Geoapify breaker stays open before a trial request."
    )
    surs_population_url: str = setting(
        "https://pxweb.stat.si/SiStatData/api/v1/sl/Data/05C4010S.px",
        description="PxWeb table of SURS with the population and area of municipalities.",
    )
    surs_timeout_seconds: float = setting(30.0, gt=0, description="HTTP timeout of one request.")
    surs_refresh_hours: float = setting(
        168.0,
        gt=0,
        description="How old the population may get before SURS is asked again. New numbers are "
        "published twice a year.",
    )
