#!/usr/bin/env python3
"""Chunk and publish selected Markdown and OpenAPI files to the NexQA stage KB."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml


SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
KB_ROOT = REPO_ROOT / "knowledge-base"
DEFAULT_BASE_URL = "https://kb.stage.trimble-ai.com/v1"
DEFAULT_LIBRARY_ID = "e4e50e67-2d36-485b-bad6-5f36fd66acdd"
DEFAULT_DOCUMENT_LIST = SCRIPT_DIR / "documents.txt"
DEFAULT_STATE_FILE = SCRIPT_DIR / ".upload-state.json"
PIPELINE_ID = "nexqa-md-chunker"
PIPELINE_VERSION = "1.1"
OPENAPI_PIPELINE_VERSION = "1.0"
TARGET_CHARS = 3500
MAX_CHARS = 9000
MIN_CHARS = 600
MAX_API_CHARS = 10000
UPLOAD_BATCH_SIZE = 100
OPENAPI_METHODS = {
    "get",
    "put",
    "post",
    "delete",
    "options",
    "head",
    "patch",
    "trace",
}


class UploadError(RuntimeError):
    pass


@dataclass
class Chunk:
    content: str
    heading_path: str


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Markdown/OpenAPI chunker and Trimble Knowledge Service uploader."
    )
    parser.add_argument(
        "--upload",
        action="store_true",
        help="Call the API. Without this flag the command is a read-only dry run.",
    )
    parser.add_argument(
        "--changed",
        action="store_true",
        help="Process new documents and changes to content, pipeline, source URI or destination.",
    )
    parser.add_argument(
        "--file",
        action="append",
        default=[],
        metavar="PATH",
        help="Process one listed source file; repeat to process more than one.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Write the generated document/chunk payload preview to this JSON file.",
    )
    parser.add_argument("--base-url", default=os.getenv("KB_BASE_URL", DEFAULT_BASE_URL))
    parser.add_argument(
        "--library-id", default=os.getenv("KB_LIBRARY_ID", DEFAULT_LIBRARY_ID)
    )
    parser.add_argument(
        "--actor",
        default=os.getenv("KB_ACTOR"),
        help="Source actor such as users:<id>. Defaults to the JWT sub claim.",
    )
    parser.add_argument(
        "--source-base-uri",
        default=os.getenv("KB_SOURCE_BASE_URI"),
        help="Optional source URL prefix. Defaults to a stable urn:nexqa URI.",
    )
    parser.add_argument(
        "--replace-staging",
        action="store_true",
        help="Supersede an existing staging generation. Use only after confirming no other writer owns it.",
    )
    parser.add_argument(
        "--publish-timeout",
        type=int,
        default=180,
        help="Seconds to wait for asynchronous v2 publication.",
    )
    return parser.parse_args()


def read_document_list(path: Path = DEFAULT_DOCUMENT_LIST) -> list[Path]:
    result: set[Path] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        value = line.strip()
        if not value or value.startswith("#"):
            continue
        if not value.startswith("knowledge-base/") or ".." in Path(value).parts:
            raise UploadError(f"Source must be under knowledge-base/: {value}")
        for source in REPO_ROOT.glob(value):
            if not source.is_file():
                continue
            if not source.resolve().is_relative_to(KB_ROOT):
                raise UploadError(f"Source outside knowledge-base/: {source}")
            # Match whole tokens so "control-plane" is not mistaken for a plan.
            tokens = re.split(r"[-_.\s]+", source.stem.lower())
            rel_parts = source.relative_to(KB_ROOT).parts
            folders = {part.lower() for part in rel_parts[:-1]}
            if tokens[0] == "readme" or {"plan", "plans", "standards", "assets"} & (
                folders | set(tokens)
            ):
                continue
            if source.suffix.lower() not in {".md", ".yaml", ".yml"}:
                print(f"Unsupported file (not uploaded): {relative_path(source)}", file=sys.stderr)
                continue
            result.add(source.resolve())
    if not result:
        raise UploadError(f"No eligible documents matched {path}")
    return sorted(result)


def relative_path(path: Path) -> str:
    return path.resolve().relative_to(REPO_ROOT).as_posix()


def select_files(args: argparse.Namespace, listed: list[Path]) -> list[Path]:
    allowed = {path.resolve() for path in listed}
    if args.file:
        selected = list(dict.fromkeys((REPO_ROOT / value).resolve() for value in args.file))
        unlisted = [relative_path(path) for path in selected if path not in allowed]
        if unlisted:
            raise UploadError(
                "Refusing excluded or unlisted files: " + ", ".join(unlisted)
            )
    else:
        selected = listed

    missing = [relative_path(path) for path in selected if not path.is_file()]
    if missing:
        raise UploadError("Missing source files: " + ", ".join(missing))

    return selected


def parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise UploadError("Markdown file has no YAML frontmatter")
    try:
        end = next(index for index in range(1, len(lines)) if lines[index].strip() == "---")
    except StopIteration as exc:
        raise UploadError("Markdown frontmatter is not closed") from exc

    try:
        metadata = yaml.safe_load("\n".join(lines[1:end]))
    except yaml.YAMLError as exc:
        raise UploadError(f"Invalid YAML frontmatter: {exc}") from exc
    if not isinstance(metadata, dict):
        raise UploadError("Expected a YAML mapping in frontmatter")
    for key in ("tags", "services"):
        if key in metadata and not isinstance(metadata[key], list):
            raise UploadError(f"Frontmatter {key} must be a list")
    required = ("id", "title", "category", "domain", "last_updated")
    missing = [key for key in required if not metadata.get(key)]
    if missing:
        raise UploadError("Missing frontmatter fields: " + ", ".join(missing))
    body = "\n".join(lines[end + 1 :]).strip()
    if not body:
        raise UploadError("Markdown body is empty")
    return metadata, body


def heading_sections(body: str, title: str) -> list[Chunk]:
    lines = body.splitlines()
    starts = [index for index, line in enumerate(lines) if re.match(r"^##\s+", line)]
    if not starts:
        return split_large_section(body, title)
    starts.append(len(lines))
    chunks: list[Chunk] = []
    if starts[0] > 0 and "\n".join(lines[: starts[0]]).strip():
        chunks.extend(split_large_section("\n".join(lines[: starts[0]]), title))
    for position in range(len(starts) - 1):
        section_lines = lines[starts[position] : starts[position + 1]]
        h2 = re.sub(r"^##\s+", "", section_lines[0]).strip()
        section = "\n".join(section_lines).strip()
        if len(section) <= TARGET_CHARS:
            chunks.append(Chunk(section, f"{title} > {h2}"))
            continue
        chunks.extend(split_h3_section(section_lines, title, h2))
    return merge_small_chunks(chunks)


def split_h3_section(lines: list[str], title: str, h2: str) -> list[Chunk]:
    h3_starts = [index for index, line in enumerate(lines) if re.match(r"^###\s+", line)]
    if not h3_starts:
        return split_large_section("\n".join(lines), f"{title} > {h2}")
    boundaries = [0, *h3_starts, len(lines)]
    chunks: list[Chunk] = []
    for index in range(len(boundaries) - 1):
        start, end = boundaries[index], boundaries[index + 1]
        if start == end:
            continue
        text = "\n".join(lines[start:end]).strip()
        if not text:
            continue
        h3_match = re.search(r"(?m)^###\s+(.+)$", text)
        heading = f"{title} > {h2}"
        if h3_match:
            heading += f" > {h3_match.group(1).strip()}"
        chunks.extend(split_large_section(text, heading))
    return chunks


def split_large_section(text: str, heading: str) -> list[Chunk]:
    text = text.strip()
    if len(text) <= TARGET_CHARS:
        return [Chunk(text, heading)] if text else []
    blocks = markdown_blocks(text)
    pieces: list[str] = []
    current = ""
    for block in blocks:
        for part in split_oversized_block(block):
            candidate = f"{current}\n\n{part}".strip() if current else part
            # Keep a heading with its first block, even for a long workflow.
            limit = MAX_CHARS if re.fullmatch(r"#{1,6} .+", current) else TARGET_CHARS
            if current and len(candidate) > limit:
                pieces.append(current)
                current = part
            else:
                current = candidate
    if current:
        pieces.append(current)
    return [Chunk(piece, heading) for piece in pieces]


def markdown_blocks(text: str) -> list[str]:
    blocks: list[str] = []
    current: list[str] = []
    in_fence = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        if not in_fence and not line.strip() and current:
            blocks.append("\n".join(current).strip())
            current = []
        elif line.strip() or current:
            current.append(line)
    if current:
        blocks.append("\n".join(current).strip())
    return [block for block in blocks if block]


def split_oversized_block(block: str) -> list[str]:
    if len(block) <= MAX_CHARS:
        return [block]
    lines = block.splitlines()
    is_table = len(lines) >= 2 and "|" in lines[0] and re.match(r"^\s*\|?[\s:|-]+\|", lines[1])
    prefix = lines[:2] if is_table else []
    content_lines = lines[2:] if is_table else lines
    parts: list[str] = []
    current = list(prefix)
    for line in content_lines:
        candidate = "\n".join([*current, line])
        if len(candidate) > MAX_CHARS and len(current) > len(prefix):
            parts.append("\n".join(current))
            current = [*prefix, line]
        elif len(line) > MAX_CHARS:
            if current and len(current) > len(prefix):
                parts.append("\n".join(current))
            parts.extend(line[i : i + MAX_CHARS] for i in range(0, len(line), MAX_CHARS))
            current = list(prefix)
        else:
            current.append(line)
    if len(current) > len(prefix):
        parts.append("\n".join(current))
    return parts


def merge_small_chunks(chunks: list[Chunk]) -> list[Chunk]:
    def fits(first: Chunk, second: Chunk) -> bool:
        return (
            len(first.content) + len(second.content) + 2 <= TARGET_CHARS
            and len(first.heading_path) + len(second.heading_path) + 3 <= 500
        )

    merged: list[Chunk] = []
    index = 0
    while index < len(chunks):
        chunk = chunks[index]
        if (
            merged
            and len(chunk.content) < MIN_CHARS
            and fits(merged[-1], chunk)
        ):
            previous = merged[-1]
            merged[-1] = Chunk(
                f"{previous.content}\n\n{chunk.content}",
                f"{previous.heading_path} + {chunk.heading_path}",
            )
        elif (
            len(chunk.content) < MIN_CHARS
            and index + 1 < len(chunks)
            and fits(chunk, chunks[index + 1])
        ):
            following = chunks[index + 1]
            merged.append(
                Chunk(
                    f"{chunk.content}\n\n{following.content}",
                    f"{chunk.heading_path} + {following.heading_path}",
                )
            )
            index += 1
        else:
            merged.append(chunk)
        index += 1
    return merged


def normalize_tag(value: str) -> str:
    value = value.strip().lower()
    value = re.sub(r"[^a-z0-9._:-]+", "-", value)
    return value.strip("-")[:128]


def build_tags(metadata: dict[str, Any]) -> list[str]:
    tags = [
        f"category:{normalize_tag(str(metadata['category']))}",
        f"domain:{normalize_tag(str(metadata['domain']))}",
        f"doc:{normalize_tag(str(metadata['id']))}",
    ]
    if metadata.get("status"):
        tags.append(f"status:{normalize_tag(str(metadata['status']))}")
    tags.extend(normalize_tag(str(tag)) for tag in metadata.get("tags", []))
    tags.extend(
        f"service:{normalize_tag(str(service))}" for service in metadata.get("services", [])
    )
    unique = list(dict.fromkeys(tag for tag in tags if tag))
    if len(unique) > 50:
        raise UploadError(f"{metadata['id']} exceeds the 50-tag limit ({len(unique)})")
    return unique


def iso_date(value: str) -> str:
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return value + "T00:00:00Z"
    return value


def source_uri(args: argparse.Namespace, path: Path, document_id: str) -> str:
    if args.source_base_uri:
        return (
            args.source_base_uri.rstrip("/")
            + "/"
            + urllib.parse.quote(relative_path(path), safe="/")
        )
    return f"urn:nexqa:knowledge-base:{document_id}"


def build_markdown_document(
    path: Path, args: argparse.Namespace, actor: str
) -> dict[str, Any]:
    raw = path.read_bytes()
    metadata, body = parse_frontmatter(raw.decode("utf-8"))
    chunks = heading_sections(body, str(metadata["title"]))
    payload_chunks = []
    for index, chunk in enumerate(chunks):
        contextual_content = f"Context: {chunk.heading_path}\n\n{chunk.content}".strip()
        if not contextual_content or len(contextual_content) > MAX_API_CHARS:
            raise UploadError(
                f"{relative_path(path)} chunk {index} has {len(contextual_content)} characters"
            )
        payload_chunks.append(
            {
                "chunkIndex": index,
                "chunkType": "contextual",
                "contentType": "text/markdown",
                "content": contextual_content,
                "location": {
                    "displayPath": chunk.heading_path,
                    "headingPath": chunk.heading_path,
                },
            }
        )
    updated_at = iso_date(str(metadata["last_updated"]))
    document_id = str(metadata["id"])
    job_id = f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:8]}"
    pipeline = {"id": PIPELINE_ID, "version": PIPELINE_VERSION, "jobId": job_id}
    source = {
        "uri": source_uri(args, path, document_id),
        "createdAt": updated_at,
        "createdBy": actor,
        "updatedAt": updated_at,
        "updatedBy": actor,
        "contentType": "text/markdown",
        "title": str(metadata["title"]),
        "size": len(raw),
    }
    return {
        "path": relative_path(path),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "documentId": document_id,
        "pipeline": pipeline,
        "source": source,
        "tags": build_tags(metadata),
        "chunks": payload_chunks,
    }


def add_openapi_chunks(
    chunks: list[dict[str, Any]], heading: str, yaml_content: str
) -> None:
    parts = split_oversized_block(yaml_content.strip())
    total = len(parts)
    for part_number, part in enumerate(parts, start=1):
        part_heading = heading
        if total > 1:
            part_heading += f" > Part {part_number} of {total}"
        content = f"Context: {part_heading}\n\n{part}".strip()
        if len(content) > MAX_API_CHARS:
            raise UploadError(
                f"OpenAPI chunk '{part_heading}' has {len(content)} characters"
            )
        chunks.append(
            {
                "chunkIndex": len(chunks),
                "chunkType": "contextual",
                "contentType": "text/yaml",
                "content": content,
                "location": {
                    "displayPath": part_heading,
                    "headingPath": part_heading,
                },
            }
        )


def build_openapi_document(
    path: Path, args: argparse.Namespace, actor: str
) -> dict[str, Any]:
    raw = path.read_bytes()
    try:
        specification = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        raise UploadError(f"Invalid OpenAPI YAML in {relative_path(path)}: {exc}") from exc
    if not isinstance(specification, dict) or not (
        specification.get("openapi") or specification.get("swagger")
    ):
        raise UploadError(f"{relative_path(path)} is not an OpenAPI specification")

    info = specification.get("info") or {}
    title = str(info.get("title") or path.stem)
    version = str(info.get("version") or "unknown")
    # Preserve the published ID for the original consolidated contract.
    document_id = (
        "api-iot-control-plane-bootstrap-openapi-v2-1"
        if path.stem == "openapi-iot-control-plane-and-bootstrap-api-v2.1"
        else f"api-{normalize_tag(path.stem)}"
    )
    chunks: list[dict[str, Any]] = []

    overview = {
        "openapi": specification.get("openapi", specification.get("swagger")),
        "info": info,
        "servers": specification.get("servers", []),
        "tags": specification.get("tags", []),
        "security": specification.get("security", []),
        "externalDocs": specification.get("externalDocs"),
    }
    overview = {key: value for key, value in overview.items() if value not in (None, [], {})}
    add_openapi_chunks(
        chunks,
        f"{title} > Overview",
        yaml.safe_dump(overview, sort_keys=False, allow_unicode=True),
    )

    paths = specification.get("paths") or {}
    if not isinstance(paths, dict):
        raise UploadError(f"{relative_path(path)} has an invalid paths object")
    for api_path, path_item in paths.items():
        if not isinstance(path_item, dict):
            continue
        path_parameters = path_item.get("parameters")
        for method, operation in path_item.items():
            if str(method).lower() not in OPENAPI_METHODS or not isinstance(operation, dict):
                continue
            operation_id = operation.get("operationId")
            heading = f"{title} > {str(method).upper()} {api_path}"
            if operation_id:
                heading += f" > {operation_id}"
            operation_chunk = {
                "path": api_path,
                "method": str(method).upper(),
                **({"pathParameters": path_parameters} if path_parameters else {}),
                "operation": operation,
            }
            add_openapi_chunks(
                chunks,
                heading,
                yaml.safe_dump(operation_chunk, sort_keys=False, allow_unicode=True),
            )

    components = specification.get("components") or {}
    if isinstance(components, dict):
        for component_type, component_items in components.items():
            if not isinstance(component_items, dict):
                continue
            for component_name, component_value in component_items.items():
                heading = (
                    f"{title} > Components > {component_type} > {component_name}"
                )
                component_chunk = {
                    "componentType": component_type,
                    "componentName": component_name,
                    "definition": component_value,
                }
                add_openapi_chunks(
                    chunks,
                    heading,
                    yaml.safe_dump(component_chunk, sort_keys=False, allow_unicode=True),
                )

    if len(chunks) == 1:
        raise UploadError(f"{relative_path(path)} contains no operations or components")

    modified = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()
    job_id = f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:8]}"
    pipeline = {
        "id": "nexqa-openapi-chunker",
        "version": OPENAPI_PIPELINE_VERSION,
        "jobId": job_id,
    }
    source = {
        "uri": source_uri(args, path, document_id),
        "createdAt": modified,
        "createdBy": actor,
        "updatedAt": modified,
        "updatedBy": actor,
        "contentType": "application/yaml",
        "title": f"{title} {version}",
        "size": len(raw),
    }
    return {
        "path": relative_path(path),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "documentId": document_id,
        "pipeline": pipeline,
        "source": source,
        "tags": [
            "category:api-spec",
            "domain:iot",
            "format:openapi",
            f"version:{normalize_tag(version)}",
            "control-plane",
            "bootstrap",
        ],
        "chunks": chunks,
    }


def build_document(path: Path, args: argparse.Namespace, actor: str) -> dict[str, Any]:
    if path.suffix.lower() in {".yaml", ".yml"}:
        return build_openapi_document(path, args, actor)
    if path.suffix.lower() == ".md":
        return build_markdown_document(path, args, actor)
    raise UploadError(f"Unsupported source type: {relative_path(path)}")


def upload_metadata(document: dict[str, Any], args: argparse.Namespace) -> dict[str, str]:
    return {
        "documentId": document["documentId"],
        "sha256": document["sha256"],
        "pipelineVersion": document["pipeline"]["version"],
        "sourceUri": document["source"]["uri"],
        "baseUrl": args.base_url.rstrip("/"),
        "libraryId": args.library_id,
    }


def prepare_documents(
    args: argparse.Namespace, state: dict[str, Any], actor: str
) -> list[dict[str, Any]]:
    listed = read_document_list()
    selected = set(select_files(args, listed))
    seen: dict[str, str] = {}
    documents = []
    # Check identity across the entire collection, even for --file and --changed.
    for path in listed:
        try:
            document = build_document(path, args, actor)
        except UploadError as exc:
            raise UploadError(f"{relative_path(path)}: {exc}") from exc
        doc_id = document["documentId"]
        if doc_id in seen:
            raise UploadError(f"Duplicate ID {doc_id}: {seen[doc_id]} and {document['path']}")
        seen[doc_id] = document["path"]
        if path not in selected:
            continue
        previous = state["documents"].get(doc_id, {})
        if args.changed and all(
            previous.get(key) == value for key, value in upload_metadata(document, args).items()
        ):
            continue
        documents.append(document)
    return documents


def decode_jwt_subject(token: str) -> str | None:
    try:
        encoded = token.split(".")[1]
        encoded += "=" * (-len(encoded) % 4)
        payload = json.loads(base64.urlsafe_b64decode(encoded))
        subject = payload.get("sub")
        return str(subject) if subject else None
    except (IndexError, ValueError, json.JSONDecodeError):
        return None


def resolve_actor(explicit_actor: str | None, token: str | None) -> str:
    actor = explicit_actor
    if not actor and token:
        subject = decode_jwt_subject(token)
        actor = f"users:{subject}" if subject else None
    if not actor:
        if token:
            raise UploadError("Cannot infer actor from token; pass --actor users:<id>.")
        return "users:dry-run"
    if not re.fullmatch(r"(users|applications):[^:\s]+", actor):
        raise UploadError("--actor must look like users:<id> or applications:<id>.")
    return actor


def load_state() -> dict[str, Any]:
    if not DEFAULT_STATE_FILE.exists():
        return {"documents": {}}
    try:
        state = json.loads(DEFAULT_STATE_FILE.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise UploadError(f"Invalid state file: {DEFAULT_STATE_FILE}") from exc
    # Legacy state used file paths as keys. Only the stable ID identifies a
    # published document; never open the historical paths to compare content.
    by_id = {}
    for record in state["documents"].values():
        doc_id = record["documentId"]
        record.setdefault("pipelineVersion", "1.0")
        record.setdefault("baseUrl", DEFAULT_BASE_URL)
        record.setdefault("libraryId", DEFAULT_LIBRARY_ID)
        record.setdefault("sourceUri", f"urn:nexqa:knowledge-base:{doc_id}")
        by_id[doc_id] = record
    state["documents"] = by_id
    return state


def save_state(state: dict[str, Any]) -> None:
    temporary = DEFAULT_STATE_FILE.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    temporary.replace(DEFAULT_STATE_FILE)


class KnowledgeClient:
    def __init__(self, base_url: str, library_id: str, token: str):
        normalized = base_url.rstrip("/")
        if not normalized.endswith("/v1"):
            raise UploadError("--base-url must end in /v1.")
        self.v1 = normalized
        self.v2 = normalized[:-3] + "/v2"
        self.library_id = library_id
        self.token = token

    def request(
        self,
        method: str,
        url: str,
        body: dict[str, Any] | None = None,
        expected: tuple[int, ...] = (200,),
        allow_not_found: bool = False,
    ) -> tuple[int, dict[str, Any]]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(
            url,
            data=data,
            method=method,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/json",
                **({"Content-Type": "application/json"} if data is not None else {}),
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                status = response.status
                raw = response.read()
        except urllib.error.HTTPError as error:
            status = error.code
            raw = error.read()
            if allow_not_found and status == 404:
                return status, {}
            detail = raw.decode("utf-8", errors="replace")
            raise UploadError(f"{method} {url} returned {status}: {detail}") from error
        except urllib.error.URLError as error:
            raise UploadError(f"{method} {url} failed: {error.reason}") from error
        if status not in expected:
            raise UploadError(f"{method} {url} returned unexpected status {status}")
        if not raw:
            return status, {}
        try:
            return status, json.loads(raw)
        except json.JSONDecodeError as exc:
            raise UploadError(f"{method} {url} returned invalid JSON") from exc

    def document_url(self, document_id: str) -> str:
        library = urllib.parse.quote(self.library_id, safe="")
        document = urllib.parse.quote(document_id, safe="")
        return f"{self.v1}/libraries/{library}/documents/{document}"

    def get_document(self, document_id: str) -> dict[str, Any] | None:
        status, response = self.request(
            "GET",
            self.document_url(document_id) + "?fields=stagingInfo",
            expected=(200,),
            allow_not_found=True,
        )
        return None if status == 404 else response

    def create_document(self, document: dict[str, Any]) -> dict[str, Any]:
        library = urllib.parse.quote(self.library_id, safe="")
        body = {
            "id": document["documentId"],
            "pipeline": document["pipeline"],
            "source": document["source"],
            "tags": document["tags"],
        }
        _, response = self.request(
            "POST",
            f"{self.v1}/libraries/{library}/documents?fields=stagingInfo",
            body,
            expected=(200, 201),
        )
        return response

    def create_generation(self, document: dict[str, Any]) -> int:
        body = {
            "pipeline": document["pipeline"],
            "source": document["source"],
            "tags": document["tags"],
            "chunkUpdateMode": "replace",
        }
        _, response = self.request(
            "POST",
            self.document_url(document["documentId"]) + "/generations",
            body,
            expected=(200, 201),
        )
        generation = staging_generation_id(response)
        if generation is None:
            raise UploadError("Generation response has no stagingGenerationId.")
        return generation

    def upload_chunks(self, document_id: str, generation: int, chunks: list[dict[str, Any]]) -> None:
        url = self.document_url(document_id) + f"/generations/{generation}/chunks"
        for offset in range(0, len(chunks), UPLOAD_BATCH_SIZE):
            batch = chunks[offset : offset + UPLOAD_BATCH_SIZE]
            _, response = self.request("POST", url, {"chunks": batch}, expected=(200, 201))
            if response.get("errorCount", 0) or response.get("errors"):
                raise UploadError(
                    f"Chunk upload failed for {document_id}: "
                    + json.dumps(response.get("errors", response), indent=2)
                )
            created = response.get("createdCount")
            if created is not None and created != len(batch):
                raise UploadError(
                    f"Chunk upload for {document_id} created {created}/{len(batch)} chunks."
                )

    def publish(self, document_id: str, generation: int, timeout: int) -> None:
        current = self.get_document(document_id)
        if not current or staging_generation_id(current) != generation:
            raise UploadError(
                f"{document_id}: staging generation changed before publish; refusing to publish."
            )
        library = urllib.parse.quote(self.library_id, safe="")
        document = urllib.parse.quote(document_id, safe="")
        url = f"{self.v2}/libraries/{library}/documents/{document}/generations/{generation}/publish"
        self.request("POST", url, expected=(200, 202, 204))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            descriptor = self.get_document(document_id)
            if descriptor and descriptor.get("generationId") == generation:
                return
            status = str(
                (descriptor or {}).get("stagingInfo", {}).get("status", "")
            ).lower()
            if status == "failed":
                raise UploadError(f"{document_id}: publication failed.")
            time.sleep(2)
        raise UploadError(
            f"{document_id}: publish was accepted but generation {generation} "
            f"was not visible within {timeout} seconds."
        )


def staging_generation_id(document: dict[str, Any]) -> int | None:
    value = document.get("stagingGenerationId")
    if value is None:
        staging = document.get("stagingInfo") or {}
        value = staging.get("stagingGenerationId", staging.get("generationId"))
    return int(value) if value is not None else None


def upload_document(
    client: KnowledgeClient,
    document: dict[str, Any],
    replace_staging: bool,
    timeout: int,
) -> int:
    document_id = document["documentId"]
    existing = client.get_document(document_id)
    if existing is None:
        created = client.create_document(document)
        generation = staging_generation_id(created)
        if generation is None:
            generation = client.create_generation(document)
        action = "created"
    else:
        active_staging = staging_generation_id(existing)
        if active_staging is not None and not replace_staging:
            raise UploadError(
                f"{document_id} already has staging generation {active_staging}. "
                "Finish or inspect it, or rerun with --replace-staging."
            )
        generation = client.create_generation(document)
        action = "updated"
    client.upload_chunks(document_id, generation, document["chunks"])
    client.publish(document_id, generation, timeout)
    print(f"{action}: {document_id} generation={generation} chunks={len(document['chunks'])}")
    return generation


def preview(documents: list[dict[str, Any]]) -> dict[str, Any]:
    chunk_lengths = [
        len(chunk["content"]) for document in documents for chunk in document["chunks"]
    ]
    return {
        "documentCount": len(documents),
        "chunkCount": len(chunk_lengths),
        "minimumChunkCharacters": min(chunk_lengths, default=0),
        "maximumChunkCharacters": max(chunk_lengths, default=0),
        "averageChunkCharacters": (
            round(sum(chunk_lengths) / len(chunk_lengths)) if chunk_lengths else 0
        ),
        "documents": documents,
    }


def main() -> int:
    args = parse_args()
    token = os.getenv("KB_TOKEN")
    if args.upload and not token:
        raise UploadError("KB_TOKEN is required with --upload.")
    actor = resolve_actor(args.actor, token)
    state = load_state()
    documents = prepare_documents(args, state, actor)
    report = preview(documents)

    if args.output:
        output = args.output if args.output.is_absolute() else REPO_ROOT / args.output
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    print(
        f"documents={report['documentCount']} chunks={report['chunkCount']} "
        f"chunk_chars={report['minimumChunkCharacters']}-"
        f"{report['maximumChunkCharacters']} avg={report['averageChunkCharacters']}"
    )
    for document in documents:
        print(
            f"  {document['path']} -> {document['documentId']} "
            f"({len(document['chunks'])} chunks)"
        )
    if not args.upload:
        print("Dry run only. Add --upload to create/update and publish these documents.")
        return 0
    if not documents:
        print("Nothing changed; no API calls made.")
        return 0

    client = KnowledgeClient(args.base_url, args.library_id, token or "")
    for document in documents:
        generation = upload_document(
            client, document, args.replace_staging, args.publish_timeout
        )
        state["documents"][document["documentId"]] = {
            **upload_metadata(document, args),
            "generationId": generation,
            "uploadedAt": datetime.now(timezone.utc).isoformat(),
        }
        save_state(state)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (UploadError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        raise SystemExit(1)
