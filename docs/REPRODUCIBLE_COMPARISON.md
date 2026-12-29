# So sánh tái lập: baseline-v1 và hybrid-v1

Kết quả đợt chạy đã hoàn tất: [COMPARISON_V1_RESULTS.md](history/COMPARISON_V1_RESULTS.md).

## Phạm vi

Benchmark dùng 17 ID trong `configs/games.json`, chạy offline trọn trận từ các cấu hình ban đầu đã chụp. Mỗi solver tự sinh vị trí, nhiên liệu và giao thông về sau. Không dùng các trạng thái ngày tương lai đã ghi trên server.

Cả hai dùng cùng fixture, vai trò Agent, luật mô phỏng, dung tích nhiên liệu, lịch step, ngưỡng giao thông và quy ước lưu lượng đối thủ bằng 0. Với Mock, số đội chia lưu lượng vẫn giữ đúng cấu hình. Kết quả này không phải điểm nộp live.

## Mã nguồn được đóng băng

- `versions/baseline-v1/source/`: bản nguồn trước khi triển khai hybrid; `original-config.json` lưu cấu hình lịch sử.
- `versions/hybrid-v1/source/`: bản nguồn Beam + ALNS và decoder tiếp nhiên liệu.
- Mỗi phiên bản có `manifest.json` chứa SHA-256 các file.
- `benchmarks/comparison-v1/manifest.json` khóa đồng thời hai phiên bản, cấu hình chung, bộ đầu vào và script tái lập.

Bản sao các module `models.py`, `routing.py`, `simulator.py`, `greedy.py` của hai phiên bản có nội dung byte giống nhau. Bản hybrid bổ sung tìm kiếm ở tầng lập lịch; không thay đổi luật để tăng điểm. Nó giữ phương án Greedy hợp lệ làm incumbent dự phòng.

Mã trong snapshot được import bằng namespace riêng khi benchmark. Các thay đổi sau này ở package `hexudon/` đang phát triển không tự thay thế mã đã chốt của phép so sánh này.

Token và `.venv` không được sao chép vào snapshot. `requirements-lock.txt` được lưu với từng phiên bản; benchmark này chỉ dùng Python chuẩn và chạy với CPython 3.14.4 đã ghi trong cấu hình.

## Cấu hình có hiệu lực

Cả hai solver đọc **cùng một file** `benchmarks/comparison-v1/config.json`. Mọi kết quả ghi lại nguyên cấu hình và `comparison_config_sha256`; harness xác nhận hash hai phía bằng nhau cho mỗi bài.

Cấu hình lịch sử ở `versions/baseline-v1/original-config.json` dùng để tra cứu nguồn gốc. Cấu hình chung trong bundle mới là cấu hình có hiệu lực của phép so sánh.

```json
{
  "seed": 20261108,
  "repetitions": 2,
  "planner": {
    "refuelers": 1,
    "refuel_threshold": 0.25,
    "search": {
      "beam_width": 4,
      "beam_depth": 6,
      "branch_factor": 6,
      "alns_iterations": 32,
      "destroy_fraction": 0.2
    }
  }
}
```

Baseline vẫn là một lượt Greedy xác định và không dùng bộ sinh ngẫu nhiên. Các tham số Beam/ALNS nằm trong cùng cấu hình để kiểm soát phiên bản nâng cao; baseline không có những vòng tìm kiếm đó để thực thi. Vì vậy đây là so sánh cùng điều kiện bài toán, **không phải phép so sánh bằng CPU**. Thời gian và CPU của mỗi solver được báo riêng, không thêm thời gian đợi giả cho baseline.

## Seed và ngân sách tìm kiếm

Master seed là số nguyên **20261108**. Seed cho mỗi ngày được suy ra bằng:

```text
first_64_bits(SHA256("hexudon-v1|master_seed|game_id|day"))
```

Cách suy ra không phụ thuộc thứ tự chạy bài hay hash ngẫu nhiên của Python. Hybrid dùng một `random.Random(day_seed)` cục bộ. Không dùng thời gian hệ thống để tạo seed.

