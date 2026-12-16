"""Shared building blocks for Poraba občin Python microservices.

Modules:
    config      layered settings (env, .env, YAML ConfigMap, config server)    req 14
    logs        structured JSON logging                                         req 19
    metrics     Prometheus metrics                                              req 20
    health      /health/live, /health/ready                                     req 11
    api         FastAPI factory, problem+json errors, OpenAPI conventions       req 5
    context     correlation id + tenant id propagation                          req 10
    events      event envelope and typed payloads                               req 12, 18
    messaging   NATS JetStream publish / durable consumers                      req 18
    resilience  retry + circuit breaker                                         req 13
    db          SQLAlchemy async + Alembic helpers                              req 3
    blob        Azure Blob Storage
"""

__version__ = "0.1.0"
