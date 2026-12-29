# Quá trình thực hiện dự án PROCON 2026 – HEXUDON

Cập nhật ngày **12/11/2026**. Báo cáo được tổng hợp từ mã nguồn, bản chụp phiên bản, hồ sơ chạy và kết quả kiểm chứng trong workspace. Các mốc phát triển dựa trên ngày ghi trong hồ sơ dự án.

## Mục tiêu dự án

Tôi xây dựng chương trình chơi HEXUDON cho PROCON 2026. Bài toán yêu cầu điều phối xe tuần tra và xe tiếp nhiên liệu trên bản đồ lục giác để thu thập udon qua nhiều ngày, trong giới hạn số bước, nhiên liệu và điều kiện giao thông. Công việc gồm kết nối với server thi, xây dựng mô phỏng để kiểm tra phương án và phát triển các phiên bản lập kế hoạch có thể đo lường và tái lập.

Các bảng benchmark dùng bộ điểm `(loại toàn trận, tổng loại theo ngày, tổng phần)` và so lần lượt từ trái sang phải. Ví dụ, tăng số phần vẫn có thể dẫn đến điểm thấp hơn nếu tổng loại theo ngày giảm. **Practice** là nhóm bài luyện tập có thể chạy lại cho đội. **Mock Test** là nhóm bài mô phỏng thi. **Reference** là bộ điểm tham chiếu được cung cấp để đối chiếu. [Danh sách bài](../configs/games.json) · [Tài liệu dự án](../README.md)

## Các giai đoạn thực hiện

### 08/11 — Xây dựng nền tảng và baseline

