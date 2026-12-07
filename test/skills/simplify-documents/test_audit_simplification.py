from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = (
    REPO_ROOT
    / "skills"
    / "simplify-documents"
    / "scripts"
    / "audit_simplification.py"
)
FIXTURES = Path(__file__).resolve().parent / "fixtures"


class AuditSimplificationTest(unittest.TestCase):
    def run_audit(
        self,
        simplified: str,
        *extra: str,
        original: str = "source.md",
        protected: str = "protected.json",
        stdin: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--original",
                original if original == "-" else str(FIXTURES / original),
                "--simplified",
                str(FIXTURES / simplified),
                "--protected-file",
                str(FIXTURES / protected),
                "--json",
                *extra,
            ],
            check=False,
            capture_output=True,
            text=True,
            input=stdin,
        )

    def test_good_sample_meets_ratio_and_protection(self) -> None:
        result = self.run_audit(
            "concise-good.md",
            "--target-output-ratio",
            "0.65",
            "--tolerance",
            "0.10",
        )
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
        report = json.loads(result.stdout)
        self.assertTrue(report["target_met"])
        self.assertTrue(report["protected_passages_met"])

    def test_missing_protected_passage_fails(self) -> None:
        result = self.run_audit("concise-bad.md")
        self.assertEqual(result.returncode, 1)
        report = json.loads(result.stdout)
        self.assertFalse(report["protected_passages_met"])

    def test_reads_original_from_stdin_for_in_place_edits(self) -> None:
        result = self.run_audit(
            "concise-good.md",
            original="-",
            stdin=(FIXTURES / "source.md").read_text(encoding="utf-8"),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["protected_passages_met"])

    def test_ratio_miss_fails(self) -> None:
        result = self.run_audit(
            "concise-good.md",
            "--target-output-ratio",
            "0.20",
            "--tolerance",
            "0.01",
        )
        self.assertEqual(result.returncode, 1)
        report = json.loads(result.stdout)
        self.assertFalse(report["target_met"])

    def test_protected_passage_must_exist_in_source(self) -> None:
        result = self.run_audit(
            "concise-good.md",
            protected="protected-not-in-source.json",
        )
        self.assertEqual(result.returncode, 1)
        report = json.loads(result.stdout)
        self.assertFalse(report["protected_passages"][0]["present_in_source"])

    def test_every_protected_occurrence_must_be_preserved(self) -> None:
        result = self.run_audit(
            "concise-repeated-bad.md",
            original="source-repeated.md",
            protected="protected-repeated.json",
        )
        self.assertEqual(result.returncode, 1)
        report = json.loads(result.stdout)
        self.assertEqual(report["protected_passages"][0]["source_occurrences"], 2)
        self.assertEqual(report["protected_passages"][0]["output_occurrences"], 1)
        self.assertFalse(report["protected_passages_met"])

    def test_protected_passages_must_keep_source_order(self) -> None:
        result = self.run_audit(
            "concise-reordered-bad.md",
            original="source-ordered.md",
            protected="protected-ordered.json",
        )
        self.assertEqual(result.returncode, 1)
        report = json.loads(result.stdout)
        self.assertFalse(report["protected_passages_ordered"])
        self.assertFalse(report["protected_passages_met"])

    def test_protection_detects_normalized_line_endings(self) -> None:
        with TemporaryDirectory() as directory:
            original = Path(directory) / "original.md"
            simplified = Path(directory) / "simplified.md"
            protected = Path(directory) / "protected.json"
            original.write_bytes(b"line one\r\nline two\r\n")
            simplified.write_bytes(b"line one\nline two\n")
            protected.write_text(json.dumps(["line one\r\nline two"]), encoding="utf-8")

            unchanged = self.run_audit(
                str(original), original=str(original), protected=str(protected)
            )
            result = self.run_audit(
                str(simplified), original=str(original), protected=str(protected)
            )

        self.assertEqual(unchanged.returncode, 0, unchanged.stderr or unchanged.stdout)
        self.assertEqual(result.returncode, 1, result.stderr or result.stdout)
        report = json.loads(result.stdout)
        self.assertEqual(report["protected_passages"][0]["source_occurrences"], 1)
        self.assertEqual(report["protected_passages"][0]["output_occurrences"], 0)

    def test_ratio_counts_citation_urls_and_includes_boundary(self) -> None:
        with TemporaryDirectory() as directory:
            original = Path(directory) / "original.md"
            simplified = Path(directory) / "simplified.md"
            protected = Path(directory) / "protected.json"
            citation = "[a]: https://example.com/source"
            protected.write_text(json.dumps([citation]), encoding="utf-8")
            reference_length = len(citation.replace(" ", ""))
            original.write_text("x" * (100 - reference_length) + "\n" + citation)

            for length, exit_code in ((55, 0), (65, 0), (66, 1)):
                with self.subTest(length=length):
                    simplified.write_text("x" * (length - reference_length) + "\n" + citation)
                    result = self.run_audit(
                        str(simplified),
                        "--target-output-ratio",
                        "0.60",
                        original=str(original),
                        protected=str(protected),
                    )
                    self.assertEqual(result.returncode, exit_code, result.stderr or result.stdout)
                    self.assertTrue(json.loads(result.stdout)["protected_passages_met"])

    def test_one_evidence_link_cannot_replace_distinct_anchors(self) -> None:
        with TemporaryDirectory() as directory:
            original = Path(directory) / "original.md"
            simplified = Path(directory) / "simplified.md"
            protected = Path(directory) / "protected.json"
            page = "https://example.com/migration.md"
            links = [f"{page}#L85", f"{page}#L35", f"{page}#L51"]
            original.write_text(
                "\n".join(f"[Evidence {index}]({link})" for index, link in enumerate(links)),
                encoding="utf-8",
            )
            simplified.write_text(f"[Migration evidence]({links[0]})", encoding="utf-8")
            protected.write_text(json.dumps(links), encoding="utf-8")

            result = self.run_audit(
                str(simplified), original=str(original), protected=str(protected)
            )

        self.assertEqual(result.returncode, 1, result.stderr or result.stdout)
        report = json.loads(result.stdout)
        self.assertEqual(
            [item["output_occurrences"] for item in report["protected_passages"]], [1, 0, 0]
        )


if __name__ == "__main__":
    unittest.main()
