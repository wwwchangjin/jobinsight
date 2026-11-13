from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from jobinsight.db import Database  # noqa: E402
from jobinsight.llm import (  # noqa: E402
    DeepSeekAPIError,
    DeepSeekResponse,
    JobExtractor,
    SYSTEM_PROMPT_V2,
    TokenUsage,
)
from jobinsight.models import JobRecord, SourcePolicy  # noqa: E402
from jobinsight.services import (  # noqa: E402
    CleanedJDInputError,
    PILOT_OCCUPATIONS,
    build_cleaned_extraction_plan,
    run_cleaned_extractions,
)
from scripts.run_f2_cleaned_extraction import main as f2_main  # noqa: E402


class GroundedClient:
    def __init__(self, *, mode: str = "success") -> None:
        self.mode = mode
        self.messages: list[list[dict[str, str]]] = []
        self.calls = 0

    def chat_json(self, messages, *, max_tokens=1200):
        self.calls += 1
        self.messages.append(messages)
        if self.mode == "api_error":
            raise DeepSeekAPIError("synthetic API failure")
        if self.mode == "invalid_json":
            content = "not-json"
        else:
            user = messages[1]["content"]
            incoming = json.loads(user.split("\n", 1)[1])
            title = incoming["job_title"]
            payload = {
                "job_title": title,
                "education": "本科",
                "experience_years_min": 2,
                "professional_skills": ["Excel"],
                "soft_skills": ["沟通能力"],
                "certificates": ["资格证"],
            }
            if self.mode == "schema_error":
                payload["invented"] = "not allowed"
            content = json.dumps(payload, ensure_ascii=False)
        return DeepSeekResponse(
            content=content,
            model="deepseek-chat-actual",
            usage=TokenUsage(10, 5, 15),
            request_id="synthetic-f2",
        )


class V2GroundedClient(GroundedClient):
    def chat_json(self, messages, *, max_tokens=1200):
        self.calls += 1
        self.messages.append(messages)
        if self.mode == "api_error":
            raise DeepSeekAPIError("synthetic API failure")
        payload = {
            "education": "本科",
            "experience_years_min": 2,
            "professional_skills": ["Excel"],
            "soft_skills": ["沟通能力"],
            "certificates": ["资格证"],
        }
        return DeepSeekResponse(
            content=json.dumps(payload, ensure_ascii=False),
            model="deepseek-chat-actual",
            usage=TokenUsage(10, 5, 15),
            request_id="synthetic-f2-v2",
        )


