# Cách thử bản dự báo traffic và beam search

[Tiêu chí chốt trước khi chạy](PLAN.md) · [Mã thử nghiệm](../../experiments/tt_vn26/) · [Dữ liệu đầu vào và dấu vân tay](../../artifacts/tt-vn26-20261214/paired-final/manifest.json)

## Hai bản thi

Đối chứng dùng [trọng tài 09/12](../../deliverables/hexudon-trongtai-20261209/hexudon-tt/trongtai/arbiter.py) trong gói PROCON_TT. Đã đối chiếu 19 tệp của bản giải nén với [ZIP](../../deliverables/PROCON_TT.zip), gồm trọng tài, adapter và hai binary. Đó là phiên bản có thể kiểm tra trong dự án. Chưa xác nhận mã băm của bản chạy trên máy thi.

- [Bản mới](../../experiments/tt_vn26/candidate.py) giữ hai solver tạo đề xuất hôm nay. Dự báo bổ sung dùng cho beam và trọng tài tính ngày mai. Các tìm kiếm nội bộ của hai solver vẫn dùng dự báo sẵn có.
- [Dự báo](../../experiments/tt_vn26/forecast.py) lấy tối đa 4 đội mẫu có thứ tự ổn định từ danh sách xe đầu ngày. Mỗi đội chạy HEXA4U một ngày với 0,2 giây, giả sử xe tuần tra đầy xăng. Tải ước lượng được nhân lên theo số đội và trọng số 0,95. Tổng ước lượng hai ngày cũ được điều chỉnh theo khoảng tải mà mức đường sáng nay cho phép, sau khi trừ tải đã biết của đội mình. Dự báo có thể quay về hàm gốc khi thiếu dữ liệu hoặc thời gian.
- [Beam](../../experiments/tt_vn26/beam.py) giữ tối đa 4 nhánh mỗi tầng, tối đa 3 tầng, mỗi tầng sửa một xe tuần tra khác. Mỗi lần sửa thay đuôi tuyến trong 13 bước cuối với tối đa 2 lần di chuyển mới. Tối đa 82 phương án được mô phỏng mỗi ngày. Bộ lọc bảo vệ số loại toàn trận đã thấy và số loại hôm nay của phương án gốc tốt nhất. Nếu hai chỉ số giữ nguyên thì cho phép giảm tối đa 2 phần. Thứ tự ưu tiên xét khả năng chạm nhiều loại sớm trong 16 bước đầu ngày sau theo đường dự báo và xăng cuối ngày. Đây là ước lượng cục bộ, chưa giải lịch tiếp xăng cho cả ngày mai.
- Trọng tài có hai suất. Bản cũ xét HEXA4U và ALNS. Bản mới giữ đề xuất gốc tốt nhất hôm nay, có thể dành suất thứ hai cho beam. Từng phương án được chạy tiếp bằng cả hai solver. So sánh theo số loại đã thấy cộng hợp hai ngày, tổng số loại hai ngày, tổng phần hai ngày, rồi số loại và số phần hôm nay. Khi hòa toàn bộ ưu tiên ALNS. Ngày cuối dùng trọng tài gốc. Mỗi lần chọn tuyến khác ALNS, cập nhật lại dữ liệu đường và xóa tuyến dự tính cũ của ALNS theo cơ chế gốc.

## Dữ liệu đối đầu

[ZIP 15 map](../../maps-vn-2026.zip) chứa cấu hình tĩnh, thiếu hành động và traffic thi thật của IUH.Vichdo. Xem [kiểm tra hai ZIP](../tc2-20261214/README.md). [Trình so sánh](../../experiments/tt_vn26/bench.py) kiểm tra từng byte của các map đã giải nén trước và sau khi chạy. Từng cặp dùng chung vai trò do [ALNS gốc chọn một lần](../../experiments/tt_vn26/roles.py) với ngân sách 15 giây và xuất phát cùng trạng thái. Giữ nguyên số bước theo map, tồn kho đặt lại mỗi ngày.

[Trình tạo đối thủ](../../experiments/tt_vn26/ghosts.py) chạy một trận tham chiếu đủ 4, 6, 8 hoặc 10 đội tùy map, với HEXA4U từng ngày, mỗi đội một xe bồn luân phiên theo chỉ số đội. Seed cơ sở 20261214, ngân sách yêu cầu 0,15 giây cho từng đội mỗi ngày. [Kho tham chiếu](../../artifacts/tt-vn26-20261214/ghosts/reference/) lưu cả lệnh lẫn từng khung hình của 862 ngày-đội. Bỏ tải của đội đại diện, giữ lại 740 ngày-đội đối thủ. Hai phiên bản chỉ nhận vị trí, vai trò của đối thủ ở đầu ngày theo danh sách xe phẳng. Đây là giả định về dữ liệu quan sát, cần kiểm lại nếu máy chủ trả xe theo nhóm đội.

Ở mỗi nhánh, cộng lượt chiếm đường thực tế của mình với tải đối thủ cố định, cộng hai ngày gần nhất rồi chia cho số đội để tính mức đường tiếp theo. Vị trí và xăng chuyển ngày lấy từ replay của chính nhánh đó. Cách này không mô phỏng việc đối thủ đổi tuyến khi ta thay đổi giao thông. Cả dự báo và đối thủ dùng cùng họ HEXA4U nên hiệu quả dự báo có thể khác khi gặp chiến thuật khác.

