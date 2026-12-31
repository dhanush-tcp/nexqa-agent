---
id: feature-bootstrap-certificate-rotation
title: Trimble IoT and IAM Bootstrap Provisioning and Certificate Rotation
category: feature
domain: provisioning
services:
  - Bootstrap Configuration API
  - Bootstrap Certificate API
  - IAM Bootstrap API
  - IAM Devices API
  - IAM Device Certificate API
  - IoT Control Plane API
  - Bootstrap Migration
  - Certificate Due Manager
status: draft
last_updated: 2026-12-30
tags:
  - bootstrap
  - bootstrap-v1
  - bootstrap-v2
  - certificate-rotation
  - provisioning
  - x509
  - jwt
  - csr
  - rotation-lock
  - iam
  - profiles
  - aws
  - azure
---

# Trimble IoT and IAM Bootstrap Provisioning and Certificate Rotation

## Bootstrap Provisioning Overview and Scope

Bootstrap provisioning lets a field device obtain (and later renew) its operational X.509 certificate without an operator issuing the certificate manually. Trimble exposes **two bootstrap surfaces** that share similar rotation-lock concepts but differ in where configuration lives, how the device authenticates, and whether Trimble IoT activation is part of the same call.

| Path | Platform name | Primary audience | Configuration store | Certificate call |
| --- | --- | --- | --- | --- |
| **IoT Bootstrap** | Bootstrap **v1** | Devices managed in **Profiles** (legacy); IoT-centric programs | IoT **Bootstrap Configuration API** (per IoT device profile ID) | IoT **Bootstrap Certificate API** — device-signed **JWT** (`POST /v1/certificates`) |
| **IAM Bootstrap** | Bootstrap **v2** | Devices managed in **IAM** | IAM device record (`publicKey` on `POST`/`PATCH /devices`) | IAM **Bootstrap API** — **CSR** in JSON body (`POST /bootstrap`) |

