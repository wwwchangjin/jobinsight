from __future__ import annotations

import json
from collections import Counter, defaultdict
from typing import Any

from jobinsight.db import Database
from jobinsight.education import (
    EDUCATION_CATEGORIES,
    EDUCATION_NORMALIZATION_VERSION,
    normalize_education,
)


LATEST_EXTRACTION_JOIN = """
LEFT JOIN job_extractions AS e ON e.id = (
    SELECT e2.id FROM job_extractions AS e2
    WHERE e2.source=j.source AND e2.job_id=j.job_id AND e2.status='success'
    ORDER BY CASE WHEN e2.prompt_version='stage_f2_real_v2' THEN 0 ELSE 1 END,
             e2.updated_at DESC, e2.id DESC LIMIT 1
)
"""
NORMALIZATION_VERSION = "stage_f3_rules_v1"


class JobDataService:
    def __init__(self, database: Database) -> None:
        self.database = database
        self.database.initialize()

    def dataset_metadata(self) -> dict[str, Any]:
        with self.database.connect() as connection:
            rows = connection.execute(
                "SELECT name, dataset_type FROM data_sources "
                "WHERE display_allowed=1 ORDER BY name"
            ).fetchall()
        types = sorted({str(row["dataset_type"]) for row in rows})
        dataset_type = types[0] if len(types) == 1 else ("mixed" if types else "empty")
        return {
            "dataset_type": dataset_type,
            "is_demo": dataset_type == "synthetic_demo",
            "sources": [str(row["name"]) for row in rows],
            "database": self.database.path.name,
        }

    def _normalized_for_jobs(self, connection, job_ids: list[str]) -> dict[tuple[str, str], dict[str, list[Any]]]:
        if not job_ids:
            return {}
        placeholders = ",".join("?" for _ in job_ids)
        rows = connection.execute(
            f"""
            SELECT source, job_id, normalized_skill, skill_type, skill_category,
                   quality_status, original_skill, normalization_reason
            FROM normalized_skills
            WHERE ((source='boss_zhipin' AND prompt_version='stage_f2_real_v2')
                OR (source='studio_synthetic' AND prompt_version='studio_rules_v1')
                OR (source='beijing_open_20251201' AND prompt_version='classroom_rules_v1'))
              AND normalization_version=? AND job_id IN ({placeholders})
            ORDER BY job_id, quality_status, normalized_skill
            """,
            (NORMALIZATION_VERSION, *job_ids),
        ).fetchall()
        result: dict[tuple[str, str], dict[str, list[Any]]] = {}
        seen: dict[tuple[str, str], set[tuple[str, str]]] = defaultdict(set)
        for row in rows:
            identity = (row["source"], row["job_id"])
            bucket = result.setdefault(identity, {"professional": [], "soft": [], "review": []})
            key = (str(row["skill_type"]), str(row["normalized_skill"]).casefold())
            if row["quality_status"] == "accepted" and key not in seen[identity]:
                bucket[str(row["skill_type"])].append(str(row["normalized_skill"]))
                seen[identity].add(key)
            elif row["quality_status"] == "needs_review":
                bucket["review"].append({
                    "original_skill": str(row["original_skill"]),
                    "normalized_skill": str(row["normalized_skill"]),
                    "skill_type": str(row["skill_type"]),
                    "skill_category": str(row["skill_category"]),
                    "quality_status": "needs_review",
                    "reason": str(row["normalization_reason"]),
                })
        return result

    @staticmethod
    def _loads(value: Any) -> list[str]:
        try:
            parsed = json.loads(value or "[]")
        except (TypeError, json.JSONDecodeError):
            return []
        return [str(item) for item in parsed if isinstance(item, str)] if isinstance(parsed, list) else []

    def list_jobs(
        self,
        *,
        search: str | None = None,
        occupation: str | None = None,
        limit: int = 50,
        offset: int = 0,
        ranked: list[int] | None = None,
    ) -> dict[str, Any]:
        filters = ["ds.display_allowed=1"]
        parameters: list[Any] = []
        rank_join, order = "", "j.id"
        if ranked is not None:
            rank_join = "JOIN json_each(?) ranks ON ranks.value=j.id"
            parameters.append(json.dumps(ranked))
            order = "ranks.key"
        elif search:
            filters.append(
                "(j.job_title LIKE ? OR j.company_name LIKE ? OR j.occupation_category LIKE ?)"
            )
            token = f"%{search.strip()}%"
            parameters.extend((token, token, token))
        if occupation:
            filters.append("COALESCE(NULLIF(TRIM(COALESCE(j.occupation_category,j.industry)),''),'未标注') = ?")
            parameters.append(occupation)
        where = " AND ".join(filters)
        base = f"""
            FROM jobs AS j
            JOIN data_sources AS ds ON ds.name=j.source
            {LATEST_EXTRACTION_JOIN}
            {rank_join}
            WHERE {where}
        """
        with self.database.connect() as connection:
            total = int(connection.execute(f"SELECT COUNT(*) {base}", parameters).fetchone()[0])
            rows = connection.execute(
                f"""
                SELECT j.job_id, j.source, j.job_title, j.company_name,
                       j.occupation_category, j.city, j.salary_raw, j.detail_status,
                       COALESCE(e.education, j.education) AS education, j.experience,
                       e.experience_years_min, e.professional_skills_json,
                       e.status AS extraction_status, ds.dataset_type
                {base}
                ORDER BY {order} LIMIT ? OFFSET ?
                """,
                (*parameters, limit, offset),
            ).fetchall()
            normalized = self._normalized_for_jobs(
                connection, [str(row["job_id"]) for row in rows]
            )
        items = []
        for row in rows:
            item = dict(row)
            raw_skills = self._loads(item.pop("professional_skills_json"))
            skills = normalized.get((row["source"], row["job_id"]), {})
            item["professional_skills"] = skills.get("professional", raw_skills)
            items.append(item)
        return {**self.dataset_metadata(), "total": total, "items": items}

    def get_job(self, job_id: str, source: str | None = None) -> dict[str, Any] | None:
        with self.database.connect() as connection:
            row = connection.execute(
                f"""
                SELECT j.job_id, j.source, j.job_title, j.company_name, j.industry,
                       j.occupation_category, j.city, j.salary_raw, j.salary_min,
                       j.salary_max, j.salary_period, j.salary_months, j.education,
                       j.experience, cj.cleaned_jd, j.detail_status,
                       j.job_description AS original_job_description,
                       j.quality_status, ds.dataset_type,
                       CASE WHEN ds.dataset_type='classroom_boss' THEN j.source_url END AS classroom_url,
                       e.model_requested, e.model_response, e.status AS extraction_status,
                       e.education AS extracted_education, e.experience_years_min,
                       ne.education_normalized,
                       e.professional_skills_json, e.soft_skills_json,
                       e.certificates_json
                FROM jobs AS j
                JOIN data_sources AS ds ON ds.name=j.source
                {LATEST_EXTRACTION_JOIN}
                LEFT JOIN cleaned_job_descriptions AS cj ON cj.id = (
                    SELECT cj2.id FROM cleaned_job_descriptions AS cj2
                    WHERE cj2.source=j.source AND cj2.job_id=j.job_id
                    ORDER BY cj2.updated_at DESC, cj2.id DESC LIMIT 1
                ) AND cj.cleaning_status='clean'
                LEFT JOIN normalized_education AS ne ON ne.id = (
                    SELECT ne2.id FROM normalized_education AS ne2
                    WHERE ne2.source=j.source AND ne2.job_id=j.job_id
                      AND ne2.normalization_version=?
                    ORDER BY ne2.updated_at DESC, ne2.id DESC LIMIT 1
                )
                WHERE ds.display_allowed=1 AND j.job_id=? AND (? IS NULL OR j.source=?)
                ORDER BY j.id LIMIT 1
                """,
                (EDUCATION_NORMALIZATION_VERSION, job_id, source, source),
            ).fetchone()
            normalized = self._normalized_for_jobs(
                connection, [str(row["job_id"])] if row is not None else []
            )
        if row is None:
            return None
        item = dict(row)
        cleaned_jd = item.pop("cleaned_jd")
        original_jd = item.pop("original_job_description")
        # Real BOSS records are displayable only through the F1 derivative.
        # The synthetic Stage C fixture predates F1 and remains available for
        # offline regression tests without weakening the real-data boundary.
        item["job_description"] = (
            cleaned_jd
            if cleaned_jd
            else (original_jd if item["dataset_type"] == "synthetic_demo" and item['source'] != 'studio_synthetic' else None)
        )
        raw_professional = self._loads(item.pop("professional_skills_json"))
        raw_soft = self._loads(item.pop("soft_skills_json"))
        skills = normalized.get((row["source"], row["job_id"]), {})
        normalized_professional = skills.get("professional", [])
        normalized_soft = skills.get("soft", [])
        item["original_professional_skills"] = raw_professional
        item["original_soft_skills"] = raw_soft
        item["normalized_professional_skills"] = normalized_professional
        item["normalized_soft_skills"] = normalized_soft
        has_f3_rows = bool(skills)
        item["professional_skills"] = (
            normalized_professional if has_f3_rows else raw_professional
        )
        item["soft_skills"] = normalized_soft if has_f3_rows else raw_soft
        item["review_skills"] = skills.get("review", [])
        item["description_source"] = (
            "f1_cleaned" if cleaned_jd else (
                "synthetic_fixture" if item["job_description"] else None
            )
        )
        item["normalization_version"] = NORMALIZATION_VERSION if skills else None
        item["certificates"] = self._loads(item.pop("certificates_json"))
        return item

    def overview(self) -> dict[str, Any]:
        with self.database.connect() as connection:
            row = connection.execute(
                """
                SELECT COUNT(DISTINCT j.id) AS total_jobs,
                       COUNT(DISTINCT CASE WHEN j.detail_status='full_jd' THEN j.id END) AS full_jd,
                       SUM(CASE WHEN j.detail_status='list_only' THEN 1 ELSE 0 END) AS list_only,
                       COUNT(DISTINCT j.occupation_category) AS occupation_count,
                       ROUND(AVG(CASE WHEN j.salary_period='month' THEN (j.salary_min + j.salary_max) / 2.0 END), 0) AS average_salary
                FROM jobs AS j JOIN data_sources AS ds ON ds.name=j.source
                WHERE ds.display_allowed=1
                """
            ).fetchone()
            extracted = int(
                connection.execute(
                    """
                    SELECT COUNT(DISTINCT e.source || ':' || e.job_id)
                    FROM job_extractions AS e
                    JOIN data_sources AS ds ON ds.name=e.source
                    WHERE ds.display_allowed=1 AND e.status='success'
                    """
                ).fetchone()[0]
            )
        data = dict(row)
        data["extracted_jobs"] = extracted
        return {**self.dataset_metadata(), "data": data}

    def skills(
        self,
        limit: int = 20,
        *,
        occupation: str | None = None,
        skill_type: str | None = None,
    ) -> dict[str, Any]:
        with self.database.connect() as connection:
            rows = connection.execute(
                """
                SELECT MIN(ns.normalized_skill) AS label, ns.skill_category, ns.skill_type,
                       COUNT(DISTINCT j.id) AS count
                FROM normalized_skills AS ns
                JOIN jobs AS j ON j.source=ns.source AND j.job_id=ns.job_id
                JOIN data_sources AS ds ON ds.name=ns.source
                WHERE ds.display_allowed=1 AND ns.normalization_version=?
                  AND ns.prompt_version IN ('stage_f2_real_v2','studio_rules_v1','classroom_rules_v1')
                  AND ns.quality_status='accepted'
                  AND (? IS NULL OR j.occupation_category=?)
                  AND (? IS NULL OR ns.skill_type=?)
                GROUP BY ns.normalized_skill COLLATE NOCASE, ns.skill_category, ns.skill_type
                ORDER BY count DESC, label LIMIT ?
                """,
                (NORMALIZATION_VERSION, occupation, occupation, skill_type, skill_type, limit),
            ).fetchall()
            sample_size = int(connection.execute(
                """
                SELECT COUNT(DISTINCT j.id) FROM job_extractions AS e
                JOIN jobs AS j ON j.source=e.source AND j.job_id=e.job_id
                JOIN data_sources AS ds ON ds.name=e.source
                WHERE ds.display_allowed=1 AND e.prompt_version IN ('stage_f2_real_v2','studio_rules_v1','classroom_rules_v1','stage_c_demo_v1')
                  AND e.status='success' AND (? IS NULL OR j.occupation_category=?)
                """, (occupation, occupation),
            ).fetchone()[0])
            # Stage C/D demo databases predate F3. Preserve their extraction-
            # backed analytics; real BOSS data is served from accepted F3 rows.
            if not rows:
                fallback_rows = connection.execute(
                    f"""
                    SELECT e.professional_skills_json, e.soft_skills_json
                    FROM jobs AS j
                    JOIN data_sources AS ds ON ds.name=j.source
                    {LATEST_EXTRACTION_JOIN}
                    WHERE ds.display_allowed=1 AND e.status='success' AND ds.dataset_type='synthetic_demo'
                      AND (? IS NULL OR j.occupation_category=?)
                    """,
                    (occupation, occupation),
                ).fetchall()
            else:
                fallback_rows = []
        if fallback_rows:
            fields = (
                ("professional_skills_json",)
                if skill_type == "professional"
                else (("soft_skills_json",) if skill_type == "soft" else (
                    "professional_skills_json", "soft_skills_json"
                ))
            )
            counts: Counter[str] = Counter()
            for row in fallback_rows:
                for field in fields:
                    counts.update(set(self._loads(row[field])))
            data = [
                {
                    "label": label,
                    "count": count,
                    "sample_size": sample_size,
                    "frequency_percent": round(count * 100 / sample_size, 1)
                    if sample_size else 0,
                }
                for label, count in sorted(
                    counts.items(), key=lambda item: (-item[1], item[0].casefold())
                )[:limit]
            ]
            return {
                **self.dataset_metadata(),
                "sample_size": sample_size,
                "data": data,
            }
        data = []
        for row in rows:
            item = dict(row)
            item["sample_size"] = sample_size
            item["frequency_percent"] = round(int(row["count"]) * 100 / sample_size, 1) if sample_size else 0
            data.append(item)
        return {**self.dataset_metadata(), "sample_size": sample_size, "data": data}

    def skill_categories(self, *, occupation: str | None = None) -> dict[str, Any]:
        with self.database.connect() as connection:
            rows = connection.execute(
                """
                SELECT ns.skill_category AS label,
                       COUNT(DISTINCT ns.job_id || ':' || LOWER(ns.normalized_skill)) AS count
                FROM normalized_skills AS ns
                JOIN jobs AS j ON j.source=ns.source AND j.job_id=ns.job_id
                JOIN data_sources AS ds ON ds.name=ns.source
                WHERE ds.display_allowed=1 AND ns.normalization_version=?
                  AND ns.quality_status='accepted'
                  AND (? IS NULL OR j.occupation_category=?)
                GROUP BY ns.skill_category ORDER BY count DESC, label
                """, (NORMALIZATION_VERSION, occupation, occupation),
            ).fetchall()
            sample_size = int(connection.execute(
                """
                SELECT COUNT(DISTINCT e.source || ':' || e.job_id)
                FROM job_extractions AS e
                JOIN jobs AS j ON j.source=e.source AND j.job_id=e.job_id
                JOIN data_sources AS ds ON ds.name=e.source
                WHERE ds.display_allowed=1 AND e.prompt_version IN ('stage_f2_real_v2','studio_rules_v1','classroom_rules_v1','stage_c_demo_v1')
                  AND e.status='success' AND (? IS NULL OR j.occupation_category=?)
                """,
                (occupation, occupation),
            ).fetchone()[0])
        return {
            **self.dataset_metadata(),
            "sample_size": sample_size,
            "data": [dict(row) for row in rows],
        }

    def skills_by_occupation(self, *, limit: int = 5) -> dict[str, Any]:
        occupations = self.occupations()["data"]
        data = []
        for row in occupations:
            result = self.skills(limit, occupation=str(row["label"]), skill_type="professional")
            data.append({"occupation": row["label"], "sample_size": result["sample_size"], "skills": result["data"]})
        return {**self.dataset_metadata(), "data": data}

    def skill_coverage(self) -> dict[str, Any]:
        with self.database.connect() as connection:
            row = connection.execute(
                """
                SELECT COUNT(DISTINCT j.source || ':' || j.job_id) AS total_jobs,
                       COUNT(DISTINCT CASE WHEN j.detail_status='full_jd'
                           THEN j.source || ':' || j.job_id END) AS full_jd,
                       COUNT(DISTINCT CASE WHEN e.id IS NOT NULL
                           THEN j.source || ':' || j.job_id END) AS normalized_jobs
                FROM jobs AS j JOIN data_sources AS ds ON ds.name=j.source
                LEFT JOIN job_extractions AS e ON e.source=j.source AND e.job_id=j.job_id
                  AND e.prompt_version IN ('stage_f2_real_v2','studio_rules_v1','classroom_rules_v1','stage_c_demo_v1') AND e.status='success'
                WHERE ds.display_allowed=1
                """
            ).fetchone()
        data = dict(row)
        data["coverage_percent"] = round(data["normalized_jobs"] * 100 / data["full_jd"], 1) if data["full_jd"] else 0
        return {**self.dataset_metadata(), "data": data}

    def _distribution(self, expression: str) -> dict[str, Any]:
        with self.database.connect() as connection:
            rows = connection.execute(
                f"""
                SELECT COALESCE(NULLIF(TRIM({expression}), ''), '未标注') AS label,
                       COUNT(*) AS count
                FROM jobs AS j
                JOIN data_sources AS ds ON ds.name=j.source
                {LATEST_EXTRACTION_JOIN}
                WHERE ds.display_allowed=1
                GROUP BY label ORDER BY count DESC, label
                """
            ).fetchall()
        return {**self.dataset_metadata(), "data": [dict(row) for row in rows]}

    def education(self) -> dict[str, Any]:
        counts = {category: 0 for category in EDUCATION_CATEGORIES}
        with self.database.connect() as connection:
            rows = connection.execute(
                f"""
                SELECT ne.education_normalized, e.education AS extracted_education,
                       j.education AS job_education
                FROM jobs AS j
                JOIN data_sources AS ds ON ds.name=j.source
                {LATEST_EXTRACTION_JOIN}
                LEFT JOIN normalized_education AS ne ON ne.id = (
                    SELECT ne2.id FROM normalized_education AS ne2
                    WHERE ne2.source=j.source AND ne2.job_id=j.job_id
                      AND ne2.normalization_version=?
                    ORDER BY ne2.updated_at DESC, ne2.id DESC LIMIT 1
                )
                WHERE ds.display_allowed=1
                """,
                (EDUCATION_NORMALIZATION_VERSION,),
            ).fetchall()
        for row in rows:
            category = row["education_normalized"]
            if category not in counts:
                raw = row["extracted_education"] or row["job_education"]
                category = normalize_education(raw).education_normalized
            counts[str(category)] += 1
        return {
            **self.dataset_metadata(),
            "sample_size": len(rows),
            "data": [
                {"label": category, "count": counts[category]}
                for category in EDUCATION_CATEGORIES
            ],
        }

    def experience(self) -> dict[str, Any]:
        return self._distribution(
            "CASE WHEN e.experience_years_min IS NOT NULL "
            "THEN CAST(e.experience_years_min AS TEXT) || '年以上' ELSE j.experience END"
        )

    def occupations(self) -> dict[str, Any]:
        # Industry labels can be displayed but only extracted occupations are valid advice targets.
        with self.database.connect() as connection:
            rows = connection.execute(
                f"""
                SELECT COALESCE(NULLIF(TRIM(COALESCE(j.occupation_category, j.industry)), ''), '未标注') AS label,
                       COUNT(*) AS count,
                       COUNT(CASE WHEN e.id IS NOT NULL AND j.occupation_category=TRIM(j.occupation_category)
                                  AND j.occupation_category<>'' THEN 1 END) AS sample_size
                FROM jobs AS j
                JOIN data_sources AS ds ON ds.name=j.source
                {LATEST_EXTRACTION_JOIN}
                WHERE ds.display_allowed=1
                GROUP BY label ORDER BY count DESC, label
                """
            ).fetchall()
        return {**self.dataset_metadata(), "data": [dict(row) for row in rows]}


__all__ = ["JobDataService"]
