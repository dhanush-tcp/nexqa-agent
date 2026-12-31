---
id: feature-telemetry-validation-lks
title: Trimble IoT Telemetry Validation and Last-Known-State (F13)
category: feature
domain: telemetry
services:
 - IoT Control Plane API
 - Telemetry Processor
 - Events Stream Trigger
status: draft
last_updated: 2026-12-28
tags:
 - aws
 - telemetry
 - lks
 - last-known-state
 - schema-validation
 - dead-letter-queue
 - optimistic-locking
 - dynamodb
 - otel
---

# Trimble IoT Telemetry Validation and Last-Known-State (F13)

## Telemetry Validation and LKS Overview and Scope

Telemetry Validation and Last-Known-State (LKS) is the platform capability that turns a device's raw telemetry
publishes into two durable outcomes: a validated, flagged raw event row, and a continuously merged per-device
snapshot of "the last value of everything the device has ever sent." Every device publishes compact telemetry
JSON (a single data span, a tracking update, or a batch of nested spans and/or opaque events) on a single
platform-managed telemetry topic. A background processor validates each message against the platform's
telemetry schema, annotates the originating raw event row with the validation outcome, and merges the message's
readings into a per-device state document using a per-leaf last-write-wins rule. Applications read the current
merged state through a dedicated read API, either as a plain value/metadata snapshot or as an OpenTelemetry
(OTel)-shaped export.

- **Cloud scope: AWS only.** Device telemetry validation and LKS maintenance is an AWS-only capability; the
  platform data model documents LKS as an AWS-scoped entity, and no equivalent Azure IoT Hub pipeline was found
  for this capability. Azure device state is served through the separate Azure Device Twin model, which is
  outside this document's scope.
- **Regions:** LKS state is maintained per region, in a regional store aligned with the same regions used for
  the regional events store (US, AP, EU). A device's region (from its registry record) determines which
  regional LKS store its state lives in.
- **Independent of per-device-group routing rules:** telemetry publishes travel over a single, platform-wide
  telemetry topic that is not scoped to an individual Device Group's custom topic namespace. This is a
  materially different mechanism from the per-group AWS Message Routing Rules covered in
  [AWS Message Routing Rules (F08)](./feature-aws-message-routing-rules.md): a device group does **not** need
  its own F08 rule for telemetry validation or LKS to apply. See
  [Telemetry Validation and LKS End-to-End Workflows](#telemetry-validation-and-lks-end-to-end-workflows) for
  the verified basis for this and the one area of residual uncertainty.
- **Exclusions:** General per-group message routing, archival, and Custom Function actions are F08's scope, not
  this document's. Harvesting and browsing of raw historical events (including the validation flags this
  feature writes) is [Event and Message Harvesting (F15)](./feature-event-message-harvesting.md). The AWS
  device shadow (a separate desired/reported-state construct) and Azure device twin are out of scope.
- **Role in the platform:** This feature is the second AWS-only asynchronous workflow described at a
  platform level in [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md), and
  its stores are documented in [IoT Data Model and Persistence](../foundation/data-model-and-persistence.md).

## Telemetry Validation and LKS Actors and Dependencies

