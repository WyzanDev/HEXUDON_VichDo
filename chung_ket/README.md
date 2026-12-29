# Lưu trữ vòng chung kết PROCON 2026 (10/12/2026)

IUH.Vichdo (id 15) xếp top 4. Đội vô địch là IUH.Brainiac (id 14, Vũ). BTC đã hủy match 17. Đây là bản lưu trữ **chỉ đọc**. Muốn chạy hay sửa gì thì sao chép ra `experiments/` trước.

Phân tích: [Vì sao top 4](../reports/chung-ket-20261210/VI_SAO_TOP4.md) · [Kế hoạch và kết quả dọn 18/12](../reports/chung-ket-20261210/KE_HOACH_DON_DEP.md)

| Thư mục | Nội dung | Nguồn |
|---|---|---|
| `toi/hexudon-tt/` | Bản đã thi: client `./thi`, HEXA4U (máy 2), ALNS/m2, trọng tài `trongtai/arbiter.sh`. Có `token.txt`, `url.txt` và chứng chỉ BTC ngày thi | Ổ WSL máy Phú, `~/procon/hexudon-tt` |
| `toi/host_lan/` | Host thử nghiệm và các trận LAN | `~/procon/host` |
| `toi/scripts_2may/` | Script mạng 2 máy (Phú + KAI), `HUONG_DAN_THI_2MAY.md`; `PROCON_THI_windows/` là bản 21:59 ngày 9/12 | `~/procon`, `PROCON_THI.zip` |
| `toi/trongtai-20261209/` | Gói trọng tài 9/12. `experiments/tt_vn26*` và `tests/test_tt_vn26.py` dùng thư mục này | `deliverables/` cũ |
| `vu/hexthi/` | Solver IUH.Brainiac bản 20261209-1730: M3 + HEXA5duo, `solver/opp_model.py`, `m3server.py`, trọng tài 8 kế hoạch. `config.json` có token của họ | `hexthi.zip` |
| `vu/procon2026-hexa/` | Mã HEXA/HEXA4U/HEXA5 | `procon2026-hexa.zip` |
| `maps/vn-2026/` | 15 cấu hình thi M13, M15, M19, M20 | `maps-vn-2026.zip` |
| `maps/host/` | Bộ map host (level40_v2, mock14, btc_official...) | host 7/12 |
| `maps/level40-20261207/` | 40 map level | `hexudon_40_level_maps.zip` |
| `logs/client_logs/` | 42 log client 9–10/12 (JSON lines; sự kiện `MAP_END` có xếp hạng và TC của mọi đội) | `~/procon/hexudon-tt/client/reports` |
| `logs/trongtai_state/` | `arbiter.jsonl` (171 dòng, mỗi ngày một quyết định) và trạng thái 19 game | `trongtai/state` |
| `logs/may2_lan.log` | Log worker HEXA4U máy KAI | `~/procon` |
| `logs/bash_history_may_phu.txt` | Lệnh đã gõ trên máy Phú | `~/.bash_history` |
| `logs/runs_thu_9-12/` | 3 game thử match 14 tối 9/12 | `runs/` cũ |
| `logs/bang_xep_hang_tung_game.txt` | Bảng hạng và TC từng game, trích từ client log | Tạo ngày 18/12 |

Trong `toi/hexudon-tt/client/reports/client_logs/` và `toi/hexudon-tt/trongtai/state/` cũng có bản giống hệt `logs/`, vì đó là chỗ client tự ghi.
