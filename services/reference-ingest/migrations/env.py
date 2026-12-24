from poraba_common.db import run_alembic_online
from reference_ingest.adapters.tables import Base
from reference_ingest.config import Settings

run_alembic_online(Settings().database_url, Base.metadata)
