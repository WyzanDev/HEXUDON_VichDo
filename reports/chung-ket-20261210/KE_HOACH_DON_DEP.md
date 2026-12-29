# Kế hoạch dọn thư mục PROCON (ĐÃ THỰC HIỆN 18/12/2026)

## Kết quả

- Thư mục giảm từ 15 GB xuống khoảng 830 MB. Ổ trống tăng từ 12 GB lên 26 GB.
- Chép sang `chung_ket/` trước, so khớp với `diff -r`, rồi mới xóa hẳn (không qua Thùng rác).
- Bộ test `.venv/bin/python -m pytest -q tests` vẫn cho 348 passed, 3 skipped, trước và sau khi dời.

Khác so với kế hoạch dưới đây, theo quyết định của bạn hoặc do phát hiện thêm khi làm:

- **Đã xóa:** `PROCON.zip`, cùng mọi zip đã có bản giải nén giống hệt (đã kiểm tra từng file). Còn giữ 2 zip log trong `chung_ket/maps/host/` vì không có bản giải nén.
- **Giữ theo ý bạn:**
  - Mã Python nghiên cứu.
  - Token (`secrets/`, `chung_ket/toi/hexudon-tt/token.txt`, `chung_ket/vu/hexthi/config.json`).
  - `external/kietlucvu-20261201`, giữ nguyên chỗ cũ.
  - 3 game thử 9/12, trong `chung_ket/logs/runs_thu_9-12/`.
- **Giữ thêm vì mã nghiên cứu cần:**
  - `build/` (binary C++), `benchmarks/` (fixture cho test), `versions/`, toàn bộ `experiments/`.
  - `.venv/`, vì test chạy bằng nó; chỉ xóa `.venv-ml/`.
  - `artifacts/tt-vn26-20261214` và `artifacts/tt-vn26b-20261214`, vì báo cáo sau chung kết trỏ tới.
  - `external/m2plus-20261202` và `external/src_m2csc-20261202` (mã nguồn m2).
- **Đường dẫn đã sửa:**
  - `experiments/tt_vn26/*.py` và `tests/test_tt_vn26.py` giờ trỏ tới `chung_ket/toi/trongtai-20261209` và `chung_ket/maps/vn-2026`.
  - `bench.py` hết đọc `maps-vn-2026.zip`.
- **Chưa sửa:** ba script kiểm tra một lần trong `reports/tc2-20261214/` còn trỏ tới replay host và các zip đã xóa, nên không chạy lại được. Link trong `docs/history` và nhiều ghi chú memory tới `deliverables/`, `artifacts/` cũ cũng không còn mở được.

---

Bản kế hoạch gốc ngày 18/12/2026 (thư mục khi đó nặng 15 GB, ổ còn khoảng 12 GB):

Mục tiêu: chỉ giữ solver của Vũ (IUH.Brainiac), solver của mình, các thành phần cần để chạy lại, cấu hình map và logs/cấu hình trận chung kết. Những thứ còn lại được dọn.

## Cấu trúc sau khi dọn (đề xuất)

```
PROCON/
├── AGENTS.md, TASK.md, README.md, .agents/, .claude/   # giữ để agent làm việc tiếp
├── chung_ket/
│   ├── toi/            # solver mình chạy ngày 10/12 (hexudon-tt + script 2 máy)
│   ├── vu/             # solver IUH.Brainiac (hexthi) + mã nguồn HEXA
│   ├── maps/           # 15 cấu hình thi + bản đồ host level40_v2, mock14
│   └── logs/           # client logs 9–10/12, trọng tài, máy 2, lịch sử lệnh
├── reports/chung-ket-20261210/   # tổng kết này
└── archive/            # vài zip gốc, nén lại nếu cần giữ
```

## A. GIỮ: di chuyển vào `chung_ket/`

