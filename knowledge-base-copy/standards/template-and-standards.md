---
id: kb-template-and-standards
title: Trimble IoT Knowledge Base Template and Content Standards
category: standards
domain: iot
status: active
last_updated: 2026-12-28
tags:
  - standards
  - template
  - rag
  - qa-knowledge
---

# Trimble IoT Knowledge Base Template and Content Standards

## Purpose

This document defines the structure, metadata, writing rules, and standard template for all Markdown documents in the Trimble IoT Knowledge Base. Following these standards keeps documents concise, accurate, maintainable, and optimized for RAG chunking and retrieval.

## Core Content Principles

All Knowledge Base documents must follow these rules:

- **Markdown primary:** Store knowledge as plain Markdown files. Companion binary assets (architecture diagrams as PNG/SVG, and optional editable diagram sources) may live under `foundation/assets/` when paired with a Markdown inventory that restates every important labeled component for RAG retrieval. Do not add orphan images with no Markdown companion.
- **QA functional focus:** Explain what the system does, how components interact, what rules and validations apply, what state transitions occur, and what QA risks exist.
- **No code or internal implementation details:** Never include source code, code snippets, programming examples, internal class names, method names, or internal code architecture details.
- **No repository paths or external reference lists:** Do not include source file paths, line numbers, repository citations, or external reference sections. Link only to related documents inside this Knowledge Base.
- **Verified facts only:** Document only behavior verified through documentation or application inspection. Never invent or speculate about undocumented behavior.
- **Single source of truth:** Keep one primary topic or feature per document and link to related documents instead of duplicating content.

## RAG Retrieval and Chunking Guidelines

To maximize retrieval accuracy when chunks are fetched independently:

- **Use descriptive headings:** Include the relevant service, API, entity, or feature name in every H2 and H3 heading (for example, `## AWS IoT Rules Business Rules and Validations` rather than `## Business Rules`).
- **Make sections self-contained:** Ensure each section makes sense on its own without relying on pronouns like "it" or "this service" referring back to an earlier section.
- **Group rules with validations:** Keep preconditions, business rules, limits, and expected error outcomes together under the capability they govern.
- **Describe workflows sequentially:** Present multi-step and cross-service workflows as numbered steps showing trigger, participating services, state changes, and failure outcomes.
- **Use tables for structured mappings:** Use concise Markdown tables for endpoints, services, state transitions, quotas, error outcomes, and dependency matrices.
- **Keep documents focused and bounded:** Split large topics into separate feature documents rather than creating monolithic pages.

## Metadata Convention

Every Knowledge Base Markdown document begins with a YAML frontmatter block containing the following fields:

| Field | Required | Description |
| --- | --- | --- |
| `id` | Yes | Unique kebab-case identifier for the document (for example, `foundation-system-overview` or `feature-device-lifecycle`). |
| `title` | Yes | Clear, descriptive document title containing the IoT domain and topic name. |
| `category` | Yes | One of `index`, `standards`, `foundation`, `feature`, or `service`. |
| `domain` | Yes | Primary domain area (for example, `iot`, `messaging`, `ota`, `telemetry`, `security`). |
| `services` | Recommended | List of IoT control-plane or background services covered by the document. |
| `status` | Yes | `foundational`, `active`, or `draft`. |
| `last_updated` | Yes | ISO date (`YYYY-MM-DD`) of the most recent verified update. |
| `tags` | Yes | Concise lowercase keywords aiding search and filtering. |

## Standard Feature Document Template

When adding a new feature document under `features/`, use the following section order and adapt only where a section genuinely does not apply:

### 1. Feature Overview and Scope
- What the feature does in plain functional terms.
- Supported cloud providers (`AWS`, `Azure`, or both), supported regions, and any explicit exclusions.
- High-level role in the IoT platform and links to related foundational or feature documents.

### 2. Impacted Services and Components
- Table listing each participating control-plane service, background processor, and external platform dependency with its role in this feature.
- For any background processor that has a published document under `services/`, link to it instead of restating its trigger, retry, or dead-letter behavior here. Keep only the one-line role this feature needs; the integration contract lives in the service document (single source of truth).

### 3. API Contracts and Inputs
- Table of relevant endpoints (HTTP method, path, purpose, authentication/authorization requirement, key inputs, success status/outcome, and key error statuses).
- Note any cloud-specific request or response differences.

### 4. Business Rules, Validations, and State Transitions
- Mandatory preconditions (such as IAM registration or parent group existence).
- Validation rules, uniqueness constraints, quotas, and boundaries.
- Lifecycle states and allowed/disallowed state transitions.

### 5. Data and Persistence Behavior
- Logical entities and stores created, read, updated, or deleted.
- Relationship edges, retention/TTL expectations, and eventual-consistency or ordering behavior.

