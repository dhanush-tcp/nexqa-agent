---
name: nexqa-testcase-generator
description: >-
  Generates QA test cases for a Jira story that belongs to an epic, using the
  epic's design documentation (Google Drive) plus product internal-architecture
  knowledge and platform-level services context (IAM, TID, etc.) from MCP
  sources. Produces a flat markdown list plus optional sibling Zephyr JSON
  (approval-gated upload via jira etools). Runs a clarification Q&A phase
  first. Use when the user asks to generate/write test cases, test scenarios,
  or a test plan for a Jira story/epic, or mentions "testcase generation" or
  Zephyr upload for this product.
---

# Test Case Generation from Epic Design Doc + Jira Story

Generates a complete test case document for one Jira story (child of an epic)
by combining the epic's design documentation, the story's Jira details, and
internal product knowledge. This skill is **generic**: everything product- or
MCP-specific lives in one clearly marked section below so the skill can be
re-pointed at a different product/repo by editing only that section.

## Required Inputs

Ask the user for these if not already given (don't guess):
1. **Epic design documentation** — a Google Drive doc/file link or name.
2. **Jira Story ID(s)** — one or more stories under that epic to generate test cases for.

If the user gives an Epic ID but no story ID, use Jira to list/confirm the
stories under that epic and ask the user to confirm which ones to cover.

## Product & Tool Sources (edit this section only when reusing the skill)

These are the only product-specific bindings in this skill. To adapt the
skill for a different product/repo, change the MCP names/tool names and
Zephyr project-key options here — do not change the workflow below.

| Purpose | MCP / Tool to use | Notes |
| --- | --- | --- |
| Jira story, epic, acceptance criteria, comments | `jira etools` MCP (`jira_get-issue`, `jira_search-issues`, `jira_get-comments`, `jira_get-issue-changelog`) | Generic across products |
| Zephyr Scale test cases (search, get, create, update, steps) | `jira etools` MCP (`jira_zephyr_search-testcases`, `jira_zephyr_get-testcase`, `jira_zephyr_create-testcase`, `jira_zephyr_update-testcase`, `jira_zephyr_replace-teststeps`, …) | Fetch live structure from existing cases; **do not** store a Zephyr schema in this skill/repo |
| Design documentation source | Google Drive MCP (`search`, `read_file` / `read_file_content`, `export_file`) | Generic across products |
| Internal product/architecture knowledge (how the system actually behaves, APIs, state machines, constraints) | **Product internal-knowledge MCP** — currently `user-nexqa-knowledge-mcp` and `user-nexqa-knowledge-stage` for Trimble NexQA IoT | **Swap this binding only** for other products |
| Platform-level services context (shared platform teams/services — IAM, TID, and other platform services documentation) | **Platform knowledge MCP** — currently `platform-kb` | Shared across products that depend on the same platform; swap only if the platform KB MCP name differs |
| **Zephyr / Jira project key options** (asked in Step 2 when Zephyr JSON is requested) | Default choices for this repo: **`IAM`**, **`IOT`** | **Replace these options** when reusing the skill for another product/repo |

Treat the product internal-knowledge MCP as the source of truth for *how this
product behaves internally* (state transitions, error codes, product
permission models, limits), the platform-kb MCP as the source of truth for
*how shared platform services behave* (IAM, TID, identity, licensing, and
other platform teams), and the design doc + Jira as the source of truth for
*what this story/epic requires*. When they conflict, flag it as a
clarification question.

## Workflow

### Step 1 — Gather context (read-only, don't generate yet)

1. Fetch the Jira story(ies): description, acceptance criteria, linked
   issues, labels, components, and the parent epic. Fetch epic-level
   comments/changelog only if the story is ambiguous.
2. Locate and read the epic's design documentation via Google Drive MCP.
   If multiple docs match, ask the user which one.
3. Query the product internal-knowledge MCP for the feature area(s) touched
   by the story (e.g. lifecycle rules, permission model, error/edge
   behaviour, dependencies on other components). Pull only what's relevant
   to this story — don't dump unrelated feature docs into context.
4. Query the platform-kb MCP for any shared platform services the story
   depends on (e.g. IAM, TID, identity, licensing, or other platform-team
   services). Pull only the platform context needed for this story's
   preconditions, permission/config scenarios, and dependency scenarios.
5. Note every ambiguity, undocumented edge case, unclear expected
   **response code**, missing **API/path** detail, or conflict between the
   design doc, Jira description, product internal knowledge, and platform
   knowledge as you go — these become Step 2 questions.

### Step 2 — Clarification phase (mandatory, before generating any test case)

Use `AskQuestion` (or ask conversationally if unavailable). Always include:

1. Any open ambiguities/conflicts from Step 1 (specific, one question per
   item — skip if none). **Must ask here** when a response code, error
   message, API path/method, or payload field under test is not clear
   (point at API spec / design doc gaps).
2. **Test category scope** — which categories to include (multi-select):
   - Positive scenarios (happy path)
   - Negative scenarios (invalid input/error handling)
   - Boundary conditions (limits, edge values, thresholds)
   - Permission and configuration scenarios (roles, access control, settings/flags)
   - Dependency scenarios (upstream/downstream systems, integration failures)
3. **Output location** — where to write outputs. Suggest under repo root:
   `nexqa-output/testcases-<STORY-KEY>/`
   (example: `nexqa-output/testcases-IAM-9734/`). Create if missing.
4. **Zephyr JSON** — ask whether they need a Zephyr-ready JSON sibling file.
   - If **no**: generate markdown only.
   - If **yes**:
     a. Ask **project key** using the options from **Product & Tool Sources**
        (currently `IAM`, `IOT`; accept another key if the user names one).
     b. Using `jira etools` Zephyr tools, **search/get existing test cases**
        in that project and learn the live field/step shape from a
        representative case. **Do not** copy or store that schema into this
        skill or `reference/` — fetch on the fly each run.
     c. If matching/existing cases are found: follow that format for the
        local Zephyr JSON.
     d. If **none** are present or usable: propose a practical best-practice
        shape aligned with what `jira_zephyr_create-testcase` /
        `jira_zephyr_replace-teststeps` accept **today**, ask the user to
        **confirm**, then proceed.

Do not proceed to Step 3 until the user has answered. Generate only for
selected categories.

### Step 3 — Generate test cases

Follow the markdown template and conventions in
[reference/testcase-template.md](reference/testcase-template.md).

Rules:
- Output a **flat list** of `### TC-NN` cases only (e.g. `TC-01`, `TC-02`) —
  **no** story key in the ID, and **no** `## Behaviour:` headers.
- **Merge overlapping / same-mode scenarios** into one TC when they share
  category, setup, and mode. Each check is a numbered step with easy-to-read
  execution text only (no per-step title prefix). Split TCs only when
  preconditions, category, or cleanup materially differ.
- Keep a **Category** label on every test case.
- Every test case must have: **Preconditions** (from zero), numbered
  **Steps** + Expected Results, **Cleanup** (dependency-ordered), and an
  **Approval** field set to `0` initially.
- **Preconditions from zero** — do not assume product state already exists
  (e.g. do not start with “device already present in IoT”). Build required
  state in order from scratch (example: create device in IAM → activate in
  IoT → then exercise the story behaviour). Fixed/shared fixtures are
  allowed only when the user **explicitly** said to reuse them; mark those
  as fixed in Preconditions.
- **Easy English** — simple words in execution steps; no dense phrasing.
- **API steps** — name the call with **HTTP method** + **path suffix**.
  Include expected **response code** and **error message** when expected.
  For **POST / PATCH / PUT** (and other body-mutating calls), include a
  **space-effective payload** of only the fields under test (compact
  inline JSON or key=value list in the Step cell — not full schemas or
  code dumps).
- **Cleanup** — remove **all resources this case created**, in
  **dependency-safe order** (dependents before parents). Do **not** delete
  resources marked as explicit **fixed** fixtures. If nothing was created
  beyond fixed fixtures, say so clearly.
- **No code otherwise** — no code blocks, class/function names, CLI, or
  pseudo-code beyond method + path + compact payload for API steps.
- Only generate for categories chosen in Step 2.

### Step 4 — Coverage matrix + files

1. End the markdown with a coverage matrix mapping each acceptance criterion
   to **TC + step**(s) and Category (see template).
2. Write markdown:
   `<output-dir>/testcases-<STORY-KEY>.md`
3. If Zephyr JSON was requested in Step 2, write a sibling file in the
   **same folder**:
   `<output-dir>/testcases-<STORY-KEY>.zephyr.json`
   Shape (local wrapper — Zephyr body fields come from the **live** sample /
   confirmed best practice, not from a stored reference):

   ```json
   {
     "storyKey": "<STORY-KEY>",
     "projectKey": "<IAM|IOT|...>",
     "testCases": [
       {
         "localId": "TC-01",
         "approval": 0,
         "zephyrKey": null,
         "zephyr": { }
       }
     ]
   }
   ```

   - `approval`: `0` = not approved (default); non-zero / `1` = approved for
     upload after review.
   - `zephyrKey`: null until uploaded; then the real Zephyr key (e.g.
     `IAM-T123`).
   - `zephyr`: payload fields/steps matching the live project format.
4. Do **not** upload to Zephyr in this step.

### Step 5 — Approve in chat vs upload (separate actions)

**Approve (chat only — no Zephyr calls):**
- When the user says they are approving cases in chat (e.g. “approving
  TC-01, TC-02” / “approve tc-01 tc-002”), update **only** those IDs:
  - markdown: set `**Approval:** 1` on each named case
  - Zephyr JSON (if present): set `"approval": 1` on each matching
    `localId`
- Do **not** upload to Zephyr on an approve message.
- Normalize IDs flexibly (`TC-01`, `tc-01`, `TC-1`, `tc-002` → match the
  local case).

**Upload (only when explicitly asked):**
- Run Zephyr upload **only** if the user asks to upload/sync to Zephyr.
- Upload **only** cases with `approval` / Approval set (not `0`).
- Use `jira etools` Zephyr create/update/steps tools with the chosen
  `projectKey`.
- After each successful create/update, write the returned Zephyr test case
  key into that entry’s `zephyrKey` and keep the local JSON in sync.
- Never upload unapproved cases. Never treat “approve” as “upload”.

## Output

- Always: markdown test case document.
- Optional (Step 2): sibling Zephyr JSON next to the markdown.
- No tool/MCP call logs in the deliverables.

## Token efficiency

- Don't fetch or paste entire design docs or full product/platform knowledge
  pages; extract only facts needed for the cases.
- Don't re-fetch Jira/Drive/product-knowledge/platform-kb content already
  gathered in the same session.
- For Zephyr format: fetch a small sample of existing cases; don't dump the
  whole project catalog into the conversation.
- Keep clarification questions short and specific.
