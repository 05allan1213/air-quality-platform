# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

The approved local frontend stack is Vue 3, TypeScript, Vite, Vue Router, Pinia, Axios, Element Plus, and ECharts. The backend is the existing Django modular monolith with PostgreSQL as its authoritative business database. These choices come from the approved project design and S08 plan.

## Product Purpose

The platform collects CNEMC observations, normalizes them, saves them in PostgreSQL and presents their history and statistics in the local web application. Its users are the thesis author, local researchers and the campus defense audience.

## Positioning

The sole current baseline is [V4.0](docs/SYSTEM_DESIGN.md). The national page uses genuine L snapshots. City and station pages follow their own products and observation times. Users can trace displayed values to their acquisition and independently reproduce statistics from the database.

## Operating Context

The ten modules serve observation, research and collection/governance. The app uses Django Session and CSRF on one origin. Within the applicable source conditions, collected data automatically flows through normalization, persistence, analysis and display. Source information records evidence, attribution and actual exceptions. The historical Beijing batch retains its original scope.

## Capabilities and Constraints

Separate L, C, S, T, D, H and F. Use reliable identities, compatible windows and stated coverage. Preserve real peaks, missingness and revision history. Show usable observations where other products, locations or expected counts are missing. UseGrant and production acceptance gates are retired in the V4.0 design. Implementation and real data coverage are tracked in the 08.10 ledger.

## Frontend

The matching frontend is `air-quality-frontend` at `v1.0.0`. Its DESIGN.md governs the approved Clear Sky Glass presentation. See the [deployment and demonstration guide](README.md).

## Accessibility & Inclusion

The frontend design specification adopts applicable WCAG 2.2 AA checks, including keyboard operation, visible focus, responsive layouts, readable chart alternatives, and reduced-motion behavior.
