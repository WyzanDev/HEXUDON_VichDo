# Coordinated-v2: cải thiện không huấn luyện và kiểm tra với Reference

Ngày thực hiện: 09/11/2026. Bản thử này dùng simulator hiện có để kiểm tra phương án ngày hiện tại và benchmark các bài đã có. Không huấn luyện mô hình, tạo môi trường huấn luyện hay rollout ngày tương lai. Chưa đáp ứng điều kiện vượt Reference trên tất cả bài chung; cấu hình mặc định của dự án vẫn giữ baseline.

## Điểm yếu đã xác định

| Điểm yếu của hybrid-v1 | Bằng chứng / cơ chế | Cách xử lý và trạng thái |
| --- | --- | --- |
| Chưa giữ được độ phủ nhãn hiệu trong ngày ngắn | Q01 thiếu loại 8/15 ở day05; Q03 thiếu loại 5 ở day04 | V2 xây các bộ khung phủ loại, Beam phân công chung nhiều xe, rồi chèn cứu loại còn thiếu. Đã khôi phục đủ loại ở cả hai bài trong lượt chốt |
| Khởi tạo và mở nhánh còn hẹp | Beam v1 width 4, depth 6, branch 6; ưu tiên thời điểm tới, chưa phân biệt mức hiếm của loại | Thêm 12 khởi tạo bằng regret insertion, độ hiếm và biến thể có seed; Beam riêng cho độ phủ width 96, branch 16 khi còn thiếu loại |
| Tìm kiếm phân công còn cục bộ | ALNS v1 32 vòng; phần chèn chủ yếu xấp xỉ bằng thời gian đi | V2 dùng 256 vòng, giữ nhiều phương án để khởi động lại, đổi mức phá tuyến, chèn cứu loại |
| Chuyển nhiệm vụ giữa xe còn hạn chế | Khó thay cả cụm tuyến bằng các thao tác chèn nhỏ | V2 có chuyển đoạn 1–2 điểm, đảo thứ tự tuyến, đổi điểm và đổi phần cuối tuyến giữa hai xe; xếp hạng theo giảm quãng đi và cân bằng độ dài |
| Mục tiêu vẫn theo từng ngày | Điểm hiện tại và nhiên liệu cuối ngày chưa đo được giá trị vị trí/giao thông cho phần còn lại của trận | Vẫn là giới hạn của bản chốt. Những thay đổi làm tốt hơn ngày hiện tại không bảo đảm tốt hơn cả trận |
| Oracle chỉ thử hai đường cực trị | `Router.feasible` thử nhanh nhất và ít nhiên liệu nhất | Chưa triển khai Pareto routing; đây là khoảng trống lý thuyết, chưa chứng minh là nguyên nhân hụt điểm ở Q08 |
| Lịch hỗ trợ và chọn vai trò còn đơn giản | Điểm hẹn gồm vài ứng viên; chọn xe đầu làm tanker, ngưỡng nạp 25% | Giữ nguyên trong bản chốt để so cùng điều kiện. Chưa có tối ưu chính xác lịch nhiều cuộc hẹn hoặc lựa chọn vai trò |

Độ phủ được cải thiện bằng tìm kiếm có giới hạn, không phải bảo đảm mọi trạng thái đều có thể phủ đủ loại. Simulator bảo đảm tính hợp lệ của phương án đã chọn; nó không chứng minh phương án tối ưu.

## Chẩn đoán tĩnh ở các ngày bị thiếu loại

Không cần mô phỏng tương lai để tìm thấy vấn đề phân công:

- Q01 day05 có 69 step. Từ trạng thái đầu ngày của hybrid-v1, một patrol có thể tới loại 8 trong 35 step, tốn 31 fuel; tới loại 15 trong 27 step, tốn 26 fuel. Xe đang có 468 fuel.
- Q03 day04 có 72 step. Loại 5 có thể tới trong 37 step, tốn 28 fuel từ một patrol đang có 62 fuel.

