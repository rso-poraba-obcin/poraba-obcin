"""reference-ingest: locates the recipients of municipal payments.

Addresses come from `transactions.month.replaced` events and, for older months, from an import
out of analytics-api. They are looked up in the GURS address register (loaded into the
service's own database); Geoapify is asked about the few the register does not have. Other
services get the coordinates over gRPC.

Layout (clean architecture: dependencies point inwards):
    domain.py       addresses, names and matching, no I/O
    ports.py        interfaces the application needs
    application.py  use cases, depend only on domain + ports
    adapters/       implementations of the ports (SQLAlchemy, httpx) and the gRPC servicer
    api.py          HTTP interface (FastAPI routers + request/response schemas)
    main.py         composition root: builds adapters and wires everything together
"""

__version__ = "0.1.0"
