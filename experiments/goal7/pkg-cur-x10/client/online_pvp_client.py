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


def run_streaming_subprocess(
    cmd: str | list[str],
    stdin_payload: str,
    kill_mono_deadline: float,
    on_line,
    on_stderr=None,
) -> int:
    """Run a solver and stream its output without requiring a helper module."""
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
        REPO_ROOT / "claudesolution" / "bin",
        REPO_ROOT / "solver",
        REPO_ROOT / "claudesolution",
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
        if "c8" in b_stem or b_stem == "hexmulti":
            title = f"👑 Claude C8 / Hexmulti ({found_bin.name})"
        elif "c5" in b_stem:
            title = f"🛡️ Claude C5 ({found_bin.name})"
        elif b_stem.startswith("c") and len(b_stem) >= 2 and b_stem[1].isdigit():
            title = f"🧠 Claude {b_stem[:2].upper()} ({found_bin.name})"
        elif b_stem.startswith("sol"):
            title = f"⚡ Codex ({found_bin.name})"
        else:
            title = f"📁 Executable Solver ({found_bin.name})"
        return f"\"{found_bin.resolve()}\" --time {time_sec}", f"{title} [Thời gian: {time_sec}s/ngày]"

    # 2. Kiểm tra nếu người dùng truyền file mã nguồn C++ (.cpp, .cc, .cxx)
    if s_lower.endswith((".cpp", ".cc", ".cxx")) or Path(s_clean).suffix in (".cpp", ".cc", ".cxx"):
        cpp_cand = Path(s_clean)
        if not cpp_cand.is_absolute():
            for d in [Path.cwd(), REPO_ROOT, REPO_ROOT / "claudesolution", REPO_ROOT / "codexsolution"]:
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
    for d in [Path.cwd(), REPO_ROOT, REPO_ROOT / "claudesolution", REPO_ROOT / "codexsolution"]:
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
        "c8": "c8_cluster_auto",
        "claude": "c8_cluster_auto",
        "claude_c8": "c8_cluster_auto",
        "claude_c5": "c5_cluster_chase",
        "hexmulti": "hexmulti",
    }
    for k, v in claude_aliases.items():
        if s_lower in (k, v):
            bin_cand = REPO_ROOT / "claudesolution" / "bin" / v
            bin_exe = REPO_ROOT / "claudesolution" / "bin" / f"{v}.exe"
            target_bin = bin_cand if bin_cand.is_file() else (bin_exe if bin_exe.is_file() else None)
            if not target_bin and v == "hexmulti":
                cpp_src = REPO_ROOT / "claudesolution" / "hexmulti.cpp"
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


def _urllib_exchange(url: str, method: str, body: bytes | None, headers: dict, timeout: float):
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.headers, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


def http_exchange(url: str, method: str, body: bytes | None, headers: dict, timeout: float):
    """One HTTP request -> (status, response headers, raw body bytes). Network failures raise.

    A request on a reused connection that fails before a response arrives is retried once on a fresh connection
    (the server may have closed the idle connection); a duplicate plan or role choice is harmless on the server.
    """
    parsed = urllib.parse.urlsplit(url)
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
    path = root / f"{safe_id}_{stamp}.log"
    stream = path.open("x", encoding="utf-8")
    old_stdout, old_stderr = sys.stdout, sys.stderr
    _DIAGNOSTIC_LOG = stream
    sys.stdout = TeeLogger(old_stdout, "stdout")
    sys.stderr = TeeLogger(old_stderr, "stderr")
    try:
        diagnostic_event("SESSION_START", contest_id=contest_id, team_id=team_id)
        print(f"📋 File log để gửi khi cần debug: {path.resolve()}")
        yield path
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


