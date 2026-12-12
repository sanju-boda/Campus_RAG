import argparse
import contextlib
import json
import sqlite3
from pathlib import Path
from dotenv import load_dotenv
from deepeval.metrics import (
    AnswerRelevancyMetric,
    ContextualPrecisionMetric,
    ContextualRecallMetric,
    FaithfulnessMetric,
)
from deepeval.test_case import LLMTestCase
from retrieval import query_with_context

load_dotenv()

USERS_DB = Path(__file__).parent / "users.db"


def get_user_id(username: str | None) -> int | None:
    if not username or not USERS_DB.exists():
        return None
    with contextlib.closing(sqlite3.connect(USERS_DB)) as conn:
        row = conn.execute("SELECT id FROM users WHERE username = ?", (username.strip(),)).fetchone()
    if not row:
        raise ValueError(f"User '{username}' not found in {USERS_DB.name}")
    return int(row[0])


def run_eval(cases_path: Path, report_path: Path, model: str = "gpt-4o-mini") -> None:
    cases = json.loads(cases_path.read_text(encoding="utf-8"))
    results = []

    for i, c in enumerate(cases, 1):
        uid = get_user_id(c.get("username"))
        answer, _, citations, contexts = query_with_context(
            query=c["query"],
            course_id=c["course_id"],
            k=int(c.get("k", 4)),
            user_id=uid,
        )
        tc = LLMTestCase(
            input=c["query"],
            actual_output=answer,
            expected_output=c.get("expected_output"),
            retrieval_context=contexts,
        )
        metrics = [AnswerRelevancyMetric(model=model), FaithfulnessMetric(model=model)]
        if c.get("expected_output"):
            metrics += [ContextualPrecisionMetric(model=model), ContextualRecallMetric(model=model)]

        scores = {}
        for m in metrics:
            m.measure(tc)
            scores[m.__class__.__name__] = {"score": m.score, "passed": m.is_successful(), "reason": m.reason}

        print(f"[{i}/{len(cases)}] {c['course_id']} | {c['query']}")
        for name, info in scores.items():
            print(f"  - {name}: {info['score']:.2f} ({'PASS' if info['passed'] else 'FAIL'})")

        results.append({
            "course_id": c["course_id"],
            "query": c["query"],
            "answer": answer,
            "citations": citations,
            "scores": scores,
        })

    report_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"Saved report -> {report_path}")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Evaluate CampusRAG with DeepEval.")
    p.add_argument("--cases", type=Path, default=Path(__file__).parent / "eval_cases.json")
    p.add_argument("--out", type=Path, default=Path(__file__).parent / "deepeval_report.json")
    p.add_argument("--model", default="gpt-4o-mini")
    args = p.parse_args()
    run_eval(args.cases, args.out, args.model)
