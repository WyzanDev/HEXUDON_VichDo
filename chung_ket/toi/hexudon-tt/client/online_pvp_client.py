#!/usr/bin/env python3
"""HEXUDON Online PvP Client (Dành cho 2 người bạn thi đấu Online qua API).

Hướng dẫn sử dụng nhanh:
1. Bạn A chạy terminal:
   python3 online_pvp_client.py --server http://localhost:8000 --game pvp_match_01 --team friend_A

2. Bạn B chạy terminal:
   python3 online_pvp_client.py --server http://localhost:8000 --game pvp_match_01 --team friend_B

(Nếu đấu từ xa qua Internet, hãy đổi --server thành đường dẫn Cloudflare của Host:
 python3 online_pvp_client.py --server https://happen-pale-baskets-twice.trycloudflare.com --game pvp_match_01 --team friend_A)

Quy trình tự động hóa:
- Pha 0 (Agent Types): Nộp vai trò xe (0: Xe tuần tra ăn mì, 1: Xe tiếp nhiên liệu).
- 10 Ngày thi đấu (Days 0..9):
  + Nhận thông tin vị trí các xe, xăng xe, và lưu lượng đường (Traffic) kẹt xe mới nhất.
  + Thuật toán (my_custom_solver) tính đường đi tối ưu đến các quán mì udon.
  + Nộp lệnh di chuyển (actions).
  + Trận cạnh tranh đợi hết deadline ngày N; máy chủ chốt bài, tính traffic và mở ngày N+1.
- Kết thúc:
  + Xuất bảng điểm xếp hạng chi tiết (TC1: Số nhãn hiệu mì, TC2: Tích lũy hàng ngày, TC3: Tổng bát mì).
  + Mở link xem Replay trực quan hóa trận đấu xe của 2 bạn đối đầu nhau!
"""

from __future__ import annotations

import argparse
import heapq
import base64
import http.client
import importlib.machinery
import importlib.util
import io
import json
import math
import os
import re
import select
import signal
import socket
import shutil
import shlex
import subprocess
import sys
import threading
import time
import zipfile
import urllib.error
import urllib.parse
import urllib.request
import uuid
import traceback
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path


_INPROC: dict = {}


def inprocess_adapter(cmd):
    """The packaged m2 adapter loaded into this process (once), so a new day does not start an interpreter and re-import
    the rules runtime. Returns (module, extra argv) or None for any other solver. HEXUDON_INPROCESS=0 turns it off."""
    if os.environ.get("HEXUDON_INPROCESS", "1") == "0" or not isinstance(cmd, str):
        return None
    try:
        parts = shlex.split(cmd)
    except ValueError:
        return None
    for i, part in enumerate(parts[:2]):
        path = Path(part)
        if path.name == "hexudon_m2" and path.is_file():
            if part not in _INPROC:
                loader = importlib.machinery.SourceFileLoader("hexudon_m2_adapter", str(path))
                module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
                module.__file__ = str(path)
                loader.exec_module(module)
                _INPROC[part] = module
            return _INPROC[part], parts[i + 1:]
    return None


