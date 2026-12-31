---
id: feature-iam-device-lifecycle-management
title: Trimble IAM Device Lifecycle Management
category: feature
domain: provisioning
services:
  - IAM Devices API
  - IAM Device Certificate API
status: draft
last_updated: 2026-12-30
tags:
  - iam
  - devices-blu
  - device-crud
  - device-block
  - device-search
  - account-visibility
  - device-mediated-application
---

# Trimble IAM Device Lifecycle Management

## IAM Device Lifecycle Overview and Scope

This document covers the core record-lifecycle of a device as owned by the IAM **Devices BLU** (`iam/devices` repository): creating, reading, listing, searching, updating, and deleting the IAM device entity itself, its block/unblock (BLOCKED/ACTIVE) state, its account-visibility rules, and device-mediated applications (DMAs) nested under a device. This is distinct from the **Trimble IoT** device record and activation lifecycle, which lives in a separate repository and feature document.

- **In scope:** device create/get/list/search/update/delete, uniqueness-key enforcement, device block/unblock and its cross-cutting gate on other device operations, account-visibility rules for `include=full` responses, and device-mediated application (DMA) CRUD.
- **Out of scope (linked):** public-key configuration and operational certificate issuance via Bootstrap, and the Device Certificate API's certificate association/quota rules ([Bootstrap and Certificate Rotation](./feature-bootstrap-certificate-rotation.md)); device ownership transfer between accounts ([Device Account Transfer](./feature-device-account-transfer.md)); Trimble IoT activation, connectivity, and the separate IoT device record ([Device Activation and Lifecycle](./feature-device-activation-lifecycle.md)); permission evaluation itself ([Resource Authorization and IAM Migration](./feature-resource-authorization.md)).

| Scope Item | Detail |
| --- | --- |
| Cloud providers | AWS (IAM Devices BLU is an AWS Lambda/API Gateway service). |
| Identity systems | IAM only. |
| Regions | `[Requires Clarification: per-region deployment of the IAM Devices BLU and cross-region device lookup behavior]` |
| Exclusions | Legacy Profiles device records are a separate, unrelated data model and are not covered here. |

## IAM Device Lifecycle Actors and Dependencies

| Actor / Service / Feature | Role | Impact if Unavailable or Misbehaving |
| --- | --- | --- |
| Integrating application (TID bearer) | Creates, reads, lists, searches, updates (including block/unblock), and deletes devices; creates/reads/deletes device-mediated applications. | — |
| Device itself (device-issued token) | May self-update **only** its own `publicKey` via `PATCH /devices/{deviceId}`; cannot set `unlockCertRotation`, `status`/`statusMetaData`, `friendlyName`, or `intentOfUse` on itself. | Device self-service limited to key rotation prep. |
| Trimble Identity (TID) | When `IS_DEVICE_STATUS_SYNC_ENABLED` is on, the Devices BLU propagates a block/unblock `status` change to the device's TID identity so TID-level authentication can also be gated. | If sync fails, the IAM status change is rolled back to keep IAM and TID consistent. |
| [Bootstrap and Certificate Rotation](./feature-bootstrap-certificate-rotation.md) | Reads/writes the same `publicKey`, `publicKeyFingerprint`, `certificate_rotate_metadata`, and blocked-device gate owned here. | Bootstrap issuance and rotation-lock unlock depend on this device record. |
| [Device Account Transfer](./feature-device-account-transfer.md) | Reads/writes the device-to-account relation and respects the same blocked-device gate. | Transfers blocked while the device is `BLOCKED`. |
| [Resource Authorization](./feature-resource-authorization.md) | Evaluates `CREATE`/`READ`/`UPDATE`/`DELETE`/`MANAGE_STATUS`/`SEARCH` actions on the `devices` resource type, including group-implicit relations on create. | 403 on the relevant operation. |

## IAM Device Lifecycle Functional Capabilities