def _api_request_inner(url, method, data, token, timeout_sec, request_id):
    # This is only a per-request network timeout, not the in-game agent selection limit.
    headers = {"Content-Type": "application/json", "X-Request-ID": request_id}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    body = json.dumps(data, separators=(",", ":")).encode("utf-8") if data is not None else None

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
        self.th = threading.Thread(target=self._run, daemon=True)
        self.th.start()

    def offer(self, actions) -> None:
        with self.cv:
            self.pending = actions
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
                offered = self.pending_mono
            if acts == self.last_sent:
                continue
            left = self.deadline - self.stop_margin - time.monotonic()
            if left <= 0:
                continue  # too late: the final submission takes over
            t_send = time.monotonic()
            code, resp = self._post(acts, min(1.5, max(0.3, left)))
            t_done = time.monotonic()
            data = resp.get("data") if isinstance(resp.get("data"), dict) else resp
            # accepted = HTTP 2xx (as hexudon-api/room/send.py) and no REJECTED status in the body (local server)
            ok = code is not None and 200 <= code < 300 and not (isinstance(data, dict) and data.get("status") in ("REJECTED", "ERROR"))
            if ok:
                self.last_sent, self.last_resp = acts, resp
                self.sent += 1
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
            headers["Authorization"] = f"Bearer {self.token}"
        body = json.dumps({**self.base, "actions": acts}, separators=(",", ":")).encode("utf-8")
        t0 = time.monotonic()
        try:
            code, _, raw_bytes = http_exchange(self.url, "POST", body, headers, timeout)
            raw = raw_bytes.decode("utf-8", "replace")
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
    """Collect solver role updates locally and submit the final choice once.

    Posting a provisional choice can start day zero before role solving finishes.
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

    def stop(self):
        payload = {"game_id": self.game_id, "team_id": self.team_id, "types": list(self.current_types)}
        if self.generation is not None:
            payload["generation"] = self.generation
        result = api_request(self.url, method="POST", data=payload, token=self.token, timeout_sec=1.5)
        if not result.get("error") and not result.get("detail") and result.get("ok") is not False:
            self.last_confirmed_types = list(self.current_types)
            self.sent_count += 1
        return list(self.current_types)


def poll_clock(server, game_id, team_id, token):
    response = api_request(f"{server}/api/game/live?game_id={game_id}&team_id={team_id}", token=token, timeout_sec=1.5)
    if response.get("error") == "Endpoint not found":
        response = api_request(f"{server}/api/game/state?game_id={game_id}&team_id={team_id}", token=token, timeout_sec=1.5)
    return response.get("data") if isinstance(response.get("data"), dict) else response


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
    detail = " ".join(f"{key}={value}" for key, value in fields.items())
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime())
    print(f"[{stamp}] [{event}] {detail}", flush=True)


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
    """Chạy toàn bộ 1 trận đấu 1v1 trên 1 map cụ thể từ Pha 0 đến Ngày 10."""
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

    # Join explicitly before reading the map. The server starts the selection
    # clock only after every contestant has joined.
    joined = api_request(f"{server}/api/game/join", method="POST",
                         data={"game_id": game_id, "team_id": team_id}, token=token)
    join_supported = "error" not in joined
    if not join_supported and str(joined.get("error", "")).strip().lower() == "endpoint not found":
        # Older already-running hosts do not have the explicit lobby endpoint.
        # Keep the client usable against them; their existing selection flow
        # still waits for every team to submit roles.
        print("⚠ Host chưa có API join mới; tiếp tục theo luồng tương thích cũ.")
    elif not join_supported:
        print(f"❌ Không vào được phòng: {joined.get('error')}")
        return {"error": joined.get("error", "Join failed"), "http_status": joined.get("http_status"), "game_id": game_id}
    if join_supported:
        print("⏳ Đã vào phòng. Đang chờ tất cả người chơi tham gia...")
        while True:
            lobby = poll_clock(server, game_id, team_id, token)
            lobby_data = lobby.get("data") if isinstance(lobby.get("data"), dict) else lobby
            phase = lobby_data.get("status", "")
            if phase in ("interrupted", "deleted"):
                return {"error": "Trận bị gián đoạn", "game_id": game_id}
            if phase not in ("waiting_for_players", "waiting", "pending"):
                break
            joined_count = len(lobby_data.get("joined_teams", []))
            waiting_list = lobby_data.get("waiting_for_players", [])
            if waiting_list:
                total_target = len(waiting_list) + joined_count
                print(f"  Đã vào: {joined_count}/{total_target} (người chơi); đang chờ người chơi còn lại...", end="\r", flush=True)
            else:
                total_count = len(lobby_data.get("teams", {})) or joined_count
                print(f"  Đã vào: {joined_count}/{total_count}; đang chờ người chơi còn lại...", end="\r", flush=True)
            time.sleep(0.2)
        print("\n✓ Đã đủ người; bắt đầu pha chọn vai trò xe.")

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
        print("💡 Gợi ý: Hãy tạo trận đấu trên Web Dashboard hoặc gọi POST /api/host/init-match trước.")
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

    # The server starts this deadline after all teams have joined. Use its live
    # remaining time for local type selection; fall back to the map's configured
    # limit for older hosts that do not expose selection_deadline_in.
    selection_state = api_request(
        f"{server}/api/game/day?game_id={game_id}&team_id={team_id}", token=token
    )
    selection_info = selection_state.get("data") if isinstance(selection_state.get("data"), dict) else selection_state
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
    selection_solver_timeout = max(0.05, selection_budget * 0.9)
    print(
        f"  Thời hạn chọn xe theo map: {float(selection_limit):.1f}s; "
        f"còn {selection_budget:.1f}s, dành tối đa {selection_solver_timeout:.1f}s cho solver."
    )

    # Cập nhật game_id thực tế nếu được chuyển tiếp (ví dụ tham gia qua Tournament ID)
    real_gid = cfg_resp.get("game_id") or config_data.get("game_id")
    if real_gid and real_gid != game_id:
        print(f"  📌 Nhận diện giải đấu: Đã tự động kết nối vào đúng trận của bạn: '{real_gid}'")
        game_id = real_gid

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
    print("  Đang chọn đội hình; chỉ gửi lựa chọn cuối cùng trước hạn.")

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
    final_types = type_submitter.stop()
    if type_submitter.last_confirmed_types is None:
        print("❌ Server chưa xác nhận lựa chọn xe; kiểm tra kết nối hoặc thời hạn chọn xe.")
        return {"error": "Role selection not confirmed", "game_id": game_id}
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

    # 3. Vòng lặp các ngày thi đấu
    print("\n[3/4] BẮT ĐẦU 10 NGÀY THI ĐẤU & CẠNH TRANH LƯU LƯỢNG ĐƯỜNG (TRAFFIC)")
    current_day = 0
    x_history = []
    solver_state = None  # x5b: state of the plan submitted on the previous day (None after any fallback)

    while current_day < total_days:
        print(f"\n--- 📅 NGÀY {current_day} / {total_days - 1} (Số bước: {day_steps[current_day]}) ---")

        # Lấy day info (vị trí xe, xăng, và bảng traffic mới tính lại)
        t_day_req = time.time()  # x5b: request send time; the server clock deadline is >= t_day_req + day_deadline_in
        day_resp = api_request(f"{server}/api/game/day?game_id={game_id}&team_id={team_id}", token=token)
        day_data = day_resp.get("data") if isinstance(day_resp.get("data"), dict) else day_resp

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

        print(f"  Vị trí các xe hiện tại : {[a.get('pos') for a in agents]}")
        print(f"  Mức xăng còn lại       : {[a.get('fuel') for a in agents]}")
        print(f"  Tình hình tắc đường    : {busy} ô đường bận (Busy - tốc độ x1/2) | {jammed} ô kẹt xe (Jammed - tốc độ x1/4)")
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
            print(f"  Đang tính toán với {solver_display}...")
            payload = {
                "game_id": game_id,
                "responses": {
                    "config": {"status": 200, "data": config_data},
                    "day": {"status": 200, "data": day_data},
                },
                "x_history": x_history,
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
                last_err_lines = []
                practice = bool(config_data.get("is_practice") or day_data.get("is_practice"))
                streamer = (StreamSubmitter(f"{server}/api/game/actions",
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
                                    # Solvers stream improving plans; the server keeps the latest valid one.
                                    if streamer is not None:
                                        streamer.offer(candidate)
                        except Exception:
                            pass
                    return False

                def _on_err(line: str) -> bool:
                    last_err_lines.append(line)
                    if len(last_err_lines) > 5:
                        last_err_lines.pop(0)

                kill_mono = solver_deadline_mono
                try:
                    run_streaming_subprocess(cmd_to_run, json.dumps(payload), kill_mono, _on_line, on_stderr=_on_err)
                finally:
                    if streamer is not None:
                        last_streamed_actions[0], last_streamed_response[0] = streamer.close()
                        client_event("STREAM_SUBMIT_DONE", game=game_id, team=team_id, day=current_day, posts=streamer.sent)

                if latest_actions[0]:
                    actions = latest_actions[0]
                    pending_state = latest_state[0]  # the state that belongs to the plan being submitted
                    if last_err_lines:
                        last_err_line = last_err_lines[-1]
                        print(f"  📊 {last_err_line}")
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
        print(f"  ✓ Đã tính xong ({calc_time:.3f}s | Kế hoạch: {len(actions)} xe). Đang nộp lệnh lên server...")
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
        submit_url = f"{server}/api/game/actions"
        post_budget = max(0.3, float(day_budget) - calc_time)
        if solver_cmd and last_streamed_actions[0] == actions:
            # This exact final plan has already been submitted from the stream.
            sub_resp = last_streamed_response[0] or {}
        else:
            sub_resp = api_request(submit_url, method="POST", data=submit_payload, token=token,
                                   timeout_sec=min(5.0, post_budget))
        sub_data = sub_resp.get("data") if isinstance(sub_resp.get("data"), dict) else sub_resp
        # If the response was lost, check server state and retry the exact same payload.
        if sub_resp.get("error"):
            client_event("SUBMIT_RESPONSE_LOST", game=game_id, team=team_id, day=current_day,
                         error=sub_resp.get("error"))
            confirm = api_request(f"{server}/api/game/day?game_id={game_id}&team_id={team_id}", token=token,
                                  timeout_sec=min(2.0, post_budget))
            confirm_data = confirm.get("data") if isinstance(confirm.get("data"), dict) else confirm
            if can_retry_submission(submit_payload, confirm_data):
                client_event("SUBMIT_RETRY", game=game_id, team=team_id, day=current_day)
                sub_resp = api_request(submit_url, method="POST", data=submit_payload, token=token,
                                       timeout_sec=min(2.0, max(0.3, float(confirm_data.get("day_deadline_in", 1.0)))))
                sub_data = sub_resp.get("data") if isinstance(sub_resp.get("data"), dict) else sub_resp
        submission_status = sub_resp.get("submission_status") or sub_data.get("status") or "UNKNOWN"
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
        solver_state = pending_state if accepted else None  # x5b
        completed_day = current_day
        if sub_resp.get("advanced"):
            next_d = sub_resp.get("next_day")
            print(f"  ✓ Cả 2 bạn đã nộp đủ! Máy chủ đã tính toán lại lưu lượng đường và bước sang Ngày {next_d}!")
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
                    print(f"  ✓ Bạn đối thủ đã nộp xong! Server đã cập nhật Traffic chung và chuyển sang Ngày {new_day}!")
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

    for idx, t in enumerate(ranking, 1):
        dt = detail.get(t, {})
        crown = "🥇" if idx == 1 else ("🥈" if idx == 2 else "🥉")
        print(f"{crown} Hạng {idx}: Đội '{t}'")
        print(f"     + TC1 (Số nhãn hiệu mì ăn được): {dt.get('distinct_types', 0)}")
        print(f"     + TC2 (Tổng nhãn hiệu theo ngày) : {dt.get('cumulative_daily_types', 0)}")
        print(f"     + TC3 (Tổng số bát mì đã ăn)    : {dt.get('total_servings', 0)}")

    print(f"\n📺 Link Replay trận này: {server}/replay?game_id={game_id}")
    return {"game_id": game_id, "ranking": ranking, "detail": detail}


def run_tournament_flow(
    server: str,
    tourn_id: str,
    team_id: str,
    token: str | None,
    solver_cmd: str | None,
    solver_display: str,
    timeout_sec: float,
    margin_sec: float = 0.0,
) -> None:
    """Tự động thi đấu liên tục toàn bộ giải đấu Swiss Stage & Playoffs cho đến khi trao cúp vô địch."""
    report_url = f"{server}/swiss/?t={tourn_id}"
    print("=" * 80)
    print("  🏆 IUHEXUDON TOURNAMENT AUTO-RUNNER (SWISS & PLAYOFFS ONLINE)")
    print("=" * 80)
    print(f"Máy chủ thi đấu : {server}")
    print(f"Mã giải đấu     : {tourn_id}")
    print(f"Đội của bạn     : {team_id}")
    print(f"Thuật toán      : {solver_display}")
    print(f"🔗 LINK TRỰC TIẾP: 👉 {report_url}")
    print("-" * 80)
    print("🚀 BẢNG ĐẤU & BẢNG XẾP HẠNG CẬP NHẬT THEO THỜI GIAN THỰC (REALTIME):")
    print(f"   • Mở link trên trình duyệt để theo dõi diễn biến trực tiếp: {report_url}")
    print("   • Tự động thi đấu tất cả các vòng Thụy Sĩ (Swiss Stage 1, 2, 3...).")
    print("   • Tự động bốc thăm và chuyển vòng khi tất cả thí sinh hoàn thành.")
    print("   • Tự động tiến vào Vòng Loại Trực Tiếp Playoffs (Bán Kết, Chung Kết).")
    print("=" * 80 + "\n")

    played_games: set[str] = set()
    last_wait_msg = ""

    while True:
        # Contestants read status; administrative controls stay with the host.
        step_resp = api_request(f"{server}/api/tournament/status?tournament_id={tourn_id}", token=token)
        if step_resp.get("http_status") in (401, 403, 404):
            print(f"❌ Không thể tiếp tục giải: {step_resp.get('error')}")
            return
        t_data = step_resp.get("data") if step_resp.get("ok") else None
        if not t_data:
            t_resp = api_request(f"{server}/api/tournament/status?tournament_id={tourn_id}", token=token)
            t_data = t_resp.get("data") if t_resp.get("ok") else None

        if not t_data:
            print(f"❌ Không thể lấy thông tin giải đấu '{tourn_id}'! Thử lại sau 3s...")
            time.sleep(3.0)
            continue

        stage = t_data.get("stage", "swiss")
        cur_round = t_data.get("current_round", 0)
        total_rounds = t_data.get("total_swiss_rounds", 3)

        # Kiểm tra nếu giải đấu đã kết thúc hoàn toàn
        if stage == "finished":
            break

        # 2. Tìm trận đấu hiện tại của đội mình
        my_active_match = None
        current_stage_label = ""

        if stage == "swiss":
            current_stage_label = f"Vòng {cur_round} / {total_rounds} (Swiss Stage)"
            swiss_rounds = t_data.get("swiss_rounds", [])
            if swiss_rounds:
                cur_r = swiss_rounds[-1]
                for m in cur_r.get("matches", []):
                    if m.get("team1") == team_id or m.get("team2") == team_id:
                        if m.get("game_id") not in played_games and m.get("status") != "finished":
                            my_active_match = m
                            break

        elif stage == "playoffs":
            playoffs_matches = t_data.get("playoffs_bracket", {}).get("matches", {})
            for bracket_stage, m_list in playoffs_matches.items():
                for m in m_list:
                    if m.get("team1") == team_id or m.get("team2") == team_id:
                        if m.get("game_id") not in played_games and m.get("status") != "finished":
                            my_active_match = m
                            current_stage_label = f"Vòng Playoffs ({m.get('label', bracket_stage)})"
                            break
                if my_active_match:
                    break

        # 3. Nếu có trận của mình cần đấu ngay
        if my_active_match:
            gid = my_active_match["game_id"]
            opp = my_active_match["team2"] if my_active_match["team1"] == team_id else my_active_match["team1"]
            opp_name = my_active_match.get("team2_name") if my_active_match["team1"] == team_id else my_active_match.get("team1_name")
            map_name = my_active_match.get("map_name", "Q1")

            print("\n" + "#" * 80)
            print(f"  🥊 BẮT ĐẦU TRẬN ĐẤU: {current_stage_label}")
            print(f"  • Đối thủ : {opp_name or opp}")
            print(f"  • Bản đồ  : {map_name} | Game ID: {gid}")
            print(f"  • Link Live Bracket & Rank: {report_url}")
            print("#" * 80 + "\n")

            match_res = play_single_match(
                server=server,
                game_id=gid,
                team_id=team_id,
                token=token,
                solver_cmd=solver_cmd,
                solver_display=solver_display,
                timeout_sec=timeout_sec,
                margin_sec=margin_sec,
                match_title=f"GIẢI ĐẤU [{tourn_id}]: {current_stage_label} - BẢN ĐỒ '{map_name}'",
            )
            if not isinstance(match_res, dict) or match_res.get("error"):
                print("❌ Trận chưa hoàn tất; không đánh dấu đã thi hoặc chuyển vòng.")
                return
            played_games.add(gid)

            # Báo server kiểm tra và tự động cập nhật / chuyển vòng nếu tất cả cặp đấu đã xong
            api_request(f"{server}/api/tournament/status?tournament_id={tourn_id}", token=token)
            print(f"\n✓ Hoàn tất trận đấu ({gid})! Đang kiểm tra tiến độ toàn giải...")
            print(f"🔗 Xem trực tiếp cập nhật bảng đấu & thứ hạng: {report_url}")
            continue

        # 4. Nếu chưa có trận đấu tiếp theo của mình (đang chờ các bạn khác hoặc vòng khác)
        waiting_msg = ""
        if stage == "swiss":
            waiting_msg = f"⏳ Bạn đã xong trận Vòng {cur_round}. Đang chờ thí sinh khác hoàn thành để bốc thăm Vòng {cur_round + 1}...\n   👉 Xem diễn biến trực tiếp: {report_url}"
        elif stage == "playoffs":
            waiting_msg = f"⏳ Đang chờ các cặp đấu Playoffs khác hoàn thành để xác định đối thủ tiếp theo...\n   👉 Xem diễn biến trực tiếp: {report_url}"

        if waiting_msg != last_wait_msg:
            print(f"\n{waiting_msg}")
            last_wait_msg = waiting_msg
        else:
            print(".", end="", flush=True)

        time.sleep(.25)

    # 5. GIẢI ĐẤU ĐÃ KẾT THÚC HOÀN TOÀN!
    print("\n\n" + "=" * 80)
    print("  👑 GIẢI ĐẤU ĐÃ HOÀN TẤT TOÀN BỘ (TOURNAMENT FINISHED)! 👑")
    print("=" * 80)
    final_data = api_request(f"{server}/api/tournament/status?tournament_id={tourn_id}", token=token).get("data", {})
    p_bracket = final_data.get("playoffs_bracket", {})
    champion = p_bracket.get("champion") or "Chưa xác định"
    runner_up = p_bracket.get("runner_up") or "Chưa xác định"
    third_place = p_bracket.get("third_place") or "Chưa xác định"

    print(f"🥇 ĐỘI VÔ ĐỊCH (CHAMPION)   : 👑 {champion}")
    print(f"🥈 ĐỘI Á QUÂN (RUNNER-UP)   : 🥈 {runner_up}")
    print(f"🥉 HẠNG BA (THIRD PLACE)    : 🥉 {third_place}")
    print("-" * 80)

    standings = final_data.get("standings", [])
    if standings:
        print("📊 BẢNG XẾP HẠNG CHUNG CUỘC GIẢI ĐẤU:")
        for s in standings:
            tag = "🧑‍💻" if not s.get("is_bot") else "🤖"
            star = " ⭐ (BẠN)" if s.get("id") == team_id else ""
            print(f"   #{s.get('rank')} {tag} {s.get('name')}: {s.get('points')} điểm (W={s.get('wins')}, L={s.get('losses')}) | TC1={s.get('tc1_total')} | TC3={s.get('tc3_total')}{star}")

    report_url = f"{server}/swiss/?t={tourn_id}"
    print("\n" + "=" * 80)
    print("🎉 CHÚC MỪNG BẠN ĐÃ HOÀN THÀNH TOÀN BỘ GIẢI ĐẤU!")
    print(f"🔗 XEM KẾT QUẢ CHI TIẾT, BẢNG ĐIỂM, SƠ ĐỒ NHÁNH ĐẤU & REPLAY TRỰC TIẾP TẠI:")
    print(f"   👉 {report_url}")
    print("=" * 80 + "\n")


def run_battle_royale_flow(
    server: str,
    battle_id: str,
    team_id: str,
    token: str | None,
    solver_cmd: str | None,
    solver_display: str,
    timeout_sec: float,
    margin_sec: float = 0.0,
) -> None:
    """Tự động thi đấu Battle Royale liên tục qua tất cả các map cho đến khi xếp hạng chung cuộc."""
    print("=" * 80)
    print("  🔥 IUHEXUDON BATTLE ROYALE AUTO-RUNNER (HỖN CHIẾN NHIỀU MAP) 🔥")
    print("=" * 80)
    print(f"Máy chủ thi đấu : {server}")
    print(f"Mã phòng đấu    : {battle_id}")
    print(f"Đội của bạn     : {team_id}")
    print(f"Thuật toán      : {solver_display}")
    print("-" * 80)
    print("🚀 ĐẤU HỖN CHIẾN CHIA SẺ TRAFFIC & XẾP HẠNG THEO TỔNG TRỌNG SỐ TỪNG MAP:")
    print("   • Tự động thi đấu qua toàn bộ các map trong playlist giải đấu.")
    print("   • Thứ hạng từng map quyết định điểm xếp hạng (Top 1 được điểm cao nhất).")
    print("   • Tự động bước sang map kế tiếp khi hoàn thành 10 ngày.")
    print("=" * 80 + "\n")

    played_games = set()
    while True:
        clock = poll_clock(server, battle_id, team_id, token)
        if clock.get("http_status") in (401, 403, 404):
            print(f"❌ Không thể tiếp tục phòng: {clock.get('error')}")
            return
        phase = clock.get("contest_phase") or clock.get("status")
        if phase == "finished":
            break
        if phase in ("interrupted", "deleted"):
            print("❌ Phòng bị gián đoạn; cần host xử lý trước khi thi tiếp.")
            return
        canonical = clock.get("game_id")
        if not canonical or canonical == battle_id or phase in ("pending", "map_transition") or canonical in played_games:
            time.sleep(clock_poll_delay(clock))
            continue
        result = play_single_match(server=server, game_id=canonical, team_id=team_id, token=token,
                                   solver_cmd=solver_cmd, solver_display=solver_display,
                                   timeout_sec=timeout_sec, margin_sec=margin_sec,
                                   match_title=f"BATTLE ROYALE [{battle_id}] — {canonical}")
        if not isinstance(result, dict) or result.get("error"):
            print(f"❌ Chưa hoàn tất map: {(result or {}).get('error', 'Mất đồng bộ')}")
            return
        played_games.add(canonical)
        # The room's monotonic transition clock controls the next map.
        # No additional fixed client delay or repeated full summary requests.

    # Giải đấu Battle Royale đã kết thúc!
    print("\n\n" + "=" * 80)
    print("  👑 KẾT THÚC GIẢI ĐẤU HỖN CHIẾN BATTLE ROYALE CHUNG CUỘC! 👑")
    print("=" * 80)
    final_resp = api_request(f"{server}/api/battle-royale/status?game_id={battle_id}", token=token)
    final_data = final_resp.get("data", {})
    overall_lb = final_data.get("overall_leaderboard", [])

    if overall_lb:
        top1 = overall_lb[0]
        top2 = overall_lb[1] if len(overall_lb) > 1 else None
        top3 = overall_lb[2] if len(overall_lb) > 2 else None

        print(f"👑 NHÀ VÔ ĐỊCH (CHAMPION)   : 🥇 {top1.get('name')} (TC1={top1.get('total_tc1')} | TC2={top1.get('total_tc2')} | TC3={top1.get('total_tc3')} udon)")
        if top2:
            print(f"🥈 Á QUÂN (RUNNER-UP)       : 🥈 {top2.get('name')} (TC1={top2.get('total_tc1')} | TC2={top2.get('total_tc2')} | TC3={top2.get('total_tc3')} udon)")
        if top3:
            print(f"🥉 HẠNG BA (THIRD PLACE)    : 🥉 {top3.get('name')} (TC1={top3.get('total_tc1')} | TC2={top3.get('total_tc2')} | TC3={top3.get('total_tc3')} udon)")
        print("-" * 80)

        print("📊 BẢNG XẾP HẠNG CHUNG CUỘC TOÀN BỘ CÁC MAP (TỔNG TC1 > TC2 > TC3):")
        print(f"{'Hạng':<6} {'Đội Thi Đấu':<24} {'Tổng TC1':<10} {'Tổng TC2':<10} {'Tổng TC3':<12} {'Điểm Trọng Số':<14} {'Map Thắng':<10}")
        print("-" * 80)
        for s in overall_lb:
            star = " ⭐ (BẠN)" if s.get("team_id") == team_id else ""
            t_name = (s.get("name") or s.get("team_id"))[:22]
            print(f"#{s.get('rank'):<5} {t_name:<24} {s.get('total_tc1'):<10} {s.get('total_tc2'):<10} {s.get('total_tc3'):<12} {s.get('total_points', 0):<14} {s.get('map_wins', 0):<10}{star}")

    map_results = final_data.get("map_results", [])
    if map_results:
        print("\n📺 LINK XEM LẠI REPLAY TỪNG BẢN ĐỒ:")
        for mr in map_results:
            print(f"   👉 Map {mr.get('map_index', 0) + 1} ({mr.get('map_name')}): {server}{mr.get('replay_url')}")

    print("=" * 80 + "\n")


def main():
    parser = argparse.ArgumentParser(
        description="IUHEXUDON Online PvP Client (Thi đấu 1v1 đối kháng trực tiếp qua API - Hỗ trợ cả 1 map hoặc chuỗi nhiều map)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Ví dụ câu lệnh thi đấu:
  1. Thi đấu chuỗi nhiều map (BO3, BO5 hoặc danh sách map):
     python3 online_pvp_client.py ./solution --server http://localhost:8000 --series pvp_series_01 --team TEAM_A
     python online_pvp_client.py solution.exe --server http://localhost:8000 --series pvp_series_01 --team TEAM_B
     python3 online_pvp_client.py hexmulti --server http://localhost:8000 --series bo3_live --maps Q1,Q2,Q3 --team TEAM_A

  2. Thi đấu 1 map đơn lẻ:
     python3 online_pvp_client.py ./solution --server http://localhost:8000 --game match_01 --team TEAM_A
     python online_pvp_client.py solution.exe --server http://localhost:8000 --game match_01 --team TEAM_B
     python3 online_pvp_client.py -s c8 --server http://localhost:8000 --game match_01 --team TEAM_A

  3. Script Python, Bash và bundle có dependency:
     python3 online_pvp_client.py -s ./solution.py --server URL --game ID --team TEAM
     python3 online_pvp_client.py -s ./run.sh --server URL --game ID --team TEAM
     python3 online_pvp_client.py --solver-cmd 'python3 ./solver.py --mode fast' --server URL --game ID --team TEAM
     python3 online_pvp_client.py -s ./bundle/run.sh --solution-bundle ./bundle --solution-entrypoint run.sh --server URL --game ID --team TEAM
        """
    )
    parser.add_argument(
        "positional_solver",
        nargs="?",
        default=None,
        help="Đường dẫn file executable (vd: ./solution, hexmulti trên Linux hoặc solution.exe trên Windows), hoặc alias (c8, c5, codex, custom...)"
    )
    parser.add_argument("--server", type=str, default="http://localhost:8000", help="Địa chỉ máy chủ thi đấu")
    parser.add_argument("--game", type=str, default="online_match_01", help="Mã trận đấu hoặc Series ID")
    parser.add_argument("--series", type=str, default=None, help="Mã chuỗi trận đấu nhiều map (Series ID)")
    parser.add_argument("--maps", type=str, default=None, help="Danh sách các map thi đấu (vd: Q1,Q2,Q3 hoặc BO3, BO5)")
    parser.add_argument("--team", type=str, required=True, help="Tên đội của bạn (vd: friend_A hoặc friend_B)")
    parser.add_argument("--token", type=str, default=None, help="Mã Token bảo mật (tùy chọn)")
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
        "--time", type=str, default="1.5",
        help="Hạn thời gian tính toán cho mỗi ngày (giây, mặc định 1.5s). "
             "'auto' = client tự căn ngân sách còn lại của ngày; alias nội bộ có thể cần thư mục solver"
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
    with client_log_session(args.series or args.game, args.team):
        return _run_client(args, parser)