### 6. End-to-End Workflows and Asynchronous Events
- Numbered sequence for primary happy-path flows and key alternate flows.
- Asynchronous queues, streams, rules, or platform events triggered, along with delivery, retry, compensation/rollback, and dead-letter behavior.

### 7. Error Handling and Edge Cases
- Expected behavior for invalid inputs, unauthorized requests, missing dependencies, cloud throttling, partial failures, and disaster-recovery mode.
- Known accepted limitations or platform quirks.

### 8. QA Considerations
- **Positive scenarios:** Core functional flows and cloud parity checks.
- **Negative scenarios:** Validation failures, authorization denials, missing prerequisites, and invalid state transitions.
- **Boundary scenarios:** Quotas, timeouts, payload/size limits, pagination boundaries, and rate limits.
- **Integration scenarios:** Cross-service async handoffs, IAM/Profiles/TID/DataOcean dependencies, and multi-group or multi-region behavior.
- **Regression hotspots:** Areas with known drift, eventual consistency, non-atomic writes, or legacy interaction.

### 9. Related Knowledge Base Documents
- Relative links to related foundational and feature documents inside this Knowledge Base.

## Standard Background Service Document Template

Background processors (AWS Lambdas, Azure Functions, and long-running workers with no public HTTP surface) need a different depth than a feature document: the integration contract (trigger, retry, dead-letter, idempotency, ordering, and observable state) rather than an API/business narrative. Use a dedicated document under `services/` whenever a background processor is shared by more than one feature, or when its trigger/failure/retry behavior is non-trivial enough that a one-line row in a feature document's "Impacted Services" table would lose important QA-relevant detail.

A `services/` document does not repeat the business narrative already told in its owning feature document(s); it links back to them instead. Pair AWS Lambda DL/dead-letter processors (for example, an `*OutboundDLProcessor` or `*LicenseEventsDLProcessor`) with their primary processor in the same document rather than creating a separate one, unless the dead-letter processor has materially different business logic worth its own document.

When adding a new service document under `services/`, use the following section order and adapt only where a section genuinely does not apply:

### 1. Service Overview and Ownership
- Runtime model (AWS Lambda, Azure Function, long-running container/worker), deployment name if relevant to QA (for example, queue or function name), and which repository it lives in.
- Which feature(s) this service belongs to, with links. A service with more than one owning feature must list all of them.
- One-paragraph plain-language purpose.

### 2. Trigger Contract
- Exact trigger source: queue name, stream/table, Event Hub, blob path, IoT Rule, or platform event subscription.
- Delivery model: single-record vs. batch, partial-batch-failure reporting, FIFO/ordering guarantees, polling vs. push.
- Expected payload shape in functional terms (what fields matter, not code/schema syntax).

### 3. Upstream Dependencies
- What produces the trigger: which API call, which other service, or which platform event, and under what condition it fires (or does not fire).
- Preconditions that must hold for the trigger to arrive at all.

### 4. Processing Steps
- Numbered functional steps the service performs on a successful run, in QA-readable language (no code or class names).
- Any branching logic tied to cloud provider, region, or feature flag.

### 5. Downstream Outputs and Side Effects
- Stores, tables, or collections written, and which fields/records only this service owns.
- Messages, events, or notifications emitted, and which services or external consumers receive them.

### 6. Failure, Retry, and Dead-Letter Behavior
- What happens on a transient failure: retry count/backoff where known from the inspected repos or infrastructure definitions.
- Dead-letter destination (queue, hub, table) and what a QA engineer should expect to find there.
- Any self-healing, suppression, or reconciliation logic (for example, suppressing false-positive dead-letter entries).
- Poison-message / partial-batch behavior if applicable.

### 7. Idempotency and Ordering
- Whether reprocessing the same trigger record is safe, and what breaks if it is not.
- Whether message order matters for correctness, and what enforces or risks that order.

### 8. State Owned and Observable
- Which logical entity/store fields are authoritative here (only this service writes them).
- How a QA engineer can verify success or failure without source access: which store/table to check, which status field/value to expect, which queue depth or dead-letter entry indicates failure.

### 9. Multi-Region, Multi-Group, and DR Behavior
- Region or DR-mode-specific behavior, if applicable; otherwise state "not applicable" explicitly rather than omitting the section.

### 10. Related Knowledge Base Documents
- Links to the owning feature document(s), related service documents (for example, a primary processor linking to its paired DL processor), and relevant foundational documents.

## Related Knowledge Base Documents

- [Trimble IoT Knowledge Base Index](../README.md)
- [Feature Knowledge Index](../features/README.md)
- [Background Service Knowledge Index](../services/README.md)