Đây là kiểm tra khả năng tới từng loại riêng lẻ. Nó không chứng minh có lịch đồng thời lấy đủ mọi loại từ cùng trạng thái đó. Tuy nhiên, nó cho thấy chưa thể kết luận chỉ vị trí cuối ngày trước hoặc thiếu nhiên liệu gây ra hai ca thua.

## Điểm trọn trận của cùng một phiên bản chốt

Điểm `(A,B,C)` so từ trái sang phải: loại toàn trận, tổng loại theo ngày, tổng phần. Reference lấy kết quả tốt nhất theo thứ tự này trong ba seed đã lưu.

| Practice | Hybrid-v1 | Coordinated-v2 | Reference tốt nhất | V2 / Reference |
| --- | --- | --- | --- | --- |
| Q01 | (20,198,578) | (20,200,609) | (20,200,602) | Thắng |
| Q03 | (20,199,599) | (20,200,630) | (20,200,562) | Thắng |
| Q04 | (20,200,591) | (20,200,627) | (20,200,604) | Thắng |
| Q06 | (15,150,701) | (15,150,717) | (15,150,604) | Thắng |
| Q07 | (15,150,781) | (15,150,797) | (15,150,639) | Thắng |
| Q08 | (15,150,642) | (15,150,666) | (15,150,694) | **Thua** |
| Q09 | (15,150,646) | (15,150,670) | (15,150,666) | Thắng |
| Q10 | (15,150,659) | (15,150,669) | (15,150,633) | Thắng |

V2 thắng hybrid-v1 trên cả 8 bài chung; so với Reference tốt nhất là 7 thắng, 0 hòa, 1 thua. Không ghép điểm tốt nhất theo từng bài từ các biến thể khác nhau. Không dùng ID, đáp án hay hành động trong Reference để quyết định phương án; Reference chỉ được đọc bởi harness đánh giá.

Q08 tăng 24 phần so với hybrid-v1 nhưng vẫn thiếu 28 phần so với Reference. Vì vậy chưa thể đánh dấu đạt yêu cầu “vượt Reference trên tất cả bài”.

## Cấu hình, khả năng tái lập và giới hạn công bằng

- Master seed `20261108`; seed ngày vẫn là SHA-256 của master, game ID, ngày, giống cơ chế v1.
- Cùng fixture ban đầu, số đội, vai trò xe đầu làm tanker, nhiên liệu, tồn kho, lịch ngày, ngưỡng giao thông và simulator với benchmark v1.
- Không thay đổi các bundle hoặc source snapshot baseline-v1/hybrid-v1 đã khóa.
- CPU/work budget khác hybrid-v1: v1 dùng 32 ALNS vòng, v2 dùng 256 vòng và các bước tìm kiếm bổ sung. Chưa được diễn giải toàn bộ mức tăng điểm là lợi ích riêng của cấu trúc thuật toán khi bằng CPU.
- Kiểm tra tăng riêng ALNS của hybrid cũ lên 256 vòng trên Q08 chỉ đạt `(15,150,657)`. Lượt đối chứng phát triển lưu tại `artifacts/coordinated-dev/control-hybrid256/`; đây là một ca đối chứng, không phải toàn suite bằng CPU.
- Reference dùng 3 giây/ngày, 4 luồng và máy khác; không có binary/harness đầy đủ để chạy đối chứng bằng ngân sách trong workspace này. Điểm ở bảng chỉ so các mức kết quả đã ghi nhận.
- Hai tiến trình độc lập đã cho cùng hash diễn tiến và điểm trên cả tám bài: **16 trận, 160 phương án ngày hợp lệ**. Phát lại kiểm tra trạng thái đầu/cuối, loại, điểm và lưu lượng bằng simulator. Kết quả tổng ở `benchmarks/coordinated-v2/summary.json`.
- Trên 160 ngày, solver trung bình **2,227s wall / 2,222s CPU**, lớn nhất **6,250s wall**. Chỉ đo tìm phương án; kiểm chứng/ghi file đo riêng. Chưa là cam kết đáp ứng mọi deadline online.
- Đây là tám bài đã dùng phát triển, không phải tập kiểm tra chưa nhìn thấy. Đã chạy bổ sung chín ID còn lại (tám Mock và Practice Q02) bằng cùng nguồn/cấu hình trong `benchmarks/coordinated-v2-mock`; xem [bảng đủ 17 bài](CURRENT_BEST_VS_REFERENCE.md). Chưa nộp bản này lên server hoặc đánh giá đối thủ thật.