def run_streaming_subprocess(
    cmd: str | list[str],
    stdin_payload: str,
    kill_mono_deadline: float,
    on_line,
    on_stderr=None,
) -> int:
    """Run a solver and stream its output without requiring a helper module."""
    inproc = inprocess_adapter(cmd)
    if inproc is not None:
        module, argv = inproc
        return module.main(payload=json.loads(stdin_payload), argv=argv, emit=on_line, kill_mono=kill_mono_deadline)
    popen_options = {
        "shell": isinstance(cmd, str),
        "stdin": subprocess.PIPE,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "bufsize": 1,
    }
    if os.name == "nt":
        popen_options["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        popen_options["start_new_session"] = True
    proc = subprocess.Popen(cmd, **popen_options)
    stop_early = threading.Event()

    def feed_stdin() -> None:
        try:
            proc.stdin.write(stdin_payload)
            proc.stdin.flush()
            proc.stdin.close()
        except (BrokenPipeError, OSError, AttributeError):
            pass

    def read_stdout() -> None:
        try:
            for raw in proc.stdout:
                line = raw.strip()
                if line and on_line(line):
                    stop_early.set()
                    break
        except Exception:
            pass

    def read_stderr() -> None:
        try:
            for raw in proc.stderr:
                line = raw.strip()
                if line and on_stderr:
                    on_stderr(line)
        except Exception:
            pass

    threads = [
        threading.Thread(target=feed_stdin, daemon=True),
        threading.Thread(target=read_stdout, daemon=True),
        threading.Thread(target=read_stderr, daemon=True),
    ]
    for thread in threads:
        thread.start()

    while proc.poll() is None:
        if stop_early.is_set() or time.monotonic() >= kill_mono_deadline:
            try:
                if os.name == "nt":
                    proc.terminate()
                else:
                    os.killpg(proc.pid, signal.SIGTERM)
            except (ProcessLookupError, PermissionError, OSError):
                pass
            try:
                proc.wait(timeout=0.05)
            except subprocess.TimeoutExpired:
                try:
                    if os.name == "nt":
                        proc.kill()
                    else:
                        os.killpg(proc.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError, OSError):
                    pass
            break
        time.sleep(min(0.015, max(0.001, kill_mono_deadline - time.monotonic())))

    for thread in threads[1:]:
        thread.join(timeout=0.05)
    for stream in (proc.stdin, proc.stdout, proc.stderr):
        try:
            stream.close()
        except (AttributeError, OSError):
            pass
    return proc.returncode if proc.returncode is not None else -1

# =====================================================================
# 🗺️ HỆ TỌA ĐỘ HEXAGONAL (EVEN-R POINTY-TOP) & TRAFFIC ROAD RULES
# =====================================================================

DIRS_EVEN: tuple[tuple[int, int], ...] = (
    (-1, 0),
    (-1, 1),
    (0, 1),
    (1, 1),
    (1, 0),
    (0, -1),
)
DIRS_ODD: tuple[tuple[int, int], ...] = (
    (-1, -1),
    (-1, 0),
    (0, 1),
    (1, 0),
    (1, -1),
    (0, -1),
)


def get_hex_neighbor(pos: int, direction: int, width: int, height: int) -> int:
    """Trả về chỉ số ô lân cận theo hướng 0..5 trên lưới Hex. Trả về -1 nếu ra ngoài biên."""
    row, col = divmod(pos, width)
    if not (0 <= row < height and 0 <= col < width):
        return -1
    dirs = DIRS_EVEN if row % 2 == 0 else DIRS_ODD
    dr, dc = dirs[direction]
    nr, nc = row + dr, col + dc
    if 0 <= nr < height and 0 <= nc < width:
        return nr * width + nc
    return -1


def get_movement_cost(source_pos: int, cells: list[int], traffics: dict[int, int]) -> tuple[int, int]:
    """Tính chi phí di chuyển khi rời ô source_pos: (số_bước_tiêu_tốn, số_xăng_tiêu_tốn).

    Luật di chuyển PROCON 2026:
    - Hồ nước (Pond = 3): Không thể đi qua.
    - Đồng bằng (Plain = 0): 2 bước, 1 xăng.
    - Núi non (Mountain = 2): 3 bước, 2 xăng.
    - Đường giao thông (Road = 1):
        + status 0 (Thông thoáng - Free): 1 bước, 2 xăng.
        + status 1 (Đông xe - Busy):       2 bước, 2 xăng.
        + status 2 (Kẹt cứng - Jammed):    4 bước, 2 xăng.
    """
    if source_pos < 0 or source_pos >= len(cells):
        return 9999, 9999
    terrain = cells[source_pos]
    if terrain == 3:  # Hồ nước
        return 9999, 9999
    if terrain == 1:  # Đường bộ (ảnh hưởng bởi Traffic)
        status = traffics.get(source_pos, 0)
        steps = 1 if status == 0 else (2 if status == 1 else 4)
        return steps, 2
    if terrain == 0:  # Đồng bằng
        return 2, 1
    if terrain == 2:  # Núi non
        return 3, 2
    return 9999, 9999


# =====================================================================
# 🧠 KHÔNG GIAN THUẬT TOÁN CỦA BẠN (CUSTOM SOLVER)
# Hãy sửa đổi logic trong hàm này để đánh bại đối thủ của bạn!
# =====================================================================

def my_custom_solver(config: dict, day_info: dict) -> list[list[int]]:
    """HÀM THUẬT TOÁN GIẢI CỦA BẠN.

    Đầu vào:
    - config:
        + width, height: Kích thước lưới
        + cells: Mảng phẳng các ô bản đồ (0: plain, 1: road, 2: mountain, 3: pond)
        + spots: Danh sách các quán mì [{'pos': 31, 'brand': 0, 'stocks': 5}, ...]
        + daySteps: Số bước di chuyển cho phép trong từng ngày [55, 230, ...]
    - day_info:
        + day: Ngày hiện tại (0..9)
        + agents: Danh sách xe của bạn [{'pos': 433, 'fuel': 96, 'kind': 0}, ...]
        + others: Vị trí xe của bạn đối thủ [{'pos': 433, 'kind': 0}, ...]
        + traffics: Tình trạng tắc đường trên các ô [{'pos': 25, 'status': 0}, ...]
          (status 0: Thông thoáng, status 1: Bận/Busy x1/2 tốc độ, status 2: Kẹt/Jammed x1/4 tốc độ)
    Đầu ra:
    - actions: Danh sách kế hoạch di chuyển cho từng xe.
      Mỗi xe là một danh sách các số nguyên:
        + Hướng đi: 0..5 (tiêu hao số bước tương ứng địa hình/traffic)
        + Đứng chờ: -k (đứng yên chờ k bước)
      LƯU Ý QUAN TRỌNG: Tổng số bước của tất cả hành động của mỗi xe phải đúng bằng số bước ngày hôm nay!
    """
    width = config.get("width", 30)
    height = config.get("height", 30)

    # Flatten cells nếu đang ở dạng 2D
    raw_cells = config.get("cells") or (config.get("map") and config["map"].get("cells")) or []
    if raw_cells and isinstance(raw_cells[0], list):
        cells = [c for row in raw_cells for c in row]
    else:
        cells = list(raw_cells) or [0] * (width * height)

    day = day_info.get("day", 0)
    day_steps_list = config.get("daySteps", [55] * 10)
    steps_today = day_steps_list[day] if day < len(day_steps_list) else 55

    agents = day_info.get("agents", [])
    num_agents = len(agents) or 5

    # Đọc tình trạng traffic đường ngày hôm nay
    traffics_dict = {t["pos"]: t.get("status", 0) for t in day_info.get("traffics", []) if "pos" in t}

    # Đọc danh sách các trạm Udon
    spots_data = config.get("spots", [])
    spot_positions = set()
    for s in spots_data:
        if isinstance(s, dict):
            spot_positions.add(s.get("pos"))
        elif isinstance(s, (list, tuple)) and len(s) > 0:
            spot_positions.add(s[0])

    # Kế hoạch di chuyển cho từng xe của bạn
    plans = []

    for agent_idx, agent in enumerate(agents):
        pos = agent.get("pos", 0)
        fuel = agent.get("fuel", 100)
        kind = agent.get("kind", 0)  # 0: Patrol (ăn mì), 1: Refueler (tiếp xăng)

        # Thuật toán mẫu: Dijkstra tìm đường đến quán mì gần nhất tránh kẹt xe và hồ nước
        # Ưu tiên các quán mì khác nhau cho các xe khác nhau
        assigned_targets = set(list(spot_positions)[agent_idx % max(1, len(spot_positions)):])
        if not assigned_targets:
            assigned_targets = spot_positions

        queue = [(0, pos, fuel, [])]  # (steps_used, current_pos, current_fuel, path)
        visited = {}
        best_path = []

        while queue:
            steps_used, curr_pos, curr_fuel, path = heapq.heappop(queue)

            if curr_pos in assigned_targets and curr_pos != pos:
                best_path = path
                break

            state_key = (curr_pos, curr_fuel)
            if state_key in visited and visited[state_key] <= steps_used:
                continue
            visited[state_key] = steps_used

            step_cost, fuel_cost = get_movement_cost(curr_pos, cells, traffics_dict)
            if step_cost > 100 or steps_used + step_cost > steps_today or curr_fuel < fuel_cost:
                continue

            for d in range(6):
                nxt = get_hex_neighbor(curr_pos, d, width, height)
                if nxt < 0 or cells[nxt] == 3:  # Tránh hồ nước và ra ngoài biên
                    continue
                nxt_fuel = curr_fuel - (0 if kind == 1 else fuel_cost)
                heapq.heappush(queue, (steps_used + step_cost, nxt, nxt_fuel, path + [(d, step_cost)]))

        # Đóng gói hành động và bù đúng số bước còn lại
        car_actions = []
        total_steps_taken = 0
        for d, cost in best_path:
            car_actions.append(d)
            total_steps_taken += cost

        # Đứng chờ nốt số bước còn lại để khớp đúng chuẩn số bước ngày hôm nay
        remaining_wait = steps_today - total_steps_taken
        if remaining_wait > 0:
            car_actions.append(-remaining_wait)
        elif remaining_wait < 0:
            # Fallback nếu vượt quá số bước
            car_actions = [-steps_today]

        plans.append(car_actions)

    return plans


# =====================================================================
# 🌐 GIAO TIẾP VỚI MÁY CHỦ THI ĐẤU (REST API CLIENT)
# =====================================================================

REPO_ROOT = Path(__file__).resolve().parent
PRODUCT_ROOT = REPO_ROOT.parent  # thư mục product: client/, solution/, token.txt, url.txt


def compile_cpp_solver(cpp_path: Path) -> Path:
    """Tự động biên dịch file mã nguồn C++ sang file thực thi nếu chưa có hoặc file nguồn bị thay đổi."""
    out_dir = cpp_path.parent / "bin"
    if not out_dir.exists():
        out_dir = cpp_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    is_win = (sys.platform == "win32")
    bin_name = f"{cpp_path.stem}.exe" if is_win else cpp_path.stem
    out_bin = out_dir / bin_name

    # Kiểm tra xem có cần biên dịch lại không (nếu binary chưa có hoặc cũ hơn source code)
    need_build = (not out_bin.is_file()) or (out_bin.stat().st_mtime < cpp_path.stat().st_mtime)
    if need_build:
        print(f"🔨 Phát hiện mã nguồn C++ '{cpp_path.name}'. Đang tự động biên dịch bằng g++ -O2...")
        cmd = [
            "g++", "-O2", "-std=c++17", "-pthread",
            f"-DSOLVER_NAME=\"{cpp_path.stem}\"",
            "-DDEFAULT_CLUSTER=1",
            "-DDEFAULT_STRATEGY=-1",
            str(cpp_path),
            "-o", str(out_bin),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"Lỗi biên dịch {cpp_path}:\n{res.stderr}")
        try:
            out_bin.chmod(0o755)
        except Exception:
            pass
        print(f"✓ Biên dịch thành công ➔ File thực thi: {out_bin}")
    else:
        try:
            out_bin.chmod(0o755)
        except Exception:
            pass

    return out_bin


def find_executable(name: str) -> Path | None:
    """Tìm kiếm file thực thi (Linux ELF binary hoặc Windows .exe) linh hoạt trên nhiều thư mục."""
    is_win = (sys.platform == "win32")
    clean_name = name.strip()

    # Danh sách các biến thể tên (xử lý chéo Linux / Windows)
    variants = []
    # Nếu trên Linux mà gõ đuôi .exe -> thử bỏ .exe trước
    if not is_win and clean_name.lower().endswith(".exe"):
        variants.append(clean_name[:-4])
    # Nếu trên Windows mà thiếu .exe -> thử thêm .exe trước
    if is_win and not clean_name.lower().endswith(".exe"):
        variants.append(f"{clean_name}.exe")

    variants.append(clean_name)
    if clean_name.lower().endswith(".exe"):
        variants.append(clean_name[:-4])
    else:
        variants.append(f"{clean_name}.exe")

    search_dirs = [
        Path.cwd(),
        REPO_ROOT,
        REPO_ROOT / "solution" / "bin",
        REPO_ROOT / "solver",
        REPO_ROOT / "solution",
        REPO_ROOT / "codexsolution",
    ]

    for v in variants:
        v_path = Path(v)
        if v_path.is_file() and v_path.suffix.lower() not in (".cpp", ".cc", ".cxx"):
            return v_path.resolve()
        for d in search_dirs:
            cand = d / v
            if cand.is_file() and cand.suffix.lower() not in (".cpp", ".cc", ".cxx"):
                return cand.resolve()

    return None


def resolve_solver(solver_name: str | None, solver_cmd: str | None, time_sec: float) -> tuple[str | None, str]:
    """Phân giải tên hoặc đường dẫn solver thành câu lệnh thực thi và nhãn hiển thị.
    Hỗ trợ linh hoạt cả Linux (binary ELF) và Windows (.exe), cũng như tự động biên dịch .cpp.
    """
    if solver_cmd:
        return solver_cmd, f"Lệnh tùy biến: '{solver_cmd}'"

    if not solver_name or solver_name.strip().lower() in ("custom", "python", "dijkstra", "sample"):
        return None, "🐍 Python Dijkstra Mẫu (my_custom_solver)"

    s_clean = solver_name.strip()
    s_lower = s_clean.lower()

    # 0. alpha: solver chính (SA + rollout 2 ngày, chọn số xe xăng bằng mô phỏng), dùng hết luồng CPU
    if s_lower in ("alpha", "alpha_adapter", "alpha_adapter.py", "auto", "best"):
        ad = REPO_ROOT / "solver" / "alpha_adapter.py"
        return (f'"{sys.executable}" "{ad}" --time {time_sec}',
                f"🅰️ alpha (SA + rollout, state riêng mỗi trận, dùng hết luồng CPU) [Thời gian: {time_sec}s/ngày]")

    # 0a. hexteam: điều phối đa xe xăng, phân cụm Rk song song, tự động thích nghi map
    if s_lower in ("hexteam", "hexteam.py", "team"):
        ht = REPO_ROOT / "solver" / "hexteam.py"
        return (f'"{sys.executable}" "{ht}" --time {time_sec}',
                f"🛡️ hexteam (Đa xe xăng, phân cụm Rk song song) [Thời gian: {time_sec}s/ngày]")

    # 0b. hexgen_par: chạy song song nhiều hexgen, mặc định dùng hết luồng CPU của máy (--k auto)
    if s_lower in ("hexgen_par", "hexgen_par.py", "par"):
        par = REPO_ROOT / "solver" / "hexgen_par.py"
        return (f'"{sys.executable}" "{par}" --time {time_sec}',
                f"🚀 hexgen_par (song song, dùng hết luồng CPU) [Thời gian: {time_sec}s/ngày]")

    # 1. Tìm file thực thi nhị phân (Linux binary hoặc Windows .exe)
    found_bin = find_executable(s_clean)
    if found_bin:
        try:
            found_bin.chmod(0o755)
        except Exception:
            pass
        if found_bin.suffix.lower() == ".py":
            return (f'"{sys.executable}" "{found_bin.resolve()}" --time {time_sec}',
                    f"🐍 Python Solver ({found_bin.name}) [Thời gian: {time_sec}s/ngày]")
        if found_bin.suffix.lower() == ".sh":
            return (f'bash "{found_bin.resolve()}" --time {time_sec}',
                    f"🐚 Shell Solver ({found_bin.name}) [Thời gian: {time_sec}s/ngày]")
        if found_bin.suffix.lower() == ".exe" and sys.platform != "win32":
            wine = shutil.which("wine") or shutil.which("wine64")
            if wine:
                return (f'{shlex.quote(wine)} {shlex.quote(str(found_bin.resolve()))} --time {time_sec}',
                        f"🪟 Windows Solver qua Wine ({found_bin.name}) [Thời gian: {time_sec}s/ngày]")
        if found_bin.suffix.lower() in (".cmd", ".bat") and sys.platform != "win32":
            wine = shutil.which("wine") or shutil.which("wine64")
            if wine:
                win_path = "Z:" + str(found_bin.resolve()).replace("/", "\\")
                return (f'{shlex.quote(wine)} cmd /c "{win_path}" --time {time_sec}',
                        f"🪟 Windows Script qua Wine ({found_bin.name}) [Thời gian: {time_sec}s/ngày]")
        b_stem = found_bin.stem.lower()
        if b_stem.startswith("hexudon"):
            title = f"🍜 HEXUDON {'m2' if 'm2' in b_stem else 'x10'} ({found_bin.name})"
        elif "c8" in b_stem or b_stem == "hexmulti":
            title = f"👑 Claude C8 / Hexmulti ({found_bin.name})"
        elif "c5" in b_stem:
            title = f"🛡️ Claude C5 ({found_bin.name})"
        elif b_stem.startswith("c") and len(b_stem) >= 2 and b_stem[1].isdigit():
            title = f"🧠 Claude {b_stem[:2].upper()} ({found_bin.name})"
        elif b_stem.startswith("sol"):
            title = f"⚡ Codex ({found_bin.name})"
        else:
            title = f"📁 Executable Solver ({found_bin.name})"
        budget = "theo giờ mỗi ngày của map" if float(time_sec) >= 999 else f"{time_sec}s/ngày"
        return f"\"{found_bin.resolve()}\" --time {time_sec}", f"{title} [Thời gian: {budget}]"

    # 2. Kiểm tra nếu người dùng truyền file mã nguồn C++ (.cpp, .cc, .cxx)
    if s_lower.endswith((".cpp", ".cc", ".cxx")) or Path(s_clean).suffix in (".cpp", ".cc", ".cxx"):
        cpp_cand = Path(s_clean)
        if not cpp_cand.is_absolute():
            for d in [Path.cwd(), REPO_ROOT, REPO_ROOT / "solution", REPO_ROOT / "codexsolution"]:
                if (d / s_clean).is_file():
                    cpp_cand = d / s_clean
                    break
        if cpp_cand.is_file():
            try:
                bin_path = compile_cpp_solver(cpp_cand)
                return f"\"{bin_path.resolve()}\" --time {time_sec}", f"⚡ C++ Tự Động Biên Dịch ({cpp_cand.name}) [{time_sec}s/ngày]"
            except Exception as ex:
                print(f"⚠️ {ex}")

    # 3. Kiểm tra xem có file source .cpp trùng tên không để tự động compile
    for d in [Path.cwd(), REPO_ROOT, REPO_ROOT / "solution", REPO_ROOT / "codexsolution"]:
        for ext in (".cpp", ".cc", ".cxx"):
            cand_src = d / f"{Path(s_clean).stem}{ext}"
            if cand_src.is_file():
                try:
                    bin_path = compile_cpp_solver(cand_src)
                    return f"\"{bin_path.resolve()}\" --time {time_sec}", f"⚡ C++ Tự Động Biên Dịch ({cand_src.name}) [{time_sec}s/ngày]"
                except Exception as ex:
                    print(f"⚠️ {ex}")
                break

    # 4. Danh mục các alias của Claude
    claude_aliases = {
        "c1": "c1_free_chase",
        "c2": "c2_free_rdv",
        "c3": "c3_free_escort",
        "c4": "c4_free_auto",
        "c5": "c5_cluster_chase",
        "c6": "c6_cluster_rdv",
        "c7": "c7_cluster_escort",
        "c8": "hexudon_m2",
        "claude": "hexudon_m2",
        "claude_c8": "hexudon_m2",
        "claude_c5": "c5_cluster_chase",
        "hexmulti": "hexmulti",
    }
    for k, v in claude_aliases.items():
        if s_lower in (k, v):
            bin_cand = REPO_ROOT / "solution" / "bin" / v
            bin_exe = REPO_ROOT / "solution" / "bin" / f"{v}.exe"
            target_bin = bin_cand if bin_cand.is_file() else (bin_exe if bin_exe.is_file() else None)
            if not target_bin and v == "hexmulti":
                cpp_src = REPO_ROOT / "solution" / "hexmulti.cpp"
                if cpp_src.is_file():
                    target_bin = compile_cpp_solver(cpp_src)
            if target_bin:
                try:
                    target_bin.chmod(0o755)
                except Exception:
                    pass
                title_tag = "👑 Claude C8 (Vô địch Worlds)" if "c8" in v else ("🛡️ Claude C5 (Siêu ổn định)" if "c5" in v else f"Claude ({v})")
                return f"\"{target_bin.resolve()}\" --time {time_sec}", f"🧠 {title_tag} [Thời gian: {time_sec}s/ngày]"

    # 5. Danh mục các alias của Codex
    codex_aliases = {
        "sol0": "sol0.sh",
        "sol1": "sol1.sh",
        "sol2": "sol2.sh",
        "sol3": "sol3.sh",
        "sol4": "sol4.sh",
        "sol5": "sol5.sh",
        "sol6": "sol6.sh",
        "sol7": "sol7.sh",
        "sol8": "sol8.sh",
        "codex": "sol8.sh",
        "codex_sol8": "sol8.sh",
        "codex_sol2": "sol2.sh",
    }
    for k, v in codex_aliases.items():
        if s_lower in (k, v):
            sh_path = REPO_ROOT / "codexsolution" / v
            if sh_path.is_file():
                try:
                    sh_path.chmod(0o755)
                except Exception:
                    pass
                return f"\"{sh_path.resolve()}\" --time {time_sec}", f"⚡ Codex ({v}) [Thời gian: {time_sec}s/ngày]"

    # 6. Fallback cuối cùng
    return f"{s_clean} --time {time_sec}", f"⚙️ {s_clean} [Thời gian: {time_sec}s/ngày]"


# =====================================================================
# 🔌 HTTP TRANSPORT: keep-alive + TCP_NODELAY (26/11)
# =====================================================================
# urllib opens a new TCP connection for every request, so each poll and plan submission paid one extra RTT for the
# handshake (~28 ms over Tailscale). Each thread now keeps one persistent connection per host, with TCP_NODELAY so a
# request body never waits behind its headers for a delayed ACK. A server that closes connections (HTTP/1.0,
# "Connection: close") still works: the connection is simply reopened. HEXUDON_HTTP_KEEPALIVE=0 restores urllib.
HTTP_KEEPALIVE = os.environ.get("HEXUDON_HTTP_KEEPALIVE", "1") == "1"
_HTTP_LOCAL = threading.local()
_RETRYABLE_STALE = (http.client.RemoteDisconnected, http.client.BadStatusLine, BrokenPipeError,
                    ConnectionResetError, ConnectionAbortedError)


def _uses_env_proxy(parsed) -> bool:
    try:
        proxies = urllib.request.getproxies()
        return bool(proxies.get(parsed.scheme)) and not urllib.request.proxy_bypass(parsed.hostname or "")
    except Exception:  # noqa: BLE001
        return False


def _socket_is_stale(sock) -> bool:
    """An idle keep-alive socket that is readable has been closed (EOF) or broken by the server."""
    try:
        readable, _, _ = select.select([sock], [], [], 0)
        return bool(readable)
    except (OSError, ValueError):
        return True


def _http_connection(parsed, timeout: float) -> tuple[http.client.HTTPConnection, bool]:
    """This thread's connection to scheme://host:port; returns (connection, reused)."""
    conns = getattr(_HTTP_LOCAL, "conns", None)
    if conns is None:
        conns = _HTTP_LOCAL.conns = {}
    key = (parsed.scheme, parsed.hostname, parsed.port)
    conn = conns.get(key)
    if conn is not None and conn.sock is not None and _socket_is_stale(conn.sock):
        conn.close()
    if conn is None:
        cls = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
        conn = conns[key] = cls(parsed.hostname, parsed.port, timeout=timeout)
    conn.timeout = timeout
    reused = conn.sock is not None
    if reused:
        conn.sock.settimeout(timeout)
    else:
        conn.connect()
        try:
            conn.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except (OSError, AttributeError):
            pass
    return conn, reused


def http_warm(url: str, timeout: float = 1.5) -> None:
    """Open this thread's connection ahead of time so the first real request skips the handshake."""
    parsed = urllib.parse.urlsplit(url)
    if not HTTP_KEEPALIVE or parsed.scheme not in ("http", "https") or _uses_env_proxy(parsed):
        return
    try:
        _http_connection(parsed, timeout)
    except Exception:  # noqa: BLE001  the real request reports network problems
        pass


CLIENT_USER_AGENT = "hexudon-pvp-client/2026.12"
NO_ENDPOINT_HTTP = (404, 405)  # BTC (FastAPI) answers 404/405 for host-only endpoints such as /join and /live
WAIT_NEXT_ROUND = False  # --wait-next-round: a finished/pending BTC Mock question is waited for until its next round
PRACTICE_RESET = False  # --practice-reset: reset our own BTC practice game before playing it
BTC_MODE = False  # the official BTC site (FastAPI 404 shape); the local match server gives False. Only role posting differs.
# BTC submit route for each kind of match (OpenAPI of hexudon.hairbui76.id.vn, 07/12/2026).
SUBMIT_PATHS = {"normal": "/api/game/actions", "practice": "/api/game/practice/actions",
                "competitive": "/api/game/competitive/actions"}
SUBMIT_VIA_RE = re.compile(r"submit via (/game/[a-z_/-]+)")


def endpoint_missing(response: dict) -> bool:
    """The server has no such endpoint (self-host: "Endpoint not found"; BTC FastAPI: HTTP 404/405)."""
    return (response.get("http_status") in NO_ENDPOINT_HTTP
            or str(response.get("error", "")).strip().lower() in ("endpoint not found", "not found", "method not allowed"))


def fastapi_route_missing(response: dict) -> bool:
    """The official BTC server (FastAPI) has no such route: {"detail": "Not Found"} 404 or "Method Not Allowed" 405.
    The self-host answers 404 {"error": ...} also for a missing object (e.g. an unknown series), so that is no sign."""
    return response.get("detail") in ("Not Found", "Method Not Allowed")


def _urllib_exchange(url: str, method: str, body: bytes | None, headers: dict, timeout: float):
    headers = {"User-Agent": CLIENT_USER_AGENT, **headers}
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.headers, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


def safe_url(url: str) -> str:
    """Percent-encode the query (team names such as "IUH 1" contain spaces; http.client rejects a raw space)."""
    parts = urllib.parse.urlsplit(url)
    if not parts.query:
        return url
    query = urllib.parse.urlencode(urllib.parse.parse_qsl(parts.query, keep_blank_values=True))
    return urllib.parse.urlunsplit(parts._replace(query=query))


def http_exchange(url: str, method: str, body: bytes | None, headers: dict, timeout: float):
    """One HTTP request -> (status, response headers, raw body bytes). Network failures raise.

    A request on a reused connection that fails before a response arrives is retried once on a fresh connection
    (the server may have closed the idle connection); a duplicate plan or role choice is harmless on the server.
    """
    url = safe_url(url)
    parsed = urllib.parse.urlsplit(url)
    headers = {"User-Agent": CLIENT_USER_AGENT, **headers}
    if not HTTP_KEEPALIVE or parsed.scheme not in ("http", "https") or _uses_env_proxy(parsed):
        return _urllib_exchange(url, method, body, headers, timeout)
    target = parsed.path or "/"
    if parsed.query:
        target += "?" + parsed.query
    for attempt in range(2):
        conn, reused = _http_connection(parsed, timeout)
        try:
            conn.request(method, target, body=body, headers=headers)
            resp = conn.getresponse()
            raw = resp.read()
            if resp.will_close:
                conn.close()
            if 300 <= resp.status < 400 and resp.headers.get("Location"):
                return _urllib_exchange(url, method, body, headers, timeout)  # urllib follows redirects
            return resp.status, resp.headers, raw
        except _RETRYABLE_STALE:
            conn.close()
            if reused and attempt == 0:
                continue
            raise
        except BaseException:
            conn.close()
            raise
    raise ConnectionError("unreachable")


_RTT_HISTORY: list[float] = []
# P1 (25/11): a request that timed out or lost its connection is not a round trip; recording it set the RTT p95 to the
# timeout itself (15 s / 3 s / 1.5 s) and the margin to 0.15 + 2 x that (30.4 s at m85 ksk_v2 -> EMERGENCY_SAFE_WAIT).
# HEXUDON_RTT_LEGACY=1 restores the old behaviour (failed requests recorded, margin never capped).
RTT_LEGACY = os.environ.get("HEXUDON_RTT_LEGACY", "") == "1"
# x5b (B2): echo the solver's own solver_state of the submitted plan into the next day's payload, as the offline evaluators do
# (pvp_package_replay.py / maquy_replay.py: state = data.get('solver_state')). HEXUDON_CLIENT_SOLVER_STATE=0 restores the old payload.
CLIENT_SOLVER_STATE = os.environ.get("HEXUDON_CLIENT_SOLVER_STATE", "1") != "0"
STREAM_MARGIN_FLOOR = 1.0   # with stream-submit the margin is at most max(floor, share x solve_left): the streamed plans are
STREAM_MARGIN_SHARE = 0.25  # already on the server, so a large margin only costs solving time


def record_rtt(rtt_sec: float, ok: bool = True) -> None:
    if not ok and not RTT_LEGACY:
        return
    if 0.001 <= rtt_sec <= 30.0:
        _RTT_HISTORY.append(rtt_sec)
        if len(_RTT_HISTORY) > 50:
            _RTT_HISTORY.pop(0)


def get_rtt_p95() -> float:
    if not _RTT_HISTORY:
        return 0.15
    sorted_rtt = sorted(_RTT_HISTORY)
    idx = int(math.ceil(0.95 * len(sorted_rtt))) - 1
    return sorted_rtt[max(0, idx)]


def submission_margin(rtt_p95: float, solve_left: float, streaming: bool) -> float:
    """Seconds kept free before the day deadline for the final submission (0.15 + 2 x RTT p95). With stream-submit the
    improving plans are already on the server, so the margin is capped at max(STREAM_MARGIN_FLOOR, STREAM_MARGIN_SHARE x
    solve_left): a slow network costs at most a quarter of the solving time and never the whole day (P1)."""
    m = 0.15 + max(0.05, 2.0 * rtt_p95)
    if streaming and not RTT_LEGACY:
        m = min(m, max(STREAM_MARGIN_FLOOR, STREAM_MARGIN_SHARE * max(0.0, solve_left)))
    return m


_DIAGNOSTIC_LOG = None
_DIAGNOSTIC_LOCK = threading.Lock()


def _redact_diagnostics(value):
    if isinstance(value, dict):
        return {key: "[REDACTED]" if any(secret in str(key).lower()
                for secret in ("token", "password", "authorization", "cookie", "api_key"))
                else _redact_diagnostics(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_redact_diagnostics(item) for item in value]
    return value


def diagnostic_event(event: str, **fields) -> None:
    """Persist each event immediately, including calls from solver threads."""
    with _DIAGNOSTIC_LOCK:
        if _DIAGNOSTIC_LOG is None:
            return
        try:
            _DIAGNOSTIC_LOG.write(json.dumps(_redact_diagnostics({
                "time_epoch": time.time(), "event": event, **fields}), ensure_ascii=False) + "\n")
            _DIAGNOSTIC_LOG.flush()
        except (OSError, ValueError, TypeError) as exc:
            print(f"Không ghi được diagnostic log: {exc}", file=sys.__stderr__)


class TeeLogger:
    """Send terminal output to the same diagnostic file as API events."""
    def __init__(self, output, stream_name):
        self.output = output
        self.stream_name = stream_name

    def write(self, data: str) -> int:
        self.output.write(data)
        self.output.flush()
        diagnostic_event("CONSOLE", stream=self.stream_name, text=data)
        return len(data)

    def flush(self) -> None:
        self.output.flush()


@contextmanager
def client_log_session(contest_id: str, team_id: str):
    """Keep one local file open across room polling, days and every map."""
    global _DIAGNOSTIC_LOG
    if _DIAGNOSTIC_LOG is not None:
        yield
        return
    root = Path(os.environ.get("HEXUDON_CLIENT_LOG_DIR", str(REPO_ROOT / "reports/client_logs")))
    root.mkdir(parents=True, exist_ok=True)
    safe_id = re.sub(r"[^a-zA-Z0-9_.-]", "_", contest_id).strip(".") or "contest"
    stamp = datetime.now().astimezone().strftime("%Y%m%d_%H%M%S_%f%z")
    safe_team = re.sub(r"[^a-zA-Z0-9_.-]", "_", str(team_id or "team"))
    path = root / f"{safe_id}_{safe_team}_{stamp}_{os.getpid()}.log"  # two teams may start in the same instant
    stream = path.open("x", encoding="utf-8")
    old_stdout, old_stderr = sys.stdout, sys.stderr
    _DIAGNOSTIC_LOG = stream
    sys.stdout = TeeLogger(old_stdout, "stdout")
    sys.stderr = TeeLogger(old_stderr, "stderr")
    try:
        diagnostic_event("SESSION_START", contest_id=contest_id, team_id=team_id)
        print(f"📋 File log để gửi khi cần debug: {path.resolve()}")
        yield path
    except (KeyboardInterrupt, SystemExit) as ex:
        diagnostic_event("SESSION_STOPPED", reason=type(ex).__name__)
        if isinstance(ex, KeyboardInterrupt):
            print("\n⏹  Dừng theo Ctrl+C.", flush=True)
            raise SystemExit(130)
        raise
    except BaseException:
        diagnostic_event("SESSION_ERROR", traceback=traceback.format_exc())
        traceback.print_exc()
        raise
    finally:
        print(f"📋 Log cuộc thi đã lưu tại: {path.resolve()}")
        diagnostic_event("SESSION_END", contest_id=contest_id, team_id=team_id)
        sys.stdout, sys.stderr = old_stdout, old_stderr
        with _DIAGNOSTIC_LOCK:
            _DIAGNOSTIC_LOG = None
            stream.close()


def api_request(url: str, method: str = "GET", data: dict | None = None, token: str | None = None,
                timeout_sec: float = 15.0) -> dict:
    request_id = uuid.uuid4().hex
    parsed = urllib.parse.urlsplit(url)
    query = {k: v for k, v in urllib.parse.parse_qs(parsed.query).items()
             if k in ("game_id", "team_id", "game", "day", "id", "tournament_id")}
    diagnostic_event("HTTP_REQUEST", request_id=request_id, method=method,
                     path=parsed.path, query=query, payload=data)
    started = time.monotonic()
    result = _api_request_inner(url, method, data, token, timeout_sec, request_id)
    diagnostic_event("HTTP_RESPONSE", request_id=request_id,
                     elapsed_sec=time.monotonic() - started, response=result)
    return result


# BTC giới hạn ~5 lần ĐỌC mỗi giây cho mỗi đội (429 "retry in 1s"), tính chung mọi chương trình dùng cùng token
# (client, ./xem, ./kiemtra). Trên BTC client giãn các GET >= READ_GAP giây và chờ đúng số giây BTC yêu cầu khi bị 429.
# BTC (09/12) còn giới hạn ~2 lần GHI (POST: gửi vai trò, nộp bài) mỗi giây: mọi POST cách nhau >= WRITE_GAP giây.
READ_GAP = 0.0
WRITE_GAP = 0.0
_WRITE_LOCK = threading.Lock()
_NEXT_WRITE = [0.0]
_READ_LOCK = threading.Lock()
_NEXT_READ = [0.0]
_RETRY_RE = re.compile(r"retry in (\d+(?:\.\d+)?)\s*s", re.I)


def _pace_read() -> None:
    if READ_GAP <= 0 and _NEXT_READ[0] <= time.monotonic():
        return
    with _READ_LOCK:
        wait = _NEXT_READ[0] - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _NEXT_READ[0] = time.monotonic() + READ_GAP


def _pace_write(latest_mono: float | None = None) -> bool:
    """Giữ một lượt POST (cách lượt trước >= WRITE_GAP) rồi chờ tới lượt. False = lượt rơi sau latest_mono: bỏ, không gửi."""
    with _WRITE_LOCK:
        now = time.monotonic()
        start = max(now, _NEXT_WRITE[0])
        if latest_mono is not None and start > latest_mono:
            return False
        _NEXT_WRITE[0] = start + WRITE_GAP
    if start > now:
        time.sleep(start - now)
    return True


def _note_rate_limit(raw: str, headers=None, write: bool = False) -> None:
    secs = None
    try:  # BTC: chờ đúng header Retry-After (giây); không có thì đọc "retry in Ns" trong thân, mặc định 1 s
        ra = headers.get("Retry-After") if headers is not None else None
        secs = min(30.0, max(0.0, float(ra))) if ra not in (None, "") else None
    except (TypeError, ValueError, AttributeError):
        secs = None
    if secs is None:
        found = _RETRY_RE.search(raw or "")
        secs = float(found.group(1)) if found else 1.0
    if write:
        with _WRITE_LOCK:
            _NEXT_WRITE[0] = max(_NEXT_WRITE[0], time.monotonic() + secs)
    else:
        with _READ_LOCK:
            _NEXT_READ[0] = max(_NEXT_READ[0], time.monotonic() + secs)
    diagnostic_event("RATE_LIMITED", retry_in=secs, write=write)


# Token hết hạn giữa trận (BTC: token sống ~48 h): server trả 401. Client đọc lại file token; dán token mới vào
# token.txt là client dùng ngay, không phải tắt. Trong lúc chưa có token mới, client báo to và tiếp tục chờ/thử lại.
TOKEN_FILE: list = [None]
TOKEN_NOW: list = [None]
_TOKEN_WARNED = [0.0]


def _on_auth_rejected(code: int, raw: str) -> None:
    path = TOKEN_FILE[0]
    if path:
        try:
            fresh = Path(path).read_text().strip()
            if fresh.lower().startswith("bearer "):
                fresh = fresh[7:].strip()
        except OSError:
            fresh = ""
        if fresh and fresh != TOKEN_NOW[0]:
            TOKEN_NOW[0] = fresh
            print(f"\n🔑 Đã đọc token mới từ {path}; thử lại ngay.", flush=True)
            diagnostic_event("TOKEN_RELOADED", path=path)
            return
    if time.monotonic() - _TOKEN_WARNED[0] > 5:
        _TOKEN_WARNED[0] = time.monotonic()
        where = f"dán token mới vào {path} (client tự đọc lại, KHÔNG cần tắt)" if path else "chạy lại với token mới"
        print(f"\n❌❌ SERVER TỪ CHỐI TOKEN ({code}: {raw[:80]}). Token hết hạn hoặc sai: {where}.", flush=True)
        diagnostic_event("TOKEN_REJECTED", http_status=code)


def _api_request_inner(url, method, data, token, timeout_sec, request_id):
    # This is only a per-request network timeout, not the in-game agent selection limit.
    headers = {"Content-Type": "application/json", "X-Request-ID": request_id}
    if token and TOKEN_NOW[0]:
        token = TOKEN_NOW[0]
    if token:
        headers["Authorization"] = f"Bearer {token}"

    body = json.dumps(data, separators=(",", ":")).encode("utf-8") if data is not None else None

    if method == "GET":
        _pace_read()
    else:
        _pace_write()
    t_start = time.monotonic()
    try:
        code, resp_headers, raw_bytes = http_exchange(url, method, body, headers, timeout_sec)
    except Exception as ex:
        record_rtt(time.monotonic() - t_start, ok=False)  # timeout / connection error: not a round trip (P1)
        return {"error": str(ex)}
    record_rtt(time.monotonic() - t_start)
    diagnostic_event("HTTP_STATUS", request_id=request_id, http_status=code,
                     server_request_id=resp_headers.get("X-Request-ID") if resp_headers else None)
    raw = raw_bytes.decode("utf-8", "replace")
    if code == 429:
        _note_rate_limit(raw, resp_headers, write=method != "GET")
    if code in (401, 403) and "1010" not in raw:
        _on_auth_rejected(code, raw)
    if code is not None and code < 400:
        try:
            return json.loads(raw)
        except Exception as ex:  # noqa: BLE001
            return {"error": str(ex)}
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict) and "error" not in parsed:
            detail = parsed.get("detail")
            if isinstance(detail, list) and detail:
                parsed["error"] = detail[0].get("msg", str(detail[0]))
            elif isinstance(detail, str):
                parsed["error"] = detail
            else:
                parsed["error"] = f"HTTP {code}"
        if isinstance(parsed, dict):
            parsed["http_status"] = code
        return parsed
    except Exception:
        return {"error": f"HTTP {code}: {raw}"}


def poll_state_safe(url: str, token: str | None = None, timeout_sec: float = 3.0) -> dict:
    """Safe state polling with short timeout to prevent network lockup."""
    return api_request(url, method="GET", token=token, timeout_sec=timeout_sec)


def body_of(response: dict) -> dict:
    return response.get("data") if isinstance(response.get("data"), dict) else response


def transient_error(response: dict) -> bool:
    """A failure worth repeating: no reply at all (network, timeout), a server error, or "too many requests"."""
    if not response.get("error") and not response.get("detail"):
        return False
    code = response.get("http_status")
    return code is None or code >= 500 or code in (401, 403, 429)  # 401/403: chờ token mới (xem _on_auth_rejected)


def match_running(day_data: dict) -> bool:
    """True only for a day response of a match in play (the selection phase sends no car list)."""
    return (isinstance(day_data.get("agents"), list) and bool(day_data["agents"])
            and all(isinstance(a, dict) and "kind" in a and "pos" in a for a in day_data["agents"])
            and isinstance(day_data.get("day"), int) and day_data["day"] >= 0)


def fetch_day(url: str, token: str | None, total_days: int, give_up_sec: float):
    """GET the day until the reply can be used: a car list, or an end of the match. A failed or incomplete reply is
    repeated at once and never reaches the solver. Returns (request epoch, response, data), or None after give_up_sec."""
    started, tries = time.monotonic(), 0
    while True:
        sent = time.time()
        response = api_request(url, method="GET", token=token, timeout_sec=1.5 if tries < 3 else 5.0)
        data = body_of(response)
        status = data.get("status")
        day = data.get("day")
        if (match_running(data) or status in ("finished", "interrupted", "deleted")
                or (isinstance(day, int) and day >= total_days)):
            return sent, response, data
        tries += 1
        if tries <= 3 or tries % 25 == 0:
            client_event("DAY_FETCH_RETRY", tries=tries, status=status, error=response.get("error"))
        if time.monotonic() - started > give_up_sec:
            return None
        time.sleep(0.1)


def can_retry_submission(payload: dict, state: dict) -> bool:
    """Retry an unchanged request only within the same live contest context.

    A later day or submitted_today cannot prove this particular plan arrived.
    """
    return (state.get("day") == payload.get("day")
            and state.get("game_id", payload.get("game_id")) == payload.get("game_id")
            and ("generation" not in payload or state.get("generation") == payload["generation"])
            and isinstance(state.get("day_deadline_in"), (int, float))
            and state["day_deadline_in"] > .3)


STREAM_SUBMIT = True  # --no-stream-submit turns it off (main()); never used in practice matches


class StreamSubmitter:
    """Submit improving plans in the background while the solver runs; the newest plan always wins.

    The real competition server keeps the LAST valid submission of the day (user, 21/11), so a valid plan is on the
    server as early as possible and every improvement replaces it. Posting happens on this thread so a slow request
    never blocks reading the solver's stdout. Nothing is posted after deadline_epoch - stop_margin; the caller's
    final submission (always after close()) stays the last one.
    """

    def __init__(self, url: str, base_payload: dict, token, deadline_epoch: float, stop_margin: float = 0.25, *, deadline_mono: float | None = None):
        self.url, self.base, self.token = url, base_payload, token
        self.deadline = deadline_mono if deadline_mono is not None else time.monotonic() + max(0., deadline_epoch - time.time())
        self.stop_margin = stop_margin
        self.cv = threading.Condition()
        self.pending = None
        self.closed = False
        self.last_sent = None
        self.last_resp = None
        self.sent = 0
        self.pending_mono = None
        self.pending_meta = None
        self.last_meta = None
        self.th = threading.Thread(target=self._run, daemon=True)
        self.th.start()

    def offer(self, actions, meta=None) -> None:
        with self.cv:
            self.pending = actions
            self.pending_meta = meta
            self.pending_mono = time.monotonic()
            self.cv.notify()

    def _run(self) -> None:
        http_warm(self.url)  # the connection is open before the solver's first plan arrives
        while True:
            with self.cv:
                while self.pending is None and not self.closed:
                    self.cv.wait(0.1)
                if self.pending is None and self.closed:
                    return
                acts, self.pending = self.pending, None
                offered, meta = self.pending_mono, self.pending_meta
            if acts == self.last_sent:
                continue
            left = self.deadline - self.stop_margin - time.monotonic()
            if left <= 0:
                continue  # too late: the final submission takes over
            # BTC ~2 POST/s: chờ lượt ghi; lượt rơi quá sát hạn thì bỏ để chừa lượt cho bài nộp cuối
            if not _pace_write(self.deadline - self.stop_margin - WRITE_GAP - 0.1):
                continue
            with self.cv:  # trong lúc chờ lượt có kế hoạch mới hơn: gửi cái mới nhất
                if self.pending is not None:
                    acts, self.pending = self.pending, None
                    offered, meta = self.pending_mono, self.pending_meta
            if acts == self.last_sent:
                continue
            left = self.deadline - self.stop_margin - time.monotonic()
            if left <= 0:
                continue
            t_send = time.monotonic()
            code, resp = self._post(acts, min(1.5, max(0.3, left)))
            t_done = time.monotonic()
            data = resp.get("data") if isinstance(resp.get("data"), dict) else resp
            # accepted = HTTP 2xx (as hexudon-api/room/send.py) and no REJECTED status in the body (local server)
            ok = code is not None and 200 <= code < 300 and not (isinstance(data, dict) and data.get("status") in ("REJECTED", "ERROR"))
            if ok:
                self.last_sent, self.last_resp, self.last_meta = acts, resp, meta
                self.sent += 1
                with PRINT_LOCK:
                    print(f"\r\033[K    ↑ nộp {self.sent:>2}  {tc_text(meta)}  {src_text(meta)}", flush=True)
            else:
                print(f"\r\033[K    ✗ nộp lỗi (HTTP {code}): {(data or {}).get('error') or resp.get('error') or ''}"[:120], flush=True)
            client_event("STREAM_SUBMIT_RESULT", game=self.base.get("game_id"), team=self.base.get("team_id"),
                         day=self.base.get("day"), n=self.sent,
                         http=code, status=resp.get("submission_status") or (data or {}).get("status"),
                         valid=(data or {}).get("valid"), replaced=(data or {}).get("replaced_previous"),
                         error=(data or {}).get("error") or resp.get("error"),
                         queue_ms=round((t_send - offered) * 1000, 2) if offered is not None else None,
                         post_ms=round((t_done - t_send) * 1000, 2))

    def _post(self, acts, timeout: float):
        """POST one plan; returns (HTTP status or None if unknown, parsed body)."""
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {TOKEN_NOW[0] or self.token}"
        body = json.dumps({**self.base, "actions": acts}, separators=(",", ":")).encode("utf-8")
        t0 = time.monotonic()
        try:
            code, resp_headers, raw_bytes = http_exchange(self.url, "POST", body, headers, timeout)
            raw = raw_bytes.decode("utf-8", "replace")
            if code == 429:
                _note_rate_limit(raw, resp_headers, write=True)
        except Exception as ex:  # noqa: BLE001  network: unknown whether the server got it
            record_rtt(time.monotonic() - t0, ok=False)  # not a round trip (P1)
            return None, {"error": str(ex)}
        record_rtt(time.monotonic() - t0)
        try:
            body = json.loads(raw)
        except Exception:  # noqa: BLE001
            body = {"raw": raw[:200]}
        return code, body if isinstance(body, dict) else {"data": body}

    def close(self, timeout: float = 2.0):
        """Stop accepting plans, wait for an in-flight post; returns (last plan accepted by the server, response)."""
        with self.cv:
            self.closed = True
            self.cv.notify()
        self.th.join(timeout)
        return self.last_sent, self.last_resp


class TypeStreamSubmitter:
    """Collect solver role updates locally and submit the final choice at the end of the window.

    A provisional choice is sent early (send_now) only where the server keeps the last one: a normal BTC match
    (Mock Q18 07/12: three posts, last one kept). On a BTC practice game and on the self-host the first post starts
    day zero, so there only the final choice is sent.
    """
    def __init__(self, url, game_id, team_id, token, initial_types, interval_sec=.1, generation=None):
        self.url, self.game_id, self.team_id, self.token = url, game_id, team_id, token
        self.generation = generation
        self.current_types = list(initial_types)
        self.last_confirmed_types = None
        self.sent_count = 0

    def update_types(self, new_types):
        if (len(new_types) == len(self.current_types)
                and all(type(value) is int and value in (0, 1) for value in new_types)):
            self.current_types = list(new_types)

    def _post(self, types: list, timeout_sec: float = 1.5):
        payload = {"game_id": self.game_id, "team_id": self.team_id, "types": list(types)}
        if self.generation is not None:
            payload["generation"] = self.generation
        result = api_request(self.url, method="POST", data=payload, token=self.token, timeout_sec=timeout_sec)
        ok = not result.get("error") and not result.get("detail") and result.get("ok") is not False
        if ok:
            self.last_confirmed_types = list(types)
            self.sent_count += 1
        client_event("TYPES_POST", types=list(types), ok=ok, error=result.get("error"))
        return ok, result

    def send_now(self) -> bool:
        """Send the current (provisional) choice now; only where the server keeps the last choice."""
        return self._post(self.current_types)[0]

    def stop(self, deadline_mono: float | None = None):
        """Send the final choice; returns the roles the server holds (the last confirmed post)."""
        final = list(self.current_types)
        if final == self.last_confirmed_types:
            return final  # the early post already holds this choice
        while True:
            ok, result = self._post(final)
            if ok:
                break
            if not transient_error(result) or deadline_mono is None or time.monotonic() >= deadline_mono:
                if self.last_confirmed_types is not None:
                    print(f"  ⚠️ Lựa chọn cuối {final} không được nhận ({result.get('error')}); "
                          f"server giữ lựa chọn đã gửi trước {self.last_confirmed_types}.")
                break
            client_event("TYPES_RETRY", error=result.get("error"))
            time.sleep(0.2)
        return list(self.last_confirmed_types or final)


def poll_clock(server, game_id, team_id, token):
    response = api_request(f"{server}/api/game/state?game_id={game_id}&team_id={team_id}", token=token, timeout_sec=1.5)
    return response.get("data") if isinstance(response.get("data"), dict) else response


def detect_match_kind(server, game_id, token, cfg: dict) -> str:
    """normal / practice / competitive. BTC: /board has is_practice (it may be 409 before play starts, then a practice
    game is recognised by players == 1 in /config); a competitive practice match answers /competitive/state."""
    board = api_request(f"{server}/api/game/board?game_id={game_id}", token=token, timeout_sec=3.0)
    practice = board.get("is_practice") if isinstance(board.get("is_practice"), bool) else cfg.get("is_practice")
    if not isinstance(practice, bool):
        practice = BTC_MODE and cfg.get("players") == 1
    if not practice:
        return "normal"
    comp = api_request(f"{server}/api/game/competitive/state?game_id={game_id}", token=token, timeout_sec=3.0)
    return "competitive" if not comp.get("error") else "practice"


def submit_redirect(response: dict) -> str | None:
    """BTC refuses a plan sent to the wrong route with e.g. 409 "practice game: submit via /game/practice/actions"."""
    found = SUBMIT_VIA_RE.search(str(response.get("error") or response.get("detail") or ""))
    return f"/api{found.group(1)}" if found else None


BTC_WAIT_STATUSES = ("pending", "waiting", "waiting_for_players", "not_started", "scheduled", "created")


PRINT_LOCK = threading.Lock()   # countdown line vs. submission lines
QUESTION_STARTS: dict = {}   # game_id -> startsAt (server epoch) from /manager/api/question, for the countdown


def fmt_left(sec: float) -> str:
    sec = max(0, int(sec + 0.999))
    h, m, x = sec // 3600, sec % 3600 // 60, sec % 60
    return f"{h}:{m:02d}:{x:02d}" if h else f"{m:02d}:{x:02d}"


def status_line(text: str) -> None:
    """One line rewritten in place (countdown); a real newline is printed by end_status_line()."""
    print("\r\033[K" + text, end="", flush=True)


def end_status_line() -> None:
    print("", flush=True)


def wait_btc_round(server, game_id, team_id, token, max_wait: float | None = None) -> None:
    """Without /join (BTC): wait until roles can be chosen or the match is running, showing a live countdown.

    pending / selection_opens_in > 0 / the game not created yet -> keep waiting (no time limit: stop with Ctrl+C), and
    poll fast in the last seconds so no selection time is lost. finished -> return (the caller reads the result), or
    with --wait-next-round wait for the question's next round."""
    started, saw_finished, counting = time.monotonic(), False, False
    opens_at = None          # monotonic time the selection window opens (from the server, else startsAt)
    next_poll = 0.0
    status, err = "", None
    try:
        while max_wait is None or time.monotonic() - started < max_wait:
            now = time.monotonic()
            if now >= next_poll:
                clock = poll_clock(server, game_id, team_id, token)
                err = clock.get("error") if isinstance(clock, dict) else "?"
                status = str(clock.get("status", "")) if not err else ""
                opens = clock.get("selection_opens_in") if not err else None
                if isinstance(opens, (int, float)) and opens > 0:
                    opens_at = time.monotonic() + float(opens)
                elif isinstance(QUESTION_STARTS.get(game_id), (int, float)):
                    left = float(QUESTION_STARTS[game_id]) - time.time()
                    opens_at = time.monotonic() + left if left > 0 else None
                else:
                    opens_at = None
                if not err:
                    if status == "finished" or (saw_finished and status not in ("selecting_agents", "in_progress", "running")):
                        if not WAIT_NEXT_ROUND:
                            if counting:
                                end_status_line()
                            return
                        saw_finished = True
                    elif status in ("selecting_agents", "in_progress", "running") or (
                            status not in BTC_WAIT_STATUSES and opens_at is None):
                        if counting:
                            end_status_line()
                        print(f"  ✓ Server ở trạng thái {status or '?'} (ngày {clock.get('day')}): vào trận.", flush=True)
                        return
                left = (opens_at - time.monotonic()) if opens_at else None
                # far away: poll every 3 s (BTC read limit); last 8 s: as often as the read pacing allows
                gap = 3.0 if left is None or left > 8 else 0.25
                next_poll = time.monotonic() + gap
            waited = fmt_left(time.monotonic() - started)
            if saw_finished:
                text = f"  ⏳ Vòng này đã kết thúc; chờ vòng mới · đã chờ {waited}"
            elif err:
                text = f"  ⏳ Câu chưa có trên server ({str(err)[:40]}); vẫn chờ · đã chờ {waited}"
            elif opens_at:
                text = f"  ⏳ PENDING · pha chọn xe mở sau {fmt_left(opens_at - time.monotonic())}"
            else:
                text = f"  ⏳ Trạng thái {status or '?'}; chờ server mở pha chọn xe · đã chờ {waited}"
            status_line(text + "   (Ctrl+C để dừng)")
            counting = True
            time.sleep(0.2)
    except KeyboardInterrupt:
        end_status_line()
        print("⏹  Dừng chờ (Ctrl+C).", flush=True)
        raise SystemExit(130)


def add_btc_deadline(server, game_id, team_id, token, day_data: dict) -> None:
    """BTC /day sends endsAt (server epoch) only. Take the server's own countdown from /state (no clock-skew risk), and
    never exceed endsAt on the local clock. Sets day_deadline_in and the epoch it was measured from."""
    sent = time.time()
    clock = poll_clock(server, game_id, team_id, token)
    left = clock.get("day_deadline_in") if clock.get("day") == day_data.get("day") else None
    candidates = []
    if isinstance(left, (int, float)):
        candidates.append(float(left))
    if isinstance(day_data.get("endsAt"), (int, float)):
        candidates.append(float(day_data["endsAt"]) - sent)
    if candidates:
        day_data["day_deadline_in"] = max(0.0, min(candidates))
        day_data["_deadline_ref_epoch"] = sent
        client_event("BTC_DEADLINE", day=day_data.get("day"), state_left=left,
                     ends_at_left=(float(day_data["endsAt"]) - sent) if isinstance(day_data.get("endsAt"), (int, float)) else None)


def clock_poll_delay(clock):
    remaining = clock.get("day_deadline_in") or clock.get("selection_deadline_in") or clock.get("lobby_deadline_in") or clock.get("transition_deadline_in")
    if isinstance(remaining, (int, float)):
        return min(.25, max(.01, remaining / 4))
    if clock.get("status") == "in_progress" and isinstance(clock.get("day_deadline_in"), (int, float)):
        # The day deadline has passed (0) and the server is switching days: with a kept-alive connection a poll costs
        # one RTT, so look often enough to start the next day within ~25 ms of the switch.
        return .025
    return .1


def client_event(event: str, **fields: object) -> None:
    diagnostic_event(event, **fields)
    """Compact timestamped diagnostics; intentionally omit tokens and action contents."""
    if not (VERBOSE or any(w in event for w in ("LOST", "RETRY", "ERROR", "FAIL", "REDIRECT", "REJECT", "SKIPPED"))):
        return  # still in the file log (diagnostic_event above); HEXUDON_VERBOSE=1 shows every event on screen
    detail = " ".join(f"{key}={value}" for key, value in fields.items())
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime())
    print(f"[{stamp}] [{event}] {detail}", flush=True)