- **Create a device** — `POST /devices` (optional `groupId` query parameter to associate an implicit group relation at creation time), optional `preferredDeviceId`, optional `intentOfUse`. Returns `201` with the device (excluding `publicKeyFingerprint`).
- **Get a device by account** (list) — `GET /devices`, filterable by RSQL `q`, sortable, paginated (bookmark cursors), with an elevated page size for allowlisted applications on a safe subset of query parameters.
- **Get devices for a dealer's customer account** — `GET /accounts/{dealerAccountId}/doingBusinessWith/{customerAccountId}/devices`, scoped to the dealer/customer business relation.
- **Get a single device** — `GET /devices/{deviceId}`, optional `include=full` for the extended response (certificate-rotation metadata, `status`/`statusMetaData`, `certRotationLock`-equivalent detail, account visibility slots).
- **Search devices by unique key** — `POST /devices/search` with either `(model, manufacturer, serialNumber)` or `(sku, serialNumber)`; a serial-number-only search additionally uses an OpenSearch-backed lookup path.
- **Update a device** — `PATCH /devices/{deviceId}`. A single endpoint multiplexes several mutually exclusive update intents: ordinary field update (`publicKey`, `model`, `manufacturer`, `firmware`, `description`, `sku`), `friendlyName`/`intentOfUse` (written to the device-account relation, not the device record), `unlockCertRotation=true` (see [Bootstrap and Certificate Rotation](./feature-bootstrap-certificate-rotation.md)), and `status`/`statusMetaData` (block/unblock — see below).
- **Delete a device** — `DELETE /devices/{deviceId}` (`204`). Blocked if the device still has a group relation, an associated certificate, or an associated device-mediated application.
- **Get a device's account references** — `GET /devices/{deviceId}/accounts`, paginated.
- **Device-mediated application (DMA) lifecycle** — `POST`/`GET`/`DELETE /devices/{deviceId}/applications` and `GET`/`PATCH /devices/{deviceId}/applications/{applicationId}`: a device can create up to 3 sub-identities ("applications") of itself, each with its own CSR-issued certificate and independent rotation-lock state, used for device-mediated workloads that need their own credential separate from the parent device's.

## IAM Device Lifecycle Business Rules, Validations, and State Transitions

### Device Uniqueness and Field Validation (code-verified)

- Uniqueness is enforced on **any** of these key combinations already existing on another device: `(manufacturer, model, serialNumber)`, `(serialNumber, sku)`, `(serialNumber, publicKeyFingerprint)` — violating any combination returns `409` (`DEV_007`) naming the conflicting field combination (with `publicKeyFingerprint` reported back to the caller as `publicKey` for readability).
- `manufacturer`, `model`, `sku`, and `publicKey` reject empty-but-present values (whitespace-only) with dedicated errors (`DEV_045`, `DEV_046`, `DEV_043`, `DEV_042`).
- `publicKey`, when provided, must be a PEM-parseable **RSA or EC** public key (`DEV_049` wrong type, `DEV_050` unparseable); its SHA-256 fingerprint is computed and stored alongside it.
- `preferredDeviceId`, when provided at create time, must be a valid GUID (`DEV_044`).
- `friendlyName` (if provided) is capped at 100 characters (dedicated length-check error, code not captured in this pass); an **empty string** is a valid, intentional "clear the alias" signal, distinct from omitting the field.
- `intentOfUse`, if provided, must be one of `resale`/`demo` (dedicated validation error, code not captured in this pass); it is accepted on create and persisted per-relation, and on update **only** by a non-self caller (a device cannot set its own `intentOfUse`).
- Device search (`POST /devices/search`) requires either `sku` or **both** `model` and `manufacturer` together with `serialNumber`; any other combination is rejected (`DEV_053`), and `serialNumber` itself is always required (`DEV_054`).

### Device Self-Update Restriction (code-verified)

When the caller's identity **is** the device being updated (`token_data.identity_type == "device"` and `token_data.sub == deviceId`), authorization is bypassed but the update is restricted: **only `publicKey` may change.** Any other field present in the same PATCH — including `unlockCertRotation`, `friendlyName`, `intentOfUse`, or `status`/`statusMetaData` — causes the whole request to be rejected. A device cannot unlock its own certificate-rotation lock, block/unblock itself, or set its own display name or intended use.

### Device Block/Unblock (Status) Rules (code-verified)

- `status` is scoped **exclusively** to `ACTIVE`/`BLOCKED` by design (ADR 011) — it is never overloaded with certificate-rotation, transfer, or provisioning state, each of which has its own dedicated field/relation.
- `status` and `statusMetaData` must be the **only** fields present in a status-changing PATCH request; combining either with any other device field (including `publicKey`, `friendlyName`, `intentOfUse`, or `unlockCertRotation`) is rejected (`DEV_123`: *"No other fields are allowed when {status/statusMetaData} is provided"*).
- Providing `status` without `statusMetaData` (or vice versa) is rejected (`DEV_119`/`DEV_124`) — the two fields are a required pair.
- `status` must normalize (case-insensitively) to `ACTIVE` or `BLOCKED`; any other value is rejected (`DEV_118`).
- Blocking (`status=BLOCKED`) requires both a non-empty `statusMetaData.reason` (`DEV_120`) and a non-empty `statusMetaData.comment` (`DEV_121`, ≤250 characters, `DEV_122`). Unblocking (`status=ACTIVE`) requires `statusMetaData.comment` but **forbids** `statusMetaData.reason` being present (`DEV_125`) — reason is block-only audit context.
- A `BLOCKED` device rejects **every** mutating device/certificate/bootstrap/transfer operation that checks the blocked-device gate (`DEV_117` on Devices BLU endpoints; `BTS_009` on Bootstrap) — reads (get, list, search, transfer-history) are **not** gated.
- When `IS_DEVICE_STATUS_SYNC_ENABLED` is on, a successful status-only update additionally propagates to the device's TID identity; if that propagation fails, the IAM status change is **rolled back** to the pre-update value so IAM and TID never disagree about block state.

