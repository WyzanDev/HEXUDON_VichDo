"""Read-only collection of server standings, to compare our results with other teams.

Only GET requests are sent; nothing is submitted, selected or reset, and the token is never stored.

Mock games reuse their game ID: a new round (identified by ``startsAt``) replaces the previous standings
on the server about every ten minutes, so standings must be saved while a round is visible. Each pass
reads ``config``, ``state`` and ``result`` and keeps the most advanced snapshot of every round.

Practice games are per team (``{game_id}:{team_id}``). ``practice/score`` serves any team's current
practice score; a team can reset and replay, so every team's best observed score is kept, plus a log of
changes.

Scores are compared with the official ordering: distinct types over the match, then the sum of daily
distinct types, then total servings, then the lower cumulative response time.
"""
from __future__ import annotations

import base64
import json
from pathlib import Path
import time

from hexudon.app.api import APIError
from hexudon.core.records import now, read, save


def own_team_id(settings) -> str:
    """Team ID from the bearer token's payload (the token itself is never stored or printed)."""
    token = settings.token_file.read_text().strip()
    segment = token.split(".")[1]
    payload = json.loads(base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4)))
    return str(payload["id"])


def score_key(detail: dict) -> tuple:
    """Official ordering: more types, more daily types, more servings, then less response time."""
    return (detail.get("distinct_types", 0), detail.get("cumulative_daily_types", 0),
            detail.get("total_servings", 0), -float(detail.get("cumulative_response_time") or 0.0))


def played(detail: dict | None) -> bool:
    return bool(detail) and (detail.get("days_submitted") or 0) > 0


# --------------------------------------------------------------------------- Mock rounds

def mock_snapshot(client, game_id: str) -> dict:
    """One read of a Mock game: round identity, progress and every team's scoring detail."""
    client.settings.game_id = game_id
    config = client.get("config")
    state = client.get("state")
    result = client.get("result")
    return {"fetched_at": now(), "game_id": game_id, "starts_at": config.get("startsAt"),
            "days": len(config.get("daySteps", [])), "status": state.get("status"), "day": state.get("day"),
            "teams": sorted(state.get("teams", {}), key=lambda t: (len(t), t)),
            "ranking": result.get("ranking", []), "detail": result.get("detail", {})}


def _progress(snap: dict) -> tuple:
    return (snap.get("status") == "finished", snap.get("day") if snap.get("day") is not None else -1,
            sum(d.get("days_submitted", 0) for d in snap.get("detail", {}).values()))


def store_round(root: Path, label: str, snap: dict) -> Path:
    """Keep the most advanced snapshot per round; a later read never replaces a more complete one."""
    round_id = str(int(snap["starts_at"])) if snap.get("starts_at") is not None else "unknown"
    path = Path(root) / label / f"round-{round_id}.json"
    if path.exists() and _progress(read(path)) > _progress(snap):
        return path
    save(path, snap)
    return path


def mock_best(game_dir: Path) -> tuple[dict, int, int]:
    """Best round per team over all saved rounds of one Mock game."""
    best, rounds, active = {}, 0, 0
    for path in sorted(game_dir.glob("round-*.json")):
        snap = read(path)
        rounds += 1
        active += any(played(d) for d in snap.get("detail", {}).values())
        for team, detail in snap.get("detail", {}).items():
            if played(detail) and (team not in best or score_key(detail) > score_key(best[team]["detail"])):
                best[team] = {"detail": detail, "round": snap.get("starts_at"), "status": snap.get("status"),
                              "seen_at": snap.get("fetched_at")}
    return best, rounds, active


# --------------------------------------------------------------------------- Practice scores

def practice_score(client, game_id: str, team: str) -> dict | None:
    """A team's current practice score, or None when that team has no game for this question (404)."""
    client.settings.game_id = f"{game_id}:{team}"
    try:
        data = client.get("practice/score")
    except APIError as error:
        if error.status in (403, 404):
            return None
        raise
    return data.get("detail", {}).get(str(team))