VERBOSE = os.environ.get("HEXUDON_VERBOSE", "") not in ("", "0")


def tc_text(meta) -> str:
    """'TC1 25 · TC2 50 · TC3 214' from the arbiter's {"tc": [...]} (empty if the solver did not say)."""
    tc = (meta or {}).get("tc")
    if not (isinstance(tc, list) and len(tc) == 3):
        return "TC chưa rõ"
    return f"TC1 {tc[0]:>3} · TC2 {tc[1]:>3} · TC3 {tc[2]:>4}"


def src_text(meta) -> str:
    src = str((meta or {}).get("src") or "").upper()
    today = (meta or {}).get("today")
    extra = f", hôm nay {today[0]} nhãn/{today[1]} bát" if isinstance(today, list) and len(today) == 2 else ""
    return f"({src}{extra})" if src or extra else ""


def print_day_total(day, meta, state, team_id) -> None:
    """Hết ngày: tổng TC1-TC3 (theo bài đã chốt) và số liệu server báo cho đội mình (nếu /state có)."""
    line = f"  ═══ TỔNG SAU NGÀY {day}: {tc_text(meta)}"
    teams = (state or {}).get("teams") if isinstance(state, dict) else None
    me = None
    if isinstance(teams, dict) and teams:
        me = teams.get(str(team_id)) or (next(iter(teams.values())) if len(teams) == 1 else None)
    if isinstance(me, dict) and isinstance(me.get("distinct_types"), list):
        line += f"   | server: {len(me['distinct_types'])} nhãn, {me.get('total_servings', '?')} bát"
    print(line + " ═══", flush=True)


