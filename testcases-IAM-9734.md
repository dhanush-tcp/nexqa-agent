# Test Cases: IAM-9734 — Expose Intent of Use for Dealer Visibility, Filtering & Sorting

**Epic:** CDXP-1989 — Device Intent of Purchase
**Design doc:** [Design: Device Intent of Purchase](https://docs.google.com/document/d/1D8qN4lRmVUEGjdjnMcUEA1q_0XxZftIaayGQsTBRw-s/edit?tab=t.0)
**Scope (categories covered):** Positive, Negative, Boundary, Permission/Configuration, Dependency
**Assumptions / open items:**
- This document covers only the read-visibility, filter/sort, and search-index-sync portions of the design (IAM-9734's actual scope). The write/default-preserve endpoints (`PATCH /devices/{deviceId}`, `POST /sync/devices`, `PATCH /sync/devices/{deviceId}?fields=shipmentData`) and CloudEvent publication belong to a separate story and are out of scope here.
- Dealer vs. customer account-type semantics, the `doingBusinessWith` customer view, and the "absent, not null" contract are taken as described in the design doc and the Jira description; no deeper platform-kb source was available to corroborate the account-type model.
- The relative sort order of devices with no `intentOfUse` value set (nulls) is not specified in the design doc or story; TC-IAM-9734-13 is written against the most defensible assumption (nulls do not error and are stably ordered) and flagged as a gap if the actual behavior differs.
- `intentOfUse` values are set up via direct test data seeding (relation `payload`) since the write endpoints that would normally set them are out of scope for this story's test cases.

---

## Behaviour: Dealer-context + include=full read gating

`intentOfUse` is returned on device detail/listing reads only when the request is in the dealer-owning account's context, that account's type is explicitly `dealer`, and `include=full` is requested; it is omitted (never `null`) in every other context, even when a value exists on the relation.

### TC-IAM-9734-01 — Dealer owner reads device with include=full returns intentOfUse
**Category:** Positive

**Preconditions:**
- A dealer-type account `D1` exists and owns device `DEV1`.
- The `D1`–`DEV1` relation payload has `intentOfUse = "demo"`.

**Steps:**
| # | Step | Expected Result |
| - | --- | --- |
| 1 | As `D1`, send `GET /devices/{DEV1}?include=full` | HTTP 200 |
| 2 | Inspect the response body | `intentOfUse` field is present and equals `"demo"` |

**Cleanup:**
- Delete the `D1`–`DEV1` relation and device `DEV1`.
- Delete account `D1`.

*Justification: design doc "Returns `intentOfUse` only in the dealer-owning context... only with `include=full`"; Jira AC TS-005/TS-006.*

### TC-IAM-9734-02 — Dealer owner reads device without include=full omits intentOfUse
**Category:** Permission/Configuration

**Preconditions:**
- A dealer-type account `D1` exists and owns device `DEV1`.
- The `D1`–`DEV1` relation payload has `intentOfUse = "demo"`.

**Steps:**
| # | Step | Expected Result |
| - | --- | --- |
| 1 | As `D1`, send `GET /devices/{DEV1}` (no `include=full`) | HTTP 200 |
| 2 | Inspect the response body | `intentOfUse` key is absent entirely (not present, not `null`) |

**Cleanup:**
- Delete the `D1`–`DEV1` relation and device `DEV1`.
- Delete account `D1`.

*Justification: Jira AC TS-018 — "Given a read without include=full, then intentOfUse is absent."*

### TC-IAM-9734-03 — Customer reads device post-transfer never sees intentOfUse
**Category:** Permission/Configuration

**Preconditions:**
- A dealer-type account `D1` and a customer-type account `C1` exist.
- Device `DEV1` was originally dealer-owned with `intentOfUse = "demo"` on the `D1`–`DEV1` relation, then transferred so `C1` now owns it.

**Steps:**
| # | Step | Expected Result |
| - | --- | --- |
| 1 | As `C1`, send `GET /devices/{DEV1}?include=full` | HTTP 200 |
| 2 | Inspect the response body | `intentOfUse` key is absent, even though a value exists historically on the prior dealer relation |

**Cleanup:**
- Delete the `C1`–`DEV1` relation and device `DEV1`.
- Delete accounts `D1` and `C1`.

*Justification: design doc Non-Goal "Device self-read/self-write" and visibility rule "Absent... otherwise — including for the doingBusinessWith customer view and pre-existing devices"; Jira description "customer reads post-transfer" must never leak the value.*

### TC-IAM-9734-04 — Dealer viewing customer-owned device (doingBusinessWith) never sees intentOfUse
**Category:** Permission/Configuration

**Preconditions:**
- A dealer-type account `D1` and a customer-type account `C1` exist, with a `doingBusinessWith` relationship from `D1` to `C1`.
- Device `DEV1` is owned by `C1`; the `C1`–`DEV1` relation payload has `intentOfUse = "resale"` (e.g. seeded directly, simulating a leftover/legacy value).

**Steps:**
| # | Step | Expected Result |
| - | --- | --- |
| 1 | As `D1`, send `GET /devices/{DEV1}?include=full` in the `doingBusinessWith` customer view | HTTP 200 |
| 2 | Inspect the response body | `intentOfUse` key is absent |

**Cleanup:**
- Delete the `D1`→`C1` `doingBusinessWith` relationship.
- Delete the `C1`–`DEV1` relation and device `DEV1`.
- Delete accounts `D1` and `C1`.

*Justification: Jira description "dealer-viewing-customer" explicitly listed as a context where the value must be omitted; design doc "Explicitly check the owning account's type is dealer before including the value."*

### TC-IAM-9734-05 — Pre-existing device with no value ever written is absent, not defaulted
**Category:** Boundary

**Preconditions:**
- A dealer-type account `D1` exists and owns device `DEV2`.
- The `D1`–`DEV2` relation payload has no `intentOfUse` key at all (simulating a pre-existing device created before this feature shipped).

**Steps:**
| # | Step | Expected Result |
| - | --- | --- |
| 1 | As `D1`, send `GET /devices/{DEV2}?include=full` | HTTP 200 |
| 2 | Inspect the response body | `intentOfUse` key is absent (not defaulted to `"resale"`, not `null`) |

**Cleanup:**
- Delete the `D1`–`DEV2` relation and device `DEV2`.
- Delete account `D1`.

*Justification: Jira AC TS-017 — "Given a pre-existing device with no value ever written, then intentOfUse is absent, not defaulted."; design doc Non-Goal "Backfilling intentOfUse on pre-existing devices."*

### TC-IAM-9734-06 — Non-dealer account type owning the device never sees intentOfUse even with include=full
**Category:** Permission/Configuration

**Preconditions:**
- An account `A1` of a non-dealer type (e.g. `customer`) owns device `DEV3` directly (not via transfer).
- The `A1`–`DEV3` relation payload has `intentOfUse = "demo"` (seeded directly to test the gate in isolation).

**Steps:**
| # | Step | Expected Result |
| - | --- | --- |
| 1 | As `A1`, send `GET /devices/{DEV3}?include=full` | HTTP 200 |
| 2 | Inspect the response body | `intentOfUse` key is absent because the owning account's type is not `dealer`, regardless of ownership or `include=full` |

**Cleanup:**
- Delete the `A1`–`DEV3` relation and device `DEV3`.
- Delete account `A1`.

*Justification: design doc "Explicitly check the owning account's type is dealer before including the value - omit it in every other context... even if a value happens to exist on that relation."*

---

## Behaviour: Filter on intentOfUse

Device listing supports exact-match (`==`) and multi-value (`=in=`) filtering on `intentOfUse`, independent of whether `include=full` is requested.

### TC-IAM-9734-07 — Single-value filter returns only matching devices
**Category:** Positive

**Preconditions:**
- Dealer account `D1` owns `DEV1` (`intentOfUse = "demo"`) and `DEV2` (`intentOfUse = "resale"`).

**Steps:**
| # | Step | Expected Result |
| - | --- | --- |
| 1 | As `D1`, send `GET /devices?q=intentOfUse==demo` | HTTP 200 |
| 2 | Inspect the result set | Only `DEV1` is returned; `DEV2` is excluded |

**Cleanup:**
- Delete the `D1`–`DEV1` and `D1`–`DEV2` relations and both devices.
- Delete account `D1`.

*Justification: Jira AC TS-007 — "Given a single-value filter on intentOfUse, then only matching devices are returned."*

### TC-IAM-9734-08 — Multi-value filter (=in=) returns all matching devices
**Category:** Positive

**Preconditions:**
- Dealer account `D1` owns `DEV1` (`intentOfUse = "demo"`), `DEV2` (`intentOfUse = "resale"`), and `DEV3` (no `intentOfUse` set).

**Steps:**
| # | Step | Expected Result |
| - | --- | --- |
| 1 | As `D1`, send `GET /devices?q=intentOfUse=in=(resale,demo)` | HTTP 200 |
| 2 | Inspect the result set | `DEV1` and `DEV2` are both returned; `DEV3` is excluded |

**Cleanup:**
- Delete the `D1`–`DEV1`, `D1`–`DEV2`, and `D1`–`DEV3` relations and all three devices.
- Delete account `D1`.

*Justification: Jira AC TS-008 — "Given a multi-value filter (=in=), then all matching devices are returned."*

### TC-IAM-9734-09 — Filter works without include=full
**Category:** Permission/Configuration

**Preconditions:**
- Dealer account `D1` owns `DEV1` (`intentOfUse = "demo"`).

**Steps:**
| # | Step | Expected Result |
| - | --- | --- |
| 1 | As `D1`, send `GET /devices?q=intentOfUse==demo` (no `include=full`) | HTTP 200 |
| 2 | Inspect the result set | `DEV1` is returned in the filtered list, confirming filter/sort function independently of `include=full` (even though the field itself stays absent from each listed device's body per TC-IAM-9734-02) |

**Cleanup:**
- Delete the `D1`–`DEV1` relation and device `DEV1`.
- Delete account `D1`.

*Justification: design doc "Filter/sort work regardless of include=full."*

### TC-IAM-9734-10 — Filter with no matches returns an empty result, not an error
**Category:** Boundary

**Preconditions:**
- Dealer account `D1` owns only `DEV1` (`intentOfUse = "resale"`).

**Steps:**
| # | Step | Expected Result |
| - | --- | --- |
| 1 | As `D1`, send `GET /devices?q=intentOfUse==demo` | HTTP 200 (not an error) |
| 2 | Inspect the result set | Result set is empty; no error is raised for a filter that matches zero devices |

**Cleanup:**
- Delete the `D1`–`DEV1` relation and device `DEV1`.
- Delete account `D1`.

*Justification: boundary case of TS-007 — a supported value with zero matches must not be confused with an unsupported-value rejection (TS-013).*

---

## Behaviour: Sort on intentOfUse

Device listing supports sorting by `intentOfUse`, independent of `include=full`.

### TC-IAM-9734-11 — Ascending sort orders devices by intentOfUse
**Category:** Positive

**Preconditions:**
- Dealer account `D1` owns `DEV1` (`intentOfUse = "resale"`) and `DEV2` (`intentOfUse = "demo"`).

**Steps:**
| # | Step | Expected Result |
| - | --- | --- |
| 1 | As `D1`, send `GET /devices?sortBy=intentOfUse` | HTTP 200 |
| 2 | Inspect the order of the result set | Devices are ordered by `intentOfUse` value consistently (e.g. `demo` before `resale`, matching the service's defined collation) |

**Cleanup:**
- Delete the `D1`–`DEV1` and `D1`–`DEV2` relations and both devices.
- Delete account `D1`.

*Justification: Jira AC TS-009 — "Given a sort request on intentOfUse, then results are ordered accordingly."*

### TC-IAM-9734-12 — Descending sort reverses the order
**Category:** Positive

**Preconditions:**
- Dealer account `D1` owns `DEV1` (`intentOfUse = "resale"`) and `DEV2` (`intentOfUse = "demo"`).

**Steps:**
| # | Step | Expected Result |
| - | --- | --- |
| 1 | As `D1`, send `GET /devices?sortBy=intentOfUse&sortOrder=desc` (or the service's documented descending syntax) | HTTP 200 |
| 2 | Inspect the order of the result set | Order is the exact reverse of TC-IAM-9734-11's ascending result |

**Cleanup:**
- Delete the `D1`–`DEV1` and `D1`–`DEV2` relations and both devices.
- Delete account `D1`.

*Justification: Jira AC TS-009, extended to verify sort direction handling.*

### TC-IAM-9734-13 — Sorting with some devices missing intentOfUse does not error
**Category:** Boundary

**Preconditions:**
- Dealer account `D1` owns `DEV1` (`intentOfUse = "demo"`) and `DEV3` (no `intentOfUse` set).

**Steps:**
| # | Step | Expected Result |
| - | --- | --- |
| 1 | As `D1`, send `GET /devices?sortBy=intentOfUse` | HTTP 200, no error |
| 2 | Inspect the result set | Both `DEV1` and `DEV3` are present in a stable, deterministic order on repeated calls |

**Cleanup:**
- Delete the `D1`–`DEV1` and `D1`–`DEV3` relations and both devices.
- Delete account `D1`.

*Justification: gap — the design doc and story don't specify null-ordering semantics for sort; this test only asserts "no error + stable order" and should be revisited once the actual ordering rule is confirmed (see header Assumptions).*

---

## Behaviour: Validation of unsupported intentOfUse values

Filter requests using a value outside `{resale, demo}` are rejected with a clear validation error naming the allowed set.

### TC-IAM-9734-14 — Single-value filter with unsupported value is rejected
**Category:** Negative

**Preconditions:**
- Dealer account `D1` owns `DEV1` (`intentOfUse = "demo"`).

**Steps:**
| # | Step | Expected Result |
| - | --- | --- |
| 1 | As `D1`, send `GET /devices?q=intentOfUse==rental` | HTTP 400 |
| 2 | Inspect the error body | Validation error naming the supported values (`resale`, `demo`) |

**Cleanup:**
- Delete the `D1`–`DEV1` relation and device `DEV1`.
- Delete account `D1`.

*Justification: Jira AC TS-013 — "Given an unsupported filter value, then the request is rejected with a validation error listing supported values."; design doc Non-Goal "Intent values beyond resale/demo (e.g. RENTAL)."*

### TC-IAM-9734-15 — Multi-value filter containing one unsupported value is rejected
**Category:** Negative

**Preconditions:**
- Dealer account `D1` owns `DEV1` (`intentOfUse = "demo"`).

**Steps:**
| # | Step | Expected Result |
| - | --- | --- |
| 1 | As `D1`, send `GET /devices?q=intentOfUse=in=(demo,rental)` | HTTP 400 |
| 2 | Inspect the error body | Validation error naming the supported values; the request is rejected outright rather than silently dropping the invalid value and matching on `demo` alone |

**Cleanup:**
- Delete the `D1`–`DEV1` relation and device `DEV1`.
- Delete account `D1`.

*Justification: extension of TS-013 to the `=in=` multi-value operator explicitly called out in the design doc's filtering section.*

### TC-IAM-9734-16 — Unsupported value is case-sensitive / exact-match only (no wildcard)
**Category:** Negative

**Preconditions:**
- Dealer account `D1` owns `DEV1` (`intentOfUse = "demo"`).

**Steps:**
| # | Step | Expected Result |
| - | --- | --- |
| 1 | As `D1`, send `GET /devices?q=intentOfUse==Demo*` (wildcard / case variant) | HTTP 400 |
| 2 | Inspect the error body | Validation error — wildcard filtering is not supported for this field and the value is not in the allowed set as given |

**Cleanup:**
- Delete the `D1`–`DEV1` relation and device `DEV1`.
- Delete account `D1`.

*Justification: design doc "exact-match only (no wildcard), multi-occurrence allowed (=in=), closed allowed-value set {resale, demo}."*

---

## Behaviour: Regression safety for existing filter/sort fields

Adding `intentOfUse` as a new filterable/sortable field must not break existing filter/sort behavior on other device fields.

### TC-IAM-9734-17 — Existing filter/sort on another field remains unaffected
**Category:** Dependency

**Preconditions:**
- Dealer account `D1` owns `DEV1` and `DEV2` with distinct values for an existing filterable/sortable field (e.g. `status` or `model`).

**Steps:**
| # | Step | Expected Result |
| - | --- | --- |
| 1 | As `D1`, send `GET /devices?q=<existingField>==<value>` using a pre-existing filter field | HTTP 200, same result set as before this change shipped |
| 2 | As `D1`, send `GET /devices?sortBy=<existingField>` using a pre-existing sort field | HTTP 200, same ordering behavior as before this change shipped |

**Cleanup:**
- Delete the `D1`–`DEV1` and `D1`–`DEV2` relations and both devices.
- Delete account `D1`.

*Justification: Jira AC NFR-001 — "Given existing filter/sort regression tests for other fields, then they remain green."*

---

## Behaviour: Device search-index schema + sync

The device index schema adds `intentOfUse` as a new searchable attribute on the relation's per-relationship entry, and the existing background indexing process syncs persisted values into OpenSearch without requiring a reindex.

### TC-IAM-9734-18 — Persisted intentOfUse value is synced into the search index
**Category:** Dependency

**Preconditions:**
- Dealer account `D1` owns device `DEV1`.
- The `D1`–`DEV1` relation payload is updated (via direct seeding) so `intentOfUse = "demo"`.

**Steps:**
| # | Step | Expected Result |
| - | --- | --- |
| 1 | Allow the background indexing process to run (poll/wait for its normal sync interval) | No errors in the indexing pipeline |
| 2 | Query the device search index directly (or via `GET /devices?q=intentOfUse==demo`) for `DEV1` | `DEV1`'s indexed document contains `intentOfUse: "demo"` on the `D1` relation entry |

**Cleanup:**
- Delete the `D1`–`DEV1` relation and device `DEV1`; confirm the index entry is removed/updated accordingly.
- Delete account `D1`.

*Justification: Jira AC "Sync the new attribute to opensearch"; design doc "Search-index sync... add intentOfUse as a new attribute on that same per-relationship entry."*

### TC-IAM-9734-19 — Additive index schema change requires no reindex of existing devices
**Category:** Dependency

**Preconditions:**
- A pre-existing device `DEV2` (indexed before this schema change) with no `intentOfUse` value and no re-indexing triggered since the schema change.

**Steps:**
| # | Step | Expected Result |
| - | --- | --- |
| 1 | Search/filter devices on an existing indexed field (e.g. `model`) that includes `DEV2` | `DEV2` is still returned correctly; no index corruption or missing-field errors from the additive mapping change |
| 2 | Filter devices with `q=intentOfUse==demo` | `DEV2` is correctly excluded (it has no indexed value for the new field) without errors |

**Cleanup:**
- No cleanup required (no new resources created; `DEV2` is pre-existing test fixture data).

*Justification: design doc Rollout Approach — "Add intentOfUse to the search-index mapping... (additive)... zero behavior change for callers who don't send or request it"; "No zero-downtime migration is required."*

### TC-IAM-9734-20 — Filter/sort tolerate index-sync lag without erroring
**Category:** Boundary

**Preconditions:**
- Dealer account `D1` owns device `DEV3`.
- The `D1`–`DEV3` relation payload is updated so `intentOfUse = "demo"`, immediately before the background indexing process has had a chance to run.

**Steps:**
| # | Step | Expected Result |
| - | --- | --- |
| 1 | Immediately (before the next indexing cycle) send `GET /devices?q=intentOfUse==demo` as `D1` | HTTP 200, no error (index may not yet reflect the new value — `DEV3` may be transiently absent from the result, which is acceptable eventual-consistency behavior) |
| 2 | Wait for the next indexing cycle, then repeat the same filter request | `DEV3` is now present in the result set |

**Cleanup:**
- Delete the `D1`–`DEV3` relation and device `DEV3`.
- Delete account `D1`.

*Justification: dependency/boundary scenario inferred from the documented eventual-consistency behavior of this product's background indexing processes; the design doc does not state an SLA for sync latency, so this test only asserts "no error," flagged as an assumption in the header.*

---

## Coverage Matrix

| Acceptance Criterion / Behaviour | Positive | Negative | Boundary | Permission/Config | Dependency |
| --- | --- | --- | --- | --- | --- |
| TS-005/TS-006 — intentOfUse present for dealer owner + include=full | TC-IAM-9734-01 | — | — | — | — |
| TS-018 — intentOfUse absent without include=full | — | — | — | TC-IAM-9734-02 | — |
| Dealer-only visibility gate (customer post-transfer / dealer-viewing-customer / non-dealer owner) | — | — | — | TC-IAM-9734-03, TC-IAM-9734-04, TC-IAM-9734-06 | — |
| TS-017 — pre-existing device absent, not defaulted | — | — | TC-IAM-9734-05 | — | — |
| TS-007 — single-value filter returns only matches | TC-IAM-9734-07 | — | TC-IAM-9734-10 | — | — |
| TS-008 — multi-value filter (=in=) returns all matches | TC-IAM-9734-08 | — | — | — | — |
| Filter/sort independent of include=full | — | — | — | TC-IAM-9734-09 | — |
| TS-009 — sort orders results accordingly | TC-IAM-9734-11, TC-IAM-9734-12 | — | TC-IAM-9734-13 | — | — |
| TS-013 — unsupported filter value rejected with validation error | — | TC-IAM-9734-14, TC-IAM-9734-15, TC-IAM-9734-16 | — | — | — |
| NFR-001 — existing filter/sort regression tests remain green | — | — | — | — | TC-IAM-9734-17 |
| Device index schema modified for intentOfUse | — | — | — | — | TC-IAM-9734-19 |
| Sync the new attribute to OpenSearch | — | — | TC-IAM-9734-20 | — | TC-IAM-9734-18 |