| Actor / Service / Feature | Role in Telemetry Validation and LKS | Impact if Unavailable or Misbehaving |
| --- | --- | --- |
| Field device | Publishes telemetry JSON (data span, tracking update, or batch) to the platform telemetry topic over MQTT. | No telemetry, no state, no raw event. |
| Platform telemetry ingestion rule (AWS IoT Core) | Matches publishes on the fixed platform telemetry topic, writes the raw record into the regional events store, and enqueues an ingest message for the Telemetry Processor. This rule is platform-managed infrastructure, not a resource created through the F08 rule CRUD API. | No raw row, no ingest message — telemetry is silently dropped before the Telemetry Processor ever runs. |
| Telemetry Processor | Consumes the ingest queue in batches with partial-batch failure reporting. Validates each message, flags the raw row, and maintains the per-device LKS document using per-leaf last-write-wins and optimistic version locking. Routes unprocessable (poison) messages to a dedicated dead-letter queue. | Raw rows stay unflagged (`validated` absent); LKS state stops advancing; messages queue up and are eventually redriven or dead-lettered. |
| Regional events store (shared with [F08](./feature-aws-message-routing-rules.md) and [F15](./feature-event-message-harvesting.md)) | Durable raw-row storage. The Telemetry Processor only annotates a row that already exists here — it never creates the row itself. | If the raw row isn't visible yet when the processor runs, the flag write is treated as a transient failure and retried; a row that never arrives blocks validation forever for that message. |
| Regional LKS state store | Holds the one merged document per device (per-leaf values, per-leaf timestamps, version, document-level write time). | LKS reads return "not found" until the first valid message creates the document. |
| IoT Control Plane API | Hosts the LKS read endpoint: resolves the registry device, authorizes the caller, resolves the device's telemetry identifier and region, and projects the stored document (or an OTel export) to the caller. | No way for applications to read current device state (ingestion and merge still continue in the background). |
| [Device Connectivity and MQTT Access (F04)](./feature-device-connectivity-mqtt-access.md) | Devices must be permitted to connect and publish before any telemetry can reach the ingestion rule. | No publishes reach the platform telemetry topic. |
| [Resource Authorization (F03)](./feature-resource-authorization.md) | Backs the Read-permission check on the LKS read endpoint. | Unauthorized callers are denied with 403. |
| [AWS Message Routing Rules (F08)](./feature-aws-message-routing-rules.md) | A device group's own custom rules write into the **same** regional events store used by this feature, but through a separate, group-scoped mechanism. F08's rules are not a prerequisite for this feature. | Not applicable to telemetry validation/LKS; F08 unavailability only affects a group's own custom-routed messages. |
| [Event and Message Harvesting (F15)](./feature-event-message-harvesting.md) | Reads the same regional events store, including the `validated`/`schemaValid`/error fields this feature writes, for historical event browsing. | Historical/audit visibility into validation outcomes is lost; live ingestion and LKS merge are unaffected. |

## Telemetry Validation and LKS Read API Contract

| Method & Path | Purpose | Authorization | Key Inputs | Success | Key Errors |
| --- | --- | --- | --- | --- | --- |
| `GET /iot/v2.1/devices/{deviceId}/last_known_state` | Returns the device's current merged telemetry state. | Read permission on the Devices resource type, scoped to the device and its parent Device Group(s) (same model as other device-level reads). | `deviceId` (registry GUID, route); optional `format` query parameter (`otel` or `raw`). | `200` with the state payload (see below). | `400` invalid `format` value; `403` not authorized; `404` device not configured for state retrieval, missing region, region not supported, or no state document exists yet; `500` unexpected backend failure. |