def upload_solution(*args, **kwargs) -> bool:
    return True


def play_single_match(
    server: str,
    game_id: str,
    team_id: str,
    token: str | None,
    solver_cmd: str | None,
    solver_display: str,
    timeout_sec: float,
    margin_sec: float = 0.0,
    match_title: str | None = None,
) -> dict:
    """Chạy toàn bộ 1 trận đấu 1v1 trên 1 map cụ thể từ Pha 0 đến ngày cuối."""
    if _DIAGNOSTIC_LOG is None:
        with client_log_session(game_id, team_id):
            return play_single_match(server, game_id, team_id, token, solver_cmd,
                                     solver_display, timeout_sec, margin_sec, match_title)
    try:
        diagnostic_event("MAP_START", game_id=game_id, team_id=team_id)
        result = _play_single_match_inner(
            server=server,
            game_id=game_id,
            team_id=team_id,
            token=token,
            solver_cmd=solver_cmd,
            solver_display=solver_display,
            timeout_sec=timeout_sec,
            margin_sec=margin_sec,
            match_title=match_title,
        )
        diagnostic_event("MAP_END" if result and not result.get("error") else "MAP_ABORTED",
                         game_id=game_id, team_id=team_id, result=result)
        return result
    except BaseException:
        diagnostic_event("MAP_ERROR", game_id=game_id, team_id=team_id,
                         traceback=traceback.format_exc())
        raise