def update_practice(root: Path, label: str, team: str, detail: dict | None, at: str) -> None:
    """Record a team's latest practice score and keep its best observed one; log every change."""
    path = Path(root) / label / "teams.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    teams = read(path) if path.exists() else {}
    entry = teams.setdefault(team, {"best": None, "best_at": None, "latest": None, "latest_at": None})
    if detail is None:
        entry["missing_at"] = at
    else:
        if detail != entry.get("latest"):
            with (Path(root) / label / "history.jsonl").open("a") as log:
                log.write(json.dumps({"at": at, "team": team, "detail": detail}) + "\n")
        entry.update(latest=detail, latest_at=at)
        entry.pop("missing_at", None)
        if played(detail) and (entry["best"] is None or score_key(detail) > score_key(entry["best"])):
            entry.update(best=detail, best_at=at)
    save(path, teams)


def practice_best(game_dir: Path) -> dict:
    path = game_dir / "teams.json"
    teams = read(path) if path.exists() else {}
    return {team: {"detail": e["best"], "seen_at": e["best_at"]} for team, e in teams.items() if played(e.get("best"))}


# --------------------------------------------------------------------------- Team names

def fetch_team_names(client, game_ids) -> dict[str, str]:
    """Team names from the manager service: every game is a question of a match that lists its teams."""
    names, matches = {}, set()
    for game_id in game_ids:
        try:
            match_id = client.manager_get(f"question/{game_id}").get("match_id")
            if match_id is None or match_id in matches:
                continue
            teams = client.manager_get(f"match/{match_id}").get("teams", [])
        except APIError:
            continue  # the server drops connections under load; the next refresh fills the gap
        matches.add(match_id)
        names.update({str(t["id"]): t["name"] for t in teams if t.get("id") is not None and t.get("name")})
    return names


def team_names(root: Path) -> dict[str, str]:
    path = Path(root) / "team_names.json"
    return read(path) if path.exists() else {}


def update_names(root: Path, names: dict[str, str]) -> dict[str, str]:
    """Merge newly read names into the store; a failed read never erases known names."""
    known = team_names(root)
    if names:
        known.update(names)
        save(Path(root) / "team_names.json", known)
    return known


# --------------------------------------------------------------------------- Report

def summarise(root: Path, team_id: str | None) -> dict:
    report, names = {}, team_names(root)
    for game_dir in sorted(p for p in Path(root).iterdir() if p.is_dir() and p.name != "probe"):
        if game_dir.name.startswith("practice"):
            best, rounds, active = practice_best(game_dir), None, None
        else:
            best, rounds, active = mock_best(game_dir)
        ordered = sorted(best.items(), key=lambda item: score_key(item[1]["detail"]), reverse=True)
        rank = next((i + 1 for i, (team, _) in enumerate(ordered) if team == team_id), None)
        ours = best.get(team_id)
        other = next((e for team, e in ordered if team != team_id), None)
        report[game_dir.name] = {
            "rounds_seen": rounds, "rounds_with_submissions": active, "teams_played": len(best),
            "ours": None if ours is None else {"score": list(score_key(ours["detail"])[:3]), "rank": rank},
            "best_other": None if other is None else list(score_key(other["detail"])[:3]),
            "top": [{"team": team, "name": names.get(team), "score": list(score_key(e["detail"])[:3]),
                     "response_time": e["detail"].get("cumulative_response_time"),
                     "days_submitted": e["detail"].get("days_submitted"), "seen_at": e.get("seen_at"),
                     "round": e.get("round")} for team, e in ordered[:10]],
        }
    return report


def render_markdown(report: dict, team_id: str | None, updated_at: str, names: dict | None = None) -> str:
    fmt = lambda s: "—" if s is None else "(" + ", ".join(map(str, s)) + ")"
    names = names or {}
    own = f"{team_id} ({names[team_id]})" if team_id in names else team_id
    lines = ["# Bảng điểm thu thập từ server", "",
             f"Cập nhật {updated_at}. Đội mình: {own}. Điểm theo thứ tự: loại toàn trận, tổng loại theo ngày, "
             "tổng phần. Mock: tốt nhất qua các vòng đã lưu. Practice: điểm cao nhất từng thấy của mỗi đội.", "",
             "| Bài | Vòng đã lưu | Vòng có đội nộp | Số đội đã chơi | Cao nhất của đội khác | Của mình | Hạng |",
             "|---|---:|---:|---:|---|---|---:|"]
    for label, row in report.items():
        ours = row["ours"]
        lines.append(f"| {label} | {row['rounds_seen'] if row['rounds_seen'] is not None else '—'} | "
                     f"{row['rounds_with_submissions'] if row['rounds_with_submissions'] is not None else '—'} | "
                     f"{row['teams_played']} | {fmt(row['best_other'])} | {fmt(ours['score'] if ours else None)} | "
                     f"{ours['rank'] if ours else '—'} |")
    for label, row in report.items():
        if row["top"]:
            lines += ["", f"## {label}", "", "| Hạng | ID | Tên đội | Điểm | Ngày đã nộp | Thấy lúc |",
                      "|---:|---:|---|---|---:|---|"]
            for i, entry in enumerate(row["top"], 1):
                mark = " (mình)" if entry["team"] == team_id else ""
                name = entry.get("name") or names.get(entry["team"]) or "—"
                lines.append(f"| {i} | {entry['team']} | {name}{mark} | {fmt(entry['score'])} | "
                             f"{entry['days_submitted']} | {entry['seen_at']} |")
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- Collection loop

