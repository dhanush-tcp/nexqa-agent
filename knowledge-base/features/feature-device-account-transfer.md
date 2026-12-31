---
id: feature-device-account-transfer
title: Trimble IAM Device Account Transfer
category: feature
domain: provisioning
services:
  - IAM Devices API
  - Scheduled Device Transfer Processor
status: draft
last_updated: 2026-12-30
tags:
  - device-transfer
  - device-ownership
  - iam
  - devices-blu
  - scheduled-transfer
  - eventbridge-scheduler
  - approval-workflow
---

# Trimble IAM Device Account Transfer

## Device Account Transfer Overview and Scope

Device Account Transfer lets an IAM device's **ownership** move from one account to another — for example a dealer selling a device to a customer, or a customer moving a device between its own accounts. Ownership is modeled as a device-to-account **relation** with a status (`COMMITTED`, `PENDING`, `SCHEDULED`, `TRANSFERRED`, `REJECTED`, `CANCELED`, `FAILED`) and an append-only `history` array. All transfer logic lives in the IAM **Devices BLU** (`iam/devices` repository); the asynchronous **scheduled** path is completed by a dedicated background processor ([Scheduled Device Transfer Processor](../services/service-scheduled-device-transfer-processor.md)).

- **In scope:** initiating a transfer (immediate, pending/approval, or date-scheduled), approving/rejecting/canceling a pending or scheduled transfer, dealer/customer business-relation auto-approval, chain transfers (a device transferred A→B→A), transfer status and transfer history queries, and the interaction between transfer and the device block/unblock state.
- **Out of scope (linked):** device block/unblock mechanics and general device CRUD/search ([IAM Device Lifecycle Management](./feature-iam-device-lifecycle-management.md)); device public-key configuration and operational certificate issuance ([Bootstrap and Certificate Rotation](./feature-bootstrap-certificate-rotation.md)); Trimble IoT activation of a device, which is independent of IAM ownership ([Device Activation and Lifecycle](./feature-device-activation-lifecycle.md)); resource permission evaluation itself ([Resource Authorization and IAM Migration](./feature-resource-authorization.md)).

| Scope Item | Detail |
| --- | --- |
| Cloud providers | AWS only (IAM Devices BLU and its background processor are AWS Lambda/SQS/EventBridge Scheduler). |
| Identity systems | IAM only. |
| Regions | `[Requires Clarification: per-region deployment and whether transfer requests can cross device data regions]` |
| Exclusions | Legacy Profiles device transfer is a separate, unrelated mechanism and is not covered here. |

## Device Account Transfer Actors and Dependencies

| Actor / Service / Feature | Role | Impact if Unavailable or Misbehaving |
| --- | --- | --- |
| Source account caller | Initiates a transfer, or approves/rejects a pending transfer directed at them. | — |
| Target account caller | Initiates a transfer, or approves/rejects a pending transfer directed at them. | — |
| IAM Devices BLU | Owns all transfer state transitions, authorization checks, and history bookkeeping on the device-account relation. | Transfers fail entirely. |
| [Resource Authorization](./feature-resource-authorization.md) | Evaluates `TRANSFER` / `TRANSFER_HISTORY` permission per account for the calling subject. | 403 on transfer actions. |
| AWS EventBridge Scheduler | Holds a one-time schedule for each **scheduled** transfer (`startDate` in the future); fires once to deliver a message to the processor's SQS queue. | Scheduled transfer never completes (relation stays `SCHEDULED` indefinitely). |
| [Scheduled Device Transfer Processor](../services/service-scheduled-device-transfer-processor.md) | Consumes the EventBridge-fired SQS message and commits the scheduled transfer (`SCHEDULED`→`COMMITTED`/`TRANSFERRED`) or marks it `FAILED`. | Scheduled transfer stuck in `SCHEDULED`, or incorrectly marked `FAILED` after retries are exhausted. |
| [IAM Device Lifecycle Management](./feature-iam-device-lifecycle-management.md) | A device must exist and not be `BLOCKED` to accept any transfer action. | Transfer rejected (`DEVICE_BLOCKED`). |
| Dealer/Customer account relations (IAM accounts) | Drive the business-relation auto-approval shortcut (a dealer transferring to any of its customers, or a customer transferring back to its original dealer, is auto-approved on the target side). | Auto-approval unavailable; falls back to the pending/approval workflow. |

## Device Account Transfer Functional Capabilities

