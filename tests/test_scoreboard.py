"""Scoreboard collection: round bookkeeping, best-score tracking and ranking (no network)."""
from __future__ import annotations

import base64
import json
from types import SimpleNamespace

from hexudon.app.api import APIError
from hexudon.app.scoreboard import Collector, own_team_id, score_key, summarise


def detail(types, daily, parts, days=10, time=0.0):
    return {"distinct_types": types, "cumulative_daily_types": daily, "total_servings": parts,
            "cumulative_response_time": time, "missed_selection": False, "days_submitted": days}


class FakeClient:
    def __init__(self, responses, manager=None):
        self.settings = SimpleNamespace(game_id=None)
        self.responses = responses
        self.manager = manager or {}
        self.calls = []
        self.manager_calls = []

    def get(self, resource):
        self.calls.append((self.settings.game_id, resource))
        key = (self.settings.game_id, resource)
        if key not in self.responses:
            raise APIError(404, '{"detail":"game not found"}')
        return self.responses[key]

    def manager_get(self, resource):
        self.manager_calls.append(resource)
        if resource not in self.manager:
            raise APIError(0, "Connection failed/timed out.")
        return self.manager[resource]


def mock_round(starts_at, status, day, details):
    return {("M1", "config"): {"startsAt": starts_at, "daySteps": [100] * 10},
            ("M1", "state"): {"status": status, "day": day, "teams": {t: {} for t in details}},
            ("M1", "result"): {"ranking": list(details), "detail": details}}


def test_score_key_follows_the_official_order():
    assert score_key(detail(20, 200, 600)) > score_key(detail(19, 200, 900))
    assert score_key(detail(20, 200, 600)) > score_key(detail(20, 199, 900))
    assert score_key(detail(20, 200, 600, time=10)) > score_key(detail(20, 200, 600, time=12))


def test_mock_rounds_are_kept_apart_and_never_downgraded(tmp_path):
    games = {"mock_test": {"Q01": "M1"}}
    finished = mock_round(100.0, "finished", 10, {"53": detail(20, 200, 700), "7": detail(20, 200, 720)})
    collector = Collector(FakeClient(finished), games, tmp_path, team_id="53")
    collector.run_pass()
    # A later read of the same round that looks less complete must not overwrite the finished snapshot.
    collector.client.responses = mock_round(100.0, "in_progress", 3, {"53": detail(5, 20, 50), "7": detail(5, 20, 60)})
    collector.run_pass()
    # A new round (new startsAt) is stored separately; team 53 improves there.
    collector.client.responses = mock_round(700.0, "finished", 10, {"53": detail(20, 200, 750), "9": detail(0, 0, 0, days=0)})
    collector.run_pass()
    report = summarise(tmp_path, "53")["mock_test-Q01"]
    assert report["rounds_seen"] == 2
    assert report["ours"] == {"score": [20, 200, 750], "rank": 1}
    assert report["best_other"] == [20, 200, 720]
    assert report["teams_played"] == 2  # team 9 never submitted
    assert (tmp_path / "summary.md").read_text().startswith("# Bảng điểm")


def test_practice_keeps_each_teams_best_score_across_resets(tmp_path):
    games = {"practice": {"Q01": "P1"}}
    client = FakeClient({("P1:53", "practice/score"): {"detail": {"53": detail(32, 300, 380)}},
                         ("P1:82", "practice/score"): {"detail": {"82": detail(32, 286, 332)}}})
    collector = Collector(client, games, tmp_path, team_id="53", practice_every=1)
    collector.known_teams.update({"82", "99"})  # 99 has no practice game (404)
    collector.run_pass()
    # Team 82 resets and is mid-way through a new attempt: its best stays the earlier full score.
    client.responses[("P1:82", "practice/score")] = {"detail": {"82": detail(10, 40, 50, days=2)}}
    collector.run_pass()
    report = summarise(tmp_path, "53")["practice-Q01"]
    assert report["ours"] == {"score": [32, 300, 380], "rank": 1}
    assert report["best_other"] == [32, 286, 332]
    teams = json.loads((tmp_path / "practice-Q01" / "teams.json").read_text())
    assert teams["82"]["latest"]["total_servings"] == 50 and "missing_at" in teams["99"]
    assert len((tmp_path / "practice-Q01" / "history.jsonl").read_text().splitlines()) == 3


def test_missing_practice_teams_are_rechecked_only_periodically(tmp_path):
    games = {"practice": {"Q01": "P1"}}
    client = FakeClient({("P1:53", "practice/score"): {"detail": {"53": detail(32, 300, 380)}}})
    collector = Collector(client, games, tmp_path, team_id="53", practice_every=1, missing_every=3)
    collector.known_teams.add("99")
    for _ in range(3):
        collector.run_pass()
    asked = [game for game, _ in client.calls if game == "P1:99"]
    assert len(asked) == 1  # first pass only; the next recheck is on the fourth Practice pass


def test_team_names_come_from_the_match_and_survive_failed_refreshes(tmp_path):
    games = {"mock_test": {"Q01": "M1", "Q02": "M2"}, "practice": {"Q01": "P1"}}
    finished = mock_round(100.0, "finished", 10, {"53": detail(20, 200, 700), "7": detail(20, 200, 720)})
    manager = {"question/M1": {"match_id": 14}, "question/M2": {"match_id": 14}, "question/P1": {"match_id": 15},
               "match/14": {"teams": [{"id": 53, "name": "IUH 1"}, {"id": 7, "name": "Team Seven"}]}}
    client = FakeClient(finished, manager)  # match 15 is unreachable: its teams are simply not named yet
    collector = Collector(client, games, tmp_path, team_id="53", practice_every=99, names_every=2)
    collector.run_pass()
    assert client.manager_calls.count("match/14") == 1  # a match shared by several games is read once
    report = summarise(tmp_path, "53")["mock_test-Q01"]
    assert [(e["team"], e["name"]) for e in report["top"]] == [("7", "Team Seven"), ("53", "IUH 1")]
    text = (tmp_path / "summary.md").read_text()
    assert "Đội mình: 53 (IUH 1)" in text and "| 53 | IUH 1 (mình) |" in text
    client.manager = {}  # the next refresh fails entirely: known names are kept
    collector.run_pass()
    collector.run_pass()
    assert summarise(tmp_path, "53")["mock_test-Q01"]["top"][1]["name"] == "IUH 1"


def test_team_id_is_read_from_the_token_payload(tmp_path):
    payload = base64.urlsafe_b64encode(json.dumps({"id": 53}).encode()).decode().rstrip("=")
    token = tmp_path / "token.txt"
    token.write_text(f"header.{payload}.signature\n")
    assert own_team_id(SimpleNamespace(token_file=token)) == "53"