class Collector:
    def __init__(self, client, games: dict, root: Path, *, team_id: str | None, practice_every: int = 7,
                 missing_every: int = 6, names_every: int = 40, names_retry_every: int = 5):
        self.client, self.games, self.root, self.team_id = client, games, Path(root), team_id
        self.practice_every, self.missing_every = practice_every, missing_every
        self.names_every, self.names_retry_every = names_every, names_retry_every
        self.passes = self.practice_passes = 0
        self.known_teams: set[str] = set([team_id] if team_id else [])

    def mock_pass(self) -> list[dict]:
        rows = []
        for question, game_id in self.games.get("mock_test", {}).items():
            label = f"mock_test-{question}"
            try:
                snap = mock_snapshot(self.client, game_id)
            except APIError as error:
                rows.append({"game": label, "error": error.status})
                continue
            self.known_teams.update(snap["teams"])
            store_round(self.root, label, snap)
            rows.append({"game": label, "status": snap["status"], "day": snap["day"], "round": snap["starts_at"],
                         "teams_played": sum(played(d) for d in snap["detail"].values())})
        return rows

    def practice_pass(self) -> list[dict]:
        rows = []
        recheck_missing = self.practice_passes % self.missing_every == 0
        for question, game_id in self.games.get("practice", {}).items():
            label = f"practice-{question}"
            path = self.root / label / "teams.json"
            seen = read(path) if path.exists() else {}
            teams = sorted(self.known_teams | set(seen), key=lambda t: (len(t), t))
            found = 0
            for team in teams:
                entry = seen.get(team)
                if entry and entry.get("missing_at") and not recheck_missing:
                    continue
                try:
                    detail = practice_score(self.client, game_id, team)
                except APIError as error:
                    rows.append({"game": label, "team": team, "error": error.status})
                    continue
                update_practice(self.root, label, team, detail, now())
                found += detail is not None
            rows.append({"game": label, "teams_with_game": found})
        self.practice_passes += 1
        return rows

    def names_pass(self) -> dict:
        """Refresh team names rarely (they hardly change); retry sooner while none are known."""
        known = team_names(self.root)
        if self.passes % (self.names_every if known else self.names_retry_every) != 0:
            return {}
        game_ids = [game_id for group in self.games.values() for game_id in group.values()]
        names = fetch_team_names(self.client, game_ids)
        update_names(self.root, names)
        return {"names_read": len(names)}

    def run_pass(self) -> dict:
        rows = self.mock_pass()
        if self.games.get("practice") and self.passes % self.practice_every == 0:
            rows += self.practice_pass()
        names = self.names_pass()
        self.passes += 1
        updated = now()
        report = summarise(self.root, self.team_id)
        save(self.root / "summary.json", {"updated_at": updated, "team_id": self.team_id,
                                          "team_names": team_names(self.root), "games": report})
        (self.root / "summary.md").write_text(render_markdown(report, self.team_id, updated, team_names(self.root)))
        return {"pass": self.passes, "at": updated, "games": rows, **names}


def watch(collector: Collector, *, interval: float, passes: int | None, echo=None) -> dict:
    echo = echo or (lambda line: print(line, flush=True))  # flush: the log is read while collection runs
    while passes is None or collector.passes < passes:
        started = time.monotonic()
        echo(json.dumps(collector.run_pass(), ensure_ascii=False))
        if passes is not None and collector.passes >= passes:
            break
        time.sleep(max(0.0, interval - (time.monotonic() - started)))
    return summarise(collector.root, collector.team_id)
