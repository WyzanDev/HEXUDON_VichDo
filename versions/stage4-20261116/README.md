# stage4-20261116

Bản đóng băng mã nguồn gốc ngày 16/11/2026, trước khi tái cấu trúc thư mục `hexudon/` thành các gói con.

- `configs/config.json`: cấu hình thi đấu đang dùng (Stage 3 Exact, `portfolio-stage3-exact-unguarded`).
- `configs/portfolio-stage4-single-source.json`: ứng viên Stage 4 (team_cover + cover handoff, chỉ bật trên map single-source).
- Kỷ lục offline Practice cũ: 6089 (kế hoạch trong `artifacts/goal3`); live 5759.

Chạy lại từ snapshot này (đường dẫn native tính theo thư mục `source/`):

```bash
cd versions/stage4-20261116/source && PYTHONHASHSEED=0 ../../../.venv/bin/python -m hexudon \
  --config ../configs/portfolio-stage4-single-source.json offline --board <board.json> --run-name <name>
```

`manifest.sha256` khóa toàn bộ file. Không sửa các file ở đây.
