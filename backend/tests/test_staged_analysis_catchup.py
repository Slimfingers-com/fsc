from datetime import UTC, datetime
from time import monotonic
from types import SimpleNamespace
from uuid import uuid4

import pytest

from scripts import run_staged_analysis_catchup as job


def test_choose_targets_reserves_newest_and_oldest_without_duplicates():
    newest_first = [uuid4() for _ in range(20)]
    assert job.choose_targets(newest_first, 10) == (
        newest_first[:8] + [newest_first[-1], newest_first[-2]]
    )
    assert job.choose_targets(newest_first, 25) == newest_first
    assert job.choose_targets([], 5) == []
    assert job.choose_targets(newest_first, 1) == newest_first[:1]


def test_choose_targets_rejects_bad_limit_and_duplicates():
    story_id = uuid4()
    with pytest.raises(ValueError, match="positive"):
        job.choose_targets([story_id], 0)
    with pytest.raises(ValueError, match="unique"):
        job.choose_targets([story_id, story_id], 1)


def test_stages_run_sequentially_in_dependency_order(monkeypatch):
    ids = [uuid4() for _ in range(5)]
    stages = []
    labels = [
        "claim_relations", "evidence", "consensus", "coverage"
    ]
    monkeypatch.setattr(job, "build_services", lambda: (1, 2, 3, 4))

    def fake_runner(name):
        class Runner:
            def __init__(self, *_args, target_ids, **_kwargs):
                assert len(target_ids) == 1
                self.target_ids = target_ids
                self.cursor = 0

            def run_pending(self, *, limit):
                assert limit == 1
                stages.append(name)
                taken = min(limit, len(self.target_ids) - self.cursor)
                self.cursor += taken
                return SimpleNamespace(
                    selected=taken,
                    processed=taken,
                    skipped=0,
                    failed=0,
                )

        return Runner

    for name, attribute in zip(
        labels,
        (
            "TargetedClaimRelations", "TargetedEvidence",
            "TargetedConsensus", "TargetedCoverage",
        ),
    ):
        monkeypatch.setattr(job, attribute, fake_runner(name))
    assert job.execute_stages(ids, monotonic() + 120, 2) == 0
    assert stages == labels * len(ids)



def test_one_story_finishes_all_stages_before_next_story(monkeypatch):
    ids = [uuid4(), uuid4(), uuid4()]
    calls = []
    names = ("claim_relations", "evidence", "consensus", "coverage")
    monkeypatch.setattr(job, "build_services", lambda: (1, 2, 3, 4))

    def fake_runner(stage):
        class Runner:
            def __init__(self, *_args, target_ids, **_kwargs):
                assert len(target_ids) == 1
                self.story_id = target_ids[0]

            def run_pending(self, *, limit):
                assert limit == 1
                calls.append((self.story_id, stage))
                return SimpleNamespace(
                    selected=1, processed=1, skipped=0, failed=0
                )
        return Runner

    for name, attr in zip(
        names,
        ("TargetedClaimRelations", "TargetedEvidence",
         "TargetedConsensus", "TargetedCoverage"),
    ):
        monkeypatch.setattr(job, attr, fake_runner(name))
    assert job.execute_stages(ids, monotonic() + 120, 2) == 0
    assert calls == [
        (story_id, stage) for story_id in ids for stage in names
    ]


def test_failure_stops_before_downstream_stage(monkeypatch):
    ids = [uuid4()]
    calls = []
    monkeypatch.setattr(job, "build_services", lambda: (1, 2, 3, 4))

    class FailingRunner:
        def __init__(self, *_args, target_ids, **_kwargs):
            self.cursor = 0

        def run_pending(self, *, limit):
            calls.append("relations")
            self.cursor += 1
            return SimpleNamespace(
                selected=1, processed=0, skipped=0, failed=1
            )

    class ForbiddenRunner:
        def __init__(self, *_args, **_kwargs):
            raise AssertionError("Do not start downstream after failure")

    monkeypatch.setattr(job, "TargetedClaimRelations", FailingRunner)
    monkeypatch.setattr(job, "TargetedEvidence", ForbiddenRunner)
    assert job.execute_stages(ids, monotonic() + 120, 1) == 1
    assert calls == ["relations"]