Mỗi lần lặp là một tiến trình Python mới, với `PYTHONHASHSEED=0`. Tìm kiếm dừng theo số vòng cố định, không dừng theo số giây máy chạy. Nhờ vậy máy nhanh/chậm không làm số candidate được xét khác đi.

Thời gian thực thi, timestamp và tên thư mục lượt chạy có thể khác. Đối tượng cần tái lập là phương án, diễn tiến trạng thái và bộ điểm. `semantic_sha256` bao gồm đầu vào từng ngày, hành động, kết quả và giao thông; loại thông tin đo thời gian khỏi hash.

## Tái lập

Từ thư mục dự án, dùng môi trường đã có:

```bash
PYTHONHASHSEED=0 .venv/bin/python benchmarks/comparison-v1/reproduce.py
```

Lệnh chạy hai solver trên 17 bài, mỗi solver hai lần. Script kiểm tra manifest trước khi chạy và từ chối nếu file nguồn, cấu hình hoặc fixture được khóa đã thay đổi. Hai lượt cùng solver phải có hash diễn tiến và bộ điểm giống hệt nhau.

Kiểm tra các kết quả đã chạy mà không tính lại:

```bash
.venv/bin/python benchmarks/comparison-v1/reproduce.py --verify-only
```

Kết quả được lưu theo layout của dự án:

```text
runs/<game-id>/baseline-v1-seed20261108/
runs/<game-id>/hybrid-v1-seed20261108/
runs/<game-id>/baseline-v1-seed20261108-repeat02/
runs/<game-id>/hybrid-v1-seed20261108-repeat02/
```

Tên trùng sau một lần tái lập mới sẽ có hậu tố tăng dần; không ghi đè lượt cũ. Mỗi lượt vẫn có `result.json` và `days/dayNN/`.

`benchmarks/comparison-v1/summary.json` chứa điểm so sánh, hash và đường dẫn của mỗi lượt. Các file `*-repeatNN.json` chứa danh mục kết quả từng tiến trình. Một lượt chạy lại cập nhật danh mục này tới các thư mục mới, còn hồ sơ lượt trước vẫn được giữ trong `runs/`.

## Các thành phần đã triển khai

`hybrid-v1` thực hiện:

1. Tạo incumbent Greedy trên trạng thái đầu ngày thực tế.
2. Beam trên các danh sách điểm ghé của từng xe, giữ nhiều cách phân công.
3. Decoder dựng lại tuyến và lịch nạp với điểm hẹn ở vị trí xe, mục tiêu hoặc ô trên đường tiếp cận.
4. Hoàn thiện các seed bằng chọn mục tiêu khả thi có ưu tiên độ đa dạng.
5. ALNS với random removal, related removal, route-segment removal và brand removal; regret-2 insertion có thể chuyển nhiệm vụ sang xe khác.
6. Chọn phương án theo loại toàn trận, loại trong ngày, số phần, rồi nhiên liệu cuối ngày. Mọi candidate được mô phỏng kiểm tra.

Phiên bản này chưa triển khai BOA*/Pareto routing, D* Lite hay rollout hai ngày. Một incumbent không kém Greedy trên **cùng trạng thái đầu ngày** không bảo đảm cả trận không kém: vị trí kết thúc khác sẽ làm đầu ngày sau khác. Báo cáo phải giữ cả các ca thua ở tiêu chí độ đa dạng dù số phần tăng.

## Giới hạn đánh giá

- 17 ID thuộc 12 nhóm cấu trúc bản đồ; không xem chúng là 17 mẫu độc lập cho kết luận thống kê.
- Chỉ dùng một master seed đã chốt và kiểm tra lặp lại, chưa phải nghiên cứu độ bền qua nhiều seed.
- Các thông số đã chốt trước khi chạy suite. Không thay seed/tham số sau khi xem điểm từng bài trong cùng phiên bản.
- Thời gian ghi file và tái kiểm tra bổ sung được tách khỏi thời gian solver.
- Bảng thắng/hòa/thua dùng bộ điểm lexicographic. Nhiều phần hơn vẫn có thể thua nếu tổng loại theo ngày giảm.
