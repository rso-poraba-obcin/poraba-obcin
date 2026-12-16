"""tzijz-ingest: fetches municipal payments (UJP TZIJZ) and archives raw files.

Layout (clean architecture: dependencies point inwards):
    domain.py       entities and value objects, no I/O
    ports.py        interfaces the application needs (UJP source, raw store, repository, events)
    application.py  use cases, depend only on domain + ports
    adapters/       implementations of the ports (httpx, Azure Blob, SQLAlchemy, NATS)
    api.py          HTTP interface (FastAPI routers + request/response schemas)
    main.py         composition root: builds adapters and wires everything together
"""

__version__ = "0.1.0"