### Device Deletion Preconditions (code-verified)

Deletion is rejected with a conflict if the device still has **any** of: a group relation (`DEV_013`), an associated certificate (`DEV_014`), or an associated device-mediated application (`DEVICE_DELETE_APPLICATION_CONFLICT`, code not captured in this pass). All three associations must be cleared first.

### Account Visibility Rules for `include=full` (code-verified)

The `accounts.self`/`accounts.current`/`accounts.previous` slots on a full device response are populated based on the device's relation `status`, per the single-source-of-truth visibility table:

| Relation status | Visible slots |
| --- | --- |
| `COMMITTED` | self, current, previous |
| `TRANSFERRED` | self, current, previous |
| `SCHEDULED` | self, current |
| `PENDING` | self, current |
| `REJECTED` | self only |
| `CANCELED` | self only |
| `FAILED` | self only |

An unrecognized/missing status value defaults to full visibility (self, current, previous) and is logged as a data-quality warning rather than failing the response.

## IAM Device Lifecycle Data and Persistence Behavior

- The device entity (`manufacturer`, `model`, `serialNumber`, `sku`, `firmware`, `description`, `publicKey`, `publicKeyFingerprint`, `purchaseOrderNumber`, `salesOrderNumber`, `status`, `statusMetaData`, `certificate_rotate_metadata`) is a single logical record, separate from its device-to-account **relation** item(s) (ownership/transfer state — see [Device Account Transfer](./feature-device-account-transfer.md)) and from its certificate and group relation items.
- `DeviceResponse` (the default response shape) strips `publicKeyFingerprint`, `certificate_rotate_metadata`, `status`, `statusMetaData`, `purchaseOrderNumber`, and `salesOrderNumber`; these are exposed only via the `include=full` response (`FullDevice`/`DeviceFullResponse`), or — for `status`/`statusMetaData` specifically — also when the just-completed update **was** a status update or an `unlockCertRotation=true` request.
- Device search uses the standard DAL lookup for key-combination searches and an OpenSearch-backed index specifically for serial-number-only search.

## IAM Device Lifecycle End-to-End Workflows

### Device Creation Workflow

1. Caller (TID bearer) submits device attributes, optionally a `groupId` (creating an implicit group relation) and `preferredDeviceId`.
2. The Devices BLU validates the account and group (if given), checks create authorization (including implicit group-relation authorization when `groupId` is supplied), computes the `publicKeyFingerprint` if a `publicKey` was given, and persists the device identity plus its account association as a single logical create (with rollback of partial state on failure).
3. Caller receives `201` with the device (fingerprint excluded).

### Device Block/Unblock Workflow

1. A privileged caller (not the device itself) sends `PATCH /devices/{deviceId}` with **only** `status` and `statusMetaData`.
2. Field-exclusivity and reason/comment-pairing rules are validated (see Business Rules above).
3. The device record's `status`/`statusMetaData` are persisted.
4. If TID status-sync is enabled, the Devices BLU calls Identity (TID) to propagate the block/unblock; on failure, the IAM record is rolled back to its prior `status`/`statusMetaData` so the two systems stay consistent.
5. Caller receives `200` with the status update reflected in the response (status update responses expose `status`/`statusMetaData` even though the default response shape normally strips them).

### Device Deletion Workflow

1. Caller requests `DELETE /devices/{deviceId}`.
2. The Devices BLU authorizes the delete, confirms the device exists and is not already `BLOCKED` in a way that would itself block deletion (deletion of a blocked device is a `DEV_117`-gated mutating operation), and checks for group, certificate, and application associations.
3. If any association exists, deletion is rejected with the matching conflict error; the caller must remove groups/certificates/applications first.
4. Otherwise the device record (and its relation) is deleted; caller receives `204`.

## IAM Device Lifecycle Error Handling and Edge Cases