## Sử dụng và nguồn đã lưu

```bash
# Dùng đúng nguồn và cấu hình đã khóa, chạy hai lần toàn bộ tám bài chung
PYTHONHASHSEED=0 .venv/bin/python benchmarks/coordinated-v2/reproduce.py

# Chỉ xác minh hai lượt đã lưu và các phương án
PYTHONHASHSEED=0 .venv/bin/python benchmarks/coordinated-v2/reproduce.py --verify-only

# Chạy bản đang phát triển qua CLI, vẫn đọc token từ file riêng nếu dùng API
.venv/bin/python -m hexudon --config configs/coordinated-v2.json offline \
  --board benchmarks/coordinated-v2/inputs/c57bfe4b-55ef-416f-893f-1ccaf86a8b87.json \
  --run-name coordinated-v2-test
```

- `hexudon/solvers/coordinated.py`: giải thuật hiện tại; API/CLI chọn bằng `--solver coordinated`.
- `configs/coordinated-v2.json`: cấu hình CLI, đường dẫn token riêng, đầy đủ ngân sách tìm kiếm.
- `versions/coordinated-v2/`: nguồn, dependency lock và manifest đã chụp.
- `benchmarks/coordinated-v2/`: fixture, cấu hình có hiệu lực, nguồn Reference đã chụp, harness khóa, kết quả và hash tái lập.
- `runs/<game-id>/coordinated-v2-seed20261108[-repeat02]/`: `days/day00`…`day09` và `result.json`.
- `artifacts/coordinated-dev/`: lưu các biến thể thử và nguồn tương ứng; các lượt phát triển đã được chuyển khỏi thư mục runs chính.

Hàm kiểm tra hash trong harness đã được sửa để tái dựng đúng observation gốc (trước khi record thêm `steps_today`) và khóa ô dạng số nguyên (JSON lưu thành chuỗi). Điểm, hành động, seed và hash diễn tiến đã ghi không thay đổi. `initial-manifest.json` và `initial-reproduce.py` giữ lại provenance của hai lượt đầu; manifest hiện tại khóa checker đã sửa cùng toàn bộ nguồn/đầu vào. Nguồn solver đã chụp không bị sửa bởi bước này.

## Hướng tiếp theo vẫn không cần huấn luyện hoặc rollout

Ưu tiên giải chính xác một vùng nhỏ của phương án hiện tại: chọn một cụm điểm và hai xe, tối ưu đồng thời thứ tự ghé, điểm hẹn và phần suất còn lại bằng lập trình động hoặc mô hình ràng buộc. Giữ phần còn lại của phương án cố định, sau đó kiểm tra bằng simulator hiện tại. Cách này có thể vượt các sửa tuyến tham lam trong vùng đã chọn, nhưng không tự bảo đảm thắng Reference toàn trận.

Nếu nâng oracle, duy trì nhiều cặp chi phí thời gian/nhiên liệu không bị trội thay vì chỉ hai cực trị; hướng [bi-objective search / BOA*](https://idm-lab.org/bib/abstracts/Koen20h.html) có liên quan. Khung nhiều toán tử phá–sửa dựa trên [ALNS của Ropke và Pisinger](https://doi.org/10.1287/trsc.1050.0135); các thiết kế cụ thể và điểm trên HEXUDON ở đây là thực nghiệm của dự án, không phải bảo đảm từ hai paper.
