---
id: foundation-authentication-and-authorization
title: Trimble IoT Authentication and Authorization Model
category: foundation
domain: iot
services:
  - IoT Control Plane API
  - Bootstrap Configuration API
  - Bootstrap Certificate API
  - Custom Authorizer
status: foundational
last_updated: 2026-11-29
tags:
  - authentication
  - authorization
  - security
  - tid
  - iam
  - profiles
  - mqtt
  - x509
---

# Trimble IoT Authentication and Authorization Model

## Overview

Security in the Trimble IoT Platform spans three distinct trust boundaries:

1. **HTTP Control Plane APIs:** Caller identity via Trimble Identity (TID) bearer JWTs and resource-level authorization via Trimble IAM or legacy Profiles/Authz.
2. **Device MQTT Connectivity:** Native X.509 mutual TLS (mTLS) certificates or token-based authentication via the AWS IoT **Custom Authorizer**.
3. **Device Bootstrap and Certificate Rotation:** TID JWT protection for configuration management and device-signed asymmetric JWT proof for certificate issuance.

## Control Plane API Authentication

### Main IoT REST API (`iot/v2.1/*`, `/legacy/*`, `/admin/*`, `/internal/*`)
- Expects a TID bearer JWT in the `Authorization` header and extracts identity claims (`sub`, `azp`, `accountId`, `identity_type`).
- **Critical verification finding:** The main IoT REST API application parses bearer JWT claims **without** performing cryptographic signature, issuer, audience, or expiration verification inside the API process (`[Requires Clarification: whether upstream API Gateway enforces mandatory JWT signature, issuer, audience, and expiry validation]`).
- **Authentication bypass routes:**
  - Health checks (`/iot/v2.1/healthcheck`, `/iot/healthcheck`), Swagger documentation endpoints, and CORS `OPTIONS` preflight requests bypass JWT parsing.
  - Internal routes under `/internal/iot/*` bypass JWT parsing **except** `/internal/iot/v2.1/devices/*` and `/internal/iot/v2.1/device_skus/*`, which **do** pass through JWT parsing (unlike `/internal/iot/v2.1/groups`).

### Bootstrap APIs
- **Bootstrap Configuration API (`/bootstrap/configurations/{id}`):** Validates TID bearer JWT cryptographic signatures (`RS256`) against TID JWKS keys. Audience (`aud`) validation is disabled.
- **Bootstrap Certificate API (`/v1/certificates`, `/v1/certificates/probe`):** Authenticates the calling device using a device-signed JWT (`RS256` or `ES256`) verified against the public key stored in the device's bootstrap configuration. The token's expiration timestamp must be in the future and strictly less than 1 hour ahead.

## Resource Authorization and the IAM Migration Model

Resource-level access control in the IoT Control Plane API branches dynamically depending on the **origin** of the target Device Group or Device:

| Resource Origin | Authorization Authority | Behavior |
| --- | --- | --- |
| **IAM-origin (Modern)** | Trimble IAM | Authorizes the caller against IAM roles, accounts, TRNs, and device/group permissions. |
| **Profiles-origin (Legacy)** | Legacy Profiles + Authz | Authorizes the caller against legacy EDM Profiles and Authz policies. |
| **IAM with Profiles Fallback** | Legacy Profiles + Authz (override) | Specific groups or devices listed in the fallback override store (`iot_iam_devices`) temporarily route authorization to Profiles/Authz during migration. |

Important authorization rules and exceptions:

- **Pre-registration prerequisite:** A device must already be registered in IAM (or legacy Profiles for legacy flows) before IoT activation can succeed.
- **List actions bypass:** Certain list endpoints bypass external resource-level authorization checks and scope results by caller/request context (`[Requires Clarification: exact account/tenant scoping guarantees per list endpoint]`).
- **Replication Mode bypass:** When the IoT Control Plane API runs in **Replication Mode** (serving DR replication calls from `Disaster Resource Manager`), external resource authorization and rollback compensation are bypassed.
- **In-memory origin caching:** Resource origin and IAM-to-Profiles fallback lookup results are cached in memory without a visible expiration or cache invalidation mechanism.

## Device MQTT Authentication and Authorization

Field devices and MQTT applications authenticate to AWS IoT Core through two mechanisms:

### 1. Native X.509 Mutual TLS (mTLS)
- Devices present an X.509 client certificate (issued during provisioning or rotated via Bootstrap Certificate API) directly to AWS IoT Core or Azure IoT Hub.
- **AWS group open policy (default):** Grants devices access within `{groupId}/*` topic namespaces.
- **Per-device custom MQTT policy:** When the group's open policy is disabled, administrators can attach custom per-device MQTT topic policies via `/iot/v2.1/devices/{deviceId}/policy`.
- **IAM certificate limit:** IAM enforces a maximum of **5 active certificates per device**.

