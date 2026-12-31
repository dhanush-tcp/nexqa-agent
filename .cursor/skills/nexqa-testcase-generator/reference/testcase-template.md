# Test Case Document Template

Use this structure for the generated markdown file.
Do **not** store Zephyr field schemas here — fetch live via `jira etools`
when Zephyr JSON is requested.

```markdown
# Test Cases: <Story Key> — <Story Title>

**Epic:** <Epic Key> — <Epic Title>
**Design doc:** <link/name>
**Scope (categories covered):** <list the categories chosen in the clarification phase>
**Assumptions / open items:** <anything the user explicitly accepted as an assumption instead of clarifying>
**Zephyr JSON:** <yes — projectKey=… / no>

---

### TC-01 — <short, specific title>
**Category:** Positive | Negative | Boundary | Permission/Configuration | Dependency
**Approval:** 0

**Preconditions:**
- <build state from zero in order, e.g. create device in IAM, then activate in IoT>
- <mark any user-approved fixed/shared resource as Fixed — do not recreate/delete>

**Steps:**
| # | Step | Expected Result |
| - | --- | --- |
| 1 | <METHOD /path/suffix; for POST/PATCH/PUT include compact payload of fields under test> | <response code; error message if any; other observable result> |
| 2 | <plain action> | <observable, verifiable outcome> |

**Cleanup:**
- <delete all resources this case created, dependents first>
- <do not delete Fixed resources>
- If only fixed resources were used: "No cleanup required (fixed resources only)."

### TC-02 — <short, specific title>
... (flat list continues; no Behaviour section headers)

---

## Coverage Matrix

| Acceptance Criterion | Covered by (TC + step) | Category |
| --- | --- | --- |
| <AC 1> | TC-01 steps 1–3 | Positive |
| <AC 2> | TC-01 step 4; TC-02 steps 1–2 | Negative |
| <AC 3> | Gap: <reason> | — |

- Every acceptance criterion from the Jira story must appear as a row.
- Cite specific step numbers when a TC covers multiple ACs or only part of
  an AC; use a step range when consecutive steps apply.
- Use "Gap: <reason>" when an AC has no covering step (do not omit the row).
- Category column reflects the Category label(s) of the covering TC(s).
```

## Conventions

- **Flat list only:** emit `### TC-...` headings in sequence. Do **not** add
  `## Behaviour:` or other behaviour-grouping section headers.
- **ID format:** `TC-<NN>` only (e.g. `TC-01`, `TC-02`) — zero-padded,
  sequential. Do **not** include the story key in the test case ID.
- **Approval:** every case starts with `**Approval:** 0`. When the user
  approves in chat (e.g. “approving TC-01, TC-02”), set those cases to
  `**Approval:** 1` in the markdown and `"approval": 1` in the sibling
  JSON only — do not upload. Upload to Zephyr only when the user
  explicitly asks to upload, and only for approved cases.
- **Merge same-mode scenarios:** combine shared setup/category into one TC
  with numbered execution steps; new TC only when setup, category, or
  cleanup must differ.
- **Preconditions from zero:** always create required state in order from
  scratch unless the user explicitly named a fixed resource.
- **Execution steps:** plain action text only — no per-step short title
  prefix.
- **API steps:** **HTTP method** + **path suffix**. Expected Result includes
  **response code** and **error message** when expected. For **POST / PATCH
  / PUT**, add a **compact payload** of only fields under test in the Step
  cell (space-effective; not full schemas).
- **Cleanup:** mandatory; dependency-ordered; remove everything the case
  created; never delete Fixed resources.
- **Plain language otherwise:** no code blocks, class/function names, or
  CLI outside method + path + compact payload.
- **Sibling Zephyr JSON** (if requested): same folder as the markdown,
  named `testcases-<STORY-KEY>.zephyr.json`, with per-case `approval: 0`,
  `zephyrKey: null`, and a `zephyr` object shaped from the **live** project
  sample (or user-confirmed best practice). Do not keep a Zephyr schema in
  this reference file.
