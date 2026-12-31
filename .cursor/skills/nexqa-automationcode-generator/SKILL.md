---
name: nexqa-automationcode-generator
description: Trigger when the user provides a testcases Markdown file with approved test cases, asks to generate or plan automation suites, or wants to map approved test cases to an existing or new automation repository.
---

# Generate automation from approved Markdown test cases

Keep discovery and planning read-only. Treat case approval, repository
confirmation, and execution plan approval as separate decisions. Do not
create or modify repository files, install dependencies, run scaffolding,
or generate automation code before the user approves the execution plan.

## 1. Filter the Markdown by approval

1. Read the provided testcases Markdown file. Ask for the file or its path
   if missing. Identify the story key and design references when present.
2. Check each case's own approval field within its section. For NexQA
   Markdown, read `**Approval:** 1` as approved and `**Approval:** 0` as
   unapproved. Accept other formats only when they explicitly mark the
   case as approved. Ignore mentions in examples and coverage matrices.
   Never infer approval from a sibling JSON file or a request to automate.
3. Pause before planning or coding if no cases qualify, if a marker is
   missing or unclear, or if duplicate IDs or conflicting markers make
   approval ambiguous. Ask the user to confirm the affected IDs and
   resolve the Markdown. Recheck the file before continuing. Do not
   change approvals yourself.
4. Extract only approved cases. Preserve each ID, title, category,
   preconditions, fixed resources, numbered actions, expected results,
   cleanup, and any acceptance criteria linked to those steps.

## 2. Find and confirm the automation repository

1. Start at the active workspace folder. Inspect the root and nested
   folders for repository boundaries, workspace manifests, runner configs,
   test suites, and CI test commands. Skip dependencies and build outputs.
2. Distinguish a standalone repository from a package in a monorepo or a
   nested repository in a multi-repo workspace. Do not assume the Markdown
   location or a Git root alone identifies the automation target.
3. Show each plausible path with brief evidence. Ask the user to select
   and confirm the exact repository path and suite directory, even for a
   single match. Wait for confirmation before proceeding.
4. If no automation repository exists, do not generate code. Ask whether
   to start from scratch. If declined, stop and ask for an existing path.
   If accepted, switch to Plan mode and confirm the proposed target path,
   language, framework, test runner, project layout, authentication,
   environment configuration, and architecture. Include client, fixture,
   assertion, and cleanup patterns. Do not scaffold the project yet.

Use `SwitchMode` with `target_mode_id: plan` to enter Plan mode when
needed. If unavailable, keep planning read-only in chat.

## 3. Verify context and API details through MCP

Review the current chat and approved cases. Retrieve missing Jira story
context and design documents via MCP, even if the steps look complete.
Use the story key and document references to locate the right sources.
Ask for an identifier if you cannot identify the story or document.

For each approved case, check every operation, including setup and cleanup:

- Identify the base URL or broker endpoint and its environment setting.
- Verify the HTTP method and route, including path and query parameters,
  or the IoT topic, command, and expected event or acknowledgement.
- Verify the request or payload schema, required fields, types, and
  scenario-specific values or intentional omissions.
- Confirm the auth scheme, role, headers, and config references. Never
  request or embed secret values.
- Verify the expected status or response code, success or error message,
  and response body schema. For asynchronous operations, verify how to
  match the response and when to time out. Distinguish a documented empty
  response from an unknown response.

Discover available MCP tools by role. Look up missing or conflicting
details in this order, carrying remaining questions to the next source:

1. **NexQA MCP**: search product knowledge for contracts and behavior.
2. **Platform KB MCP**: check shared services, auth, and platform rules.
3. **Jira etools MCP**: fetch the story, acceptance criteria, and linked
   design documents. Follow document links through the relevant document
   MCP when Jira returns only a link.

Record the source for each resolved detail. Flag unavailable sources.
After checking all three for outstanding gaps, ask targeted questions by
case ID and step. State the missing field or conflicting values and ask
for the relevant API spec or decision. Wait for answers before finalizing
the plan. Do not guess values or use mocks to hide missing requirements.

## 4. Match the target repository

- Read local instructions, representative tests, runner configuration,
  and CI commands in the confirmed target. Identify the language,
  framework, folder structure, naming, clients, fixtures, helpers,
  assertions, and environment and config handling.
- Map each approved case and step to existing files and symbols. Reuse
  matching utilities and tests. Propose new helpers only for gaps.
  For a new repository, follow the design confirmed in step 2.
- Preserve setup order and expected results. Plan cleanup even on failure:
  remove resources created by the case before their dependencies, restore
  changed shared state, and never delete fixed resources.

## 5. Present the execution plan and wait

Enter Plan mode if not already there. Once requirements and contracts
are clear, present the following for review without writing a plan file
to the repository:

1. **Scope**: name the source Markdown, approved IDs, confirmed target
   path, suite, language, runner, and relevant repository conventions.
2. **Per-case mapping**: link each ID and step to its proposed test name,
   setup, client or helper calls, test data, assertions, and cleanup.
   Identify existing coverage and distinguish reuse from new work.
3. **Assumptions and mocks**: list any remaining nonblocking assumptions,
   proposed mocks, reasons, and coverage limits. State "None" if empty.
   Return to clarification for any unresolved required detail.
4. **Exact file manifest**: list every file to create or edit, including
   configuration and dependencies. Give each exact repository-relative
   path, action, purpose, key symbols, helpers or tests, and linked case
   IDs. Avoid wildcards and placeholder paths.
5. **Execution and verification**: order the changes and specify focused
   test commands, prerequisites, checks, and expected outcomes.

Ask the user to approve this plan explicitly. Stop here for planning or
mapping requests. Never treat case approval, path confirmation, or consent
to start from scratch as approval to implement.

## 6. Implement only after approval

On explicit approval to execute, recheck the approved Markdown cases and
target path. If the scope, approvals, or file manifest changed, pause and
obtain approval for a revised plan. Switch to Agent mode if needed.
Implement only the approved changes. Run the agreed checks and report
coverage by case ID, changed files, results, and any checks not run.