def _play_single_match_inner(
    server: str,
    game_id: str,
    team_id: str,
    token: str | None,
    solver_cmd: str | None,
    solver_display: str,
    timeout_sec: float,
    margin_sec: float = 0.0,
    match_title: str | None = None,
) -> dict:
    print("=" * 80)
    print(f"  🍜 {match_title or f'TRẬN ĐẤU: {game_id}'}")
    print("=" * 80)
    print(f"Địa chỉ Host: {server}")
    print(f"Mã trận đấu : {game_id}")
    print(f"Đội của bạn : {team_id}")
    print(f"Thuật toán  : {solver_display}")
    print("-" * 80)

    if PRACTICE_RESET:
        reset = api_request(f"{server}/api/game/practice/reset", method="POST", data={"game_id": game_id}, token=token)
        print(f"↺ Reset game practice: {'OK' if reset.get('ok') else reset.get('error')}")
    # Như BTC: không có phòng chờ (/join); pha chọn xe mở theo đồng hồ server
    # (pending -> selecting_agents -> in_progress -> finished), đọc qua /api/game/state.
    wait_btc_round(server, game_id, team_id, token)

    # 1. Lấy Board Config
    print("\n[1/4] Đang lấy thông tin bản đồ thi đấu từ Host...")
    cfg_resp = {}
    for _retry in range(10):
        cfg_resp = api_request(f"{server}/api/game/config?game_id={game_id}&team_id={team_id}", token=token)
        if "error" not in cfg_resp and ("width" in cfg_resp or "map" in cfg_resp):
            break
        time.sleep(1.0)

    if "error" in cfg_resp or not ("width" in cfg_resp or "map" in cfg_resp):
        print(f"❌ Không lấy được config map! Phản hồi từ Host: {cfg_resp}")
        return {"error": "Config not found", "game_id": game_id}

    # Chuẩn hóa width / height / cells
    if "map" in cfg_resp and isinstance(cfg_resp["map"], dict):
        if "width" not in cfg_resp:
            cfg_resp["width"] = cfg_resp["map"].get("width", 30)
        if "height" not in cfg_resp:
            cfg_resp["height"] = cfg_resp["map"].get("height", 30)
        if "cells" not in cfg_resp:
            cfg_resp["cells"] = cfg_resp["map"].get("cells", [])

    width = cfg_resp.get("width", 30)
    height = cfg_resp.get("height", 30)
    day_steps = cfg_resp.get("daySteps", [])
    total_days = len(day_steps)
    spots = cfg_resp.get("spots", [])
    print(f"✓ Tải map thành công! Kích thước: {width}x{height} | {len(spots)} quán Udon | {total_days} ngày thi đấu.")
    print(f"  Số bước các ngày: {day_steps}")

    # Đảm bảo config_data có map object chuẩn BTC
    config_data = dict(cfg_resp.get("data", cfg_resp))
    if "map" not in config_data or not isinstance(config_data.get("map"), dict):
        config_data["map"] = {
            "width": width,
            "height": height,
            "cells": cfg_resp.get("cells", []),
        }
    else:
        if "width" not in config_data["map"]:
            config_data["map"]["width"] = width
        if "height" not in config_data["map"]:
            config_data["map"]["height"] = height
        if "cells" not in config_data["map"]:
            config_data["map"]["cells"] = cfg_resp.get("cells", [])

    match_kind = detect_match_kind(server, game_id, token, config_data)
    submit_path = SUBMIT_PATHS[match_kind]
    config_data["is_practice"] = match_kind != "normal"
    client_event("MATCH_KIND", game=game_id, kind=match_kind, submit_path=submit_path)
    print(f"  Loại trận: {match_kind} → nộp bài qua {submit_path}")

    # The server starts this deadline after all teams have joined. Use its live
    # remaining time for local type selection; fall back to the map's configured
    # limit for older hosts that do not expose selection_deadline_in.
    for _retry in range(20):
        selection_state = api_request(
            f"{server}/api/game/day?game_id={game_id}&team_id={team_id}", token=token, timeout_sec=3.0
        )
        if not transient_error(selection_state):
            break
        time.sleep(0.3)
    selection_asked = time.monotonic()
    selection_info = selection_state.get("data") if isinstance(selection_state.get("data"), dict) else selection_state
    if not match_running(selection_info) and not isinstance(selection_info.get("selection_deadline_in"), (int, float)):
        clock = poll_clock(server, game_id, team_id, token)  # BTC: /day is 409 during selection, /state has the clock
        selection_asked = time.monotonic()
        if isinstance(clock.get("selection_deadline_in"), (int, float)):
            selection_info = {**clock, "agents": None}
    resume = match_running(selection_info) and selection_info.get("status") != "finished"
    selection_limit = (
        selection_info.get("agent_selection_time_limit")
        or config_data.get("agent_selection_time_limit")
        or config_data.get("agentSelectionTimeLimit")
        or cfg_resp.get("agent_selection_time_limit")
        or cfg_resp.get("agentSelectionTimeLimit")
        or 30.0
    )
    try:
        selection_budget = float(selection_info.get("selection_deadline_in"))
        if selection_info.get("selection_deadline_in") is None:
            selection_budget = float(selection_limit)
    except (TypeError, ValueError):
        selection_budget = float(selection_limit)
    # The final role post must reach the server before the window closes (BTC answers 400 "selection is closed"):
    # keep at least 1 s (or 3 RTT) for it, and stop the solver 0.5 s before that.
    final_send_margin = max(1.0, 3.0 * get_rtt_p95())
    selection_solver_timeout = max(0.05, min(selection_budget * 0.9, selection_budget - final_send_margin - 0.5))
    if not resume:
        print(
            f"  Thời hạn chọn xe theo map: {float(selection_limit):.1f}s; "
            f"còn {selection_budget:.1f}s, dành tối đa {selection_solver_timeout:.1f}s cho solver."
        )

    # Cập nhật game_id thực tế nếu được chuyển tiếp (ví dụ tham gia qua Tournament ID)
    real_gid = cfg_resp.get("game_id") or config_data.get("game_id")
    if real_gid and real_gid != game_id:
        print(f"  📌 Nhận diện giải đấu: Đã tự động kết nối vào đúng trận của bạn: '{real_gid}'")
        game_id = real_gid

    if resume:
        my_types = [int(a["kind"]) for a in selection_info["agents"]]
        client_event("RESUME_RUNNING_MATCH", game=game_id, team=team_id, day=selection_info.get("day"), types=my_types)
        print(f"↻ Trận đang diễn ra (ngày {selection_info.get('day')}): bỏ qua pha chọn vai trò, giữ vai trò {my_types} và trạng thái đã lưu.")
    else:
        # 2. Pha chọn vai trò xe (Selection Phase)
        print("\n[2/4] Pha chọn vai trò xe (Patrol ăn mì = 0 / Refueler tiếp xăng = 1)...")
        agents_list = cfg_resp.get("agents", [])
        num_agents = len(agents_list) if agents_list else 5
        # Cấu hình dự phòng ban đầu
        initial_types = [0] * num_agents
        if num_agents >= 4:
            initial_types[2] = 1

        # Keep provisional solver choices local until the final role selection.
        type_submitter = TypeStreamSubmitter(
            f"{server}/api/game/agent-types",
            game_id=game_id,
            team_id=team_id,
            token=token,
            initial_types=initial_types,
            interval_sec=0.1,
            generation=selection_info.get("generation"),
        )
        if BTC_MODE and match_kind == "normal":
            # BTC keeps the last role post of the window: a fallback on the server now means a lost final post
            # still leaves valid roles instead of missed_selection.
            if type_submitter.send_now():
                print(f"  ✓ Đã gửi trước đội hình dự phòng {initial_types}; lựa chọn của solver sẽ ghi đè trước hạn.")
            else:
                print("  ⚠️ Gửi đội hình dự phòng thất bại; sẽ gửi lựa chọn cuối trước hạn.")
        else:
            print("  Đang chọn đội hình; chỉ gửi lựa chọn cuối cùng trước hạn (lần gửi đầu sẽ bắt đầu ngày 0).")

        my_types = None

        if solver_cmd:
            print(f"  Đang để {solver_display} phân tích địa hình & chọn vai trò xe tối ưu...")
            types_payload = {
                "game_id": game_id,
                "responses": {
                    "config": {"status": 200, "data": config_data},
                    "day": {"status": 200, "data": {}},
                },
                "x_history": [],
                "phase": "select",
                "selection_seconds": selection_solver_timeout,
            }
            try:
                cmd_types = solver_cmd.replace("{time}", f"{selection_solver_timeout:.3f}")
                types_epoch = time.time() + selection_solver_timeout
                if "--deadline-epoch" not in cmd_types and any(k in cmd_types for k in ("maxtime", "hexteam", "hexgen_par", "hexgen", "alpha_adapter")):
                    cmd_types = f"{cmd_types} --deadline-epoch {types_epoch:.3f}"

                latest_types = [None]

                def _on_type_line(line: str) -> bool:
                    if line.startswith("{"):
                        try:
                            data = json.loads(line)
                            if "types" in data and isinstance(data["types"], list) and len(data["types"]) == num_agents:
                                latest_types[0] = data["types"]
                                # Keep the latest role candidate locally.
                                type_submitter.update_types(data["types"])
                        except Exception:
                            pass
                    return False

                kill_mono = time.monotonic() + selection_solver_timeout
                run_streaming_subprocess(cmd_types, json.dumps(types_payload), kill_mono, _on_type_line)
                if latest_types[0]:
                    my_types = latest_types[0]
                    type_submitter.update_types(my_types)
                    refueler_count = sum(1 for t in my_types if t == 1)
                    patrol_count = sum(1 for t in my_types if t == 0)
                    print(f"  ✓ Solver đã chọn chiến lược đội hình: {my_types} ({patrol_count} xe ăn mì, {refueler_count} xe tiếp xăng)")
            except Exception as ex:
                print(f"  ⚠️ Không thể gọi solver chọn types trong {selection_solver_timeout:.2f}s còn lại ({ex}), dùng cấu hình dự phòng.")

        # Submit the final role selection exactly once.
        final_types = type_submitter.stop(selection_asked + selection_budget - final_send_margin / 2)
        if type_submitter.last_confirmed_types is None:
            # The reply may have been lost, or the match may already be running: ask the server before giving up.
            probe = body_of(api_request(f"{server}/api/game/day?game_id={game_id}&team_id={team_id}", token=token,
                                        timeout_sec=3.0))
            if not match_running(probe):
                print("❌ Server chưa xác nhận lựa chọn xe; kiểm tra kết nối hoặc thời hạn chọn xe.")
                return {"error": "Role selection not confirmed", "game_id": game_id}
            final_types = [int(a["kind"]) for a in probe["agents"]]
        my_types = final_types
        refueler_count = sum(1 for t in my_types if t == 1)
        patrol_count = sum(1 for t in my_types if t == 0)
        print(f"✓ Đã nộp thành công cấu hình xe CUỐI CÙNG: {my_types} ({patrol_count} tuần tra, {refueler_count} tiếp xăng) | {type_submitter.sent_count} requests đã gửi.")

        print("⏳ Đang chờ bạn đối thủ nộp vai trò xe để trận đấu bắt đầu...")
        while True:
            st_data = poll_clock(server, game_id, team_id, token)
            status = st_data.get("status", "")
            if status in ("interrupted", "deleted"):
                return {"error": "Trận bị gián đoạn", "game_id": game_id}
            if status in ("in_progress", "finished", "running"):
                print("✓ Trận đấu đã bắt đầu! 🏁")
                break
            time.sleep(clock_poll_delay(st_data))

    if solver_cmd:
        inprocess_adapter(solver_cmd.replace("{time}", "1"))  # load before day 0 is timed
    # 3. Vòng lặp các ngày thi đấu
    print("\n[3/4] BẮT ĐẦU 10 NGÀY THI ĐẤU & CẠNH TRANH LƯU LƯỢNG ĐƯỜNG (TRAFFIC)")
    current_day = 0
    x_history = []
    solver_state = None  # x5b: state of the plan submitted on the previous day (None after any fallback)

    while current_day < total_days:
        print(f"\n━━━ 📅 NGÀY {current_day}/{total_days - 1} · {day_steps[current_day]} bước "
              f"━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")

        # Lấy day info (vị trí xe, xăng, và bảng traffic mới tính lại)
        # t_day_req (x5b): send time of the request that succeeded; the server deadline is >= t_day_req + day_deadline_in
        fetched = fetch_day(f"{server}/api/game/day?game_id={game_id}&team_id={team_id}", token, total_days,
                            max(120.0, float(sum(config_data.get("daySeconds") or []))))
        if fetched is None:
            print("❌ Không lấy được dữ liệu ngày từ server trong thời gian dài; dừng. Chạy lại lệnh để tiếp tục trận.")
            return {"error": "Day not available", "game_id": game_id}
        t_day_req, day_resp, day_data = fetched
        if (match_kind == "normal" and match_running(day_data)
                and not isinstance(day_data.get("day_deadline_in"), (int, float))):
            add_btc_deadline(server, game_id, team_id, token, day_data)
            t_day_req = day_data.pop("_deadline_ref_epoch", t_day_req)
        if day_data.get("status") in ("interrupted", "deleted"):
            return {"error": "Trận bị gián đoạn", "game_id": game_id}
        if day_data.get("status") == "finished" and not match_running(day_data):
            break

        server_day = day_data.get("day", 0)
        if server_day >= total_days:
            print(f"  ⚠️ Trận đấu '{game_id}' đã kết thúc trọn vẹn {total_days} ngày trên máy chủ!")
            break
        if server_day > current_day:
            current_day = server_day
            continue

        agents = day_data.get("agents", [])
        tf_summary = day_data.get("traffic_summary", {})
        busy = tf_summary.get("busy", 0)
        jammed = tf_summary.get("jammed", 0)
        tf_list = day_data.get("traffics")
        if isinstance(tf_list, list) and not tf_summary:  # BTC: [{"pos", "status": 0 thông / 1 bận / 2 kẹt}]
            st = [t.get("status") for t in tf_list if isinstance(t, dict)]
            busy = sum(1 for v in st if v in (1, "busy", "Busy"))
            jammed = sum(1 for v in st if v in (2, "jammed", "Jammed"))

        print(f"  xăng {[a.get('fuel') for a in agents]} · đường bận {busy} · kẹt {jammed}")
        day_budget = day_data.get("day_deadline_in")
        if not isinstance(day_budget, (int, float)) or day_budget <= 0:
            ds = day_data.get("daySeconds") or config_data.get("daySeconds") or []
            day_budget = ds[current_day] if isinstance(ds, list) and current_day < len(ds) else 30.0
        solve_left = day_data.get("solver_deadline_in", day_budget)
        if not isinstance(solve_left, (int, float)):
            solve_left = day_budget

        rtt_p95 = get_rtt_p95()
        will_stream = bool(solver_cmd) and STREAM_SUBMIT and not bool(config_data.get("is_practice") or day_data.get("is_practice"))
        adaptive_margin = submission_margin(rtt_p95, float(solve_left), will_stream)
        effective_margin = margin_sec if margin_sec > 0 else adaptive_margin
        solver_budget = max(0.2, float(solve_left) - effective_margin)
        solver_deadline_mono = time.monotonic() + solver_budget
        deadline_epoch = time.time() + solver_budget
        day_data["deadline_epoch"] = deadline_epoch
        if isinstance(day_data.get("day_deadline_in"), (int, float)) and day_data["day_deadline_in"] > 0:
            # x5b: server-clock day end (conservative); the solver watchdog stops 1 s before it
            day_data["server_deadline_epoch"] = t_day_req + float(day_data["day_deadline_in"])
        day_data["rtt_p95"] = rtt_p95
        day_data["effective_margin"] = effective_margin

        client_event("DAY_READY", game=game_id, team=team_id, day=current_day,
                     deadline_left=f"{float(day_budget):.2f}s", solve_left=f"{float(solve_left):.2f}s",
                     rtt_p95=f"{rtt_p95:.3f}s", effective_margin=f"{effective_margin:.2f}s",
                     solver_budget=f"{solver_budget:.2f}s", deadline_epoch=f"{deadline_epoch:.3f}")

        # Gọi hàm thuật toán giải (solver bên ngoài hoặc custom python solver)
        t_start = time.monotonic()
        last_streamed_actions = [None]
        last_streamed_response = [None]
        latest_meta = [None]   # TC1-TC3 of the latest plan (from the arbiter)
        posts_today = [0]
        pending_state = None
        if float(solve_left) <= effective_margin + 0.15:
            step_limit = day_data.get("step_limit_today")
            if not isinstance(step_limit, int):
                steps = config_data.get("daySteps") or config_data.get("day_steps") or []
                step_limit = steps[current_day] if isinstance(steps, list) and current_day < len(steps) else 80
            actions = [[-step_limit] for _ in agents]
            client_event("EMERGENCY_SAFE_WAIT", game=game_id, team=team_id, day=current_day,
                         deadline_left=f"{float(day_budget):.2f}s", margin=f"{effective_margin:.2f}s")
        elif solver_cmd:
            pass
            payload = {
                "game_id": game_id,
                "responses": {
                    "config": {"status": 200, "data": config_data},
                    "day": {"status": 200, "data": day_data},
                },
                "x_history": x_history,
                "phase": "day",
                **({"solver_state": solver_state} if CLIENT_SOLVER_STATE else {}),
            }
            cmd_to_run = solver_cmd.replace("{time}", f"{solver_budget:.3f}")
            if "--deadline-epoch" not in cmd_to_run and any(k in cmd_to_run for k in ("maxtime", "hexteam", "hexgen_par", "hexgen", "alpha_adapter")):
                cmd_to_run = f"{cmd_to_run} --deadline-epoch {deadline_epoch:.3f}"
            try:
                timeout_limit = max(0., solver_deadline_mono - time.monotonic())
                client_event("SOLVER_START", game=game_id, team=team_id, day=current_day,
                             timeout=f"{timeout_limit:.2f}s", deadline_epoch=f"{deadline_epoch:.3f}")

                latest_actions = [None]
                latest_state = [None]
                latest_meta[0] = None
                last_err_lines = []
                practice = bool(config_data.get("is_practice") or day_data.get("is_practice"))
                streamer = (StreamSubmitter(f"{server}{submit_path}",
                                            {"game_id": game_id, "team_id": team_id, "day": current_day, **({"generation": day_data["generation"]} if "generation" in day_data else {})},
                                            token, deadline_epoch, deadline_mono=solver_deadline_mono)
                            if STREAM_SUBMIT and not practice else None)

                def _on_line(line: str) -> bool:
                    if line.startswith("{"):
                        try:
                            data = json.loads(line)
                            if "actions" in data and isinstance(data["actions"], list):
                                candidate = data["actions"]
                                if (len(candidate) == len(agents)
                                        and all(isinstance(row, list) and row
                                                and all(isinstance(action, int) for action in row)
                                                for row in candidate)):
                                    latest_actions[0] = candidate
                                    latest_state[0] = data.get("solver_state") if isinstance(data.get("solver_state"), dict) else None
                                    latest_meta[0] = {k: data[k] for k in ("tc", "today", "src") if k in data}
                                    # Solvers stream improving plans; the server keeps the latest valid one.
                                    if streamer is not None:
                                        streamer.offer(candidate, latest_meta[0])
                        except Exception:
                            pass
                    return False

                def _on_err(line: str) -> bool:
                    last_err_lines.append(line)
                    if len(last_err_lines) > 5:
                        last_err_lines.pop(0)

                kill_mono = solver_deadline_mono
                tick_stop = threading.Event()

                def _ticker(day=current_day, dl=deadline_epoch, last_day=(current_day + 1 >= total_days)):
                    # one line rewritten each second: the solver keeps improving until the day's deadline, quietly
                    while not tick_stop.wait(1.0):
                        left = dl - time.time()
                        n = streamer.sent if streamer is not None else 0
                        with PRINT_LOCK:
                            print(f"\r\033[K    ⏱  đang tối ưu ngày {day}{' (ngày cuối)' if last_day else ''} · còn {max(0, left):.0f} s"
                                  f" tới hạn nộp · đã nộp {n} lần", end="", flush=True)
                tick = threading.Thread(target=_ticker, daemon=True)
                tick.start()
                try:
                    run_streaming_subprocess(cmd_to_run, json.dumps(payload), kill_mono, _on_line, on_stderr=_on_err)
                finally:
                    tick_stop.set()
                    tick.join(timeout=1.5)
                    with PRINT_LOCK:
                        print("\r\033[K", end="", flush=True)
                    if streamer is not None:
                        last_streamed_actions[0], last_streamed_response[0] = streamer.close()
                        posts_today[0] = streamer.sent
                        client_event("STREAM_SUBMIT_DONE", game=game_id, team=team_id, day=current_day, posts=streamer.sent)

                if latest_actions[0]:
                    actions = latest_actions[0]
                    pending_state = latest_state[0]  # the state that belongs to the plan being submitted
                    if last_err_lines:
                        last_err_line = last_err_lines[-1]
                        print(f"  📊 {last_err_line.removeprefix('[TT] ')}")
                else:
                    err_msg = last_err_lines[-1] if last_err_lines else "empty"
                    print(f"  ⚠️ Solver không trả về actions hợp lệ ({err_msg[:100]}), dùng fallback solver.")
                    actions = my_custom_solver(cfg_resp, day_data)
            except Exception as ex:
                print(f"  ⚠️ Lỗi thực thi solver ({ex}), dùng fallback solver.")
                actions = my_custom_solver(cfg_resp, day_data)
        else:
            print(f"  Đang tính toán kế hoạch di chuyển với {solver_display}...")
            actions = my_custom_solver(cfg_resp, day_data)

        if (not isinstance(actions, list) or len(actions) != len(agents)
                or any(not isinstance(row, list) or not row
                       or any(not isinstance(action, int) for action in row)
                       for row in actions)):
            client_event("PLAN_SHAPE_INVALID", game=game_id, team=team_id, day=current_day,
                         expected_agents=len(agents), actual_agents=len(actions) if isinstance(actions, list) else "not-list")
            step_limit = day_data.get("step_limit_today")
            if not isinstance(step_limit, int):
                steps = config_data.get("daySteps") or config_data.get("day_steps") or []
                step_limit = steps[current_day] if isinstance(steps, list) and current_day < len(steps) else 80
            actions = [[-step_limit] for _ in agents]
            client_event("PLAN_REPLACED_SAFE_WAIT", game=game_id, team=team_id, day=current_day)
            pending_state = None

        calc_time = time.monotonic() - t_start
        pass
        client_event("SOLVER_DONE", game=game_id, team=team_id, day=current_day,
                     elapsed=f"{calc_time:.3f}s", agents=len(actions))

        # Lưu lại x_history
        x_history.append({
            "day": current_day,
            "actions": actions,
            "day_data": day_data,
        })

        # Nộp actions
        submit_payload = {
            "game_id": game_id,
            "team_id": team_id,
            "day": current_day,
            "actions": actions,
        }
        if "generation" in day_data:
            submit_payload["generation"] = day_data["generation"]
        submit_url = f"{server}{submit_path}"
        post_budget = max(0.3, float(day_budget) - calc_time)
        if solver_cmd and last_streamed_actions[0] == actions:
            # This exact final plan has already been submitted from the stream.
            sub_resp = last_streamed_response[0] or {}
        else:
            sub_resp = api_request(submit_url, method="POST", data=submit_payload, token=token,
                                   timeout_sec=min(5.0, post_budget))
        redirect = submit_redirect(sub_resp)
        if redirect and redirect != submit_path:
            # The match kind was misread: BTC names the right route in its refusal; resend there once.
            client_event("SUBMIT_REDIRECT", game=game_id, day=current_day, old=submit_path, new=redirect)
            print(f"  ↪ Server yêu cầu nộp qua {redirect}; gửi lại.")
            submit_path = redirect
            submit_url = f"{server}{submit_path}"
            config_data["is_practice"] = True
            sub_resp = api_request(submit_url, method="POST", data=submit_payload, token=token,
                                   timeout_sec=min(5.0, post_budget))
        sub_data = sub_resp.get("data") if isinstance(sub_resp.get("data"), dict) else sub_resp
        # If the response was lost, check server state and retry the exact same payload.
        if sub_resp.get("error"):
            client_event("SUBMIT_RESPONSE_LOST", game=game_id, team=team_id, day=current_day,
                         error=sub_resp.get("error"))
            while True:
                confirm = api_request(f"{server}/api/game/day?game_id={game_id}&team_id={team_id}", token=token,
                                      timeout_sec=1.0)
                confirm_data = body_of(confirm)
                if can_retry_submission(submit_payload, confirm_data):
                    client_event("SUBMIT_RETRY", game=game_id, team=team_id, day=current_day)
                    sub_resp = api_request(submit_url, method="POST", data=submit_payload, token=token,
                                           timeout_sec=min(2.0, max(0.3, float(confirm_data.get("day_deadline_in", 1.0)))))
                    sub_data = body_of(sub_resp)
                    if not transient_error(sub_resp):
                        break
                elif not transient_error(confirm):
                    break  # the day has moved on (or the match changed): nothing left to repeat
                if time.time() > t_day_req + float(day_budget) - 0.3:
                    break
                time.sleep(0.2)
        submission_status = (sub_resp.get("submission_status") or sub_data.get("status")
                             or ("ACCEPTED" if sub_resp.get("ok") is True else "UNKNOWN"))  # BTC: {"ok": true, "day": d}
        client_event("SUBMIT_RESULT", game=game_id, team=team_id, day=current_day,
                     status=submission_status, valid=sub_data.get("valid"),
                     timed_out=sub_data.get("timed_out"), error=sub_data.get("error"))

        if submission_status == "REJECTED" or sub_data.get("timed_out") or sub_data.get("valid") is False:
            print(f"  ❌ Server từ chối bài nộp ngày {current_day}: {sub_data.get('error') or sub_resp.get('detail') or 'bài không hợp lệ/timeout'}")
        elif sub_resp.get("error"):
            print(f"  ❌ Không xác nhận được bài nộp ngày {current_day}: {sub_resp.get('error')}")
        elif sub_resp.get("detail"):
            print(f"  ❌ Server báo lỗi bài nộp ngày {current_day}: {sub_resp.get('detail')}")

        accepted = not (submission_status == "REJECTED" or sub_data.get("timed_out") or sub_data.get("valid") is False
                        or sub_resp.get("error") or sub_resp.get("detail"))
        final_meta = latest_meta[0] if solver_cmd else None
        if accepted:
            print(f"  ✅ Bài chốt ngày {current_day}: {tc_text(final_meta)}  {src_text(final_meta)}"
                  f"  · {max(posts_today[0], 1)} lần nộp", flush=True)
        posts_today[0] = 0
        solver_state = pending_state if accepted else None  # x5b
        completed_day = current_day
        if sub_resp.get("advanced"):
            next_d = sub_resp.get("next_day")
            print_day_total(completed_day, final_meta if accepted else None, None, team_id)
            current_day = next_d
        else:
            print(f"  ⏳ {sub_resp.get('message', 'Đã gửi bài; chờ server chốt ngày theo hạn giờ.')}")
            while True:
                p_data = poll_clock(server, game_id, team_id, token)
                if p_data.get("status") in ("interrupted", "deleted") or (p_data.get("day", current_day) <= current_day and "generation" in day_data and "generation" in p_data and p_data["generation"] != day_data["generation"]):
                    return {"error": "Trận bị gián đoạn hoặc reset", "game_id": game_id}
                new_day = p_data.get("day", current_day)
                p_status = p_data.get("status")

                if new_day > current_day + 1 and p_status != "finished":
                    client_event("DAY_SKIPPED", game=game_id, team=team_id, from_day=current_day, to_day=new_day)
                    print(f"\n⚠️ CẢNH BÁO: PHÁT HIỆN BỊ NHẢY CÓC NGÀY TỪ {current_day} LÊN {new_day} (DAY_SKIPPED)!")

                if new_day > current_day or p_status == "finished":
                    print_day_total(completed_day, final_meta if accepted else None, p_data, team_id)
                    current_day = new_day
                    break
                elif new_day < current_day and p_status != "finished":
                    if current_day >= total_days - 1:
                        print(f"  ✓ Đã hoàn tất ngày cuối cùng ({current_day})! Trận đấu đã hoàn thành trên máy chủ.")
                        current_day = total_days
                        break
                    print(f"\n❌ LỖI MẤT ĐỒNG BỘ: Server đang ở Ngày {new_day} nhưng Client đang ở Ngày {current_day}!")
                    print("   👉 Nguyên nhân: Máy chủ vừa được khởi động lại (restart) trong khi trận đấu đang diễn ra.")
                    print("   👉 Trận đấu hiện tại không thể tiếp tục. Vui lòng tạo phòng đấu mới và thi đấu lại!\n")
                    return None
                time.sleep(clock_poll_delay(p_data))

        diagnostic_event("DAY_END", game_id=game_id, team_id=team_id,
                         day=completed_day, next_day=current_day,
                         submission_response=sub_resp)

    # 4. Bảng xếp hạng và kết quả chung cuộc của trận đấu
    print("\n" + "=" * 80)
    print(f"  🏆 KẾT QUẢ TRẬN ĐẤU ({game_id}) 🏆")
    print("=" * 80)
    res_resp = api_request(f"{server}/api/game/result?game_id={game_id}", token=token)
    res_data = res_resp.get("data") if isinstance(res_resp.get("data"), dict) else res_resp
    ranking = res_data.get("ranking", [])
    detail = res_data.get("detail", {})

    if ranking and not TEAM_NAMES and BTC_MODE:
        load_team_names(server, token)
    for idx, t in enumerate(ranking, 1):
        dt = detail.get(t, {})
        crown = "🥇" if idx == 1 else ("🥈" if idx == 2 else "🥉")
        print(f"{crown} Hạng {idx}: Đội '{team_label(t)}'")
        print(f"     + TC1 (Số nhãn hiệu mì ăn được): {dt.get('distinct_types', 0)}")
        print(f"     + TC2 (Tổng nhãn hiệu theo ngày) : {dt.get('cumulative_daily_types', 0)}")
        print(f"     + TC3 (Tổng số bát mì đã ăn)    : {dt.get('total_servings', 0)}")

    print(f"\n📺 Link Replay trận này: {server}/replay?game_id={game_id}")
    return {"game_id": game_id, "ranking": ranking, "detail": detail}