| Failure | HTTP | Code | Notes |
| --- | --- | --- | --- |
| Invalid/missing `groupId` on create | 400 | `DEV_001` | |
| Account not found | 404 | `DEV_002` | |
| Group not found | 404 | `DEV_003` | |
| Not authorized to create devices (overall / in group) | 403 | `DEV_004`/`DEV_005` | |
| Device ID already exists (`preferredDeviceId` collision) | 409 | `DEV_006` | |
| Unique-key combination already exists | 409 | `DEV_007` | Names the conflicting field combination |
| Device not found | 404 | `DEV_008` | |
| Not authorized to update | 403 | `DEV_009` | |
| Invalid device GUID | 400 | `DEV_010` | |
| Not authorized to read / delete | 403 | `DEV_011`/`DEV_012` | |
| Delete blocked by group / certificate / application association | 409 | `DEV_013`/`DEV_014`/application-conflict | |
| Invalid `include` parameter value | 400 | not enumerated in excerpt | Only `full` (case-insensitive) is accepted |
| Invalid search condition / missing `serialNumber` | 400 | `DEV_053`/`DEV_054` | |
| Device blocked | 400 | `DEV_117` | Gates all mutating operations; not reads |
| `status` provided without `statusMetaData` (or vice versa) | 400 | `DEV_119`/`DEV_124` | |
| Invalid `status` value | 400 | `DEV_118` | |
| Missing `reason`/`comment` on block, or `comment` over 250 chars | 400 | `DEV_120`/`DEV_121`/`DEV_122` | |
| `reason` present while activating | 400 | `DEV_125` | |
| `status`/`statusMetaData` combined with other fields | 400 | `DEV_123` | |
| `unlockCertRotation` malformed / `publicKey` missing / already `ACTIVE` | 400/409 | `DEV_048`/`DEV_062`/`DEV_061` | See [Bootstrap and Certificate Rotation](./feature-bootstrap-certificate-rotation.md) |

## IAM Device Lifecycle QA Considerations

### IAM Device Lifecycle Positive Scenarios

- Create a device with and without `groupId`/`preferredDeviceId`/`intentOfUse`; verify the fingerprint is computed and the response excludes it.
- Block a device with valid `reason`/`comment`; unblock with valid `comment` and no `reason`; verify TID sync and rollback-on-sync-failure behavior if testable.
- Search by `(model, manufacturer, serialNumber)`, by `(sku, serialNumber)`, and by `serialNumber` alone (OpenSearch path).
- Device self-update of only `publicKey` via a device-issued token.
- Delete a device with no group/certificate/application associations.

### IAM Device Lifecycle Negative Scenarios

- Duplicate unique-key combination on create/update.
- Device self-update attempting to set `unlockCertRotation`, `status`, `friendlyName`, or `intentOfUse`.
- Status PATCH combined with any other device field; status PATCH missing its paired `statusMetaData`; block without `reason`; unblock with `reason` present.
- Delete attempted while a group/certificate/application association exists.
- Any mutating call against a `BLOCKED` device.

### IAM Device Lifecycle Boundary Scenarios

- `statusMetaData.comment` at exactly 250 and 251 characters.
- `friendlyName` at exactly 100 and 101 characters.
- Elevated vs. default page size on `GET /devices`, with and without the safe-parameter allowlist conditions.

### IAM Device Lifecycle Integration and Asynchronous Scenarios

- TID status-sync failure triggering an IAM status rollback.
- Device block applied mid-transfer or mid-bootstrap-rotation — confirm the in-flight operation is rejected rather than silently completing.
- Device-mediated application (DMA) creation/rotation independent of the parent device's own certificate rotation-lock state.

### IAM Device Lifecycle Regression Hotspots

- Field-exclusivity enforcement for `status`/`statusMetaData` vs. all other PATCH fields — easy to regress toward allowing a bundled update.
- Device self-update field restriction — a regression here would let a device escalate its own block state or rotation lock.
- Account-visibility default-to-full-visibility fallback silently masking a data-quality issue (unrecognized relation status) instead of surfacing it.

## IAM Device Lifecycle Items Requiring Clarification

- `[Requires Clarification: per-region deployment of the IAM Devices BLU and cross-region device lookup behavior]`
- `[Requires Clarification: the exact error code and message for friendlyName length and intentOfUse enum violations, not fully enumerated in the inspected error-code file excerpt]`
- `[Requires Clarification: DMA (device-mediated application) full business-rule depth — only its existence and the 3-application cap were confirmed; its own CSR/rotation-lock rules were not deep-dived here]`
- `[Requires Clarification: whether device deletion itself requires the device to be unblocked first, or is exempt from the DEV_117 blocked-device gate]`

## Related Knowledge Base Documents

- [Bootstrap and Certificate Rotation](./feature-bootstrap-certificate-rotation.md)
- [Device Account Transfer](./feature-device-account-transfer.md)
- [Device Activation and Lifecycle](./feature-device-activation-lifecycle.md)
- [Resource Authorization and IAM Migration](./feature-resource-authorization.md)
- [IoT Platform Dependencies](../foundation/platform-dependencies.md)
- [IoT Authentication and Authorization](../foundation/authentication-and-authorization.md)
