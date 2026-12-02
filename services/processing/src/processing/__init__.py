"""processing: parses raw payment files, categorises payments and owns the event store.

Layout (clean architecture):
    parsing.py         XLSX -> payments (UJP TZIJZ export layout)
    classification.py  rule-based categories: spending / salary / tax / own
    transactions.py    categorise + summarise a month (-> transactions.month.replaced)
    domain.py          stored events + pure projection functions
    application.py     use cases: process a month, handle tzijz.month.fetched, reprocess
    adapters/          Postgres event store, payments read model (COPY)
    api.py             query endpoints (months, payments) and admin (replay, reprocess)
    main.py            composition root
"""

__version__ = "0.1.0"