Áp dụng quy ước `Game.server_stays` của HEXA4U, tính vị trí sau mỗi bước và bỏ bước đầu tiên. Đối chiếu lại từng ngày với các khung hình từ chỉ số 2 của simulator. [Host đi kèm](../../deliverables/hexudon-trongtai-20261209/host/hexudon_host_20261207/src/core/simulator.py) chấm lệnh ở chế độ server. Host này có bộ đếm lượt chiếm đường riêng tính trước bước. Hai cách đếm từng cho kết quả khác nhau trên một số ô ở các trận tập. Thiếu replay quốc gia để kết luận cách BTC áp dụng.

## Thời gian và cách đo

Chạy tuần tự hai solver trong một trận qua `TT_SEQ=1`, mỗi tiến trình solver 1 luồng, tối đa 4 map đồng thời. Giữ seed mặc định của gói, `PYTHONHASHSEED=0`. Mỗi map đổi thứ tự chạy cũ hoặc mới trước theo chỉ số trong manifest. Cả hai dùng `TT_REAL_DAY=7` giây danh nghĩa, gồm đệm 0,25 giây. Đây là tham số để tính cửa sổ cho **từng** solver. Thời gian tổng khi chạy tuần tự có thể lớn hơn 7 giây. Để tính chi phí dự báo 1 giây và beam 0,27 giây, bản mới giảm cửa sổ tìm hôm nay 0,635 giây cho mỗi solver khi còn ngày sau. Hai bản cùng dành 1,6 giây mỗi tiến trình tìm tiếp ngày mai. Thời gian đo gồm gọi trọng tài và kiểm tra lệnh.

Đây là một lượt sàng lọc có giới hạn, chưa đo deadline thật 30, 45 hoặc 60 giây từng ngày khi chạy hai máy. Tìm kiếm giới hạn bằng đồng hồ có thể trả về tuyến khác khi chạy lại. Một cặp mỗi map chưa đủ để tách riêng tác động của traffic, beam, suất ứng viên bị thay, thời gian dành cho solver và biến thiên giữa các lượt.

TC1 đếm số loại khác nhau trong cả trận. TC2 cộng số loại khác nhau của từng ngày. TC3 cộng số phần. Thứ tự so là TC1, TC2 rồi TC3 trong từng trận. Trần TC2 theo map lấy số loại có hàng nhân số ngày. Một loại có thể bán ở nhiều quán. Mức hụt so với trần này chưa nói lên có đường đi hợp lệ nào đạt đủ hay không.

## Lỗi dữ liệu và cách xử lý

Riêng M13-G1, 32 quán đều có thêm khóa `name`. [Lần chạy đầu](../../artifacts/tt-vn26-20261214/paired-01/M13-G1/old/state/arbiter.jsonl) ghi nhận ALNS lỗi ngay ngày 1 khi [bộ đọc gốc](../../deliverables/hexudon-trongtai-20261209/hexudon-tt/solution/runtime/hexudon/core/models.py#L70) gọi `Spot(**s)`. Trọng tài vẫn gửi được HEXA4U. Trình đo chủ động dừng cặp này vì thiếu đề xuất ALNS. 14 map còn lại không có khóa đó.

[Lớp chuyển đổi](../../experiments/tt_vn26/compatible.py) bỏ đúng khóa tên trong dữ liệu gửi cho hai bên trên M13-G1. Cả hai được đo từ đầu với cùng cách chuyển đổi. Các bản đồ trên đĩa, dữ liệu chọn xe, đối thủ và bộ chấm vẫn dùng đủ thông tin. [Lượt đầu](../../artifacts/tt-vn26-20261214/paired-01/summary.json) lưu cả lỗi. [Lượt sửa](../../artifacts/tt-vn26-20261214/repair/summary.json) chỉ có M13-G1. [Công cụ gộp](../../experiments/tt_vn26/assemble.py) kiểm tra mã băm và trỏ đến từng cặp hoàn chỉnh, giữ nguyên cả hai thư mục gốc.

## Kiểm tra lại

Từ thư mục gốc, các lệnh sau dùng hành động đã lưu, không chạy lại solver. Lệnh audit không ghi tệp trừ khi truyền thêm `--report` và đường dẫn thư mục nhận báo cáo.

```bash
D=artifacts/tt-vn26-20261214
.venv/bin/python -B experiments/tt_vn26/ghosts.py --verify-only
.venv/bin/python -B experiments/tt_vn26/compatible.py --out "$D/paired-final" --verify
.venv/bin/python -B experiments/tt_vn26/audit.py "$D/paired-final"
.venv/bin/python -B experiments/tt_vn26/bounds.py --out "$D/paired-final" --positive-control --maps M20-G1 M13-G1 M13-G2 M13-G3 M13-G4 M15-G1 M15-G2 M15-G3 M19-G1 M19-G2 M19-G3 M19-G4 M20-G2 M20-G3 M20-G4
.venv/bin/python -m pytest -q tests/test_tt_vn26.py
```

Để đo lại cả hai bản với cùng vai trò và đối thủ đã lưu, chạy lệnh dưới đây với một tên thư mục mới. Không cần tạo lại đối thủ hoặc chọn xe.

```bash
.venv/bin/python -B experiments/tt_vn26/compatible.py --out artifacts/tt-vn26-20261214/paired-02
```

[Thư mục trận](../../artifacts/tt-vn26-20261214/paired-final/) chứa từng cặp `<map>/old` và `<map>/new`. Mỗi nhánh có `replay.jsonl` ghi trạng thái và lệnh, `diagnostics.jsonl` ghi hai đề xuất gốc, các ứng viên được chấm và lệnh ngày sau, `output.jsonl` ghi đầu ra trọng tài và `score.json` ghi điểm. Chỉ số ngày trong JSONL bắt đầu từ 0. Bảng báo cáo và danh sách thiếu trong score.json bắt đầu từ 1.
