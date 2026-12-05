# City Air Quality Platform

Use the [V4 system design](docs/SYSTEM_DESIGN.md), [collection contract](docs/COLLECTION.md) and [REST contract](docs/api/v1.md). Keep the matching Vue client's OpenAPI copy byte-identical. Follow [README](README.md) for private local setup and isolated verification.

Preserve the Django modular monolith, PostgreSQL, dedicated Redis, Worker queues and a single registered Beat. Use same-origin sessions, CSRF, named permissions and private ownership. Collection is bounded by the fixed endpoints, verified TLS, budgets, leases and recorded source conditions. Preserve source, batch and revision identity, transactions and missing-value semantics. Keep L/C/S/T/D/H/F domains distinct. Unknown denominators permit descriptive samples. Changes to source data, job schedules or governance in a running business installation require the operator's authorization.

Protect credentials, the current database, data volumes, private input storage and Beat custody. Verify migrations and deployment on a disposable installation. Keep public basemap, font and source attribution. UI work belongs in the separate `../air-quality-frontend` repository under its DESIGN.md.
