"""Run room solvers concurrently until cover drives alone, within one time budget."""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from room import get, send
from room.common import RoomError, atomic_write_json, day_info, load_config, load_state, phase, room_dir
from room.gamelog import memory_directory, prior_days, record_day

MAX_LINE_BYTES = 4 * 1024 * 1024        # one stdout line longer than this is read in pieces (never a valid answer)
MAX_BUFFERED_OUTPUT = 16 * 1024 * 1024  # cap for the multi-line-JSON-at-exit fallback buffer


def _kill_tree(proc: subprocess.Popen) -> None:
    """Terminate a solver and its descendants, then reap it."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)
        try:
            proc.kill()
        except OSError:
            pass
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def _run_one(key: str, cmd: list, target: Path, raw_state: bytes, t_end: float, cfg: dict, state: dict,
             on_accept=None, *, cancel_event: threading.Event | None = None,
             memory_dir: Path | str | None = None,
             extra_env: dict[str, str] | None = None) -> None:
    """Run one solver with inherited environment plus optional subprocess overrides."""
    if not cmd:
        print(f"{key}: bỏ qua (chưa cấu hình)")
        return
    remaining = t_end - time.monotonic()
    if cancel_event is not None and cancel_event.is_set():
        return
    if remaining <= 0:
        print(f"{key}: hết giờ, không chạy")
        return
    command = list(cmd)
    if command[0] in {"python", "python3"}:
        command[0] = sys.executable
        # Old configs name "fallback.py"; it now lives in solver/.
        if len(command) > 1 and command[1] == "fallback.py" and not (room_dir() / "fallback.py").is_file():
            command[1] = "solver/fallback.py"
    executable = Path(command[0])
    if not executable.is_absolute():
        room_executable = room_dir() / executable
        if room_executable.is_file():
            command[0] = str(room_executable.resolve())
    options = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    environment = os.environ.copy()
    environment["HEX_ROOM_MEMORY"] = str(memory_directory(memory_dir).resolve())
    if extra_env is not None:
        environment.update(extra_env)
    started = time.monotonic()
    try:
        proc = subprocess.Popen(command, cwd=room_dir(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=None, env=environment, **options)
        latest = [0, None]
        lock = threading.Lock()
        output = bytearray()

        def write_input() -> None:
            try:
                proc.stdin.write(raw_state)
                proc.stdin.close()
            except (BrokenPipeError, OSError):
                pass

        def read_output() -> None:
            # `output` only serves the "one multi-line JSON at exit" fallback. Stop keeping it once a
            # one-line answer arrives, and never let it grow past MAX_BUFFERED_OUTPUT, so a solver
            # streaming answers non-stop cannot exhaust memory.
            sequence = 0
            buffering = True
            while True:
                line = proc.stdout.readline(MAX_LINE_BYTES)
                if not line:
                    break
                if buffering:
                    if len(output) + len(line) > MAX_BUFFERED_OUTPUT:
                        output.clear()
                        buffering = False
                    else:
                        output.extend(line)
                if not line.strip():
                    continue
                try:
                    candidate = json.loads(line)
                except (ValueError, UnicodeDecodeError):
                    continue
                if isinstance(candidate, dict):
                    if buffering:
                        output.clear()
                        buffering = False
                    sequence += 1
                    with lock:
                        latest[0] = sequence
                        latest[1] = candidate

        writer = threading.Thread(target=write_input, daemon=True)
        reader = threading.Thread(target=read_output, daemon=True)
        writer.start()
        reader.start()
        processed = 0
        seen_candidate = False
        accepted = 0
        last_print = 0.0
        timed_out = False

        def notify_accept(candidate: dict, summary: dict) -> None:
            if on_accept is not None:
                try:
                    on_accept(candidate, summary)
                except Exception as exc:
                    print(f"{key}: callback lỗi ({type(exc).__name__})")

        def process_latest(force_print: bool = False) -> None:
            nonlocal processed, seen_candidate, accepted, last_print
            with lock:
                sequence = latest[0]
                candidate = latest[1]
            if sequence <= processed:
                return
            processed = sequence
            seen_candidate = True
            ok, reason, summary = send.validate_body(cfg, state, candidate)
            now = time.monotonic()
            if ok:
                atomic_write_json(target, candidate)
                accepted += 1
                notify_accept(candidate, summary)
                if summary:
                    message = f"{key}: cập nhật → {target.name} · brands {summary['brands']} · servings {summary['servings']} ({now - started:.1f}s)"
                else:
                    message = f"{key}: cập nhật → {target.name} ({now - started:.1f}s)"
            else:
                message = f"{key}: bỏ qua lời giải không hợp lệ – {reason}"
            if force_print or now - last_print >= 0.2:
                print(message)
                last_print = now

        try:
            while (proc.poll() is None and time.monotonic() < t_end
                   and not (cancel_event is not None and cancel_event.is_set())):
                process_latest()
                time.sleep(min(0.05, max(0.0, t_end - time.monotonic())))
            if proc.poll() is None:
                timed_out = True
                _kill_tree(proc)
                reader.join(timeout=0.3)
                process_latest(force_print=True)
                print(f"{key}: quá giờ, đã dừng")
            else:
                reader.join(timeout=max(0.2, t_end - time.monotonic()))
                if reader.is_alive():
                    _kill_tree(proc)
                    reader.join(timeout=0.3)
                process_latest(force_print=True)
        except KeyboardInterrupt:
            _kill_tree(proc)
            raise
        finally:
            writer.join(timeout=0.2)

        if not seen_candidate and not timed_out:
            try:
                candidate = json.loads(bytes(output))
            except (ValueError, UnicodeDecodeError):
                candidate = None
            if isinstance(candidate, dict):
                ok, reason, summary = send.validate_body(cfg, state, candidate)
                seen_candidate = True
                if ok:
                    atomic_write_json(target, candidate)
                    accepted += 1
                    notify_accept(candidate, summary)
                    if summary:
                        print(f"{key}: cập nhật → {target.name} · brands {summary['brands']} · servings {summary['servings']} ({time.monotonic() - started:.1f}s)")
                    else:
                        print(f"{key}: cập nhật → {target.name} ({time.monotonic() - started:.1f}s)")
                else:
                    print(f"{key}: bỏ qua lời giải không hợp lệ – {reason}")
        elapsed = time.monotonic() - started
        suffix = f" (exit {proc.returncode})" if proc.returncode and accepted == 0 else ""
        print(f"{key}: xong {elapsed:.1f}s · {accepted} lần cập nhật{suffix}")
        if accepted == 0:
            print(f"{key}: không có lời giải hợp lệ")
    except OSError as exc:
        print(f"{key}: không chạy được ({str(exc)[:100]})")
        return


def _record_chosen(memory_dir: Path, state: dict, source: str, summary: dict,
                   driver: str | None = None) -> None:
    """History is useful but must never prevent using an accepted answer."""
    try:
        day_data = state["responses"]["day"]["data"]
        record_day(memory_dir, state["game_id"], day_data["day"], source, summary,
                   day_data["agents"], driver=driver)
    except Exception as exc:
        print(f"game log: không ghi được ({type(exc).__name__})")


class Selector:
    """Select replay-validated candidates; auto switches permanently to cover after a shortfall.

    Main drives concurrent solvers, yielding only to a strictly larger cover key.
    Cover drives alone; its candidates still use the same publication and journal path.
    """

    def __init__(self, answer_dir: Path, state: dict, memory_dir: Path | str | None = None,
                 select_mode: str = "auto"):
        self.answer_dir = Path(answer_dir)
        self.state = state
        self.memory_dir = memory_directory(memory_dir)
        day, _ = day_info(state)
        self.collected_before = set()
        history = prior_days(self.memory_dir, state["game_id"], day)
        self.full_brands = len({spot["brand"]
                                for spot in state["responses"]["config"]["data"].get("spots", [])
                                if spot.get("stocks", spot.get("stock", 1)) > 0})
        self.driver = select_mode if select_mode in ("main", "cover") else "main"
        self.driver_reason = " (cấu hình)" if select_mode in ("main", "cover") else ""
        if select_mode not in ("main", "cover"):
            for previous_day, record in sorted(history.items()):
                if len(record["brands"]) < self.full_brands or record.get("driver") == "cover":
                    self.driver = "cover"
                    reason = "thiếu brand" if len(record["brands"]) < self.full_brands else "lái cover"
                    self.driver_reason = f" (ngày {previous_day + 1} {reason})"
                    break
        for record in history.values():
            self.collected_before.update(record["brands"])
        self.latest: dict[str, tuple[dict, dict]] = {}
        self.winner: str | None = None
        self.winner_candidate: dict | None = None
        self.lock = threading.Lock()

    def _key(self, source: str) -> tuple[int, int]:
        brands = set(self.latest[source][1]["brand_ids"])
        return len(brands - self.collected_before), len(brands)

    def _winning_source(self) -> str:
        other = "main" if self.driver == "cover" else "cover"
        return other if (other in self.latest and
                         (self.driver not in self.latest or self._key(other) > self._key(self.driver))) else self.driver

    def accept(self, source: str, candidate: dict, summary: dict) -> None:
        with self.lock:
            self.latest[source] = candidate, summary
            winner = self._winning_source()
            chosen, chosen_summary = self.latest[winner]
            switched = winner != self.winner
            if switched or chosen != self.winner_candidate:
                atomic_write_json(self.answer_dir / "answer.json", chosen)
                _record_chosen(self.memory_dir, self.state, winner, chosen_summary, self.driver)
                self.winner = winner
                self.winner_candidate = chosen
                if switched:
                    other = "main" if winner == "cover" else "cover"
                    other_brands = self.latest[other][1]["brands"] if other in self.latest else "-"
                    print(f"chọn: {winner} · brands {chosen_summary['brands']} ({other} {other_brands})")

    def finish(self) -> None:
        with self.lock:
            if self.latest:
                winner = self._winning_source()
                chosen, chosen_summary = self.latest[winner]
                target = self.answer_dir / "answer.json"

                def published() -> bool:
                    try:
                        return json.loads(target.read_text(encoding="utf-8")) == chosen
                    except (OSError, ValueError, UnicodeError):
                        return False

                if not published():
                    reconciled = False
                    for attempt in range(5):
                        try:
                            atomic_write_json(target, chosen)
                            reconciled = published()
                        except Exception:
                            pass
                        if reconciled:
                            _record_chosen(self.memory_dir, self.state, winner, chosen_summary, self.driver)
                            break
                        if attempt < 4:
                            time.sleep(0.1)
                    print(f"chọn: reconciliation {'ok' if reconciled else 'failed'} · {winner}")
                self.winner = winner
                self.winner_candidate = chosen
            counts = {source: self.latest[source][1]["brands"] if source in self.latest else "-"
                      for source in ("main", "cover")}
            summary = self.latest[self.winner][1] if self.winner is not None else {}
            print(f"chọn cuối: {self.winner or '-'} · brands {summary.get('brands', '-')} "
                  f"· servings {summary.get('servings', '-')} (main {counts['main']}, cover {counts['cover']}) "
                  f"· người lái: {self.driver}")


def solve_phase(cfg: dict, state: dict, raw_state: bytes, answer_dir: Path, t_end: float,
                memory_dir: Path | str | None = None) -> None:
    """Run backup, then both solvers with main driving or only cover with cover driving."""
    answer_dir = Path(answer_dir)
    answer_dir.mkdir(parents=True, exist_ok=True)
    ph = phase(state)
    if ph == "finished":
        return
    solvers = cfg.get("solvers", {})
    memory_dir = memory_directory(memory_dir)
    backup_key = f"{ph}_backup"
    _run_one(backup_key, solvers.get(backup_key, []), answer_dir / "backup.json", raw_state,
             t_end, cfg, state, memory_dir=memory_dir)
    cover_cmd = solvers.get("day_cover")
    if ph == "day" and isinstance(cover_cmd, list) and cover_cmd:
        select_mode = cfg.get("select_mode", "auto")
        if select_mode not in ("auto", "main", "cover"):
            print("select_mode không hợp lệ → dùng auto")
            select_mode = "auto"
        selector = Selector(answer_dir, state, memory_dir, select_mode)
        cover_alone = selector.driver == "cover"
        cover_threads = cfg.get("cover_threads_alone")
        if type(cover_threads) is not int or cover_threads <= 0:
            cover_threads = max(1, (os.cpu_count() or 2) * 3 // 8)
        suffix = f" · chỉ chạy cover, {cover_threads} luồng" if cover_alone else ""
        print(f"người lái: {selector.driver}{selector.driver_reason}{suffix}")
        cancel_event = threading.Event()
        workers = []
        commands = [("cover", cover_cmd)] if cover_alone else [
            ("main", solvers.get("day_main", [])), ("cover", cover_cmd)
        ]
        for source, command in commands:
            extra_env = {"HEX_COVER_THREADS": str(cover_threads)} if cover_alone and source == "cover" else None
            worker = threading.Thread(
                target=_run_one,
                args=(f"day_{source}", command, answer_dir / f"{source}.json", raw_state, t_end, cfg, state),
                kwargs={"on_accept": lambda candidate, summary, src=source: selector.accept(src, candidate, summary),
                        "cancel_event": cancel_event, "memory_dir": memory_dir, "extra_env": extra_env},
            )
            workers.append(worker)
        try:
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join()
        except KeyboardInterrupt:
            cancel_event.set()
            for worker in workers:
                if worker.ident is not None:
                    worker.join()
            raise
        selector.finish()
    else:
        callback = (lambda candidate, summary: _record_chosen(memory_dir, state, "main", summary)) if ph == "day" else None
        key = f"{ph}_main"
        _run_one(key, solvers.get(key, []), answer_dir / "answer.json", raw_state, t_end,
                 cfg, state, on_accept=callback, memory_dir=memory_dir)
    if ph == "day" and not (answer_dir / "answer.json").exists():
        ok, _, summary = send.validate_file(cfg, state, answer_dir / "backup.json")
        if ok:
            _record_chosen(memory_dir, state, "backup", summary)


def main(cfg: dict) -> int:
    """Solve the current phase and optionally submit the selected answer."""
    t_end = time.monotonic() + cfg["solve_seconds"]
    try:
        if "-g" in sys.argv[1:]:
            state = get.run_get(cfg)
            if "config" not in state.get("responses", {}):
                return 1  # get.py already printed why
        answer_dir = room_dir() / "answer"
        answer_dir.mkdir(parents=True, exist_ok=True)
        for path in answer_dir.iterdir():
            if path.is_file() or path.is_symlink():
                path.unlink()
        state = load_state()
        if state.get("game_id") != cfg["game_id"]:
            print("state.json không khớp đề, chạy với -g")
            return 1
        ph = phase(state)
        if ph == "finished":
            print("Trận đã kết thúc → không giải")
            return 1
        if ph == "types":
            print("Đang giải: chọn xe")
        else:
            d, total = day_info(state)
            print(f"Đang giải ngày {d + 1}/{total if total is not None else '?'} (API day {d})")
        raw_state = (room_dir() / "state.json").read_bytes()
        solve_phase(cfg, state, raw_state, answer_dir, t_end)
        if "-s" in sys.argv[1:]:
            return send.run_send(cfg)
        for filename in ("answer.json", "backup.json"):
            path = answer_dir / filename
            if not path.exists():
                print(f"{filename}: không có")
                continue
            ok, reason, summary = send.validate_file(cfg, state, path)
            if not ok:
                print(f"{filename}: không hợp lệ – {reason}")
            elif summary:
                print(f"{filename}: hợp lệ · brands {summary['brands']} · servings {summary['servings']}")
            else:
                print(f"{filename}: hợp lệ")
        print("Chưa gửi. Chạy send.py để gửi.")
        return 0
    except KeyboardInterrupt:
        print("Đã hủy, không gửi")
        return 130


if __name__ == "__main__":
    try:
        config = load_config()
    except RoomError as exc:
        print(exc.message)
        sys.exit(2)
    sys.exit(main(config))
