---
id: kb-index
title: Trimble IoT Knowledge Base for NexQA
category: index
domain: iot
status: foundational
last_updated: 2026-12-28
tags:
  - nexqa
  - iot
  - knowledge-base
  - index
---

# Trimble IoT Knowledge Base for NexQA

## Purpose

This Knowledge Base provides trusted, functional, QA-oriented system knowledge for **NexQA**, a context-aware QA Agent for the Trimble IoT Platform. It is structured for clean chunking and retrieval-augmented generation (RAG) so NexQA can analyze requirements, identify impacted services, generate test cases, understand cross-service workflows, assess regression risk, and investigate failures.

## Knowledge Base Structure

The Knowledge Base is organized into four top-level areas:

| Directory | Purpose |
| --- | --- |
| `standards/` | Authoring standards, document metadata conventions, and the standard Markdown templates (feature and background service) for incremental updates. |
| `foundation/` | Core platform-wide knowledge covering architecture, services, APIs, data, security, asynchronous events, dependencies, disaster recovery, quotas, and terminology. Companion assets (for example architecture PNG/SVG) live under `foundation/assets/`. |
| `features/` | Feature-level functional specifications added incrementally over time, one primary feature or logical capability per document. Tells the end-to-end business story. |
| `services/` | Deep-dive, integration-contract-level documents for individual background processors (trigger, retry, dead-letter, idempotency, and observable state). Tells what to trigger and check when testing a background service directly. Linked from feature documents rather than duplicating their content. |

## Standards and Authoring Guide

- [Document Template and Content Standards](./standards/template-and-standards.md) — Rules for metadata, headings, RAG chunk independence, QA focus, and marking gaps that require clarification.

## Foundational Documents

| Document | Scope |
| --- | --- |
| [IoT System Overview](./foundation/system-overview.md) | Platform purpose, multi-cloud AWS and Azure model, ownership boundaries, supported protocols, and high-level capabilities. |
| [IoT 2.1 API and AWS MQTT Architecture Diagram](./foundation/architecture-diagram.md) | Full AWS API/MQTT architecture PNG (v7) plus text inventory of every labeled zone, service, store, queue, and DR path. |
| [IoT Services and Components Catalog](./foundation/services-and-components.md) | Control-plane deployables and background processors, their triggers, responsibilities, and outputs. |
| [IoT API Surface Overview](./foundation/api-surface-overview.md) | Functional map of IoT REST APIs, Bootstrap APIs, API flavors, pagination, error contracts, and contract caveats. |
| [OpenAPI Control Plane and Bootstrap (2.1-consolidated)](./foundation/openapi-iot-control-plane-and-bootstrap-api-v2.1.yaml) | Machine-readable OpenAPI 3.0.1 YAML for control-plane and bootstrap routes, schemas, and provider annotations. |
| [IoT Data Model and Persistence](./foundation/data-model-and-persistence.md) | Core entities, resource relationships, logical data stores, retention, and consistency risks. |
| [IoT Authentication and Authorization](./foundation/authentication-and-authorization.md) | API bearer authentication, IAM versus legacy Profiles/Authz authorization, device X.509 and JWT MQTT access, and security QA considerations. |
| [IoT Events and Asynchronous Workflows](./foundation/events-and-async-workflows.md) | End-to-end async flows across queues, streams, rules, and platform events; rollback, delivery, and failure semantics. |
| [IoT Platform Dependencies](./foundation/platform-dependencies.md) | Integration boundaries and failure impacts across TID, IAM, Profiles/Authz, DataOcean, File Service, Trimble Event Service, AWS, and Azure. |
| [IoT Disaster Recovery and Quotas](./foundation/disaster-recovery-and-quotas.md) | Disaster recovery modes, allowed and blocked operations, regional and cloud limits, and throttling rules. |
| [IoT Domain Glossary](./foundation/glossary.md) | Standardized definitions for Trimble IoT domain, feature, and integration terms. |

## Feature Knowledge

- [Feature Knowledge Index](./features/README.md) — Index and incremental backlog for individual feature documents (device lifecycle, messaging, rules/routes, OTA, telemetry LKS, replay, bootstrap, and more).

## Background Service Knowledge

- [Background Service Knowledge Index](./services/README.md) — Index and prioritized backlog for individual background-processor deep-dive documents (trigger contracts, retry/dead-letter behavior, idempotency, and observable state for every AWS Lambda, Azure Function, and long-running worker with no public HTTP surface).

## How to Expand This Knowledge Base Incrementally

When documenting a new IoT feature or requirement:

1. Review the relevant foundational documents above and any existing related documents in `features/` and `services/`.
2. Create or update only the specific feature document under `features/` (one primary feature per document) following [Document Template and Content Standards](./standards/template-and-standards.md).
3. If the feature is backed by a background processor whose trigger/retry/dead-letter/idempotency behavior is non-trivial or shared by multiple features, create or update its document under `services/` following the [Standard Background Service Document Template](./standards/template-and-standards.md#standard-background-service-document-template), and link to it from the feature document instead of duplicating that detail.
4. Update the relevant foundational documents only when the feature changes platform-wide architecture, services, APIs, entities, events, or dependencies.
5. Update [Feature Knowledge Index](./features/README.md) and, if applicable, [Background Service Knowledge Index](./services/README.md) with links to the new or updated documents.
6. Explicitly mark any undocumented, ambiguous, or externally configured behavior with `[Requires Clarification: <short summary of what needs clarification>]` instead of guessing.
