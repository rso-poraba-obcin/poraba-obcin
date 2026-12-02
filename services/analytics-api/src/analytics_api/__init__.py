"""analytics-api: the read side (CQRS) that the UI talks to.

Consumes `transactions.month.replaced` from processing and keeps aggregates shaped for
the UI: totals per municipality and month (gross and by category) and spending per
recipient. It never reads processing's database; everything arrives as events, so the
whole database can be dropped and rebuilt by reprocessing in processing.

Layout (clean architecture):
    application.py   event handler (use case), depends on the repository port only
    adapters/        SQLAlchemy tables + repository
    api.py           REST endpoints for the UI
    main.py          composition root
"""

__version__ = "0.1.0"