- **Initiate a transfer** — `POST /devices/{deviceId}/transfer` with `desiredAccountId` (Synchronous). Optional `startDate` (date-scheduled transfer) or `requireApproval=true` query parameter (force the pending/approval workflow even when the caller would otherwise qualify for immediate transfer). `requireApproval` and `startDate` are mutually exclusive.
- **Get active transfer status** — `GET /devices/{deviceId}/transfer` (Synchronous). Returns the in-flight `PENDING` or `SCHEDULED` transfer, if any.
- **Get transfer history** — `GET /devices/{deviceId}/transfer_history` (Synchronous). Returns the account's own `COMMITTED` ownership periods, including ownership obtained via a prior transfer, newest first. **Read-only; not blocked by device `BLOCKED` status** — history remains visible even for a blocked device.
- **Act on a pending/scheduled transfer** — `PUT /devices/{deviceId}/transfer?action=APPROVE|REJECT|CANCEL` (Synchronous). `APPROVE`/`REJECT` apply only to `PENDING` transfers; `CANCEL` applies to both `PENDING` and `SCHEDULED` transfers. A `SCHEDULED` transfer only accepts `CANCEL` — not `APPROVE`/`REJECT`.
- **Scheduled transfer completion** (Asynchronous) — completed by the [Scheduled Device Transfer Processor](../services/service-scheduled-device-transfer-processor.md) when the EventBridge schedule fires.

## Device Account Transfer Business Rules, Validations, and State Transitions

### Device Account Relation Status Model

| Status | Meaning | Visible slots on `include=full` (`self`/`current`/`previous`) |
| --- | --- | --- |
| `COMMITTED` | Account currently owns the device (or owned it historically; multiple `COMMITTED` entries exist in history over time). | self, current, previous |
| `PENDING` | A transfer to/from this account is awaiting `APPROVE`/`REJECT`/`CANCEL`. | self, current |
| `SCHEDULED` | A transfer to this account is registered to auto-complete at a future `startDate`. | self, current |
| `TRANSFERRED` | A former-owner relation, immediately superseded by the new owner's `COMMITTED` relation. | self, current, previous |
| `REJECTED` | A pending transfer the target account declined. | self only |
| `CANCELED` | A pending or scheduled transfer withdrawn by the initiator (or the account with cancel rights). | self only |
| `FAILED` | A scheduled transfer that could not be completed (device became blocked, or the processor exhausted its retries). | self only |

### Transfer Initiation Decision Rules (code-verified)

Transfer permission is evaluated **per account** (`TRANSFER` action on the source account and on the target account, checked in parallel). The combination of permissions decides which of four paths executes:

| Can transfer from source | Can transfer to target | Path |
| --- | --- | --- |
| No | — | **Forbidden** (`DEVICE_TRANSFER_FORBIDDEN`, 403) |
| Yes | Yes, and `startDate` given | **Scheduled transfer** — registers an EventBridge one-time schedule and writes `SCHEDULED` relations |
| Yes | Yes, no `startDate` | **Immediate transfer** — source becomes `TRANSFERRED`, target becomes `COMMITTED` in the same request |
| Yes | No | **Pending transfer** — target becomes `PENDING`, awaiting the target account's `APPROVE`/`REJECT` |

- If the device has **no current owner** (no `COMMITTED` relation at all), the source-side permission is **vacuously granted** — there is no account to authorize against.
- `requireApproval=true` forces the **pending** path even when both source and target permissions would otherwise qualify for immediate transfer; it cannot be combined with `startDate` (`DEVICE_TRANSFER_REQUIRE_APPROVAL_WITH_START_DATE`).
- **Dealer/Customer business-relation auto-approval:** when the caller lacks explicit target-account permission, but the **source** account's type is `dealer` or `customer`, the Devices BLU checks for an existing dealer-of/customer-of account relation between source and target. For a `customer` source, auto-approval additionally requires the device's **original** `COMMITTED` history entry to show it came from the same account now being proposed as the target (i.e., a customer can only auto-transfer a device back to the dealer it originally came from). A `dealer` source auto-approves to any of its customers unconditionally once the dealer-of relation exists.
- A transfer request where `desiredAccountId` equals the device's current owning account is rejected (`DEVICE_TRANSFER_CONFLICT`, 409).
- The target account in `desiredAccountId` must exist (`DEVICE_TRANSFER_TARGET_ACCOUNT_NOT_FOUND`, 404).
- The device must exist and must not be `BLOCKED` (`DEVICE_BLOCKED`) to **initiate** a transfer or to act on one; history reads (`GET .../transfer_history`) are exempt from the block check.
- **Only one active transfer at a time:** a device with an existing `PENDING` relation rejects a new transfer with `DEVICE_TRANSFER_PENDING` (400); a device with an existing `SCHEDULED` relation rejects a new transfer with `DEVICE_TRANSFER_SCHEDULED_CONFLICT` (409).

