---
id: feature-bootstrap-certificate-rotation
title: Trimble IoT and IAM Bootstrap Provisioning and Certificate Rotation
category: feature
domain: provisioning
services:
  - Bootstrap Configuration API
  - Bootstrap Certificate API
  - IAM Bootstrap API
  - IoT Control Plane API
  - Bootstrap Migration
  - Certificate Due Manager
status: draft
last_updated: 2026-12-05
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
| Exclusions | Certificate expiry reminders (Certificate Due Manager, F16, not yet documented). Application (device-mediated) certificate rotation via IAM Application PATCH is governed by the same IAM [rotation limits](https://docs.trimblecloud.com/identity-and-access-management/how-to-guides/cert_rotation_limits/) but is not detailed here. Server-side certificate association via `POST /devices/{deviceId}/certificates` is an alternative to bootstrap, not bootstrap itself. |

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

*The following reflects Trimble IAM platform documentation and API error catalog unless marked code-verified for the IoT repository.*

### IAM Bootstrap Functional Capabilities

- **Configure public key on IAM device** — `POST /devices` or `PATCH /devices/{deviceId}` with `publicKey` (and serialNumber, model, manufacturer; optional `sku` on create). Application uses TID bearer token. PEM newlines as `\n` in JSON. [Configure Public Key guide](https://docs.trimblecloud.com/identity-and-access-management/how-to-guides/bootstrap/devices/configure-publickey/).
- **Create operational certificate** — `POST /bootstrap` with JSON `{ "csr": "..." }`. **No bearer token** in Authorization per how-to; IAM validates CSR signature against stored `publicKey` (BTS_005). CSR `common_name` must equal device **serialNumber** (BTS_006 if entity not found). Returns **201** with `certificate` and `trn`. [Create operational cert](https://docs.trimblecloud.com/identity-and-access-management/how-to-guides/bootstrap/devices/create-operational-device-cert/).
- **Renew operational certificate** — same `POST /bootstrap` when setup unchanged (~3 year validity). [Renewal guide](https://docs.trimblecloud.com/identity-and-access-management/how-to-guides/bootstrap/devices/certificate-renewal-process-device/).
- **Read lock status** — `GET /devices/{deviceId}?include=full` exposes `certRotationLock`.
- **Unlock rotation lock** — `PATCH /devices/{deviceId}` by a user or application with device update permission. **Device cannot unlock itself.** Alternatively, platform docs describe deleting an existing certificate via DELETE Certificate API to clear lock without waiting 24 h. [Rotation limits](https://docs.trimblecloud.com/identity-and-access-management/how-to-guides/cert_rotation_limits/).
- **Activate in Trimble IoT (separate)** — after v2 issuance, use IoT Control Plane activation with the new certificate ([F02](./feature-device-activation-lifecycle.md)); IoT AWS/Azure bootstrap workflows that create IAM devices without `certCommonName` expect this split.

### IAM Bootstrap Business Rules and Limits (platform documentation)

| Rule | Detail |
| --- | --- |
| Success rotation lock | Max **10 successful** certificate requests per identity in **24 hours** → SuccessRotationLock; further requests 400 with next allowed time (BTS_007). |
| Failure rotation lock | **10 consecutive failed** requests in 24 hours → FailureRotationLock (BTS_008). |
| Typical usage | ~1 request at provisioning and ~1 every ~3 years at expiry. |
| Certificate quota | Max **5** active certificates per device (Bootstrap API + Device Certificate API). At limit: 400 `Device already has 5 certificates mapped`. |
| Blocked device | Bootstrap not allowed when IAM device `status` is BLOCKED (BTS_009). |
| HTTP 429 | IAM/platform rotation docs focus on validation errors for failure lock; `[Requires Clarification: whether 429 counts toward IAM FailureRotationLock, parity with IoT bootstrap code vs IoT docs]` |
| DPoP | IAM bootstrap error catalog includes DPoP proof validation failures (BTS_250, BTS_251). `[Requires Clarification: when DPoP is required on POST /bootstrap vs CSR-only auth]` |

### IAM Bootstrap Certificate Request Validation (BTS error catalog)

| Code | HTTP | Meaning |
| --- | --- | --- |
| BTS_001–BTS_002 | 400 | Missing/empty `csr` |
| BTS_003–BTS_005 | 400 | Invalid CSR PEM / key extract / signature validation failed |
| BTS_006 | 404 | No entity for CSR `common_name` (serial number) |
| BTS_007–BTS_008 | 400 | Success or failure rotation lock |
| BTS_009 | 400 | Blocked device |
| BTS_250–BTS_251 | 400/401 | DPoP validation/binding failures |

### IAM Bootstrap End-to-End Workflow

1. Create IAM device (optionally with `groupId` query param) and associate to group; set `publicKey` on create or patch.
2. Device generates CSR (CN = serial number) and calls `POST /bootstrap`.
3. IAM issues operational certificate; device uses cert for TID mTLS device authentication.
4. If the product uses Trimble IoT: application or workflow activates device in target group with the issued certificate (not automatic in v2).
5. Renewal: repeat step 2 when certificate nears expiry.

### IAM Bootstrap Failure Handling

| Failure | HTTP | Notes |
| --- | --- | --- |
| Invalid CSR / signature | 400 (BTS_*) | Contributes to failure lock per platform |
| Device not found for CN | 404 (BTS_006) | |
| Rotation locked | 400 (BTS_007/008) | Unlock via PATCH or wait 24 h; or delete cert per docs |
| 5 certificates | 400 | Quota exhausted |
| Blocked device | 400 (BTS_009) | Unblock device status first |

## Bootstrap v1 versus v2 — QA Matrix

| Scenario | v1 (IoT Bootstrap) | v2 (IAM Bootstrap) |
| --- | --- | --- |
| Recommended for | Profiles-managed (platform default) | IAM-managed |
| App auth for setup | TID bearer on `/bootstrap/configurations` | TID bearer on `/devices` |
| Device auth for cert | JWT (RS256/ES256) | CSR + stored public key (`POST /bootstrap`) |
| CSR required | Optional | **Required** |
| IoT activate in same call | Optional (default on) | **No** — separate IoT API |
| Unlock rotation lock | PATCH bootstrap config → Active | PATCH IAM device (not self); or DELETE certificate per IAM docs |
| 429 vs failure lock | Code counts 429; IoT docs say no | `[Requires Clarification]` |
| Probe endpoint | `/v1/certificates/probe` | Not applicable |

### IoT Bootstrap (v1) QA Considerations

**Positive:** IAM-origin and Profiles-origin into AWS/Azure groups; re-rotation; CSR vs derived CN; IoT activation disabled; dual connection-context devices.

**Negative:** JWT expiry edges; group/activation validation; 403; group mismatch; probe without IoT device.

**Boundary:** 10th success/failure locks; IAM 4 vs 5 certs; connection context length.

**Integration:** Certificate Due Manager; Bootstrap Migration; delete config leaves IoT/certs in place.

**Regression hotspots:** 429 counting; failure lock after expired window without persisted window; failure threshold setting ignored; probe bypasses locks; origin misclassification; best-effort old-cert removal.

### IAM Bootstrap (v2) QA Considerations

**Positive:** POST/PATCH public key; `POST /bootstrap` returns 201 cert + TRN; CSR CN = serial; renewal same as create; mTLS to TID after issuance; IoT activation after v2 cert.

**Negative:** Missing public key; wrong CN → 404; blocked device BTS_009; 5-cert limit message; locked device until PATCH unlock.

**Boundary:** 10 successes/failures in 24 h; `certRotationLock` via `include=full`; device cannot self-unlock.

**Integration:** IoT activate device with v2-issued cert and MQTT connect ([F04](./feature-device-connectivity-mqtt-access.md)); Bootstrap Migration copying v1 config public key should align with IAM record for migrated models.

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

- `[Requires Clarification: transport auth for POST /bootstrap beyond CSR vs publicKey — DPoP requirements]`
- `[Requires Clarification: exact PATCH fields to clear SuccessRotationLock / FailureRotationLock vs DELETE certificate workaround]`
- `[Requires Clarification: whether HTTP 429 counts toward IAM failure rotation lock]`
- `[Requires Clarification: IAM bootstrap regions and rate limits]`

## Related Knowledge Base Documents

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