class F2CleanedExtractionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.database = Database(self.root / "f2.db")
        self.input_path = self.root / "cleaned.jsonl"
        self.database.initialize()
        source_id = self.database.register_source(
            SourcePolicy(
                name="boss_zhipin",
                kind="synthetic_f2_test",
                base_url="https://example.invalid/",
                license_status="pending",
                collection_allowed=False,
                llm_processing_allowed=True,
                display_allowed=False,
                dataset_type="synthetic_test",
            )
        )
        run_id = self.database.start_run(source_id)
        records = []
        for category_index, category in enumerate(PILOT_OCCUPATIONS, 1):
            for suffix in ("a", "b"):
                job_id = f"{category_index:02d}-{suffix}"
                raw_jd = f"RAW_ORIGINAL_SECRET_{job_id} 13812345678"
                raw_id, _ = self.database.save_raw_job(
                    source_id=source_id,
                    run_id=run_id,
                    source_record_id=job_id,
                    source_url=f"https://example.invalid/{job_id}",
                    payload={"job_id": job_id, "jd": raw_jd},
                )
                self.database.upsert_job(
                    JobRecord(
                        job_id=job_id,
                        source="boss_zhipin",
                        source_url=f"https://example.invalid/{job_id}",
                        company_name=f"DO_NOT_SEND_COMPANY_{job_id}",
                        job_title=f"{category}岗位{suffix}",
                        occupation_category=category,
                        city="测试市",
                        job_description=raw_jd,
                        detail_status="full_jd",
                        quality_status="complete",
                        missing_fields=[],
                        dedupe_key=f"f2-{job_id}",
                    ),
                    raw_id,
                )
                records.append(
                    {
                        "source": "boss_zhipin",
                        "job_id": job_id,
                        "occupation_category": category,
                        "job_title": f"{category}岗位{suffix}",
                        "company_name": f"DO_NOT_SEND_COMPANY_{job_id}",
                        "city": "测试市",
                        "cleaned_jd": (
                            "本科，要求2年以上经验，明确要求使用Excel，"
                            "具备沟通能力，持有资格证。"
                        ),
                        "original_length": len(raw_jd),
                        "cleaned_length": 38,
                        "cleaning_status": "clean",
                        "quality_flags": [],
                        "cleaning_version": "f1-test",
                    }
                )
        self.database.finish_run(run_id, status="success")
        self.input_path.write_text(
            "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records),
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def _run(self, client: GroundedClient, **kwargs):
        return run_cleaned_extractions(
            self.input_path,
            self.database.path,
            JobExtractor(client),
            source="boss_zhipin",
            model_requested="deepseek-chat",
            prompt_version="stage_f2_test",
            **kwargs,
        )

    def _run_v2(self, client: V2GroundedClient, **kwargs):
        return run_cleaned_extractions(
            self.input_path,
            self.database.path,
            JobExtractor(
                client,
                system_prompt=SYSTEM_PROMPT_V2,
                include_job_title=False,
                skill_policy="v2",
            ),
            source="boss_zhipin",
            model_requested="deepseek-chat",
            prompt_version="stage_f2_real_v2",
            **kwargs,
        )

    def _extraction_count(self) -> int:
        with self.database.connect() as connection:
            return int(connection.execute("SELECT COUNT(*) FROM job_extractions").fetchone()[0])

    def test_only_cleaned_jd_is_sent_and_raw_fields_are_excluded(self) -> None:
        client = GroundedClient()
        summary = self._run(client)
        self.assertEqual(summary.succeeded, 8)
        sent = json.dumps(client.messages, ensure_ascii=False)
        self.assertIn("明确要求使用Excel", sent)
        self.assertNotIn("RAW_ORIGINAL_SECRET", sent)
        self.assertNotIn("DO_NOT_SEND_COMPANY", sent)
        self.assertNotIn("13812345678", sent)

    def test_missing_cleaned_jd_never_falls_back_to_database_jd(self) -> None:
        rows = [json.loads(line) for line in self.input_path.read_text(encoding="utf-8").splitlines()]
        rows[0].pop("cleaned_jd")
        self.input_path.write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
            encoding="utf-8",
        )
        with self.assertRaisesRegex(CleanedJDInputError, "fallback is forbidden"):
            build_cleaned_extraction_plan(
                self.input_path,
                self.database.path,
                source="boss_zhipin",
                model_requested="deepseek-chat",
                prompt_version="stage_f2_test",
            )

    def test_source_and_job_id_are_stably_linked(self) -> None:
        self._run(GroundedClient())
        with self.database.connect() as connection:
            bad = connection.execute(
                """
                SELECT COUNT(*) FROM job_extractions AS e
                LEFT JOIN jobs AS j ON j.id=e.job_db_id
                WHERE e.source<>j.source OR e.job_id<>j.job_id
                """
            ).fetchone()[0]
        self.assertEqual(bad, 0)

    def test_pilot_selects_first_job_id_for_each_of_eight_occupations(self) -> None:
        plan = build_cleaned_extraction_plan(
            self.input_path,
            self.database.path,
            source="boss_zhipin",
            model_requested="deepseek-chat",
            prompt_version="stage_f2_test",
        )
        self.assertEqual([item.occupation_category for item in plan.items], list(PILOT_OCCUPATIONS))
        self.assertEqual([item.job_id for item in plan.items], [f"{index:02d}-a" for index in range(1, 9)])
        self.assertTrue(all(item.clean_count == 2 for item in plan.items))

    def test_dry_run_does_not_construct_client_or_write_database(self) -> None:
        with patch("scripts.run_f2_cleaned_extraction.DeepSeekClient") as client_type:
            result = f2_main(
                [
                    "--input", str(self.input_path),
                    "--database", str(self.database.path),
                    "--source", "boss_zhipin",
                    "--model", "deepseek-chat",
                    "--prompt-version", "stage_f2_test",
                    "--dry-run",
                ]
            )
        self.assertEqual(result, 0)
        client_type.assert_not_called()
        self.assertEqual(self._extraction_count(), 0)

    def test_normal_response_and_token_usage_are_persisted(self) -> None:
        summary = self._run(GroundedClient())
        self.assertEqual((summary.succeeded, summary.failed), (8, 0))
        self.assertEqual(summary.prompt_tokens, 80)
        self.assertEqual(summary.completion_tokens, 40)
        self.assertEqual(summary.total_tokens, 120)
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM job_extractions ORDER BY job_id LIMIT 1"
            ).fetchone()
        self.assertEqual(row["model_response"], "deepseek-chat-actual")
        self.assertEqual(row["total_tokens"], 15)
        self.assertEqual(json.loads(row["professional_skills_json"]), ["Excel"])

    def test_invalid_json_is_recorded_without_aborting_batch(self) -> None:
        summary = self._run(GroundedClient(mode="invalid_json"))
        self.assertEqual((summary.succeeded, summary.failed), (0, 8))
        self.assertTrue(all(row["error_type"] == "ExtractionValidationError" for row in summary.records))

    def test_schema_validation_failure_is_recorded(self) -> None:
        summary = self._run(GroundedClient(mode="schema_error"))
        self.assertEqual(summary.failed, 8)
        with self.database.connect() as connection:
            errors = {row[0] for row in connection.execute("SELECT error_type FROM job_extractions")}
        self.assertEqual(errors, {"ExtractionValidationError"})

    def test_api_failure_is_recorded_per_item(self) -> None:
        summary = self._run(GroundedClient(mode="api_error"))
        self.assertEqual(summary.failed, 8)
        self.assertEqual(self._extraction_count(), 8)

    def test_successful_records_are_skipped_on_repeat(self) -> None:
        first_client = GroundedClient()
        self._run(first_client)
        second_client = GroundedClient()
        second = self._run(second_client)
        self.assertEqual(second.skipped_success, 8)
        self.assertEqual(second.attempted, 0)
        self.assertEqual(second_client.calls, 0)
        self.assertEqual(self._extraction_count(), 8)

    def test_failed_records_are_retried_in_same_unique_rows(self) -> None:
        first = self._run(GroundedClient(mode="api_error"))
        self.assertEqual(first.failed, 8)
        second = self._run(GroundedClient())
        self.assertEqual(second.succeeded, 8)
        self.assertEqual(self._extraction_count(), 8)

    def test_retry_can_be_disabled(self) -> None:
        self._run(GroundedClient(mode="api_error"))
        client = GroundedClient()
        summary = self._run(client, retry_failed=False)
        self.assertEqual(summary.attempted, 0)
        self.assertEqual(client.calls, 0)

    def test_database_unique_constraint_rejects_duplicate_version(self) -> None:
        self._run(GroundedClient())
        with self.database.connect() as connection:
            row = connection.execute("SELECT * FROM job_extractions LIMIT 1").fetchone()
            with self.assertRaises(sqlite3.IntegrityError):
                connection.execute(
                    """
                    INSERT INTO job_extractions (
                        job_db_id, source, job_id, model_requested, prompt_version,
                        status, input_quality, started_at, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, 'running', 'clean', 'x', 'x', 'x')
                    """,
                    (
                        row["job_db_id"], row["source"], row["job_id"],
                        row["model_requested"], row["prompt_version"],
                    ),
                )

    def test_original_job_descriptions_are_not_modified(self) -> None:
        with self.database.connect() as connection:
            before = list(connection.execute("SELECT job_id, job_description FROM jobs ORDER BY job_id"))
        self._run(GroundedClient())
        with self.database.connect() as connection:
            after = list(connection.execute("SELECT job_id, job_description FROM jobs ORDER BY job_id"))
        self.assertEqual([tuple(row) for row in before], [tuple(row) for row in after])

    def test_non_clean_records_are_not_selected(self) -> None:
        rows = [json.loads(line) for line in self.input_path.read_text(encoding="utf-8").splitlines()]
        rows[1]["cleaning_status"] = "needs_review"
        self.input_path.write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
            encoding="utf-8",
        )
        plan = build_cleaned_extraction_plan(
            self.input_path,
            self.database.path,
            source="boss_zhipin",
            model_requested="deepseek-chat",
            prompt_version="stage_f2_test",
        )
        self.assertEqual(next(item for item in plan.items if item.occupation_category == "软件开发").clean_count, 1)

    def test_v1_and_v2_versions_do_not_overwrite_each_other(self) -> None:
        self._run(GroundedClient())
        self._run_v2(V2GroundedClient())
        with self.database.connect() as connection:
            versions = dict(
                connection.execute(
                    "SELECT prompt_version, COUNT(*) FROM job_extractions GROUP BY prompt_version"
                )
            )
        self.assertEqual(versions, {"stage_f2_test": 8, "stage_f2_real_v2": 8})

    def test_v2_failed_records_are_safely_retried(self) -> None:
        failed = self._run_v2(V2GroundedClient(mode="api_error"))
        self.assertEqual(failed.failed, 8)
        succeeded = self._run_v2(V2GroundedClient())
        self.assertEqual(succeeded.succeeded, 8)
        with self.database.connect() as connection:
            count = connection.execute(
                "SELECT COUNT(*) FROM job_extractions WHERE prompt_version='stage_f2_real_v2'"
            ).fetchone()[0]
        self.assertEqual(count, 8)


if __name__ == "__main__":
    unittest.main()