### Scheduled Transfer Date Rules (code-verified)

- `startDate` must be an RFC 3339 UTC timestamp (`YYYY-MM-DDTHH:MM:SSZ`).
- `startDate` must fall within a configured window from "now" — **minimum** `DEVICE_TRANSFER_MIN_SCHEDULE_DAYS` and **maximum** `DEVICE_TRANSFER_MAX_SCHEDULE_DAYS` days ahead (environment-configured; outside the window → `DEVICE_TRANSFER_DATE_OUT_OF_RANGE`, 400). `[Requires Clarification: the deployed min/max day values per environment]`
- Registering the EventBridge one-time schedule happens **before** the DynamoDB relation writes; if a schedule with the same name (the device ID) already exists, the request fails with `DEVICE_TRANSFER_SCHEDULED_CONFLICT` (409) rather than silently overwriting it.
- Canceling a `SCHEDULED` transfer deletes the EventBridge schedule **first**, then writes `CANCELED` to both relations; if the schedule is not found (already fired or previously deleted), the cancel fails with `DEVICE_TRANSFER_SCHEDULE_NOT_FOUND` (404) rather than silently canceling only the DynamoDB state.

### Transfer Workflow Action Rules (code-verified)

- `action` is required and must be one of `APPROVE`, `REJECT`, `CANCEL` (case-insensitive); otherwise `DEVICE_TRANSFER_ACTION_MISSING` / `DEVICE_TRANSFER_ACTION_INVALID` (400).
- The device must have an existing `COMMITTED` relation (the current owner) and an existing `PENDING` **or** `SCHEDULED` relation (the proposed target) — otherwise `DEVICE_TRANSFER_RELATION_NOT_FOUND` (400), naming the missing status.
- `desiredAccountId` in the action request must match the account on the active `PENDING`/`SCHEDULED` relation, or the request fails with `DEVICE_TRANSFER_ACTION_ACCOUNT_MISMATCH` (400).
- A `SCHEDULED` relation only accepts `CANCEL`; `APPROVE`/`REJECT` against a `SCHEDULED` relation fails with `DEVICE_TRANSFER_ACTION_INVALID`.
- Authorization for `APPROVE`/`REJECT` is checked against the **target** account (the account the `PENDING` relation belongs to); for `CANCEL` it is checked against the **source** (current owner) account. A caller without `TRANSFER` permission on the relevant account gets `DEVICE_TRANSFER_ACTION_FORBIDDEN` (403).

### Transfer History and Chain-Transfer Rules (code-verified)

- History entries are **prepended** (newest first) to the relation's `history` array and are never deleted; each entry carries `action`, `startDate`, `endDate`, `sourceAccount`, `targetAccount`, and — for `TRANSFERRED`/`SCHEDULED` entries — a `latest` or `scheduledDate` marker.
- On a `TRANSFERRED` transition, the open `COMMITTED` entry on the **previous** owner's relation is closed (`endDate` set), and if that previous owner is a **third** account (not the new target), its relation is updated directly in the same transaction.
- **Chain transfer (A→B→A):** if a device transfers back to an account that is itself the "previous owner" recorded in history, the previous-owner update is **deferred** and merged directly into the target relation's payload in the same write, instead of issuing a second, colliding update to the same DynamoDB item within one transaction.
- `roleIds`, `friendlyName`, and `intentOfUse` on the **existing** relation are explicitly preserved across every transfer-driven payload rewrite (each transfer write replaces the whole relation payload, so these fields must be copied forward explicitly); a newly created target relation starts without any of them.
- Duplicate-item protection: before any transactional write, the set of (device, account) pairs touched is checked for collisions; a collision raises `DEVICE_TRANSFER_TRANSACTION_FAILURE` (409) rather than allowing a DynamoDB `TransactWriteItems` failure to surface as an opaque 500.
- Transfer history query (`GET .../transfer_history`) returns only `COMMITTED` ownership periods relevant to the requesting account — direct ownership, or ownership gained via a prior `TRANSFERRED` hand-off — deduplicated and sorted by `startDate` descending.

## Device Account Transfer Data and Persistence Behavior