| Nguồn hiện tại | Đích | Ghi chú |
|---|---|---|
| `extract_20261218/WSL_huy/procon/hexudon-tt/` (bỏ `token.txt` và `btc_ca_bundle.pem`) | `chung_ket/toi/hexudon-tt/` | Bản đã chạy ngày 10/12: client, HEXA4U, ALNS (m2), trọng tài |
| `extract_20261218/WSL_huy/procon/*.sh, *.ps1, *.bat, *.py, HUONG_DAN_THI_2MAY.md` | `chung_ket/toi/scripts_2may/` | Script mạng 2 máy và hướng dẫn |
| `PROCON_THI.zip` (8 script, bản 21:59 ngày 9/12) | `chung_ket/toi/scripts_2may/PROCON_THI.zip` | Bản mới nhất của script Windows |
| `deliverables/PROCON_TT.zip` + `.sha256`, `deliverables/hexudon-trongtai-20261209/` | `chung_ket/toi/` | Gói trọng tài gửi đi |
| `hexthi/` (bỏ `config.json` vì có token) + `hexthi.zip` | `chung_ket/vu/` | Solver IUH.Brainiac: M3, HEXA5duo, opp_model, m3server |
| `procon2026-hexa/` + `.zip` | `chung_ket/vu/procon2026-hexa/` | Mã nguồn HEXA/HEXA4U/HEXA5 mà cả hai đội dùng |
| `external/kietlucvu-20261201/` (202 MB) | `chung_ket/vu/kietlucvu-20261201/` | Bản cũ của nhóm Kiệt–Lực–Vũ. **Cần bạn quyết:** giữ hay bỏ |
| `maps-vn-2026/` + `.zip` | `chung_ket/maps/vn-2026/` | 15 cấu hình thi ngày 10/12 |
| `external/host_20261207/hexudon_host_20261207/maps/` (18 MB), `hexudon_40_level_maps.zip`, `maps.zip` | `chung_ket/maps/` | Bản đồ host để chạy offline |
| `extract_20261218/WSL_huy/procon/hexudon-tt/client/reports/client_logs/` | `chung_ket/logs/client_logs/` | 42 file log 9–10/12 |
| `.../hexudon-tt/trongtai/state/` | `chung_ket/logs/trongtai_state/` | `arbiter.jsonl` + trạng thái 19 game |
| `.../procon/may2_lan.log`, `WSL_huy/.bash_history` | `chung_ket/logs/` | Log máy KAI, các lệnh đã gõ |
| `runs/004df232*`, `runs/58924333*`, `runs/f06e9b26*` | `chung_ket/logs/runs_thu_9-12/` | 3 game thử match 14 tối 9/12 (khoảng 134 MB). **Cần bạn quyết** |
| `reports/tc2-20261214/`, `reports/tt-vn26-20261214/`, `reports/tt-vn26b-20261214/`, `experiments/tt_vn26*` | giữ nguyên | Phân tích sau chung kết |
| `docs/TONG_KET_DU_AN.md`, `docs/SOLUTION_TOT_NHAT_HIEN_TAI.md` | giữ nguyên | Lịch sử dự án |

## B. XÓA: dung lượng lớn, không thuộc 4 nhóm cần giữ

| Mục | Dung lượng | Lý do |
|---|---:|---|
| `external/host_20261207/hexudon_host_20261207/storage/` | 6,2 GB | Replay host cục bộ ngày 7–8/12, không phải trận thi |
| `extract_20261218/PROCON/WSL/ext4.vhdx` | 2,9 GB | Đã lấy hết phần cần từ ổ WSL; zip gốc vẫn còn (xem mục C) |
| `artifacts/` (trừ `scoreboard/` nếu muốn) | 2,5 GB | Thí nghiệm 11–12/2026 đã có kết luận trong `reports/` và memory |
| `runs/` (trừ 3 game ở mục A) | khoảng 1,1 GB | Chạy offline/LAN |
| `.venv-ml/`, `.venv/` | 255 MB | Có thể tạo lại từ `requirements*.txt` |
| `experiments/` (trừ `tt_vn26*`) | khoảng 110 MB | Mã thí nghiệm cũ |
| `deliverables/` (trừ các gói ở mục A) | khoảng 200 MB | Hơn 50 gói PvP 16/11–8/12 đã bị thay thế |
| `PROCON_AI/`, `PROCON-CODEX/`, `PvP/`, `full_log/` + `.zip`, `versions/`, `build/`, `benchmarks/`, `refer/`, `hexmatch_a2_20261208.zip`, `hexudon_host_20261207.zip`, `online_pvp_client.py` ở gốc | khoảng 160 MB | Bản sao hoặc giai đoạn cũ |
| `extract_20261218/WSL_huy/backup/` | 149 MB | Bản sao cũ hơn của chính `procon/`. Chỉ còn log thử 2 máy 9/12 (`PROCON_TT_phu_test`) |

## C. CẦN BẠN QUYẾT TRƯỚC KHI DỌN

1. **`PROCON.zip` gốc (876 MB):** giữ làm bản lưu nguyên trạng (có cả ổ WSL) hay xóa vì đã trích xong?
2. **Mã Python nghiên cứu của mình** (`hexudon/`, `tests/`, `tools/`, `configs/`, `docs/history/`, `pyproject.toml`): không có trong gói thi nhưng là nền của toàn bộ nghiên cứu. Đề xuất: giữ, vì nó nhỏ (khoảng 30 MB).
3. **Token:** `hexudon-tt/token.txt`, `hexthi/config.json`, `secrets/` chứa token BTC (hết hạn 16/12). Đề xuất: xóa token, giữ `token.example.txt`.
4. **`external/kietlucvu-20261201/`** và **3 game thử 9/12** ở mục A: giữ hay bỏ.
5. **Thùng rác:** có khoảng 900 mục, trong đó có `My Documents [10-12-2026 15_49].zip` (15 ảnh chụp lúc 08:49 ngày 10/12, chưa mở). Không động tới nếu bạn không yêu cầu.

## Ước tính

- Trước khi dọn: 15 GB.
- Sau khi dọn, nếu giữ `PROCON.zip`: khoảng 1,3 GB. Nếu xóa nó: khoảng 0,4 GB.

## Thứ tự thực hiện khi bạn đồng ý

1. Tạo `chung_ket/` và **sao chép** mục A sang (chưa xóa nguồn).
2. Kiểm tra bản sao: `./thi --help` chạy được, `hexthi/run.sh setup` báo OK, đếm đủ 42 log và 171 dòng `arbiter.jsonl`.
3. Chuyển mục B vào Thùng rác (không xóa vĩnh viễn), hoặc nén vào `archive/` nếu bạn muốn giữ.
4. Cập nhật `README.md` và memory theo cấu trúc mới.