- **Default response shape is the OTel export, not the plain state document.** When `format` is omitted, or is
  explicitly `otel`, the response body is an OpenTelemetry-shaped JSON export of the current state (built from
  the same stored value/metadata trees). Only `format=raw` returns the plain projection: `deviceId` (the route's
  registry GUID, never the internal telemetry identifier), `state` (the current value of every key the device
  has sent), `metadata` (a tree mirroring `state`'s shape, with every leaf wrapped as a timestamp object), and
  `timestamp` (the document's last write time). This default-to-OTel behavior is a verified, easy-to-miss detail
  for QA: a caller that expects the plain shape and omits `format` will receive OTel JSON instead.
- **No cloud-specific request/response differences**: this endpoint is AWS-only; there is no Azure equivalent
  covered by this document.
- **Resolution path before any store read**: the registry device is loaded, the caller's Read permission is
  checked against the device and its group(s), then the device's internal telemetry identifier and region are
  resolved from the registry record before the regional state store is queried. A `404` can therefore come from
  either the registry resolution step or the absence of a state document — both are "not found" outcomes to the
  caller, but QA should distinguish them when diagnosing a failure (see the error table in
  [Telemetry Validation and LKS Failure Handling, Dead-Lettering, and Edge Cases](#telemetry-validation-and-lks-failure-handling-dead-lettering-and-edge-cases)).

## Telemetry Validation and LKS Schema Validation Rules

Every ingested message is validated against the platform telemetry schema before it is allowed to affect the
LKS document. The schema is a deliberate superset: unknown/custom keys are always allowed, so onboarding a new
device team's custom fields is not a validation concern. Validation instead focuses on message shape and a set
of structural guards:

| Rule | Verified Behavior |
| --- | --- |
| Message type (`t`) | `0` = a single data span (default), `1` = a batch of nested spans (`tele[]`) and/or opaque events (`evts[]`), `2` = a tracking update (treated like a data span). |
| Device type (`d`) and schema version (`v`) | Both optional integers with platform defaults; a non-default device type must be one the schema's producer has explicitly admitted (an un-admitted device type is rejected, not silently accepted). |
| Cross-type key guard | Batch-only keys (`evts`, `tele`) are rejected outside a batch message; known data-span/position/metric keys are rejected at the root of a batch message (they would otherwise be silently unusable by the merge model). |
| Duplicate JSON keys | Rejected — a duplicate key is legal JSON but ambiguous, and the platform has observed producers sending conflicting duplicate values for the same key. |
| Key text | Empty keys and keys containing control characters are rejected (they would become unusable or colliding storage attribute names). |
| Nesting depth | Payloads nested beyond a fixed maximum depth are rejected; deeper nesting could never be written to the state store regardless of validity. |
| `spt` (span/reading timestamp) | Optional per span; when present it must be a plain integer millisecond timestamp. A non-integer-looking `spt` is rejected. When absent, the message falls back to a batch-level timestamp or the server's receive time. A `spt` that looks like it is in seconds rather than milliseconds (implausibly old) is accepted with a warning rather than rejected, because it self-heals once a correctly-stamped reading arrives. A future-dated `spt` is also accepted, not rejected. |
| `_lks` replace envelope shape | A property may be submitted as `{ "_lks": {"mode": "replace"}, "value": … }` to request a wholesale replace instead of a per-leaf merge. Any object containing an `_lks` key that does not match this exact shape (wrong members, unknown mode, or an `_lks` envelope used as an array element) is rejected. |
| Batch event items (`evts[]`) | Stored as opaque pass-through objects — not individually field-validated, and they never feed the LKS document. Only `tele[]` items and `t=0`/`t=2` data spans are schema-validated and feed state. |

### Telemetry Validation Outcome Flags

Every message's validation outcome is written back onto the raw event row it originated from (the row written
by the platform's telemetry ingestion path, or by a device group's own routing rule when the same raw store is
shared — see [Telemetry Validation and LKS End-to-End Workflows](#telemetry-validation-and-lks-end-to-end-workflows)).

| Flag / Field | Meaning | QA-Visible Source |
| --- | --- | --- |
| `validated` | The Telemetry Processor has examined this row (set regardless of outcome). | Harvested event record ([F15](./feature-event-message-harvesting.md)). |
| `schemaValid` | `true` when the message passed every schema and structural check; `false` when any check failed. | Harvested event record; also implicitly whether the message affected the LKS document. |
| Validation errors / error count | When invalid, a bounded list of path + message violations plus a total violation count (the list is capped; the count reflects the true total even when the list is truncated). | Harvested event record. |
| Validated-at timestamp | Server time the validation outcome was written. | Harvested event record. |
| Processing-error annotation | A best-effort note added to an already-`schemaValid=true` row when the **state write** later fails terminally (not a schema problem — see the dead-letter table). | Harvested event record; primary triage should still rely on the dead-letter queue. |

A message that is schema-valid but contributes no data (for example, a batch containing only opaque events, or
an envelope with no leaf values) is marked valid and simply does not produce a state write — it is not an error
condition.

## Telemetry Validation and LKS Merge Rules

The merged per-device state document follows the same value-tree-plus-metadata-tree convention used by AWS IoT
Device Shadow and Azure IoT Hub Device Twin: a `state` tree holding the current value of every key the device
has ever sent, and a structurally identical `metadata` tree whose leaves hold the device reading timestamp
(`spt`) that produced the corresponding `state` value, plus a document-level `version` counter and last-write
time.

| Rule | Verified Behavior |
| --- | --- |
| Merge unit is the leaf | Scalars and **arrays** are leaves — an array is replaced atomically as a whole; there is no item-level array merging. Objects are not leaves; they merge member-by-member. |
| Per-leaf last-write-wins (LWW) | A leaf is updated only if the incoming device reading timestamp (`spt`) is newer than (or equal to, for idempotent redelivery) the timestamp currently stored for that exact leaf. An older reading for a leaf that already has a newer stored value is dropped for that leaf only. |
| New keys are never dropped | A key the device has never sent before is always stored on first observation, regardless of how old its timestamp looks — the first observation is by definition the last known value for that key. |
| Sibling preservation | A nested object arriving with only some of its members (for example, one interface's signal-strength reading inside a per-interface map) merges into the existing object; sibling members from earlier messages are not erased. |
| `_lks` replace (scoped wholesale replace) | A property submitted with the `_lks` replace envelope replaces that entire subtree: members the new value omits are deleted. This is the platform's only deletion mechanism — a member can only disappear from state by being omitted from an explicit replace, never by simply not being resent. The replace wins only if its timestamp is newer than every leaf currently stored anywhere inside the subtree it targets; an older replace never damages newer data underneath it. An empty replace value still records its timestamp at the (now-empty) subtree, so an older message cannot later appear to "restore" what was deliberately cleared. |
| Shape transitions (scalar ↔ object) | When a leaf's stored shape changes (a scalar becomes an object, or vice versa), the transition is resolved the same way as a replace: it wins only if newer than the maximum timestamp found anywhere in the previously stored subtree. |
| Event-only batches never touch the document | A batch containing only opaque events (no `tele[]` spans) is validated and flagged, but the LKS document — including its document-level last-write time — is left completely untouched. Event history must be read from the raw events store via [F15](./feature-event-message-harvesting.md). |
| Document freshness is per-leaf, not whole-document | There is deliberately no whole-document freshness guarantee: different keys in the same document can legitimately reflect very different reading times. Consumers must compare each leaf's own metadata timestamp, not the document-level write time, to judge that key's staleness. |

### Telemetry Validation and LKS Concurrency and Locking

| Rule | Verified Behavior |
| --- | --- |
| Optimistic version lock | The document carries a `version` counter that increments by one on every applied write. Concurrent updates for the same device are not serialized by any external lock — a losing writer detects the conflicting version and recomputes. |
| Fast path vs. merge fallback | A per-leaf conditional write is attempted first (no read required). If every targeted leaf's condition holds, the write applies directly. If any leaf's condition fails (an out-of-order reading, or a value/shape conflict), the processor falls back to reading the current document, recomputing the per-leaf winners against it, and writing those winners back under the version it just read. |
| Bootstrap | If no document exists yet for a device, the first valid message creates it outright (conditional create); losing a concurrent bootstrap race falls through to the same merge-fallback path as a normal conflict. |
| Retry bound on lock loss | The merge-fallback path retries a bounded number of times when its version-conditioned write loses a race. Exhausting the retry budget is treated as a transient failure and the message is redriven for later reprocessing — it is not dropped and not dead-lettered. |
| Large updates are chunked | A single message's set of leaf updates for one device can be split into multiple underlying writes when it is large, to stay within the state store's per-write size and expression limits. A later chunk failing terminally does not undo chunks that already applied — see the partial-apply note in the dead-letter table below. |
| Duplicate/out-of-order safety | Every write path is designed so that redelivering the same message, or delivering messages out of order, converges to the same result as if they had arrived once, in order: equal timestamps rewrite idempotently, older timestamps lose per leaf, and a fully-stale message is a safe no-op rather than an error. |

## Telemetry and LKS Data and Persistence Behavior

- **Raw telemetry event row** — one row per ingested message, in the same regional events store used by
  [F08](./feature-aws-message-routing-rules.md)'s default storage action and read by
  [F15](./feature-event-message-harvesting.md). This feature only reads and annotates that row (`validated`,
  `schemaValid`, validation errors, validated-at time, and the best-effort processing-error annotation); it
  never originates the row.
- **Per-device LKS document** — exactly one document per device, keyed by the device's internal telemetry
  identifier (distinct from the device's registry GUID — the read API resolves between the two). Holds the
  `state` value tree, the structurally mirrored `metadata` timestamp tree, a `version` counter, and the
  document's last server write time. There is no separate history of prior states; every write overwrites the
  affected leaves of the single current document.
- **Regional placement** — the LKS document lives in the region-specific store matching the device's registered
  region (US, AP, or EU), the same regional split used by the events store.
- **Retention** — no expiration was found on the LKS document itself; it persists and is continuously
  overwritten as long as the device keeps sending telemetry. (Contrast with the raw events store, whose
  time-to-live and metrics aggregation are handled by the Events Stream Trigger described in
  [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md) — that TTL applies to
  the raw row, not to the LKS document.)
- **Consistency and ordering** — at-least-once delivery end to end; no ordering guarantee is provided by the
  ingest transport itself. Correctness instead comes from the per-leaf LWW and optimistic-locking rules above,
  not from message ordering. The raw-row flag write and the LKS state write are two separate, non-atomic writes
  to two separate stores; a batch can advance one without the other if a failure occurs between them (the
  retry/dead-letter behavior below governs which one is retried).

## Telemetry Validation and LKS End-to-End Workflows

### Telemetry Validation and LKS Ingestion and Merge Workflow

1. A device publishes a telemetry message (data span, tracking update, or batch) to the single platform-managed
   telemetry topic, after connecting under [Device Connectivity and MQTT Access (F04)](./feature-device-connectivity-mqtt-access.md).
2. A platform-managed AWS IoT Core rule matching that fixed topic writes the raw record into the regional events
   store and enqueues an ingest message for the Telemetry Processor. **Verified basis for independence from
   F08:** device-provisioning automation that exercises this feature publishes to a fixed, literal platform
   telemetry topic — not to a topic namespaced under any specific Device Group — and the per-group rule CRUD
   path ([F08](./feature-aws-message-routing-rules.md)) does not add any action that enqueues to this ingest
   path. A device group therefore does not need a configured F08 rule for its telemetry to be validated and
   merged into LKS. **Residual uncertainty (flagged, not verified):** the exact infrastructure definition of
   this platform-managed rule (how it is provisioned and whether any group-level opt-out exists) lives outside
   the two application repositories inspected for this document; only its observable behavior — a fixed topic,
   independent of per-group rule configuration — is verified.
3. The Telemetry Processor consumes the ingest queue in batches (with per-record partial-batch failure
   reporting) and, for each unique message: validates it against the schema and structural guards described in
   [Telemetry Validation and LKS Schema Validation Rules](#telemetry-validation-and-lks-schema-validation-rules),
   then annotates the raw row with the outcome.
4. If the message is invalid, processing for that message stops here: the raw row stays flagged
   `schemaValid=false` with its violation details, and nothing reaches the LKS document.
5. If the message is valid and contributes at least one leaf value, its readings are grouped with any other
   valid messages for the same device in the same batch, then merged into that device's LKS document using the
   per-leaf rules in [Telemetry Validation and LKS Merge Rules](#telemetry-validation-and-lks-merge-rules) and
   the concurrency handling in
   [Telemetry Validation and LKS Concurrency and Locking](#telemetry-validation-and-lks-concurrency-and-locking).
6. Applications read the current state at any time through
   [Telemetry Validation and LKS Read API Contract](#telemetry-validation-and-lks-read-api-contract); there is
   no push notification when the document changes.

### Telemetry Validation and LKS Dead-Letter and Partial-Batch Retry Workflow

| Failure Category | Trigger | Where It Lands | Effect on the Batch |
| --- | --- | --- | --- |
| Poison at validation entry | Malformed message body, missing/blank device or trace identifier, or an oversized/control-character envelope field — all checked before any store write. | Dedicated telemetry dead-letter queue, with structured attributes describing the error type, reason, and originating message, body kept intact for later replay. | That message is removed from the batch and parked; the rest of the batch continues normally. No raw-row annotation is attempted (there is deliberately no `schemaValid=true` row left behind for an unprocessable message). |
| Quarantine-in-place (schema/structural invalid) | Any schema or structural guard violation. | The raw row itself, flagged `schemaValid=false` with its violation list — **not** the dead-letter queue. | The message is considered settled (not retried); it simply never reaches the LKS document. Replayable only by the producer resending a corrected message. |
| Terminal state-write rejection | The merged write for a device is rejected outright by the state store for a reason no retry could fix (for example, exceeding the store's maximum item size). | Dead-letter queue, with the real rejection reason; the raw row (already flagged `schemaValid=true`) also gets a best-effort processing-error annotation. | The device's LKS document can no longer accept this update until the underlying condition is resolved; a write split into multiple chunks may be **partially applied** — chunks preceding the rejected one can already be committed. |
| Transient failure | AWS throttling/timeouts, the raw row not yet being visible when the flag write runs, or exhausting the optimistic-lock retry budget. | Reported back to the ingest queue as a partial-batch item failure; the underlying queue's own redrive policy governs how many times it is retried before moving to an infrastructure-level redrive queue (separate from the application-level dead-letter queue above). | Only the failed message(s) are redelivered; successfully processed and already-dead-lettered/quarantined messages in the same batch are not reprocessed. |
| Lambda time-budget exhaustion mid-batch | The batch is taking too long relative to the function's remaining execution time. | Unfinished messages are returned as partial-batch failures for redrive; already-settled messages in the same batch keep their outcome. | Partial progress is preserved; nothing already completed is redone. |

- **Partial-batch retry is message-level, not batch-level.** A batch that contains a mix of valid, invalid,
  poison, and transiently-failing messages produces a mix of outcomes in one invocation: only the transient
  failures come back for redelivery.
- **Exact duplicate collapsing.** Byte-identical duplicate messages that arrive together in one batch (a known
  side effect of at-least-once delivery) are processed once; every duplicate copy shares that single outcome.
- **No automatic reconciliation of the dead-letter queue.** No separate processor was found that replays or
  reclassifies entries from the telemetry dead-letter queue; triage is expected to be manual (flagged as an
  observed gap, not a confirmed design decision).

## Telemetry Validation and LKS Failure Handling, Dead-Lettering, and Edge Cases

| Scenario | Verified Behavior |
| --- | --- |
| `format` query value other than `otel` or `raw` on the read API | `400` validation error. |
| Caller lacks Read permission on the device/group | `403`. |
| Registry device has no linked telemetry identifier | `404`, device not configured for state retrieval. |
| Registry device is missing a region | `404`, region required. |
| Device's region has no mapped regional LKS store | `404`, region not supported. |
| Device has never sent a valid telemetry message (no document yet) | `404`, state not found. |
| Device sends a message with `spt` that looks like POSIX seconds instead of milliseconds | Accepted and stored as-is (not rejected); a warning is logged so the producer can be alerted, and any later correctly-stamped reading will win the per-leaf comparison regardless. |
| Device sends a message with a future-dated `spt` | Accepted and stored (not rejected); self-heals under LWW once correctly-timed readings arrive. |
| A batch mixes opaque events and data spans | The events are stored for history only; the data spans are validated and merged into LKS as normal; the presence of events does not block or alter the spans' merge outcome. |
| A message replaces a subtree with `_lks` and another message in the **same batch** updates a leaf underneath that same subtree | The processor cannot express both in one atomic write; it falls back to applying the batch's spans sequentially in timestamp order rather than as one combined write — a documented, intentional rare-path behavior, not a failure. |
| A single message's leaf-update set is large enough to require multiple underlying writes | Chunked; see the partial-apply note in the dead-letter table — a terminal failure partway through leaves earlier chunks applied. |
| A device team's custom device-type identifier has never been admitted to the schema | Rejected at validation (quarantined in place) until the schema is explicitly updated to admit it — the payload's *fields* remain a free-form superset regardless, only the device-type identifier itself is gated. |
| Known accepted limitation | There is no whole-document freshness signal; a consumer must evaluate per-leaf metadata timestamps individually, never the document's single last-write time, to judge any one key's staleness. |

## Telemetry Validation and LKS QA Considerations

- **Positive scenarios:** Send an in-order data span for a brand-new device and confirm document bootstrap,
  correct `state`/`metadata` shape, and `version` starting at its initial value. Send a follow-up span with a
  newer timestamp touching only some keys and confirm untouched sibling keys and nested object members survive
  unchanged. Send a batch mixing `tele[]` spans and `evts[]` events and confirm only the spans affect LKS. Read
  the state both with `format=raw` and with `format` omitted/`otel` and confirm the two very different response
  shapes.
- **Negative scenarios:** Send payloads with duplicate JSON keys, control characters in a key, nesting beyond
  the allowed depth, a malformed or array-nested `_lks` envelope, and a non-integer `spt`; confirm each is
  quarantined in place (`schemaValid=false` with violation detail) and never reaches LKS. Send a message with a
  missing or blank device/trace identifier and confirm it reaches the dead-letter queue instead, with no raw
  row left in a misleadingly "validated" state. Call the read API for a device with no linked telemetry
  identifier, a missing region, an unsupported region, and a device that has never sent telemetry — confirm the
  correct distinct `404` reason for each, and call it without Read permission to confirm `403`.
- **Boundary scenarios:** A `spt` right at the "looks like seconds" threshold, a leaf update at the maximum
  nesting depth boundary, a single message with enough leaf updates to force write chunking, and a batch
  containing only events (confirm `updatedAt`/`version` do not move at all).
- **Integration scenarios:** Publish telemetry for a device whose group has **no** AWS Message Routing Rule
  configured at all and confirm validation and LKS merge still proceed normally (the cross-feature independence
  from [F08](./feature-aws-message-routing-rules.md) described above). Cross-check a message's validation flags
  through the [F15](./feature-event-message-harvesting.md) harvesting API against the LKS document the same
  message should have produced. Send duplicate (replayed) and out-of-order messages for one device and confirm
  convergence to the same final per-leaf state regardless of delivery order. Fire concurrent updates for the
  same device from two sources and confirm the optimistic-lock retry converges without a lost update.
- **Regression hotspots:** The default-to-OTel response shape on the read API when `format` is omitted (a
  frequent source of consumer confusion). The distinction between dead-lettered (poison) and quarantined-in-
  place (schema-invalid) outcomes — they are not interchangeable for triage. Partial chunk application on a
  terminal state-write rejection. The platform telemetry topic's independence from a device group's F08 rule
  configuration, given the residual infrastructure-ownership uncertainty noted in the workflow section above.

## Related Knowledge Base Documents

- [AWS Message Routing Rules (F08)](./feature-aws-message-routing-rules.md)
- [Event and Message Harvesting (F15)](./feature-event-message-harvesting.md)
- [Device Connectivity and MQTT Access Control (F04)](./feature-device-connectivity-mqtt-access.md)
- [Resource Authorization and IAM Migration (F03)](./feature-resource-authorization.md)
- [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md)
- [IoT Data Model and Persistence](../foundation/data-model-and-persistence.md)
- [IoT Services and Components Catalog](../foundation/services-and-components.md)
