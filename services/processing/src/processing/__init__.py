"""processing: parses raw payment files and owns the event store.

Layout (clean architecture):
    domain.py        stored events + pure projection functions
    parsing.py       XLSX parsing
    application.py   use cases (event handlers), depend on ports only
    adapters/        Postgres event store + read models
    api.py           query endpoints (CQRS read side) and admin (replay)
    main.py          composition root
"""

__version__ = "0.1.0"
