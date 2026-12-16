from poraba_common.db import run_alembic_online
from processing.adapters.tables import Base
from processing.config import Settings

run_alembic_online(Settings().database_url, Base.metadata)