def main():
    parser = argparse.ArgumentParser(
        description="HEXUDON PvP client theo API của BTC: chơi một match (match_id, mọi câu) hoặc một câu (game_id)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Ví dụ (thư mục product có token.txt và url.txt cạnh client/ và solution/):
  ./thi 14 --list          xem các câu của match 14 và trạng thái
  ./thi 14                 chơi lần lượt mọi câu của match 14
  ./thi 14 --from Q03      chơi từ câu Q03
  ./thi UUID               chơi một câu (UUID = id câu, xem bằng --list)
  Không cần --server, --token-file, -s, --time: lấy từ url.txt, token.txt, solution/, hạn nộp của server.
        """
    )
    parser.add_argument(
        "positional",
        nargs="*",
        default=[],
        help="Dạng gọn: MATCH_ID|GAME_ID TOKEN (vd: 14 eyJ...). Có thể thêm solver trước: SOLVER MÃ TOKEN"
    )
    parser.add_argument("--server", type=str, default=None,
                        help="Địa chỉ máy chủ thi đấu (bỏ trống: tự dò 127.0.0.1:8000, 192.168.50.1:8000 (LAN), 100.83.208.118:8000 (Tailscale))")
    parser.add_argument("--game", type=str, default=None, help="game_id của một câu (= id của question trên BTC)")
    parser.add_argument("--team", type=str, default=None,
                        help="Tên đội (bỏ trống: lấy claim \"name\" trong token, như BTC)")
    parser.add_argument("--token", type=str, default=None, help="Mã Token bảo mật (tùy chọn)")
    parser.add_argument("--token-file", type=str, default=None, help="File chứa token (không lộ token trong lệnh)")
    parser.add_argument("--practice-reset", action="store_true",
                        help="Server BTC: reset game practice của đội trước khi chơi (practice đã chơi xong thì phải reset)")
    parser.add_argument("--match", type=str, default=None,
                        help="Chơi lần lượt mọi câu (question) của một match theo /manager/api (vd 14). Dạng gọn: client.py 14 TOKEN")
    parser.add_argument("--list", action="store_true", help="Chỉ liệt kê các câu của match và trạng thái, không chơi")
    parser.add_argument("--from", dest="from_q", type=str, default=None,
                        help="Chế độ match: bắt đầu từ câu này (tên vd Q03, hoặc số thứ tự)")
    parser.add_argument("--wait-next-round", action="store_true",
                        help="Server BTC: nếu câu hỏi đã kết thúc thì chờ vòng mới (Mock tự reset ~10 phút)")
    parser.add_argument(
        "-s", "--solver", "--solution", "--exe",
        type=str,
        default=None,
        dest="solver",
        help="File thực thi hoặc alias: ./solution, solution.exe, hexmulti, c8, c5, codex, custom..."
    )
    parser.add_argument(
        "--solver-cmd", type=str, default=None,
        help="Lệnh tùy biến chạy solver (vd: './solution --time 1.5')"
    )
    parser.add_argument(
        "--solution-bundle", type=str, default=None,
        help="Thư mục đầy đủ hoặc file .zip chứa solution cùng dependency cần lưu để chạy lại trên host"
    )
    parser.add_argument(
        "--solution-entrypoint", type=str, default=None,
        help="Đường dẫn tương đối tới file chạy bên trong --solution-bundle (vd: bin/solution hoặc run.sh)"
    )
    parser.add_argument(
        "--time", type=str, default=None,
        help="Không cần đặt: mỗi ngày solver chạy đến hạn nộp của server (trừ margin mạng). "
             "Chỉ đặt số giây nếu muốn giới hạn thêm; 'auto' = truyền số giây còn lại cho solver lạ"
    )
    parser.add_argument(
        "--stream-submit", dest="stream_submit", action="store_true", default=True,
        help="(mặc định bật) Nộp ngay mỗi plan cải tiến solver in ra, ở luồng nền; server thi thật giữ bài nộp CUỐI "
             "(người dùng xác nhận 21/11). Không dùng ở trận practice (server practice sang ngày ngay bài đầu)."
    )
    parser.add_argument(
        "--no-stream-submit", dest="stream_submit", action="store_false",
        help="Chỉ nộp một lần, plan cuối cùng."
    )
    parser.add_argument(
        "--margin", type=float, default=0.0,
        help="Tuỳ chọn chừa thêm giây ở client (mặc định 0). Margin mạng nên đặt ở server khi tạo trận bằng submissionMarginSeconds."
    )
    args = parser.parse_args()
    apply_short_form(args, parser)
    with client_log_session(args.game, args.team):
        return _run_client(args, parser)


AUTO_SERVERS = ("http://127.0.0.1:8100", "http://192.168.50.1:8100", "http://100.83.208.118:8100",
                "http://127.0.0.1:8000", "http://192.168.50.1:8000", "http://100.83.208.118:8000", "http://localhost:8000")


def looks_like_token(text: str) -> bool:
    text = text.strip()
    return text.startswith("eyJ") or (text.count(".") == 2 and len(text) > 40)


def probe_server(url: str) -> bool:
    try:
        req = urllib.request.Request(f"{url}/manager/api/match", headers={"User-Agent": CLIENT_USER_AGENT})
        with urllib.request.urlopen(req, timeout=1.5) as resp:
            return resp.status < 500
    except urllib.error.HTTPError as ex:
        return ex.code < 500
    except Exception:  # noqa: BLE001
        return False


def auto_find_solver(cwd: Path) -> str | None:
    """Solver in the folder the command is run from: HEXUDON m2 package layout first, then common names, then the
    only executable/.exe there."""
    for rel in ("solution/bin/hexudon_m2", "bin/hexudon_m2", "hexudon_m2"):
        if (cwd / rel).is_file():
            return str(cwd / rel)
    names = ("solution", "solver", "main", "run", "hexudon", "sol")
    exts = (".exe", "", ".py", ".sh", ".bat")
    for n in names:
        for e in exts:
            f = cwd / f"{n}{e}"
            if f.is_file() and (e or os.access(f, os.X_OK)):
                return str(f)
    exes = [f for f in cwd.iterdir() if f.is_file() and f.suffix.lower() == ".exe"]
    if len(exes) == 1:
        return str(exes[0])
    return None


def apply_short_form(args, parser) -> None:
    """Short form: `client.py GAME TOKEN` run from the solution folder; server, team, solver and time are found."""
    pos = [p for p in (args.positional or []) if p.strip()]
    tokens = [p for p in pos if looks_like_token(p)]
    rest = [p for p in pos if p not in tokens]
    if tokens and not args.token and not args.token_file:
        args.token = tokens[0]
    if not args.token and not args.token_file and (PRODUCT_ROOT / "token.txt").is_file():
        args.token_file = str(PRODUCT_ROOT / "token.txt")  # product: token để cạnh client/
    if args.token_file:
        TOKEN_FILE[0] = str(Path(args.token_file).expanduser().resolve())
        args.token = Path(args.token_file).expanduser().read_text().strip()
        args.token_file = None
    if args.token:
        args.token = args.token.strip()
        if args.token.lower().startswith("bearer "):
            args.token = args.token[7:].strip()
        bad = sorted({c for c in args.token if ord(c) > 126 or c.isspace()})
        if bad:
            parser.error("token có ký tự lạ (" + " ".join(repr(c) for c in bad[:5]) + "): có thể bị che bằng •••• "
                         "hoặc bị cắt khi copy. Hãy copy lại token gốc.")
    TOKEN_NOW[0] = args.token or None
    if rest and not args.game and not args.match:
        args.game = rest.pop()
    args.positional_solver = rest[0] if rest else None
    if args.game and args.game.strip().isdigit() and not args.match:
        args.match = args.game.strip()  # BTC: match ids are integers, game (question) ids are uuids
    if args.match:
        args.game = f"match_{args.match}"
    if not args.game:
        parser.error("thiếu mã trận: python online_pvp_client.py MÃ_TRẬN TOKEN")
    url_file = PRODUCT_ROOT / "url.txt"
    if not args.server and url_file.is_file():
        args.server = next((ln.strip() for ln in url_file.read_text().splitlines()
                            if ln.strip() and not ln.strip().startswith("#")), None)  # product: dòng đầu không phải chú thích
    if not args.server:
        found = next((u for u in AUTO_SERVERS if probe_server(u)), None)
        if not found:
            parser.error("không tìm thấy server ở " + ", ".join(AUTO_SERVERS) + "; thêm --server URL")
        args.server = found
        print(f"🌐 Server: {found}")
    if not args.team:
        args.team = str(token_claims(args.token).get("name") or "team")  # BTC: no /api/auth/me; name is in the token
        print(f"👤 Đội: {args.team}")
    if args.list:
        return
    if not args.solver and not args.positional_solver and not args.solver_cmd:
        found = None
        pick = PRODUCT_ROOT / "solver.txt"  # product: đường dẫn solver (tương đối với thư mục product), dòng đầu
        if pick.is_file():
            line = next((ln.strip() for ln in pick.read_text().splitlines()
                         if ln.strip() and not ln.strip().startswith("#")), "")
            cand = (PRODUCT_ROOT / line) if line and not Path(line).is_absolute() else Path(line)
            if line and cand.is_file():
                found = str(cand)
            elif line:
                parser.error(f"solver.txt trỏ tới {cand} nhưng không có file đó")
        found = found or auto_find_solver(Path.cwd()) or auto_find_solver(PRODUCT_ROOT)
        if not found:
            parser.error(f"không thấy solver trong {Path.cwd()}; hãy cd vào thư mục solution hoặc thêm -s FILE")
        args.solver = found
        print(f"🧩 Solver: {found}")


def token_claims(token: str | None) -> dict:
    """Claims of the JWT token (BTC: {"id": 53, "name": "IUH 1", ...}); {} when it is not a JWT."""
    try:
        part = str(token or "").strip().split()[-1].split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
        return claims if isinstance(claims, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def manager_get(server: str, path: str, token: str | None):
    """BTC /manager/api takes the raw token (a 'Bearer ' prefix gives 401)."""
    headers = {"User-Agent": CLIENT_USER_AGENT}
    if token and TOKEN_NOW[0]:
        token = TOKEN_NOW[0]
    if token:
        headers["Authorization"] = token
    req = urllib.request.Request(safe_url(f"{server}{path}"), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as ex:
        return {"error": f"HTTP {ex.code}", "http_status": ex.code}
    except Exception as ex:  # noqa: BLE001
        return {"error": str(ex)}


def _rows(body):
    if isinstance(body, list):
        return body
    if isinstance(body, dict):
        for key in ("data", "questions", "matches", "items"):
            if isinstance(body.get(key), list):
                return body[key]
    return []


TEAM_NAMES: dict = {}   # "15" -> "IUH.Vichdo" (from /manager/api/match teams)


def load_team_names(server: str, token: str | None, matches=None) -> None:
    rows = matches if matches is not None else _rows(manager_get(server, "/manager/api/match", token))
    for m in rows or []:
        for t in (m.get("teams") or []) if isinstance(m, dict) else []:
            if isinstance(t, dict) and t.get("id") is not None and t.get("name"):
                TEAM_NAMES[str(t["id"])] = str(t["name"])


def team_label(team) -> str:
    return TEAM_NAMES.get(str(team), str(team))


def match_questions(server: str, token: str | None, match_id: str):
    """(match name, questions sorted by order then name) of one match from /manager/api."""
    qbody = manager_get(server, "/manager/api/question", token)
    if isinstance(qbody, dict) and qbody.get("error"):
        raise RuntimeError(f"/manager/api/question: {qbody['error']}")
    qs = [q for q in _rows(qbody) if str(q.get("match_id")) == str(match_id) and q.get("id")]
    qs.sort(key=lambda q: (q.get("order") if isinstance(q.get("order"), (int, float)) else 1e9, str(q.get("name"))))
    name = None
    matches = _rows(manager_get(server, "/manager/api/match", token))
    load_team_names(server, token, matches)
    for m in matches:
        if str(m.get("id")) == str(match_id):
            name = m.get("name")
            MATCH_START[0] = m.get("start_time")
    for q in qs:   # startsAt of each question (pending countdown)
        try:
            qd = q.get("question_data")
            qd = json.loads(qd) if isinstance(qd, str) else (qd or {})
            if isinstance(qd.get("startsAt"), (int, float)):
                QUESTION_STARTS[q["id"]] = float(qd["startsAt"])
        except Exception:  # noqa: BLE001
            pass
    return name, qs


MATCH_START = [None]


def question_status(server, game_id, team_id, token) -> dict:
    st = api_request(f"{server}/api/game/state?game_id={game_id}&team_id={team_id}", token=token, timeout_sec=5.0)
    return st.get("data") if isinstance(st.get("data"), dict) else st


def run_match_flow(server, match_id, team_id, token, solver_cmd, solver_display, args) -> None:
    name, qs = match_questions(server, token, match_id)
    print("=" * 80)
    print(f"  🏁 MATCH {match_id}{(' — ' + name) if name else ''}: {len(qs)} câu")
    print("=" * 80)
    if not qs and not args.list:
        started = time.monotonic()
        try:
            while not qs:
                start = MATCH_START[0]
                left = None
                try:
                    if start:
                        left = datetime.fromisoformat(str(start).replace("Z", "+00:00")).timestamp() - time.time()
                except ValueError:
                    left = None
                text = (f"  ⏳ Match {match_id} PENDING · bắt đầu sau {fmt_left(left)}" if left and left > 0 else
                        f"  ⏳ Match {match_id} chưa có câu nào; chờ BTC mở · đã chờ {fmt_left(time.monotonic() - started)}")
                status_line(text + "   (Ctrl+C để dừng)")
                for _ in range(25):   # re-read the question list every 5 s
                    time.sleep(0.2)
                    if left and left > 0:
                        left -= 0.2
                        status_line(f"  ⏳ Match {match_id} PENDING · bắt đầu sau {fmt_left(left)}   (Ctrl+C để dừng)")
                name, qs = match_questions(server, token, match_id)
        except KeyboardInterrupt:
            end_status_line()
            print("⏹  Dừng chờ (Ctrl+C).", flush=True)
            raise SystemExit(130)
        end_status_line()
        print(f"  ✓ Match {match_id}{(' — ' + name) if name else ''}: đã có {len(qs)} câu")
    if not qs:
        print("❌ Không có câu nào thuộc match này (kiểm tra số match và token).")
        return
    if args.list:
        for i, q in enumerate(qs, 1):
            st = question_status(server, q["id"], team_id, token)
            print(f"  {i:>2}. {str(q.get('name')):<6} {q['id']}  trạng thái={st.get('status') or st.get('error')}"
                  f"  ngày={st.get('day')}")
        return
    start = 0
    if args.from_q:
        key = args.from_q.strip().lower()
        for i, q in enumerate(qs):
            if str(q.get("name", "")).lower() == key or str(i + 1) == key or q["id"] == args.from_q.strip():
                start = i
                break
        else:
            print(f"❌ Không thấy câu '{args.from_q}' trong match {match_id}.")
            return
    results = []
    for i, q in enumerate(qs[start:], start + 1):
        gid, qname = q["id"], str(q.get("name") or q["id"])
        st = question_status(server, gid, team_id, token)
        if st.get("status") == "finished" and not WAIT_NEXT_ROUND:
            print(f"\n⏭  Câu {i}/{len(qs)} {qname}: đã kết thúc, bỏ qua (thêm --wait-next-round để chờ vòng mới).")
            results.append((qname, gid, "bỏ qua (đã kết thúc)", None))
            continue
        if WAIT_NEXT_ROUND and st.get("status") == "in_progress":
            # Joining mid-game means default roles and missing days; wait for this question's next round instead.
            print(f"\n⏳ Câu {i}/{len(qs)} {qname}: đang chạy dở (ngày {st.get('day')}); chờ vòng mới để chơi từ đầu...")
            while st.get("status") == "in_progress":
                time.sleep(5)
                st = question_status(server, gid, team_id, token)
        print(f"\n▶  Câu {i}/{len(qs)} {qname} ({gid})")
        client_event("MATCH_QUESTION_START", match=match_id, question=qname, game=gid)
        try:
            res = play_single_match(server=server, game_id=gid, team_id=team_id, token=token, solver_cmd=solver_cmd,
                                    solver_display=solver_display, timeout_sec=args.time, margin_sec=args.margin,
                                    match_title=f"MATCH {match_id} — {qname} ({i}/{len(qs)})")
        except KeyboardInterrupt:
            raise
        except Exception as ex:  # noqa: BLE001 - one broken question must not stop the match
            client_event("MATCH_QUESTION_ERROR", match=match_id, question=qname, game=gid, error=str(ex))
            print(f"❌ Câu {qname} lỗi: {ex}; chuyển sang câu sau.")
            results.append((qname, gid, f"lỗi: {ex}", None))
            continue
        if not res or res.get("error"):
            results.append((qname, gid, f"lỗi: {(res or {}).get('error', 'không rõ')}", None))
            continue
        ranking = [str(x) for x in (res.get("ranking") or [])]
        keys = [team_id, str(token_claims(token).get("id"))]  # BTC ranks by numeric team id (JWT "id")
        key = next((k for k in keys if k in ranking), team_id)
        details = res.get("detail") or {}
        detail = details.get(key) or details.get(team_id) or {}
        rank = ranking.index(key) + 1 if key in ranking else None
        results.append((qname, gid, f"hạng {rank}/{len(ranking)}" if rank else "xong", detail))
    print("\n" + "=" * 80)
    print(f"  📋 TỔNG KẾT MATCH {match_id} — đội {team_id}")
    print("=" * 80)
    for qname, gid, state, detail in results:
        tcs = ""
        if detail:
            tcs = " | TC " + "/".join(str(detail.get(k, "?")) for k in (
                "distinct_types", "cumulative_daily_types", "total_servings"))
        print(f"  {qname:<6} {state}{tcs}")


def _run_client(args, parser):
    global STREAM_SUBMIT, WAIT_NEXT_ROUND, PRACTICE_RESET, BTC_MODE
    STREAM_SUBMIT = bool(args.stream_submit)
    WAIT_NEXT_ROUND = bool(args.wait_next_round)
    PRACTICE_RESET = bool(args.practice_reset)
    if args.margin < 0:
        parser.error("--margin phải >= 0; dùng --margin 0 để tắt margin")
    if args.time is None:
        # hexudon_m2 caps its own budget at the day deadline, so 999 means "the whole day"; other solvers may take
        # --time literally, so they keep the old 1.5 s default.
        picked = str(args.solver or args.positional_solver or "c8")
        # Other solvers get the live remaining budget of each day ("auto") instead of a fixed number.
        args.time = "999" if ("hexudon_m2" in picked or picked in ("c8", "claude", "claude_c8")) else "auto"
    time_auto = str(args.time).strip().lower() == "auto"
    args.time = 1.5 if time_auto else float(args.time)

    server = args.server.rstrip("/")
    if server.startswith("https://localhost") or server.startswith("https://127.0.0.1"):
        server = server.replace("https://", "http://")
        print(f"💡 Tự động điều chỉnh URL local: {server}")
    team_id = args.team
    if args.token_file:
        args.token = Path(args.token_file).expanduser().read_text().strip()
    token = args.token or os.environ.get("HEXUDON_API_TOKEN") or team_id

    # Xác định solver được chọn
    chosen_solver = args.solver or args.positional_solver or "c8"
    if chosen_solver.strip().lower() == "maxtime" and not args.solver_cmd:
        # solver/maxtime.py: picks sol8 (BTC-style maps) or hexhub (others) and uses the whole day
        solver_cmd = f'"{sys.executable}" "{REPO_ROOT / "solver" / "maxtime.py"}" --margin {args.margin}'
        solver_display = "⏱️ maxtime (tự chọn solver theo map, dùng tối đa thời gian ngày)"
    elif time_auto and args.solver_cmd:
        inner_cmd, inner_display = resolve_solver(chosen_solver, args.solver_cmd, "{time}")
        if inner_cmd:
            solver_cmd = (f'"{sys.executable}" "{REPO_ROOT / "solver" / "maxtime.py"}" '
                          f'--margin {args.margin} --inner {shlex.quote(inner_cmd)}')
            solver_display = f"⏱️ maxtime (tối đa thời gian ngày) ← {inner_display}"
        else:
            solver_cmd, solver_display = inner_cmd, inner_display
    elif time_auto:
        # For a player's standalone solver binary, pass the live per-day budget
        # directly so online_pvp_client.py does not need solver/maxtime.py.
        inner_cmd, inner_display = resolve_solver(chosen_solver, None, "{time}")
        solver_cmd = inner_cmd
        solver_display = f"⏱️ Tự căn thời gian theo hạn ngày ← {inner_display}"
    else:
        solver_cmd, solver_display = resolve_solver(chosen_solver, args.solver_cmd, args.time)

    # Site BTC chính thức trả 404 dạng FastAPI {"detail": "Not Found"} cho route không có; server match local trả
    # {"error": ...}. Chỉ khác ở cách gửi vai trò (BTC giữ lần gửi cuối trong pha chọn xe).
    BTC_MODE = fastapi_route_missing(api_request(f"{server}/api/game/route-probe", token=token, timeout_sec=5.0))
    global READ_GAP
    READ_GAP = float(os.environ.get("HEXUDON_READ_GAP", "0.3" if BTC_MODE else "0"))  # BTC: <= ~3.3 GET/s (luật 5/s)
    _NEXT_READ[0] = max(_NEXT_READ[0], time.monotonic() + READ_GAP)  # route-probe vừa là một lần đọc (log 09/12: 5 GET/0,99 s)
    global WRITE_GAP
    WRITE_GAP = float(os.environ.get("HEXUDON_WRITE_GAP", "0.55" if BTC_MODE else "0"))  # BTC: <= ~1.8 POST/s (luật 2/s)
    if args.match:
        run_match_flow(server, args.match, team_id, token, solver_cmd, solver_display, args)
        return
    play_single_match(
        server=server,
        game_id=args.game,
        team_id=team_id,
        token=token,
        solver_cmd=solver_cmd,
        solver_display=solver_display,
        timeout_sec=args.time,
        margin_sec=args.margin,
    )

if __name__ == "__main__":
    main()