- Ownership is stored as a **device-to-account relation** item (not a field on the device record itself); the device can have multiple relation items over its lifetime (one per account it has ever been associated with), distinguished by status and history.
- `GET /devices/{deviceId}?include=full` exposes `accounts.self` / `accounts.current` / `accounts.previous`, each populated according to the status-to-visibility table above.
- Relation writes for a single transfer action (e.g. immediate transfer's source `TRANSFERRED` + target `COMMITTED`, or a chain transfer's three-way update) are executed as a **single DynamoDB transactional write** (`TransactWriteItems`) — either all relation updates in the action succeed, or none do.

## Device Account Transfer End-to-End Workflows

### Immediate Transfer Workflow

1. Caller with `TRANSFER` permission on **both** source and target accounts calls `POST /devices/{deviceId}/transfer` with `desiredAccountId` and no `startDate`.
2. The Devices BLU validates the device (exists, not blocked), the target account (exists), and that no `PENDING`/`SCHEDULED` transfer is already active.
3. Source relation is updated to `TRANSFERRED` (closing its `COMMITTED` history entry); target relation is updated/created as `COMMITTED` with a new history entry.
4. Both writes commit in one DynamoDB transaction. Caller receives `201` with status `APPROVED`.

### Pending (Approval) Transfer Workflow

1. Caller has `TRANSFER` permission on the source account only (or `requireApproval=true` was passed).
2. Target relation is created/updated as `PENDING` with a new history entry; source relation is unchanged except for its history.
3. The target account calls `PUT /devices/{deviceId}/transfer?action=APPROVE` (or `REJECT`) with matching `desiredAccountId`.
4. **Approve:** executes the same source-`TRANSFERRED` / target-`COMMITTED` transition as the immediate path. **Reject:** target relation becomes `REJECTED`; source is unaffected. Either account with cancel rights can instead call `action=CANCEL` while still `PENDING`.

### Scheduled Transfer Workflow

