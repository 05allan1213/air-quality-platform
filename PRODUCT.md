# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

The approved local frontend stack is Vue 3, TypeScript, Vite, Vue Router, Pinia, Axios, Element Plus, and ECharts. The backend is the existing Django modular monolith with PostgreSQL as its authoritative business database. These choices come from the approved project design and S08 plan.

## Product Purpose

The platform collects CNEMC observations, normalizes them, saves them in PostgreSQL and presents their history and statistics in the local web application. Its users are the thesis author, local researchers and the campus defense audience.

## Positioning

The sole current baseline is [V4.0](docs/backend-remediation/08.10/02_SYSTEM_DESIGN_V4.md). The national page uses genuine L snapshots. City and station pages follow their own products and observation times. Users can trace displayed values to their acquisition and independently reproduce statistics from the database.

## Operating Context

The ten modules serve observation, research and collection/governance. The app uses Django Session and CSRF on one origin. Within the applicable source conditions, collected data automatically flows through normalization, persistence, analysis and display. Source information records evidence, attribution and actual exceptions. The historical Beijing batch retains its original scope.

## Capabilities and Constraints

Separate L, C, S, T, D, H and F. Use reliable identities, compatible windows and stated coverage. Preserve real peaks, missingness and revision history. Show usable observations where other products, locations or expected counts are missing. UseGrant and production acceptance gates are retired in the V4.0 design. Implementation and real data coverage are tracked in the [08.10 ledger](docs/backend-remediation/08.10/MASTER_TRACKER.md).

## Frontend

The approved frontend is the separate `air-quality-frontend` repository at `93b4116`. Use its `DESIGN.md`. Stage 08.10 binds real data to the existing pages and verifies targeted consumption. Stage 09 covers complete ten-module browser workflows and visual regression.

## Accessibility & Inclusion

The frontend design specification adopts applicable WCAG 2.2 AA checks, including keyboard operation, visible focus, responsive layouts, readable chart alternatives, and reduced-motion behavior.
