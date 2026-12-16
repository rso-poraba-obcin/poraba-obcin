from analytics_api.adapters.tables import Base
from analytics_api.config import Settings
from poraba_common.db import run_alembic_online

run_alembic_online(Settings().database_url, Base.metadata)