Platform documentation directs IAM-managed devices to [Bootstrap v2 (IAM)](https://docs.trimblecloud.com/identity-and-access-management/how-to-guides/bootstrap/devices/) and Profiles-managed devices to [Bootstrap v1 (IoT)](https://docs.trimblecloud.com/iot-service/how-to-guides/bootstrap/iot-device-bootstrap-provisioning-certificate/). The IoT bootstrap service nevertheless supports **IAM-origin** devices end to end when IoT activation is enabled (June 2025 release). `[Requires Clarification: which bootstrap path IAM-origin IoT programs should use in production when both v2 and IoT-bootstrap-with-IAM-origin are available]`

**IoT Bootstrap (v1) — two halves:**

- **Bootstrap configuration (application side):** a product or setup application stores, per device, the hardware public key, hardware identity (manufacturer, model, serial number), optional connection context, and the IoT device group for activation.
- **Certificate rotation (device side):** the device signs a short-lived JWT with its hardware private key. The platform verifies the signature against the stored public key, enforces rotation limits, obtains a certificate from IAM or Profiles, and — when IoT activation is enabled — creates or updates the device in Trimble IoT.

**IAM Bootstrap (v2) — two halves:**

- **Public key configuration (application side):** an authorized caller stores the device hardware public key on the IAM device via `POST /devices` or `PATCH /devices/{deviceId}` (TID bearer token). See [Configure Public Key](https://docs.trimblecloud.com/identity-and-access-management/how-to-guides/bootstrap/devices/configure-publickey/).
- **Operational certificate (device side):** the device submits a **CSR** whose `common_name` is the device **serial number** to `POST {IAM base URL}/bootstrap`. IAM validates the CSR (including signature against the stored public key), enforces rotation limits on the IAM device identity, and returns the operational certificate and device TRN. See [Create Operational Certificate](https://docs.trimblecloud.com/identity-and-access-management/how-to-guides/bootstrap/devices/create-operational-device-cert/). **IoT activation is not part of this API**; registering the certificate with IoT is a separate step ([F02 Device Activation](./feature-device-activation-lifecycle.md)).

| Scope Item | Detail |
| --- | --- |
| Cloud providers | **v1 with IoT activation:** AWS and Azure (cloud follows the target device group). **v2:** IAM-global certificate issuance; cloud applies only when the device is later activated in IoT. |
| Identity systems | **v1:** IAM-origin or Profiles-origin (decided per bootstrap configuration). **v2:** IAM only. |
| Regions | `[Requires Clarification: which regions host the Bootstrap APIs and whether a single regional deployment serves all IoT regions]` |
| Exclusions | Certificate expiry reminders (Certificate Due Manager, F16, not yet documented). Application (device-mediated) certificate rotation via IAM Application PATCH is governed by the same IAM [rotation limits](https://docs.trimblecloud.com/identity-and-access-management/how-to-guides/cert_rotation_limits/) but is not detailed here. The Device Certificate API (`POST`/`DELETE /devices/{deviceId}/certificates`) is a server-side alternative to device self-issuance via Bootstrap; it is covered below as shared infrastructure (same quota, same blocked-device gate) because it lives in the same `devices` BLU, but its own request/response contract is not detailed here. |

## Bootstrap Provisioning Actors and Dependencies

| Actor / Service / Feature | Role | Impact if unavailable |
| --- | --- | --- |
| Product / setup application | **v1:** bootstrap configuration CRUD/unlock (TID bearer). **v2:** IAM device create/update with `publicKey` (TID bearer). | Devices cannot bootstrap. |
| Field device | **v1:** signs rotation JWT. **v2:** signs CSR with hardware private key; may need DPoP per IAM error catalog. | — |
| Trimble Identity (TID) | Validates application bearer tokens; issues service tokens (v1 orchestration). | **v1:** config 401; rotation server error (failure counted). **v2:** cannot set public key on device. |
| IAM | **v1:** permission, lookup, issuance, 5-cert limit for IAM-origin. **v2:** device store, `POST /bootstrap`, rotation locks on device, 5-cert limit. | Bootstrap fails; see [F03](./feature-resource-authorization.md). |
| Profiles / Authz | **v1 only:** Profiles-origin authorization and issuance. | Profiles-origin v1 fails. |
| IoT Control Plane API | **v1 (optional):** activate/update device with new certificate. **v2:** separate activation after certificate exists. | **v1:** rotation fails post-issuance; cert removed. **v2:** device has cert but no MQTT identity until activation. |
| [F01 Device Group Lifecycle](./feature-device-group-lifecycle.md) | **v1:** group must exist when IoT activation enabled. | v1 configuration rejected with 400. |
| [F04 Device Connectivity](./feature-device-connectivity-mqtt-access.md) | Issued certificate used for MQTT. | Cannot connect. |
| Bootstrap Migration | Copies **v1** configurations into IAM device public keys (subset of models). | IAM public key drifts from IoT bootstrap config. |
| Certificate Due Manager | Schedules expiry reminders on IoT device create/update (**v1** with IoT activation). | No renewal reminders (F16). |

## IoT Bootstrap (Bootstrap v1)

### IoT Bootstrap Functional Capabilities

- **Create or replace a bootstrap configuration** for a device ID (Synchronous; AWS and Azure). Re-submitting updates public key, group and context while preserving rotation status and counters.
- **Read a bootstrap configuration** — hardware identity, public key, status, connection context, group, last updater and time; rotation counters not returned (Synchronous).
- **Delete a bootstrap configuration** — bootstrap record only; IoT device, IAM/Profiles device and certificates untouched (204).
- **Unlock a configuration** — set status to Active (204).
- **Rotate (obtain) a certificate** — device-signed JWT, optional CSR (Synchronous).
- **Probe** — re-apply an existing certificate to the IoT device record (Synchronous).
- **Live-sync configurations to IAM** (Asynchronous; Bootstrap Migration).

### IoT Bootstrap Configuration Validation Rules

- Every configuration call requires a valid TID bearer token (RS256); otherwise 401.
- **Origin decision:** no group → Profiles-origin. With a group → IAM-origin when environment declares all devices IAM-origin or the group is IAM-origin in IoT.
- **Authorization:** IAM-origin — IAM permission on the group. Profiles-origin — Authz on the device. Denials 403; throttling 429.
- **IoT activation** (default true; must be `true` or `false`):
  - Enabled: group mandatory and must exist in IoT; IAM-origin requires IAM group membership. Profiles group membership not checked.
  - Disabled: group must not be supplied.
- Public key must be parseable PEM (400). Group ID UUID. Connection context optional, 1–128 chars. Manufacturer, model, serial from IAM/Profiles record.
- **Uniqueness:** manufacturer + model + serial (+ connection context when used) must not belong to another device ID. `[Requires Clarification: connection-context uniqueness on create may not match platform docs]`

### IoT Bootstrap Certificate Rotation Request Rules

- Signed JWT: required claims manufacturer, model, serial number, expiry (epoch seconds); optional CSR, connection context.
- Expiry in the future and &lt; 1 hour; algorithms RS256 and ES256.
- Lookup by hardware identity (+ connection context); lowercase retry for IAM. Not found → 400 "Configured Device resource not found".
- Without CSR, CN = manufacturer + model + serial concatenated; with CSR, CSR forwarded to issuer.

### IoT Bootstrap Rotation Counters and Locks (code-verified)

| Rule | Behaviour |
| --- | --- |
| Rotation window | 24 h from create, unlock, or first request after prior window ended. |
| Success lock | 10th success → SuccessRotationLock; 11th → 400 with next allowed time. |
| Failure lock | 10 consecutive failures → FailureRotationLock. Success resets failure count. |
| What counts as failure | Issuance or IoT activation errors only — not signature/claim/not-found. |
| HTTP 429 | **Counted** in IoT bootstrap code. IoT platform docs say 429 is **not** counted toward failure lock. `[Requires Clarification]` |
| Auto-unlock | Request after window end clears lock and resets counters. |
| Manual unlock | PATCH configuration status to Active (case-insensitive); 400 if already Active. |
| Thresholds | Defaults 10 / 10 / 24 h per environment; failure lock reuses success-limit setting. |

**Status lifecycle:** Active ↔ SuccessRotationLock / FailureRotationLock (unlock or window expiry).

### IoT Bootstrap Probe Behaviour (code-verified)

- Validates JWT, signature, 1-hour expiry; lookup by hardware identity only (ignores connection context).
- IoT activation enabled: **updates** existing IoT device only; no create; no lock/counter changes; no issuance.
- IoT activation disabled: empty success body.
- Always uses non-IAM bootstrap service token scope for IoT. `[Requires Clarification: IAM-origin probe support]`

### IoT Bootstrap Workflows

**Configuration:** prerequisites in IAM/Profiles and activated IoT group → application submits public key, group, context → authorize, uniqueness → store (Active, new window) → optional Bootstrap Migration sync.

**Rotation (IoT activation enabled):** JWT → validate, lock rules → IAM or Profiles certificate → IoT create/update in configured group → remove old cert, update counters → response with cert, device ID, group ID, client ID (Azure: username too) → async Certificate Due Manager.

**Alternates:** IoT activation disabled → Profiles cert only. Failure after issuance → delete new cert, increment failure count. Renewal ≈ every 3 years — repeat rotation call.

### IoT Bootstrap Failure Handling (code-verified highlights)

| Failure | Caller | Side effects |
| --- | --- | --- |
| Bad JWT | 401 | Not counted |
| Not found / locked | 400 | Not counted (except lock message) |
| Issuance / IoT errors | 4xx/5xx | Failure +1; IoT path removes new cert |
| Old cert removal fails | 200 | Old cert may remain (IAM 5-cert risk) |

- **DR:** Bootstrap APIs outside IoT Control Plane DR filter. `[Requires Clarification: IoT calls during DR]`
- **Migration DLQ:** failed live-sync records to dead-letter queue.

### IoT Bootstrap Runtime

- Synchronous HTTP including IoT activation; async Migration + Certificate Due Manager only.
- Device JWT &lt; 1 h; operational cert ~3 years (platform docs).
- Rotation settings at environment level.

## IAM Bootstrap (Bootstrap v2)

*This section is code-verified against the IAM `bootstrap` and `devices` Business Logic Units (BLUs), cross-checked with Trimble IAM platform documentation and the published API specification. Sections outside this scope (IoT Bootstrap v1) remain documented above.*

### IAM Bootstrap Impacted Components (Bootstrap and Devices BLUs)

| Component | Role |
| --- | --- |
| IAM **Bootstrap BLU** (`POST /bootstrap`) | Public, unauthenticated endpoint. Resolves the entity from the CSR, validates rotation-lock state, requests the operational certificate from the Device Certificate API using a privileged service-to-service TID token, and removes the prior certificate on successful rotation. |
| IAM **Devices BLU** | Owns device creation/update (`POST`/`PATCH /devices`), public-key configuration and validation, device block/unblock lifecycle, the Device Certificate API (`POST`/`DELETE /devices/{deviceId}/certificates`), the 5-certificate quota (shared with Bootstrap), and the `unlockCertRotation` PATCH flow. |
| Trimble Identity (TID) | Issues the privileged service token the Bootstrap BLU uses to call the Device Certificate API on the device's behalf; devices themselves use the issued operational certificate for subsequent mTLS/TID authentication. |
| Shared `common` layer | Supplies CSR/public-key parsing and fingerprinting (`BootstrapHelper`), the `DeviceStatus`/`CertificateRotationStatus` enums, and the blocked-device check (`is_device_blocked`) used identically by both BLUs. |

### IAM Bootstrap Functional Capabilities (code-verified)

- **Configure public key on IAM device** — `POST /devices` or `PATCH /devices/{deviceId}` with `publicKey` (plus `serialNumber`, `model`, `manufacturer`; optional `sku` on create). The Devices BLU validates the key is PEM-parseable **RSA or EC** (`DEV_049`/`DEV_050`) and computes/stores a SHA-256 `publicKeyFingerprint` alongside it. A device updating its own record may change **only** `publicKey`; any other field in the same PATCH is rejected. Application callers use a TID bearer token; PEM newlines must be `\n`-escaped in JSON. [Configure Public Key guide](https://docs.trimblecloud.com/identity-and-access-management/how-to-guides/bootstrap/devices/configure-publickey/).
- **Create or renew operational certificate** — `POST /bootstrap` with JSON `{ "csr": "..." }`. **No bearer token** is required or accepted (code-verified: the Bootstrap BLU reads only the CSR from the body) — the CSR's signature against the previously stored `publicKey` fingerprint **is** the authentication mechanism, confirmed by platform documentation (*"No bearer token is needed in the authorization header"*). Returns **201** with `certificate` and `trn`. Renewal uses the identical call (~3-year certificate validity per platform docs). [Create operational cert](https://docs.trimblecloud.com/identity-and-access-management/how-to-guides/bootstrap/devices/create-operational-device-cert/).
- **Read lock status** — `GET /devices/{deviceId}?include=full` exposes `certRotationLock: true|false`.
- **Unlock rotation lock** — `PATCH /devices/{deviceId}?unlockCertRotation=true` by a caller with device update permission (the device's own self-update path explicitly rejects `unlockCertRotation` — **a device cannot unlock itself**, code-verified). `unlockCertRotation` must be the literal string `"true"`; any other non-empty value is rejected (`DEV_048`), and it cannot be combined with `status`/`statusMetaData` in the same PATCH (`DEV_123`: *"No other fields are allowed when status is provided"* — status and unlock are mutually exclusive update paths). Unlocking requires the device to already have a `publicKey` configured (`DEV_062` otherwise) and fails with a conflict (`DEV_061`) if the device is already `ACTIVE` (not locked).
- **Block / unblock a device** — `PATCH /devices/{deviceId}` with `status` (`ACTIVE`/`BLOCKED` only — scoped by design to block/active and never overloaded with rotation or transfer state) and mandatory `statusMetaData.comment` (≤250 chars, `DEV_122`); `statusMetaData.reason` is additionally required/non-empty when blocking (`DEV_120`) and must be **absent** when setting `ACTIVE` (`DEV_125`). `status`/`statusMetaData` must be the only fields in the PATCH request (`DEV_123`). A blocked device is rejected from **every** bootstrap and device-certificate operation (`DEV_117` on the Devices BLU; `BTS_009` on Bootstrap).
- **Device Certificate API (alternative/complementary to Bootstrap)** — `POST /devices/{deviceId}/certificates` lets an authorized application associate a certificate (CSR, `certCommonName`, or bring-your-own certificate) server-side instead of the device self-issuing one via `POST /bootstrap`; `DELETE /devices/{deviceId}/certificates/{certificateId}` removes one. Both share the **same 5-certificate quota** as Bootstrap-issued certificates and the same blocked-device check.
- **Activate in Trimble IoT (separate)** — after a v2 certificate is issued (via either Bootstrap or the Device Certificate API), IoT activation is a distinct call outside these two BLUs ([F02 Device Activation](./feature-device-activation-lifecycle.md)).

### IAM Bootstrap Business Rules, Limits, and Validations (code-verified)

| Rule | Detail |
| --- | --- |
| CSR validation order | PEM-parse the CSR → verify CSR self-signature → extract public key and SHA-256 fingerprint from the CSR → look up the device by `(publicKeyFingerprint, serialNumber==common_name)` → check device `status` is not `BLOCKED`. Any failure before the device lookup is **not** counted toward the failure-rotation lock (JWT/CSR-format errors are rejected before an entity is identified); only issuance-stage failures increment the failure counter. |
| Success rotation lock | Max **10 successful** certificate requests per device identity in a **24-hour rotation window** → `SUCCESS_ROTATION_LOCK`; the 11th request is rejected (400, BTS_007) with the next-allowed time. |
| Failure rotation lock | **10 consecutive failed** certificate-issuance requests in the window → `FAILURE_ROTATION_LOCK` (400, BTS_008). A success resets the failure counter to 0. |
| Rotation window | 24 hours from the first request after device creation, after an unlock, or after the previous window expired; a request arriving after window expiry auto-resets counters and re-opens a fresh 24-hour window (code-verified in `bootstrap_service.py`). |
| Certificate quota | Max **5** active certificates per device, shared identically across the Bootstrap API and the Device Certificate API (`DEV_033`/`BTS_300`: *"Device already has 5 certificates mapped"*). A per-model exemption list (`iam/devices_config/cert_limit_exempt_models`) can skip this check for specific device models. |
| Blocked device | Any bootstrap or certificate-management call is rejected while device `status == BLOCKED` (`BTS_009` on Bootstrap; `DEV_117` on Devices BLU endpoints). |
| Old-certificate cleanup | On a successful rotation, the previously associated certificate is deleted via the Device Certificate API; a 404 (already deleted) is treated as success, but any other failure here does **not** fail the rotation response — the new certificate is still returned, so the old certificate may remain mapped (counts toward the 5-cert quota). |
| Manual unlock preconditions | `unlockCertRotation=true` requires an existing `publicKey` on the device (`DEV_062`) and a non-`ACTIVE` rotation status (`DEV_061` if already active); it is mutually exclusive with any other field in the same PATCH request. |
| HTTP 429 | `[Requires Clarification: whether 429/throttling responses count toward the IAM failure-rotation lock — not resolved by the devices/bootstrap BLU code, which has no explicit 429 handling path distinct from other failures]` |
| DPoP | IAM's published error catalog includes DPoP proof validation failures (BTS_250, BTS_251). `[Requires Clarification: when DPoP is required on POST /bootstrap vs CSR-only auth — not present in the inspected bootstrap/devices BLU code]` |

### IAM Bootstrap and Devices Certificate Request Validation (error catalog, code-verified)

| Code | HTTP | Meaning |
| --- | --- | --- |
| BTS_001–BTS_002 | 400 | Missing/empty `csr` |
| BTS_003 | 400 | Invalid CSR PEM |
| BTS_004 | 400 | Public key extraction from CSR failed |
| BTS_005 | 400 | CSR signature validation failed |
| BTS_006 | 404 | No device found for the CSR's `common_name` + public-key fingerprint |
| BTS_007 | 400 | Success rotation lock — next allowed time returned |
| BTS_008 | 400 | Failure rotation lock — next allowed time returned |
| BTS_009 | 400 | Operation not allowed — device is `BLOCKED` |
| BTS_300 | 400/404 | Device Certificate API call failed during issuance (passthrough from Devices BLU) |
| BTS_500 | 500 | Internal error during rotation bookkeeping |
| DEV_033 | 400 | Device already has 5 certificates mapped |
| DEV_048 | 400 | `unlockCertRotation` must be `"true"` |
| DEV_049 / DEV_050 | 400 | `publicKey` is not a parseable RSA/EC PEM key |
| DEV_061 | 409 | Device already `ACTIVE` — nothing to unlock |
| DEV_062 | 400 | `publicKey` not configured — cannot unlock/rotate |

### IAM Bootstrap End-to-End Workflow (code-verified)

1. An authorized application creates the IAM device (`POST /devices`, optionally with a `groupId`) and sets `publicKey` on create or via a subsequent `PATCH /devices/{deviceId}`; the Devices BLU validates key format and stores the computed fingerprint.
2. The device generates a key pair and CSR locally, with CSR `common_name` set to its own `serialNumber`.
3. The device calls `POST {IAM base URL}/bootstrap` with `{ "csr": "..." }` — no bearer token.
4. The Bootstrap BLU validates the CSR, resolves the device by fingerprint + serial number, confirms the device is not `BLOCKED`, checks the rotation-lock window/counters, and requests the certificate from the Device Certificate API using a privileged TID service token.
5. On success, the Bootstrap BLU deletes the device's prior certificate (if any), updates rotation metadata (resets failure count, increments success count, may set `SUCCESS_ROTATION_LOCK` at 10), and returns `201` with `certificate` and `trn`.
6. On failure after the certificate was already issued, rotation metadata is updated to increment the failure counter (may set `FAILURE_ROTATION_LOCK` at 10) before the error is re-raised.
7. If the product also uses Trimble IoT, a separate call activates the device in IoT with the newly issued certificate ([F02](./feature-device-activation-lifecycle.md)) — not part of these two BLUs.
8. Renewal repeats steps 2–6 when the certificate nears its ~3-year expiry, or immediately if unlocked early via `PATCH /devices/{deviceId}?unlockCertRotation=true`.

### IAM Bootstrap Failure Handling (code-verified)

| Failure | HTTP | Notes |
| --- | --- | --- |
| Missing/empty/invalid CSR, bad signature | 400 (BTS_001–BTS_005) | Rejected before device lookup; not counted toward failure-rotation lock |
| Device not found for fingerprint + CN | 404 (BTS_006) | |
| Device blocked | 400 (BTS_009 on Bootstrap; `DEV_117` on Devices BLU endpoints) | Unblock via `PATCH /devices/{deviceId}` with `status=ACTIVE` first |
| Success/failure rotation locked | 400 (BTS_007/BTS_008) | Unlock via `PATCH ...?unlockCertRotation=true` by a non-device caller, or wait for the 24 h window to expire |
| 5-certificate quota reached | 400 (DEV_033/BTS_300) | Exempt only for configured device models |
| Certificate-issuance call fails (Device Certificate API) | 4xx/5xx (BTS_300) passthrough, or 500 (BTS_500) | Failure counted toward `FAILURE_ROTATION_LOCK` |
| Old-certificate deletion fails post-rotation | 201 (rotation still succeeds) | Old certificate may remain mapped, consuming quota — logged, not surfaced to caller |
| Unlock attempted without `publicKey` | 400 (DEV_062) | |
| Unlock attempted while already `ACTIVE` | 409 (DEV_061) | |

## Bootstrap v1 versus v2 — QA Matrix

| Scenario | v1 (IoT Bootstrap) | v2 (IAM Bootstrap) |
| --- | --- | --- |
| Recommended for | Profiles-managed (platform default) | IAM-managed |
| App auth for setup | TID bearer on `/bootstrap/configurations` | TID bearer on `/devices` |
| Device auth for cert | JWT (RS256/ES256) | CSR + stored public key (`POST /bootstrap`) |
| CSR required | Optional | **Required** |
| IoT activate in same call | Optional (default on) | **No** — separate IoT API |
| Unlock rotation lock | PATCH bootstrap config → Active | `PATCH /devices/{deviceId}?unlockCertRotation=true` (device cannot unlock itself; requires `publicKey` configured; rejected if already `ACTIVE`) |
| 429 vs failure lock | Code counts 429; IoT docs say no | `[Requires Clarification]` — no explicit 429 path found in Bootstrap/Devices BLU code |
| Probe endpoint | `/v1/certificates/probe` | Not applicable |
| Certificate quota | Not applicable (separate IoT device cert model) | 5 certs/device, shared with Device Certificate API; per-model exemption config |
| Block/unblock device | Not applicable | `PATCH /devices/{deviceId}` with `status` + `statusMetaData` (mutually exclusive with all other update fields) |

### IoT Bootstrap (v1) QA Considerations

**Positive:** IAM-origin and Profiles-origin into AWS/Azure groups; re-rotation; CSR vs derived CN; IoT activation disabled; dual connection-context devices.

**Negative:** JWT expiry edges; group/activation validation; 403; group mismatch; probe without IoT device.

**Boundary:** 10th success/failure locks; IAM 4 vs 5 certs; connection context length.

**Integration:** Certificate Due Manager; Bootstrap Migration; delete config leaves IoT/certs in place.

**Regression hotspots:** 429 counting; failure lock after expired window without persisted window; failure threshold setting ignored; probe bypasses locks; origin misclassification; best-effort old-cert removal.

### IAM Bootstrap (v2) QA Considerations

**Positive:** `POST`/`PATCH /devices` with valid RSA/EC public key; `POST /bootstrap` (no bearer token) returns 201 with `certificate` + `trn`; CSR `common_name` = device serial number; renewal via the identical call; old certificate removed on successful rotation; manual unlock via `PATCH ...?unlockCertRotation=true`; model-exempt devices bypass the 5-cert quota; IoT activation performed as a separate step after a v2 cert.

**Negative:** `publicKey` not configured when attempting unlock (`DEV_062`); malformed/non-RSA-EC `publicKey` (`DEV_049`/`DEV_050`); missing/empty/invalid CSR or bad signature (`BTS_001`–`BTS_005`, rejected before entity lookup); CSR `common_name` not matching any device (`BTS_006`); blocked device on bootstrap or Device Certificate API calls (`BTS_009`/`DEV_117`); device attempting to unlock itself or to set `unlockCertRotation` alongside its own `publicKey` update; 5-certificate quota exhausted (`DEV_033`); status/statusMetaData validation (missing `reason`/`comment`, `reason` present while activating, non-exclusive fields in the same PATCH).

**Boundary:** 10th success vs. 10th failure in the 24-hour rotation window; rotation window auto-reset after expiry; `comment` at the 250-character limit; `DEV_061` conflict when unlocking an already-`ACTIVE` device; 5 vs. 6 certificates with and without the model-exemption config.

**Integration:** Old-certificate deletion failure during rotation (rotation still returns 201, stale cert may still count toward quota); Device Certificate API and Bootstrap API sharing the same quota and blocked-device gate; IoT activation of a device using a v2-issued certificate and subsequent MQTT connect ([F04](./feature-device-connectivity-mqtt-access.md)); Bootstrap Migration copying v1 config public keys into IAM device records should align with these validations for migrated models.

**Regression hotspots:** failures prior to device resolution (CSR format/signature) intentionally not counted toward the failure lock — a regression here would silently tighten/loosen the lock threshold; best-effort old-certificate cleanup masking a stale certificate still occupying quota; status/statusMetaData field-exclusivity rules (easy to accidentally allow a status change bundled with other device fields).

## Bootstrap Provisioning Items Requiring Clarification

**IoT Bootstrap (v1)**

- `[Requires Clarification: intended handling of HTTP 429 — code counts it toward FailureRotationLock, IoT docs say it does not]`
- `[Requires Clarification: failed rotation after window expiry and failure-lock window persistence]`
- `[Requires Clarification: per-environment thresholds; failure lock reuses success limit]`
- `[Requires Clarification: probe purpose and IAM-origin support]`
- `[Requires Clarification: IAM-origin programs — IoT bootstrap v1 vs IAM bootstrap v2 in production]`
- `[Requires Clarification: connection-context uniqueness on configuration create]`
- `[Requires Clarification: IAM 5-cert limit error surfacing]`
- `[Requires Clarification: Bootstrap behaviour during Core and Message-Flow DR]`
- `[Requires Clarification: Bootstrap API regions and rate limits]`
- `[Requires Clarification: Bootstrap Migration live sync eligibility]`
- `[Requires Clarification: certificate validity per issuer; rotation-window UTC]`

**IAM Bootstrap (v2)**

- Resolved by code + platform documentation: `POST /bootstrap` requires **no bearer token**; the CSR signature against the stored `publicKey` fingerprint is the sole authentication mechanism.
- Resolved by code: unlocking `SuccessRotationLock`/`FailureRotationLock` is exclusively `PATCH /devices/{deviceId}?unlockCertRotation=true` by a non-device caller with device update permission; no DELETE-certificate workaround exists in the Bootstrap/Devices BLU code (platform docs' DELETE-based workaround could not be confirmed against this code).
- `[Requires Clarification: whether DPoP proof validation (BTS_250/BTS_251) applies to POST /bootstrap in practice — not present in the inspected bootstrap/devices BLU code, only in the platform error catalog]`
- `[Requires Clarification: whether HTTP 429/throttling responses count toward the IAM FailureRotationLock]`
- `[Requires Clarification: IAM bootstrap regions and rate limits]`
- `[Requires Clarification: full list and governance process for the per-model certificate-limit exemption config (`iam/devices_config/cert_limit_exempt_models`)]`

## Related Knowledge Base Documents

- [F23 IAM Device Lifecycle Management (CRUD, Block/Unblock, Search, DMA)](./feature-iam-device-lifecycle-management.md)
- [F24 Device Account Transfer](./feature-device-account-transfer.md)
- [F02 Device Activation and Lifecycle](./feature-device-activation-lifecycle.md)
- [F03 Resource Authorization and IAM Migration](./feature-resource-authorization.md)
- [F04 Device Connectivity and MQTT Access Control](./feature-device-connectivity-mqtt-access.md)
- [F01 Device Group Lifecycle and Delivery Topology](./feature-device-group-lifecycle.md)
- [Authentication and Authorization](../foundation/authentication-and-authorization.md)
- [Platform Dependencies](../foundation/platform-dependencies.md)
- [Disaster Recovery, Quotas, and Operational Limits](../foundation/disaster-recovery-and-quotas.md)
- [Events and Asynchronous Workflows](../foundation/events-and-async-workflows.md)
- [Services and Components Catalog](../foundation/services-and-components.md)
- [Glossary](../foundation/glossary.md)

### Platform documentation (external)

- IAM Bootstrap v2 hub: [bootstrap/devices](https://docs.trimblecloud.com/identity-and-access-management/how-to-guides/bootstrap/devices/)
- IAM rotation limits: [cert_rotation_limits](https://docs.trimblecloud.com/identity-and-access-management/how-to-guides/cert_rotation_limits/)
- IoT Bootstrap v1 prerequisites: [iot-device-bootstrap-provisioning-certificate](https://docs.trimblecloud.com/iot-service/how-to-guides/bootstrap/iot-device-bootstrap-provisioning-certificate/)
- IoT bootstrap limits/throttling: [iot-device-bootstrap-limits-throttling](https://docs.trimblecloud.com/iot-service/reference/iot-device-bootstrap-limits-throttling/)