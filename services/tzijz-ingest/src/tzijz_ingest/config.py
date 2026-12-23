from poraba_common.config import (
    BlobSettings,
    DatabaseSettings,
    NatsSettings,
    ServiceSettings,
    setting,
)


class Settings(ServiceSettings, DatabaseSettings, NatsSettings, BlobSettings):
    service_name: str = setting("tzijz-ingest", description="Logical service name.")
    ujp_base_url: str = setting(
        "http://mock-ujp",
        description="Base URL of UJP TZIJZ: `https://storitve.ujp.gov.si` for real data, "
        "`http://mock-ujp` for local fixtures.",
    )
    ujp_url_template: str = setting(
        "{base}/{obcina}/{period}.xlsx",
        description="Download URL template. Placeholders: {base}, {obcina} (SURS code), "
        "{period} (YYYY-MM), {davcna} (tax number), {date_from}, {date_to} (DD.MM.YYYY). "
        "Real UJP: `{base}/RPU/zdijz/Excel.aspx?DatumOd={date_from}&DatumDo={date_to}"
        "&Davcna={davcna}`.",
    )
    ujp_min_interval_seconds: float = setting(
        0.0,
        ge=0,
        le=3600,
        allow_inf_nan=False,
        dynamic=True,
        description="Minimum pause between two UJP requests (politeness / rate limit). "
        "Use >= 1 against the real UJP.",
    )
    ujp_downloads_enabled: bool = setting(
        True,
        dynamic=True,
        description="Feature switch for UJP downloads. `false` pauses a running backfill and "
        "rejects single downloads.",
    )
    ujp_timeout_seconds: float = setting(30.0, description="HTTP timeout for one UJP download.")
    ujp_retry_attempts: int = setting(4, description="Attempts per download on transient errors.")
    ujp_breaker_failure_threshold: int = setting(
        5, description="Consecutive UJP failures that open the circuit breaker."
    )
    ujp_breaker_reset_seconds: float = setting(
        60.0, description="How long the UJP breaker stays open before a trial request."
    )