### 2. AWS IoT Custom Authorizer (Token-Based MQTT)
For token-based MQTT connections on AWS, the **Custom Authorizer** (Python Lambda) enforces a **fail-closed** flow:

1. Cryptographically validates the caller's TID JWT (`RS256`) against TID JWKS (audience validation is disabled).
2. Classifies the identity as either a **device** or an **application**.
3. Verifies regional binding so tokens/identities match the target AWS region.
4. Looks up group, rule, and consumer-group relationships in the IoT data stores.
5. For application identities, verifies permissions against IAM or legacy Authz.
6. Generates and returns a scoped AWS IoT policy document granting `Connect`, `Receive`, and `Subscribe` permissions. When Multi-Group mode applies, the authorizer computes the union of policies across the device's associated groups.

## Bootstrap Certificate Rotation Locks

To prevent runaway rotation loops or brute-force attempts, the **Bootstrap Certificate API** enforces two 24-hour sliding/windowed lock rules:

| Lock Condition | Threshold | Resulting Lock State | Recovery Action |
| --- | --- | --- | --- |
| Too many successful rotations | More than 10 successful rotations within 24 hours | `SuccessRotationLock` | Wait for lock expiry or `PATCH /bootstrap/configurations/{id}` setting status to `Active` to unlock immediately. |
| Too many consecutive failed rotations | More than 10 consecutive failed rotations within 24 hours | `FailureRotationLock` | `PATCH /bootstrap/configurations/{id}` setting status to `Active` to unlock immediately. |

- **Throttling exclusion rule:** HTTP `429` (rate-limit/throttling) responses do **not** increment the consecutive failure counter toward `FailureRotationLock`.
- **Typical operational certificate validity:** Approximately 3 years (`[Requires Clarification: exact validity policy per device class]`).

## Security and Authorization QA Considerations

- **Gateway JWT enforcement check:** Because the main IoT Control Plane API does not validate JWT signatures or expiry in application code, QA must verify in deployed environments that the upstream API Gateway rejects forged, malformed, and expired tokens before they reach the backend.
- **Internal endpoint boundary testing:** Verify that `/internal/iot/v2.1/groups` is not reachable from external/public callers, and verify that `/internal/iot/v2.1/devices/{id}` and `/internal/iot/v2.1/device_skus/{sku}/icon` enforce expected JWT requirements.
- **Cross-account and cross-group isolation:** Test that a valid TID token from Account A cannot read, update, publish to, or delete groups, devices, shadows, twins, rules, or harvested events belonging to Account B.
- **IAM versus Profiles migration parity:** Test CRUD and MQTT authorization against IAM-origin groups, Profiles-origin groups, and fallback-flagged groups. Verify behavior when a fallback override changes (watching for stale in-memory cache).
- **Custom Authorizer fail-closed tests:** Verify expired JWTs, invalid signatures, wrong-region tokens, unauthorized applications, and multi-group devices receive exact expected allow/deny policy results.
- **Bootstrap lock boundary tests:** Test the 10th and 11th successful rotation, the 10th and 11th consecutive failure, confirm HTTP `429` does not trigger `FailureRotationLock`, verify token expiry > 1 hour is rejected, and verify `PATCH` status to `Active` unlocks immediately.
- **Replication Mode isolation:** Verify that Replication Mode cannot be triggered or accessed from standard external client endpoints.

## Items Requiring Clarification

- `[Requires Clarification]` Upstream API Gateway configuration confirming mandatory JWT signature, issuer, audience, and expiry validation for the main IoT Control Plane API.
- `[Requires Clarification]` Network isolation and caller authentication protecting unauthenticated internal routes such as `/internal/iot/v2.1/groups`.
- `[Requires Clarification]` Whether disabling JWT audience (`aud`) validation in the Bootstrap Configuration API and Custom Authorizer is an intentional platform-wide TID convention.
- `[Requires Clarification]` Exact account/tenant filtering rules applied on list endpoints that bypass external resource authorization.
- `[Requires Clarification]` Exact expiry duration (if any) for `SuccessRotationLock` and `FailureRotationLock` without manual `PATCH` unlock.

## Related Knowledge Base Documents

- [IoT System Overview](./system-overview.md)
- [IoT API Surface Overview](./api-surface-overview.md)
- [IoT Platform Dependencies](./platform-dependencies.md)
- [IoT Data Model and Persistence](./data-model-and-persistence.md)
