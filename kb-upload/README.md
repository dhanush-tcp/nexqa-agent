# NexQA Knowledge Base Upload

This folder owns the direct Markdown/OpenAPI-to-Knowledge-Service upload flow for the NexQA stage library.

- Stage API: `https://kb.stage.trimble-ai.com/v1`
- Library: `e4e50e67-2d36-485b-bad6-5f36fd66acdd`
- Source list: `documents.txt`
- Uploader: `upload_kb.py`

`documents.txt` discovers Markdown and OpenAPI YAML recursively under `knowledge-base/foundation/`, `features/`, and `services/`. New documents there are picked up automatically. Excluded: README files; anything under `plans/` or `standards/`; anything under `assets/` (images and other binaries); and filenames whose first token is `readme` or that contain a separate `plan`/`plans` token (`control-plane` is not treated as a plan). Only `.md`, `.yaml`, and `.yml` are eligible; other extensions are skipped with a stderr notice.

The architecture PNG under `foundation/assets/` is not uploaded. Searchable coverage for the diagram comes from `foundation/architecture-diagram.md`, which inventories zones, labels, and flows in text.

Install the YAML parser dependency once:

```bash
python3 -m pip install -r kb-upload/requirements.txt
```

## Chunking approach

Each source file becomes one Knowledge Service document.

For Markdown, YAML frontmatter supplies the stable document ID, title, source date, and tags.

The uploader:

1. Parses YAML frontmatter as metadata and retains the Markdown body, including the H1, link targets, related documents and clarification notes.
2. Splits first on H2 headings and then on H3 headings when a section is large.
3. Splits oversized sections on Markdown block boundaries. Tables are kept intact where possible; a large table repeats its header rows.
4. Targets about 3,500 characters per chunk and enforces the API's 10,000-character limit.
5. Prepends a document/heading breadcrumb to every chunk and uploads it as `chunkType: contextual`.
6. Uses flat sequential `chunkIndex` values. No `parentChunkId` is set, allowing neighbor retrieval across the whole document.
7. Stores the same breadcrumb in `location.displayPath` and `location.headingPath`.

There is no arbitrary sliding-window overlap. The heading breadcrumb provides context, while the Knowledge Service neighbor operation can expand around a search hit.

For the OpenAPI YAML, the uploader:

1. Creates one stable document named `api-iot-control-plane-bootstrap-openapi-v2-1`.
2. Creates an overview chunk containing API metadata, servers, tags, and global security.
3. Creates one contextual chunk per `path + HTTP method`, including path parameters and the complete operation contract.
4. Creates one contextual chunk per component schema, parameter, response, request body, security scheme, and other named component.
5. Splits only an individual oversized operation or component into numbered parts.

This keeps API operations independently retrievable while preserving reusable schemas as separate searchable chunks. The current specification produces 249 OpenAPI chunks, all below the API's 10,000-character limit.

## Safety and authentication

The default command is a local dry run. The API is called only when `--upload` is present.

The bearer token is read from `KB_TOKEN` and is never written to disk or printed. By default, `source.createdBy` and `source.updatedBy` use `users:<JWT sub>`. Pass `--actor applications:<id>` or set `KB_ACTOR` when using an application identity.

The uploader refuses to overwrite an existing staging generation unless `--replace-staging` is explicitly supplied. This prevents one writer from silently superseding another writer's unpublished work.

## Review the generated chunks

Run from the repository root:

```bash
python3 kb-upload/upload_kb.py --output kb-upload/dry-run.json
```

This validates the collection and prints document/chunk counts. Inspect `kb-upload/dry-run.json` before uploading. The generated preview and local upload state are ignored by git. To check that the chunks retain the Markdown body lines and reconstruct the OpenAPI contract, run:

```bash
python3 -m unittest discover -s kb-upload
```

Review one document:

```bash
python3 kb-upload/upload_kb.py \
  --file knowledge-base/features/feature-firmware-ota-updates.md \
  --output kb-upload/dry-run.json
```

`--file` only accepts discovered documents. The full collection is checked for duplicate IDs before filtering, including for `--changed` and `--file`.

## Publish new or changed documents

From the repository root, review the incremental dry run, then supply the stage token locally (zsh):

```bash
python3 kb-upload/upload_kb.py --changed
read -rs 'KB_TOKEN?Stage token: '
export KB_TOKEN
python3 kb-upload/upload_kb.py --changed --upload
unset KB_TOKEN
```

For each document, the script:

1. Gets the document by its frontmatter `id`.
2. Creates the document if it does not exist.
3. Creates a `replace` staging generation when needed.
4. Uploads chunks in batches of at most 100 and fails if the response reports chunk errors.
5. Refetches the document to confirm it still owns the current staging generation.
6. Calls the asynchronous v2 publish endpoint.
7. Polls the document until its published `generationId` matches.
8. Records the successful source SHA-256, pipeline version, source URI, destination and generation in `.upload-state.json`, keyed by stable document ID.

If a document succeeds and a later one fails, state is saved for the successful document. Fix the problem and use `--changed --upload` to continue without republishing unchanged files. The older path-keyed state is read by document ID and migrated on the next successful publish. Legacy entries assume the default stage library, URN and pipeline version 1.0. Markdown is refreshed once to restore cross-references. `--changed` compares local upload history; it cannot detect a document deleted or edited independently on the server.

## Update an edited Markdown document

Keep the YAML frontmatter `id` unchanged. The ID is the stable Knowledge Service document identity even if the source filename changes.

Update one file:

```bash
python3 kb-upload/upload_kb.py \
  --file knowledge-base/features/feature-firmware-ota-updates.md \
  --upload
```

The uploader creates a new staging generation, uploads the complete newly chunked file, and publishes it. Publication atomically replaces all old chunks for that document. Chunks are immutable, so the script intentionally does not patch only the changed chunks.

If the chunking algorithm changes, increment `PIPELINE_VERSION` for Markdown or `OPENAPI_PIPELINE_VERSION` for YAML. `--changed` will then include affected documents even if their source bytes are unchanged.

## Update the OpenAPI document

When the YAML changes, keep the same path and run:

```bash
python3 kb-upload/upload_kb.py \
  --file knowledge-base/foundation/openapi-iot-control-plane-and-bootstrap-api-v2.1.yaml \
  --upload
```

The script parses the new contract, rebuilds every operation and component chunk, creates a replacement generation, and publishes it atomically. It does not leave removed operations or obsolete schemas in search.

## Existing staging generation

By default, the script stops with an explanation if a document already has an unpublished staging generation. Inspect who created it and whether it should be published or abandoned.

Only when it is safe to supersede that work:

```bash
python3 kb-upload/upload_kb.py \
  --file knowledge-base/features/feature-firmware-ota-updates.md \
  --replace-staging \
  --upload
```

Creating the new generation makes the older staging generation unpublishable.

## Source URIs

Without configuration, source URIs are stable URNs such as:

```text
urn:nexqa:knowledge-base:feature-firmware-ota-updates
```

To produce navigable source links, set a repository URL prefix:

```bash
export KB_SOURCE_BASE_URI='https://your-repository.example/path/to/repo'
```

The relative source path is appended to that value.

## Adding or removing source files

Add the file under `knowledge-base/` and run a dry run. Markdown files must have the frontmatter fields `id`, `title`, `category`, `domain`, and `last_updated`. `tags` and `services` must be lists when present. YAML files must be valid OpenAPI specifications. Additional API specifications derive their IDs from their filenames; keep those names stable.

Removing a source file prevents future updates but does not delete the already published Knowledge Service document. Deletion is intentionally outside this script to avoid accidental data loss.