def _run_client(args, parser):
    global STREAM_SUBMIT
    STREAM_SUBMIT = bool(args.stream_submit)
    if args.margin < 0:
        parser.error("--margin phải >= 0; dùng --margin 0 để tắt margin")
    time_auto = str(args.time).strip().lower() == "auto"
    args.time = 1.5 if time_auto else float(args.time)

    server = args.server.rstrip("/")
    if server.startswith("https://localhost") or server.startswith("https://127.0.0.1"):
        server = server.replace("https://", "http://")
        print(f"💡 Tự động điều chỉnh URL local: {server}")
    team_id = args.team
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

    # Kiểm tra xem đang thi đấu chuỗi nhiều map (Series) hay 1 trận đơn lẻ
    target_id = args.series or args.game
    series_info = None

    # Thử truy vấn Series từ server
    s_resp = api_request(f"{server}/api/host/series?series_id={target_id}", token=token)
    if s_resp.get("status") == "OK" and "matches" in s_resp:
        series_info = s_resp
    elif args.maps:
        # Tự động tạo series mới nếu người dùng chỉ định --maps
        raw_maps = [m.strip() for m in args.maps.split(",") if m.strip()]
        if len(raw_maps) == 1 and raw_maps[0].upper() in ("BO3", "BO-3"):
            raw_maps = ["Q1", "Q2", "Q3"]
        elif len(raw_maps) == 1 and raw_maps[0].upper() in ("BO5", "BO-5"):
            raw_maps = ["Q1", "Q2", "Q3", "Q4", "Q5"]
        elif len(raw_maps) == 1 and raw_maps[0].upper() in ("ALL", "BTC"):
            raw_maps = ["Q1", "Q2", "Q3", "Q4", "Q5"]

        init_s = api_request(f"{server}/api/host/init-series", method="POST", data={
            "series_id": target_id,
            "teams": [team_id, f"opponent_of_{team_id}"],
            "maps": raw_maps,
        }, token=token)
        if init_s.get("ok"):
            series_info = init_s

    # Kiểm tra xem args.game có phải là một Tournament ID hoặc Battle Royale ID không
    is_tournament = False
    tourn_id = None
    is_battle_royale = False
    battle_id = None

    if not series_info and args.game:
        clean_cand = args.game.strip()
        if "_sw_" not in clean_cand and "_po_" not in clean_cand:
            t_chk = api_request(f"{server}/api/tournament/status?tournament_id={clean_cand}", token=token)
            if t_chk.get("ok"):
                is_tournament = True
                tourn_id = clean_cand

        if not is_tournament:
            br_chk = api_request(f"{server}/api/battle-royale/status?game_id={clean_cand}", token=token)
            if br_chk.get("ok"):
                is_battle_royale = True
                battle_id = clean_cand
            elif clean_cand.startswith("br_"):
                # Retry in the battle loop if the initial status request failed.
                is_battle_royale = True
                battle_id = clean_cand

    if is_tournament and tourn_id:
        run_tournament_flow(
            server=server,
            tourn_id=tourn_id,
            team_id=team_id,
            token=token,
            solver_cmd=solver_cmd,
            solver_display=solver_display,
            timeout_sec=args.time,
            margin_sec=args.margin,
        )
    elif is_battle_royale and battle_id:
        run_battle_royale_flow(
            server=server,
            battle_id=battle_id,
            team_id=team_id,
            token=token,
            solver_cmd=solver_cmd,
            solver_display=solver_display,
            timeout_sec=args.time,
            margin_sec=args.margin,
        )
    elif series_info:
        matches = series_info.get("matches", [])
        maps_list = series_info.get("maps", [])
        print("=" * 80)
        print("  🏆 IUHEXUDON - BẮT ĐẦU CHUỖI ĐẤU ĐỐI KHÁNG 1V1 NHIỀU MAP (SERIES)")
        print("=" * 80)
        print(f"Địa chỉ Host : {server}")
        print(f"Mã Chuỗi Đấu : {series_info.get('series_id')}")
        print(f"Đội của bạn  : {team_id}")
        print(f"Thuật toán   : {solver_display}")
        print(f"Số Bản Đồ    : {len(matches)} bản đồ ({', '.join(maps_list)})")
        print("-" * 80)
        print("💡 Hướng dẫn truyền file Solution Executable:")
        print("   • Linux  : python3 online_pvp_client.py ./solution --series MY_SERIES --team MY_TEAM")
        print("   • Windows: python online_pvp_client.py solution.exe --series MY_SERIES --team MY_TEAM")
        print("-" * 80)

        for m in matches:
            m_idx = m["match_idx"]
            m_map = m["map_name"]
            m_gid = m["game_id"]
            match_res = play_single_match(
                server=server,
                game_id=m_gid,
                team_id=team_id,
                token=token,
                solver_cmd=solver_cmd,
                solver_display=solver_display,
                timeout_sec=args.time,
                margin_sec=args.margin,
                match_title=f"TRẬN {m_idx}/{len(matches)}: BẢN ĐỒ '{m_map}' (Game ID: {m_gid})",
            )
            if not isinstance(match_res, dict) or match_res.get("error"):
                print("❌ Trận chưa hoàn tất; dừng Series để tránh báo kết quả nhầm.")
                return
            print(f"\n✓ Hoàn thành Bản đồ {m_map}!")
            if m_idx < len(matches):
                print("⏳ Đang kết nối bản đồ tiếp theo...")

        # Tổng kết toàn bộ Series
        print("\n" + "=" * 80)
        print("  🏆 KẾT QUẢ CHUNG CUỘC TOÀN BỘ CHUỖI ĐẤU (SERIES FINAL RESULT) 🏆")
        print("=" * 80)
        final_s = api_request(f"{server}/api/host/series?series_id={target_id}", token=token)
        if final_s.get("status") == "OK":
            team_wins = final_s.get("team_wins", {})
            team_scores = final_s.get("team_scores", {})
            leader = final_s.get("leader")
            if leader and leader != "DRAW":
                print(f"👑 ĐỘI VÔ ĐỊCH SERIES: Đội '{leader}'!")
            elif leader == "DRAW":
                print("🤝 KẾT QUẢ CHUNG CUỘC SERIES: HÒA NHAU!")

            print("\n📊 TỶ SỐ TRẬN THẮNG TOÀN SERIES:")
            for t, w in team_wins.items():
                print(f"   • Đội '{t}': {w} trận thắng")

            print("\n📈 BẢNG TỔNG HỢP TIÊU CHÍ TOÀN BỘ CÁC MAP:")
            for t, sc in team_scores.items():
                print(f"   • Đội '{t}': Tổng TC1 = {sc.get('tc1_total', 0)} | Tổng TC2 = {sc.get('tc2_total', 0)} | Tổng TC3 = {sc.get('tc3_total', 0)}")

            print("\n📺 Xem lại Replay từng map trong Series:")
            for m in final_s.get("matches", []):
                print(f"   👉 Trận {m.get('match_idx')} ({m.get('map_name')}): {server}{m.get('replay_url')}")
        print("=" * 80)
    else:
        # Chạy 1 trận đơn lẻ như bình thường
        res = play_single_match(
            server=server,
            game_id=args.game,
            team_id=team_id,
            token=token,
            solver_cmd=solver_cmd,
            solver_display=solver_display,
            timeout_sec=args.time,
            margin_sec=args.margin,
        )

        # Kiểm tra xem trận vừa đấu có thuộc Giải đấu Swiss Stage & Playoffs không
        try:
            tid_cand = args.game
            t_status = api_request(f"{server}/api/tournament/status?tournament_id={tid_cand}", token=token)
            if not t_status.get("ok"):
                if "_sw_" in args.game:
                    tid_cand = args.game.split("_sw_")[0]
                    t_status = api_request(f"{server}/api/tournament/status?tournament_id={tid_cand}", token=token)
                elif "_po_" in args.game:
                    tid_cand = args.game.split("_po_")[0]
                    t_status = api_request(f"{server}/api/tournament/status?tournament_id={tid_cand}", token=token)

            if t_status.get("ok") and "data" in t_status:
                t_data = t_status["data"]
                print("\n" + "=" * 80)
                print(f"  🏆 THÔNG TIN GIẢI ĐẤU: {t_data.get('title', tid_cand)}")
                print("=" * 80)
                stage_str = "VÒNG THỤY SĨ (SWISS STAGE)" if t_data.get("stage") == "swiss" else "VÒNG LOẠI TRỰC TIẾP (PLAYOFFS)"
                print(f"• Giai đoạn hiện tại  : {stage_str} (Vòng {t_data.get('current_round')} / {t_data.get('total_swiss_rounds')})")
                print(f"• Tổng số đội thi đấu : {t_data.get('total_teams')} đội")

                standings = t_data.get("standings", [])
                if standings:
                    print("\n📊 BẢNG XẾP HẠNG GIẢI ĐẤU CẬP NHẬT:")
                    for s in standings[:10]:
                        tag = "🧑‍💻" if not s.get("is_bot") else "🤖"
                        star = " ⭐ (BẠN)" if s.get("id") == team_id else ""
                        print(f"   #{s.get('rank')} {tag} {s.get('name')}: {s.get('points')} điểm (W={s.get('wins')}, L={s.get('losses')}) | TC1={s.get('tc1_total')} | TC3={s.get('tc3_total')}{star}")

                # Tìm trận tiếp theo của đội nếu vòng tiếp theo đã bốc thăm
                swiss_rounds = t_data.get("swiss_rounds", [])
                has_next = False
                if swiss_rounds:
                    cur_r = swiss_rounds[-1]
                    for m in cur_r.get("matches", []):
                        if (m.get("team1") == team_id or m.get("team2") == team_id) and m.get("status") != "finished":
                            opp = m.get("team2") if m.get("team1") == team_id else m.get("team1")
                            print(f"\n🎯 TRẬN ĐẤU TIẾP THEO CỦA BẠN: Vòng {cur_r.get('round')} (Bản đồ: {cur_r.get('map_name')})")
                            print(f"   👉 Đối thủ tiếp theo: {opp}")
                            print(f"   👉 Chạy lệnh tiếp theo:")
                            print(f"      python3 online_pvp_client.py ./solution --server {server} --game {tid_cand} --team {team_id}")
                            has_next = True
                            break

                if not has_next:
                    if t_data.get("current_round", 0) < t_data.get("total_swiss_rounds", 3):
                        print("\n💡 Gợi ý: Hãy bấm nút '▶️ Chốt Vòng & Bốc Thăm Vòng Tiếp Theo' trên Web Dashboard để tạo vòng đấu kế tiếp!")
                    else:
                        print("\n🔥 Swiss Stage đã hoàn tất! Hãy bấm 'Bắt Đầu Vòng Playoffs' trên Web Dashboard để bước vào Tứ Kết / Bán Kết / Chung Kết!")
                print("=" * 80)
        except Exception:
            pass


if __name__ == "__main__":
    main()