- Tập hợp đề bài, đặc tả API, dữ liệu mẫu và danh sách **17 game ID** gồm 9 Practice và 8 Mock Test. Tạo gói Python `hexudon` và giao diện dòng lệnh để đọc trạng thái, chọn vai trò xe, lập kế hoạch, nộp hành động và lấy kết quả. [README](../README.md) · [Danh sách bài](../configs/games.json)
- Xây dựng mô phỏng từng bước cho di chuyển, nạp nhiên liệu, thu thập udon, tồn kho, chấm điểm và giao thông. Tích hợp việc kiểm tra phương án trước khi nộp và phát lại hành động sau khi có kết quả từ server. [Mã mô phỏng](../hexudon/core/simulator.py) · [Hồ sơ và kiểm chứng](../hexudon/core/records.py)
- Hoàn thành `baseline-v1` làm mốc đối chứng. Server chấp nhận **90/90 ngày trên 9 bài Practice** và replay khớp mô phỏng. Practice Q01 đạt `(20, 199, 502)`. Chạy thêm **8 Mock Test với 74 ngày offline**. [Kết quả baseline](history/BASELINE_RESULTS.md)
- Thử chạy một phần các bài Mock đang mở. Baseline nộp được 2 ngày ở Q01, 1 ngày ở Q05 và 5 ngày ở Q11. Q05 gặp giới hạn gọi API và server mở vòng mới trước khi lấy được replay của vòng cũ. Từ đó bổ sung điều tiết nhịp gọi API giữa các tiến trình, xử lý giới hạn cho yêu cầu đọc và kiểm tra danh tính vòng trước khi ghép kết quả. [Hồ sơ Mock và xử lý API](history/BASELINE_RESULTS.md#mock-test--phần-thực-tế-kịp-nộp)

### 08–09/11 — Cải thiện bộ lập kế hoạch và chuẩn hóa benchmark

- Phát triển `hybrid-v1` để tìm và đánh giá nhiều phương án phối hợp xe hơn. Bản này thắng baseline **15/17 ID** trong benchmark offline. Hai ca thua là Practice Q01 và Mock Q01, đều tăng số phần nhưng hụt một loại theo ngày. Cố định mã nguồn, đầu vào và seed, rồi lặp lại phép so sánh trong các tiến trình mới. Tổng cộng **68 trận và 656 phương án ngày hợp lệ**. [Kết quả v1](history/COMPARISON_V1_RESULTS.md) · [Quy trình tái lập](REPRODUCIBLE_COMPARISON.md)
- Phân tích các ngày hụt loại, đo thử các lựa chọn tìm đường trên truy vấn đã lưu và đánh giá khả năng dùng học máy để hỗ trợ lập kế hoạch. Phần học máy dừng ở đề xuất về dữ liệu, mô hình và cách đánh giá. [Kết quả đo tìm đường](../artifacts/research/router-benchmark.json) · [Đề xuất học máy](history/LEARNING_AUGMENTED_SOLVER.md)
- Phát triển `coordinated-v2`, tập trung vào độ phủ loại và phân công giữa các xe. Trên 8 bài Practice có Reference lúc đó, v2 thắng `hybrid-v1` cả 8 bài và thắng Reference **7/8**. Q08 tăng từ 642 lên 666 phần nhưng còn kém Reference 28 phần. Sau đó mở rộng benchmark ra đủ 17 ID với cùng cấu hình. [Kết quả v2](history/COORDINATED_V2_RESULTS.md) · [Bảng đủ 17 ID](history/CURRENT_BEST_VS_REFERENCE.md)

### 09–10/11 — Hoàn thiện portfolio-v3 và kiểm chứng trên server

- Khảo sát các cách cải thiện tuyến, phối hợp tiếp nhiên liệu và vị trí xe cuối ngày. Phát triển `portfolio-v3` để kết hợp nhiều nguồn phương án. Hai lượt chạy độc lập cho **34 trận và 328 ngày** có kết quả tái lập. Một cấu hình chung thắng v2 **16/17 ID**, với Mock Q18 là bài giảm điểm. Trên bộ Reference dùng lúc đó, v3 thắng **8/8 bài có đối chứng**. [Kết quả portfolio-v3](history/RESEARCH_V3_RESULTS.md)
- Nộp lại phương án `portfolio-v3` đã lưu trên **9 bài Practice**. Trong quá trình tích hợp, bổ sung lệnh chờ cuối ngày để chuỗi hành động dùng đủ số bước API yêu cầu. Server nhận **90/90 ngày**, điểm cuối khớp offline trên cả 9 bài và **13.881 khung replay** khớp mô phỏng. Các thử nghiệm Mock trong đợt này dừng ở các lượt nộp một phần. [Đối chiếu Practice trên server](../artifacts/server-submission-20261109/practice-online-vs-offline.md) · [Hồ sơ Mock](../artifacts/server-submission-20261109/mock-attempts-stopped.json)

### 10/11 — Cập nhật Reference, xử lý đầu vào trùng và tăng tốc

- Ghép bảng Reference mới ngày 10/11 theo đúng **9 game ID Practice**. Cấu hình `portfolio-v3` lịch sử thắng **6/9**. Khi lấy lượt tốt nhất từng ID từ nhiều thử nghiệm, kết quả là **7/9**, còn thua Q07 và Q10. [Đối chiếu theo ID](history/BEST_VS_REFERENCE_20261110.md) · [Bảng Reference](../refer/benchmark-by-id-20261110.json)
- Xác nhận Practice Q01 và Q02 có cùng cấu hình trò chơi. Các lượt lịch sử có thể lệch điểm do seed phụ thuộc game ID. Đổi sang seed theo cấu hình trò chơi và ngày, rồi chạy lại độc lập hai bài với `portfolio-v3`. Cả hai đạt `(20, 200, 614)` và khớp phương án, diễn tiến trên đủ 10 ngày. Các bản chụp lịch sử giữ quy tắc seed gốc để tái lập kết quả cũ. [Rà soát Q01/Q02](../artifacts/q01-q02-audit-20261110/REPORT.md) · [Kiểm chứng seed mới](../artifacts/config-seed-v2-20261110/REPORT.md)
- Đo điểm nghẽn và chuyển phần tốn thời gian của bộ lập kế hoạch sang C++17. Bốn trạng thái đo cặp cho mức tăng tốc **1,97–2,56 lần**. Chạy lại **17 trận và 164 ngày** với cùng cấu hình tìm kiếm cho kết quả và chuỗi hành động khớp bản Python. [Số đo và kiểm chứng C++](history/NATIVE_SEARCH_OPTIMIZATION.md)
- Chốt `portfolio-next-native` sau khi thử các hướng cải thiện tiếp nhiên liệu và tuyến tuần tra. Cấu hình chung thắng `portfolio-v3` chạy lại **14/17 ID** và thắng Reference mới **8/9 ID Practice**, còn thua Q07 sáu phần. Đã kiểm chứng bằng cách phát lại đủ 164 ngày. [Kết quả next-native](history/RESEARCH_NEXT_RESULTS.md)

### 10/11 — Chốt cấu hình portfolio-stage2

- Sàng lọc 13 cấu hình hoặc chính sách, gồm tăng ngân sách tìm kiếm, sửa tuyến, dự báo giá trị của phương án, thử vai trò xe và mở rộng cơ hội nạp nhiên liệu. Giữ cấu hình `portfolio-stage2` sau khi đánh giá trên **16 bộ đầu vào khác nhau, tổng cộng 154 ngày**. Q02 được gộp với Q01 trong benchmark offline vì trùng cấu hình. [Kết quả Stage 2](history/RESEARCH_STAGE2_RESULTS.md) · [Cấu hình](../configs/portfolio-stage2.json)
- Trên Practice, cấu hình chung vượt Reference **ngày 10/11** ở **8/8 cấu hình khác nhau**, đạt **5.672 phần so với 5.575**, hơn **97 phần**, với hai tiêu chí loại bằng Reference ở cả tám bài. So với `portfolio-next-native`, ba bài tăng và năm bài giảm, tổng tăng bốn phần. Q07 tăng từ 840 lên 852 phần và vượt Reference ngày 10/11 sáu phần. Biên thắng nhỏ nhất khi đó là Q08, hơn một phần. [Bảng kết quả Stage 2](history/RESEARCH_STAGE2_RESULTS.md#practice-so-reference-theo-đúng-id)
- Trên Mock, Stage 2 có **5 thắng, 2 hòa, 1 thua** so với `portfolio-next-native`, tăng tổng 17 phần. Mock Q06 giảm từ 867 xuống 862 phần. So với điểm tốt nhất từng bài trong các lượt lịch sử, Stage 2 có **3 thắng, 1 hòa, 4 thua**. Bộ Reference mới chỉ có điểm Practice. [Kết quả Mock](history/RESEARCH_STAGE2_RESULTS.md#mock-so-kết-quả-cũ-đã-lưu)
- Phát lại độc lập đủ 154 ngày, chạy lặp riêng 30 ngày và đối chiếu mã hiện tại với bản chụp ở bốn trạng thái. Thời gian lập kế hoạch cộng kiểm tra hợp lệ trung bình **11,309 giây/ngày**, lớn nhất **24,687 giây**. Có **0 ngày** vượt ngân sách offline sau khi chừa ba giây. Các số đo này được tính trước thời gian gọi API. [Kết quả kiểm chứng](../artifacts/research-stage2/final.json)

### 11/11 — Nộp portfolio-stage2 lên server Practice

Đã nộp `portfolio-stage2` với seed `20261108` trên đủ **9 ID Practice**. Hồ sơ của mỗi bài chứa bản lưu lượt cũ trước khi reset. Cả **90 phương án ngày** dùng lại kết quả Stage 2 sau khi kiểm tra với trạng thái server. Q02 dùng cùng phương án nguồn với Q01 vì hai bài có cấu hình trò chơi giống nhau và trạng thái từng ngày đều khớp. Server nhận **90/90 ngày**, điểm trọn trận khớp offline trên cả 9 ID và **13.881 khung replay** khớp mô phỏng. [Tổng hợp lượt nộp](../artifacts/server-submission-stage2-20261111/summary.json)

#### So sánh điểm Stage 2 với Reference ngày 11/11

Reference lấy từ cột **Anh Vũ** trong ảnh bảng điểm được gửi ngày 11/11. Hai tiêu chí về số loại đều đạt tối đa ở cả hai phía trên tám bài trong ảnh, nên kết quả được phân định theo số phần. Q02 có điểm server và chưa có dòng Reference trong ảnh mới.


| Bài và hồ sơ server                                                                          | Điểm server Stage 2 | Phần server v3 trước | Phần Reference 11/11 | Chênh so Reference | Kết quả          |
| ------------------------------------------------------------------------------------------------ | --------------------: | ----------------------: | --------------------: | ------------------: | ------------------ |
| [Q01](../runs/c57bfe4b-55ef-416f-893f-1ccaf86a8b87/portfolio-stage2-server-20261111/result.json) |        (20, 200, 621) |                     617 |                   599 |                 +22 | Thắng             |
| [Q02](../runs/145bdf65-54f2-41ad-a0e0-29783efdf9b3/portfolio-stage2-server-20261111/result.json) |        (20, 200, 621) |                     619 |                    — |                  — | Chưa đối chiếu |
| [Q03](../runs/ca50dfe3-0423-4c4d-be40-7520becda4cf/portfolio-stage2-server-20261111/result.json) |        (20, 200, 686) |                     656 |                   624 |                 +62 | Thắng             |
| [Q04](../runs/83f54883-4731-472e-bec2-f36f161b1374/portfolio-stage2-server-20261111/result.json) |        (20, 200, 647) |                     642 |                   632 |                 +15 | Thắng             |
| [Q06](../runs/764f35b8-83d2-45f8-99ef-8561a8ceeed3/portfolio-stage2-server-20261111/result.json) |        (15, 150, 755) |                     746 |                   721 |                 +34 | Thắng             |
| [Q07](../runs/66bb1d31-0e5e-44b7-a5db-88cb20e31775/portfolio-stage2-server-20261111/result.json) |        (15, 150, 852) |                     843 |                   844 |                  +8 | Thắng             |
| [Q08](../runs/777d23b7-18c9-498d-a2b0-fb5e6bcfd0d6/portfolio-stage2-server-20261111/result.json) |        (15, 150, 695) |                     697 |                   695 |                   0 | Hòa               |
| [Q09](../runs/aedebf80-4659-4b77-ae06-0aa2e272baa5/portfolio-stage2-server-20261111/result.json) |        (15, 150, 705) |                     697 |                   690 |                 +15 | Thắng             |
| [Q10](../runs/483dd871-8ccf-402d-971b-9f17c4615a8a/portfolio-stage2-server-20261111/result.json) |        (15, 150, 711) |                     697 |                   714 |                 −3 | Thua               |

Trên tám bài có đối chứng, Stage 2 **thắng 6, hòa 1, thua 1**. Tổng số phần là **5.672 so với 5.519**, chênh **+153 phần**. So với lượt `portfolio-v3` đã nộp trước đó, Stage 2 tăng số phần trên 8/9 ID Practice. Q08 giảm từ 697 xuống 695 phần. [Điểm server v3](../artifacts/server-submission-20261109/practice-online-vs-offline.md)

### 11/11 — Chọn cấu hình portfolio-stage3-adaptive

- Bổ sung bộ giải cho ngày ngắn, sửa tuyến ngày dài và mô phỏng trước ngày kế tiếp để chọn vị trí bàn giao. Cấu hình Adaptive giới hạn sửa tuyến sớm theo số đội, số xe và dung lượng nhiên liệu. Khi chạy từ đầu trên **16 bản đồ khác nhau**, Adaptive **thắng 12, hòa 4** so với Stage 2 và tăng **102 phần** gồm **71 Practice và 31 Mock**. Hai tiêu chí về số loại giữ nguyên ở cả 16 bài. Adaptive vượt **8/8 bài có Reference ngày 11/11**, với Q08 đạt 706 và Q10 đạt 727 phần. [Kết quả Stage 3](RESEARCH_STAGE3_RESULTS.md) · [Cấu hình Adaptive](../configs/archive/portfolio-stage3-adaptive.json)
- Phát lại độc lập **154/154 ngày**. Thời gian lập kế hoạch và kiểm tra hợp lệ có p95 **16,43 giây**, tối đa **28,66 giây**. Có **0 ngày** vượt ngân sách offline sau khi chừa ba giây. [Hồ sơ kiểm chứng Adaptive](../artifacts/research-next/s3-adaptive-all/audit.json)

### 11/11 — Tối ưu xuyên ngày và xác nhận Q07 trên server

- Tìm kiếm beam qua nhiều ngày để giữ các trạng thái khác nhau về vị trí, nhiên liệu và giao thông. Tối ưu lại các cửa sổ vài ngày bằng cách sửa tuyến và thử điểm bàn giao mới. Q07 lần lượt đạt **888 rồi 889 phần** offline. Các thử nghiệm giảm tắc nghẽn, tối ưu từng xe tuần tra qua cả trận và mô phỏng ngày kế tiếp tiếp tục tăng điểm trên cả tám bản đồ Practice. [Tìm kiếm xuyên ngày](history/RESEARCH_PRACTICE_TRAJECTORY.md) · [Sửa tuyến qua nhiều ngày](history/RESEARCH_PRACTICE_WINDOW.md) · [Đợt cải thiện Practice](history/RESEARCH_PRACTICE_GOAL.md)
- Nộp lại phương án Q07 đạt **`(15, 150, 888)`** lên server Practice. Server nhận **10/10 ngày** và xác nhận thêm **36 phần** so với lượt Stage 2 đạt 852. Điểm cuối và chuỗi hành động khớp phương án offline, với **1.517 khung replay** được kiểm chứng. [Hồ sơ xác nhận Q07](../artifacts/research-practice/q07-server-verification.json) · [Kết quả server Q07](../runs/66bb1d31-0e5e-44b7-a5db-88cb20e31775/practice-q07-888-server-20261111/result.json)

## Kết quả Practice hiện tại

Bảng ghi số phần. Hai tiêu chí về số loại đều đạt tối đa trên các lượt trong bảng. Cột server dùng lượt Stage 2 và lượt nộp lại Q07. Cột offline lấy phương án tốt nhất đã phát lại của từng bản đồ qua nhiều cấu hình và lượt tinh chỉnh. Q01 và Q02 có đầu vào giống hệt nhau nên tính một lần trong tổng. Phương án offline đã được phát lại đủ **90 ngày trên cả chín ID**, gồm Q02. [Hồ sơ offline theo bài](../artifacts/research-practice-goal/summary.json)

| Practice | Server gần nhất | Mốc đầu đợt offline | Tốt nhất offline | Tăng so với mốc đầu đợt |
|---|---:|---:|---:|---:|
| Q01/Q02 | 621 | 645 | 655 | +10 |
| Q03 | 686 | 722 | 735 | +13 |
| Q04 | 647 | 655 | 678 | +23 |
| Q06 | 755 | 806 | 815 | +9 |
| Q07 | 888 | 889 | 892 | +3 |
| Q08 | 695 | 731 | 743 | +12 |
| Q09 | 705 | 747 | 767 | +20 |
| Q10 | 711 | 728 | 754 | +26 |
| **Tổng tám bản đồ** | **5.708** | **5.923** | **6.039** | **+116** |

Kết quả offline vượt mục tiêu **6.024 phần** và cao hơn Reference trong ảnh ngày 11/11 ở cả **8/8 bài**, chênh tổng **+520 phần**. Riêng Q07 đạt **`(15, 150, 892)`** offline, hơn **9 phần** so với mốc 883 được báo sau bảng điểm. [Mốc và kết quả offline](../artifacts/research-practice-goal/summary.json) · [Reference ngày 11/11](../refer/benchmark-by-id-20261111.json) · [Mốc Q07 được báo sau](history/RESEARCH_PRACTICE_TRAJECTORY.md)

## Hệ thống và dữ liệu hiện có


| Thành phần                                                           | Nội dung                                                                                                                                                       |
| ---------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| [Mã Python](../hexudon)                                              | API client, CLI, mô phỏng, lập kế hoạch, quản lý lượt chạy và đối chiếu replay.                                                                   |
| [Mã C++](../hexudon/native/src)                                      | Các phần tính toán chuyên sâu của bộ lập kế hoạch.                                                                                                   |
| [Cấu hình](../configs)                                              | Danh sách game ID và cấu hình benchmark. `config.json` ở thư mục gốc dùng baseline. Các cấu hình Stage 2 và Stage 3 Adaptive nằm trong `configs/`. |
| [Bản chụp phiên bản](../versions) và [benchmark](../benchmarks) | Mã và dữ liệu đầu vào đã khóa, seed, lệnh tái lập và kết quả kỳ vọng theo phiên bản.                                                        |
| [Lượt chạy](../runs)                                               | Kết quả trọn trận và hồ sơ từng ngày theo game ID, gồm quan sát, phương án, dự đoán, phản hồi nộp và replay khi có dữ liệu.             |
| [Hồ sơ thực nghiệm](../artifacts) và [Reference](../refer)      | Kết quả đối chứng, phép đo thời gian, báo cáo phát lại, bảng điểm và dữ liệu tham chiếu đã cung cấp.                                      |

## Phạm vi đã kiểm chứng

- Bộ kiểm thử chạy lại ngày 12/11/2026 với **122 kiểm thử đạt**. Các kiểm thử và benchmark được bổ sung qua từng đợt để kiểm tra tính hợp lệ, tính tái lập, xử lý API và sự tương đương của phần tính toán C++.
- Benchmark offline chủ yếu dùng giao thông do đội mình tạo ra trên các đầu vào đã dùng trong phát triển. Stage 3 còn thử giao thông đối thủ mô phỏng trên Mock Q18. Kết quả tốt nhất Practice được tìm trước trên bản đồ đã biết. Khả năng tổng quát hóa trên bản đồ mới, dưới giao thông của đối thủ và deadline thi thật vẫn cần kiểm chứng. Dữ liệu về replay, cấu hình và ngân sách tính toán của Reference chưa có trong workspace. [Phạm vi Stage 2](history/RESEARCH_STAGE2_RESULTS.md#kiểm-chứng-thời-gian-và-giới-hạn) · [Thử nghiệm Stage 3](RESEARCH_STAGE3_RESULTS.md)