def test_deadline_defers_work_without_starting_a_stage(monkeypatch):
    ids = [uuid4()]
    monkeypatch.setattr(job, "build_services", lambda: (1, 2, 3, 4))

    class FakeRunner:
        def __init__(self, *_args, **_kwargs):
            self.cursor = 0

        def run_pending(self, *, limit):
            raise AssertionError("Expired budget must not execute work")

    monkeypatch.setattr(job, "TargetedClaimRelations", FakeRunner)
    assert job.execute_stages(ids, monotonic() - 1, 1) == 1


def test_targeted_selection_does_not_skip_claimable_stories():
    from datetime import timedelta

    target_ids = [uuid4() for _ in range(13)]

    class Service:
        def load_snapshot(self, _db, *, story_id):
            return story_id

        def candidate(self, story_id):
            return SimpleNamespace(story_id=story_id)

    class Repository:
        def claim_candidates(
            self, _db, *, candidates, limit, **_kwargs
        ):
            assert len(candidates) <= limit
            return [
                SimpleNamespace(story_id=c.story_id)
                for c in candidates[:limit]
            ]

    runner = job.TargetedMixin(target_ids=target_ids)
    runner.service = Service()
    runner.processing_repository = Repository()
    runner.pipeline = "claim_relations"
    runner.worker_id = "staged-cursor-test"
    runner.claim_ttl_seconds = int(timedelta(minutes=15).total_seconds())

    claimed = []
    while runner.cursor < len(target_ids):
        claimed.extend(
            runner._claim_pending(
                None,
                limit=3,
                now=datetime.now(UTC),
            )
        )

    assert len(claimed) == len(target_ids)
    assert [item.story_id for item in claimed] == target_ids


def test_rotating_audit_is_bounded_and_preserves_recent_stories():
    ids = [uuid4() for _ in range(600)]
    first = job.choose_audit_candidates(
        ids, newest_count=16, rotating_count=24, slot=100,
    )
    second = job.choose_audit_candidates(
        ids, newest_count=16, rotating_count=24, slot=101,
    )
    assert len(first) == len(second) == 40
    assert first[:16] == second[:16] == ids[:16]
    assert len(set(first)) == 40
    assert set(first[16:]) != set(second[16:])
    assert set(first[16:]).isdisjoint(ids[:16])
    assert set(second[16:]).isdisjoint(ids[:16])


def test_rotating_audit_short_list_has_no_duplicates():
    ids = [uuid4() for _ in range(5)]
    assert job.choose_audit_candidates(
        ids, newest_count=16, rotating_count=24, slot=0,
    ) == ids
    assert job.choose_audit_candidates(
        ids, newest_count=2, rotating_count=10, slot=2,
    )[:2] == ids[:2]
    assert set(job.choose_audit_candidates(
        ids, newest_count=2, rotating_count=10, slot=2,
    )) == set(ids)


def test_rotating_audit_rejects_invalid_arguments():
    ids = [uuid4()]
    with pytest.raises(ValueError, match="negative"):
        job.choose_audit_candidates(
            ids, newest_count=-1, rotating_count=1, slot=0,
        )
    with pytest.raises(ValueError, match="unique"):
        job.choose_audit_candidates(
            ids + ids, newest_count=1, rotating_count=1, slot=0,
        )


def test_main_reports_sample_only_not_false_global_freshness(monkeypatch, capsys):
    import sys

    story_id = uuid4()
    monkeypatch.setattr(job, "build_services", lambda: (None, None, None, None))
    monkeypatch.setattr(
        job, "find_missing",
        lambda _coverage, *, target_limit, audit_deadline: (
            5500, [story_id], 0, 50,
        ),
    )
    received = []
    monkeypatch.setattr(
        job, "execute_stages",
        lambda ids, **kwargs: received.extend(ids) or 0,
    )
    monkeypatch.setattr(sys, "argv", [
        "run_staged_analysis_catchup.py",
        "--max-targets", "12", "--max-minutes", "20",
    ])
    assert job.main() == 0
    assert received == [story_id]
    output = capsys.readouterr().out
    assert "eligible=5500 audited=50" in output
    assert "current_in_sample=49 missing_in_sample=1" in output
    assert "current=5499" not in output


def test_editorial_priority_is_bounded_and_preserves_live_and_rotating_work():
    ids = [uuid4() for _ in range(50)]
    prioritized = [ids[30], ids[31], ids[32], ids[33], uuid4(), ids[34]]
    result = job.choose_audit_candidates(ids, newest_count=6, rotating_count=8,
                                         slot=1, priority_ids=prioritized)
    assert result[:3] == ids[30:33]
    assert result[3:6] == ids[:3]
    assert len(result) == len(set(result)) == 14
    assert set(result).issubset(ids)