1. Caller has `TRANSFER` permission on both accounts and supplies a future `startDate` within the allowed scheduling window.
2. The Devices BLU registers a one-time EventBridge schedule (named after the device ID) targeting the Scheduled Device Transfer Processor's SQS queue, **then** writes `SCHEDULED` relations for source (status stays `COMMITTED`, with a `SCHEDULED` history entry) and target (status `SCHEDULED`).
3. At `startDate`, EventBridge Scheduler delivers a message to the SQS queue; the [Scheduled Device Transfer Processor](../services/service-scheduled-device-transfer-processor.md) validates the relation pair and the scheduled-date match, then commits the transfer (source `TRANSFERRED`, target `COMMITTED`) exactly as the immediate path does.
4. **Cancellation before the schedule fires:** either eligible account calls `action=CANCEL`; the EventBridge schedule is deleted first, then both relations move to `CANCELED`.
5. **Failure at fire time:** if the device has since become `BLOCKED`, or the processor's relation/validation checks fail irrecoverably, or retries are exhausted, both relations are marked `FAILED` instead of completing (see the processor's [failure handling](../services/service-scheduled-device-transfer-processor.md#failure-retry-and-dead-letter-behavior)).

## Device Account Transfer Error Handling and Edge Cases

| Failure | HTTP | Code | Notes |
| --- | --- | --- | --- |
| No transfer permission on either account | 403 | `DEV_015` | |
| Target already owns the device | 409 | `DEV_016` | |
| Existing `PENDING` transfer | 400 | `DEV_017` | |
| No active transfer found (status query) | 404 | `DEV_019` | |
| Not authorized to read transfer status | 403 | `DEV_020` | |
| `action` missing / invalid | 400 | `DEV_021`/`DEV_022` | |
| Expected relation status not found | 400 | `DEV_023` | Names the expected status (`PENDING`, `SCHEDULED`, or both) |
| `desiredAccountId` doesn't match active relation | 400 | `DEV_024` | |
| Not authorized to perform the action | 403 | `DEV_025` | |
| Not authorized to read transfer history | 403 | `DEV_073` | |
| Concurrent modification (transactional write conflict) | 409 | `DEV_109` | |
| Invalid `startDate` format | 400 | `DEV_110` | |
| EventBridge schedule registration failed | 500 | `DEV_111` | |
| Device already has a scheduled transfer | 409 | `DEV_112` | |
| `startDate` combined with a workflow that doesn't support it | 400 | `DEV_113` | |
| No schedule found to cancel | 404 | `DEV_114` | |
| Schedule deletion failed | 500 | `DEV_115` | |
| `startDate` outside the allowed scheduling window | 400 | `DEV_116` | |
| `requireApproval=true` combined with `startDate` | 400 | `DEV_128` | |
| `requireApproval` not `true`/`false` | 400 | `DEV_129` | |
| Target account not found | 404 | `DEV_133` | |
| Device is `BLOCKED` | 400 | `DEV_117` | Blocks transfer initiation and workflow actions; **not** transfer-history reads |

- **Device blocked mid-flight:** if a device becomes `BLOCKED` after a transfer was scheduled but before it fires, the processor detects this at execution time and marks the transfer `FAILED` rather than completing it or leaving it `SCHEDULED` forever.
- **Region mismatch:** a device lookup against the wrong data region surfaces as device-not-found to the caller rather than a region-specific error, per the shared device-not-found handling.

## Device Account Transfer QA Considerations

### Device Account Transfer Positive Scenarios

- Immediate transfer with both-side permission; pending transfer approved by the target; pending transfer rejected; pending transfer canceled by either eligible side.
- Scheduled transfer registered, left to fire naturally (or triggered in a test environment), and verified as `COMMITTED`/`TRANSFERRED` after firing.
- Dealer→customer auto-approval; customer→original-dealer auto-approval; `requireApproval=true` forcing the pending path even when both-side permission exists.
- Transfer of a device with no current owner (vacuous source permission).
- Chain transfer A→B→A, confirming history entries and `latest` flags are correct on all three legs.
- `friendlyName`/`intentOfUse`/`roleIds` surviving a transfer on the relation that already had them.

### Device Account Transfer Negative Scenarios

- No permission on source or target; target account does not exist; target already owns the device.
- Second transfer attempt while a `PENDING` or `SCHEDULED` transfer is already active.
- `APPROVE`/`REJECT` on a `SCHEDULED` relation (must be rejected); action with mismatched `desiredAccountId`; action by an unauthorized account.
- `requireApproval=true` with `startDate` in the same request.
- Transfer action attempted while the device is `BLOCKED`.
- Cancel a schedule that already fired (schedule not found).

### Device Account Transfer Boundary Scenarios

- `startDate` exactly at the minimum/maximum allowed day boundary, and one second outside each boundary.
- Scheduling two transfers back-to-back on the same device (second rejected with scheduled-conflict).
- Transfer history with many `COMMITTED`/`TRANSFERRED` entries — dedup and sort-by-`startDate` correctness.

### Device Account Transfer Integration and Asynchronous Scenarios

- Scheduled transfer firing exactly at `startDate` and validating the EventBridge→SQS→Lambda path end to end (see the [processor's service doc](../services/service-scheduled-device-transfer-processor.md) for retry/DLQ scenarios).
- Device blocked between scheduling and firing — verify `FAILED` outcome, not a stuck `SCHEDULED` relation.
- Concurrent transfer attempts on the same device from two callers — verify the transactional duplicate-item guard or the DynamoDB conflict path, not a corrupted relation pair.

### Device Account Transfer Regression Hotspots

- Chain-transfer deferred-history merge logic (easy to introduce duplicate or stale `latest=True` history entries).
- Preserved-field copy-forward (`roleIds`/`friendlyName`/`intentOfUse`) on every transfer payload rewrite — a regression here silently drops per-account customization on transfer.
- Business-relation auto-approval's asymmetry between dealer (unconditional) and customer (requires original-dealer match) sources.
- EventBridge-schedule-first-then-DynamoDB-write ordering on both create and cancel — a regression that reorders these could leave an orphaned schedule or an orphaned relation state.

## Device Account Transfer Items Requiring Clarification

- `[Requires Clarification: per-region deployment and whether transfer requests can cross device data regions]`
- `[Requires Clarification: the deployed min/max scheduling-day values per environment]`
- `[Requires Clarification: whether a device blocked mid-schedule should notify either account, or only silently mark the transfer FAILED]`
- `[Requires Clarification: product-level maximum transfer history retention / pruning, if any]`

## Related Knowledge Base Documents

- [IAM Device Lifecycle Management](./feature-iam-device-lifecycle-management.md)
- [Scheduled Device Transfer Processor](../services/service-scheduled-device-transfer-processor.md)
- [Bootstrap and Certificate Rotation](./feature-bootstrap-certificate-rotation.md)
- [Device Activation and Lifecycle](./feature-device-activation-lifecycle.md)
- [Resource Authorization and IAM Migration](./feature-resource-authorization.md)
- [IoT Platform Dependencies](../foundation/platform-dependencies.md)
- [IoT Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md)
