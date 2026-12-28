---
id: kb-template-and-standards
title: Trimble IoT Knowledge Base Template and Content Standards
category: standards
domain: iot
status: active
last_updated: 2026-12-08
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
- **Explicit gap markers:** When behavior, thresholds, or production infrastructure settings are unavailable or ambiguous, explicitly mark them inline with `[Requires Clarification: <short summary of what needs clarification>]` so every chunk states exactly what is unknown.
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
| `category` | Yes | One of `index`, `standards`, `foundation`, or `feature`. |
| `domain` | Yes | Primary domain area (for example, `iot`, `messaging`, `ota`, `telemetry`, `security`). |
| `services` | Recommended | List of IoT control-plane or background services covered by the document. |
| `status` | Yes | `foundational`, `active`, `draft`, or `needs-clarification`. |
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

### 9. Items Requiring Clarification
- Bulleted list of `[Requires Clarification]` items discovered during analysis that need confirmation from product, engineering, or infrastructure owners.

### 10. Related Knowledge Base Documents
- Relative links to related foundational and feature documents inside this Knowledge Base.

## Related Knowledge Base Documents

- [Trimble IoT Knowledge Base Index](../README.md)
- [Feature Knowledge Index](../features/README.md)
