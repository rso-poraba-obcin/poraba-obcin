from poraba_common.config import DatabaseSettings, NatsSettings, ServiceSettings, setting


class Settings(ServiceSettings, DatabaseSettings, NatsSettings):
    service_name: str = setting("analytics-api", description="Logical service name.")
    consumer_durable_name: str = setting(
        "analytics", description="JetStream durable consumer name for transactions.month.replaced."
    )
