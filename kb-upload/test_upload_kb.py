import json
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

import yaml

import upload_kb as kb


def options(**overrides):
    defaults = dict(
        file=[], changed=False, source_base_uri=None,
        base_url=kb.DEFAULT_BASE_URL, library_id=kb.DEFAULT_LIBRARY_ID,
    )
    return Namespace(**(defaults | overrides))


class UploadTests(unittest.TestCase):
    def test_discovery_and_explicit_file_exclusions(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            sources = root / "knowledge-base"
            wanted = [
                "services/new.md", "features/nested/new.md", "foundation/control-plane.yaml",
            ]
            excluded = [
                "README.md", "services/readme.MD", "plans/topic.md", "standards/template.md",
                "features/feature-plan.md", "plan_notes.md", "diagram.png",
                "foundation/assets/iot-architecture-aws-mqtt-v7.png",
            ]
            for name in wanted + excluded:
                path = sources / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            with patch.object(kb, "REPO_ROOT", root), patch.object(kb, "KB_ROOT", sources):
                listed = kb.read_document_list()
                self.assertEqual(listed, sorted(sources / name for name in wanted))
                for name in excluded:
                    with self.assertRaises(kb.UploadError):
                        kb.select_files(options(file=[f"knowledge-base/{name}"]), listed)

    def test_incremental_upload_uses_identity_and_pipeline_not_path(self):
        args = options(changed=True)
        path = kb.KB_ROOT / "foundation/system-overview.md"
        doc = kb.build_document(path, args, "users:dry-run")
        legacy = {"documents": {"previous/location.md": {
            "documentId": doc["documentId"], "sha256": doc["sha256"],
        }}}
        with patch.object(Path, "read_text", return_value=json.dumps(legacy)):
            state = kb.load_state()
        with patch.object(kb, "read_document_list", return_value=[path]):
            # The previous Markdown pipeline discarded links, so refresh once.
            self.assertEqual(len(kb.prepare_documents(args, state, "users:dry-run")), 1)
            state["documents"][doc["documentId"]] = kb.upload_metadata(doc, args)
            self.assertEqual(kb.prepare_documents(args, state, "users:dry-run"), [])
            args.library_id = "another-library"
            self.assertEqual(len(kb.prepare_documents(args, state, "users:dry-run")), 1)

    def test_duplicate_ids_fail_before_filtering(self):
        paths = [kb.KB_ROOT / "foundation/system-overview.md", kb.KB_ROOT / "foundation/glossary.md"]
        args = options(file=[kb.relative_path(paths[0])])
        docs = [{"documentId": "same", "path": kb.relative_path(p)} for p in paths]
        with patch.object(kb, "read_document_list", return_value=paths), \
             patch.object(kb, "build_document", side_effect=docs):
            with self.assertRaisesRegex(kb.UploadError, "Duplicate ID"):
                kb.prepare_documents(args, {"documents": {}}, "users:dry-run")

    def test_canonical_sources_round_trip(self):
        documents = kb.prepare_documents(options(), {"documents": {}}, "users:dry-run")
        for document in documents:
            with self.subTest(path=document["path"]):
                path = kb.REPO_ROOT / document["path"]
                source = path.read_text(encoding="utf-8")
                bodies = []
                for index, chunk in enumerate(document["chunks"]):
                    self.assertEqual(chunk["chunkIndex"], index)
                    self.assertLessEqual(len(chunk["content"]), kb.MAX_API_CHARS)
                    bodies.append(chunk["content"].split("\n\n", 1)[1])
                if path.suffix.lower() == ".md":
                    # Ignore blank separators and allow repeated large-table headers.
                    original = source.split("\n---\n", 1)[1]
                    lines = iter(line.strip() for line in "\n".join(bodies).splitlines())
                    for line in original.splitlines():
                        if line.strip():
                            self.assertIn(line.strip(), lines)
                else:
                    self.assertEqual(yaml.safe_load(source), self.rebuild_openapi(bodies))

    @staticmethod
    def rebuild_openapi(bodies):
        spec = yaml.safe_load(bodies[0])
        spec["paths"] = {}
        for body in bodies[1:]:
            item = yaml.safe_load(body)
            if "operation" in item:
                path = spec["paths"].setdefault(item["path"], {})
                if "pathParameters" in item:
                    path["parameters"] = item["pathParameters"]
                path[item["method"].lower()] = item["operation"]
            else:
                components = spec.setdefault("components", {})
                group = components.setdefault(item["componentType"], {})
                group[item["componentName"]] = item["definition"]
        return spec


if __name__ == "__main__":
    unittest.main()
