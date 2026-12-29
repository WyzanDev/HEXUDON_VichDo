# Tối ưu thời gian lập kế hoạch bằng C++

Ngày: 10/11/2026. Đây là bước bổ sung theo yêu cầu đổi ngôn ngữ trong khi so sánh các biến thể thuật toán.

## Nút thắt đã đo

Profile một trạng thái thật đã lưu của **Mock Q06, ngày 6 (chỉ số từ 0)**, dùng seed và cấu hình v3 hiện tại. Lượt có profiler mất 111,002 giây; hành động khớp bản đã lưu.

| Hàm | Số lần gọi | Thời gian gồm hàm con trong lượt có profiler |
|---|---:|---:|
| `coordinated.repair` | 512 | 71,213s |
| `coordinated.insertion_cost` | 13.795.185 | 52,984s |
| `hybrid.CachedRouter.route` | 42.427.476 | 32,672s |
| `simulator.simulate_day` | 4.088 | 15,661s |

Các hàng lồng nhau, không cộng thời gian của chúng. Profiler có overhead; không lấy thời gian có profiler làm đối chứng tăng tốc.

Nguồn máy đọc được: `artifacts/research-next/profile-mock06-day06/summary.json`; dữ liệu cProfile gốc: `profile.pstats` trong cùng thư mục.

## Phần đã chuyển

- Chuyển vòng sửa tuyến bằng regret insertion sang C++17, dùng ma trận thời gian nén theo các điểm liên quan của ngày.
- Dữ liệu ma trận được chuẩn bị một lần trên mỗi decoder; các vòng chèn lặp không cần đi qua đối tượng Route và dictionary Python hàng triệu lần.
- Giữ thứ tự duyệt, giới hạn thời gian tuyến, tồn kho, so sánh regret và tie-break như Python. Các phép chọn ngẫu nhiên vẫn do cùng `random.Random` ở Python thực hiện trước khi gọi C++.
- Giữ hành vi cập nhật danh sách đầu vào của hàm repair. Không thay seed, số vòng, số lần restart hoặc ngân sách master/Beam trong đối chứng Python–C++.
- Tích hợp bằng extension CPython, không khởi động tiến trình C++ cho từng lần sửa. Kernel được biên dịch/khóa theo hash nguồn trước khi tính giờ planner.

Mã: `hexudon/native/src/search_accel.cpp`, `hexudon/native/native_search.py`. Cờ bật: `native_search=true`. Compiler: `g++ -std=c++17 -O3 -DNDEBUG -ffp-contract=off -fPIC -shared`; cần header CPython tương ứng, đã có trên máy hiện tại. CLI/API và lưu replay tiếp tục ở Python; các kernel Beam/master trước đó vẫn dùng C++.

## Kiểm chứng

- So hàm Python và C++ trên 30 fleet ngẫu nhiên: kết quả tuyến, RNG state và hành vi cập nhật input phải khớp.
- So toàn bộ chuỗi candidate và phương án của một lượt coordinated ở ba seed.
- Kiểm tra sơ bộ trên trạng thái Mock Q06 nói trên: C++ mất 9,119 giây, hành động khớp bản Python đã lưu. Đây chưa phải cặp đo liên tiếp trong cùng điều kiện; chưa dùng để công bố hệ số tăng tốc.
- Lượt `r6-native-control-all` đã chạy lại đủ 17 ID/164 ngày với tham số v3 không đổi ngoài backend repair; toàn bộ hash trajectory khớp `control-v3-configseed`. Audit độc lập không ghi nhận ngày vượt ngân sách đã dành trong lượt C++ này. Bằng chứng: `artifacts/research-next/native-policy-equivalence.json` và `r6-native-control-all/audit.json`.

Các phép đo cặp cuối dùng `experiments/legacy/benchmark_native_search.py`, biên dịch ngoài đồng hồ, cùng state/seed/work và không dùng profiler. Kết quả cuối và bảng so sánh điểm nằm trong `docs/history/RESEARCH_NEXT_RESULTS.md`.

## Kết quả đo cặp cuối

Hai lần đo mỗi chế độ/trạng thái, lấy median; các phép đo chạy nối tiếp sau khi các job so sánh cả trận đã kết thúc. Compilation không tính trong planner.

| Trạng thái | Python | C++ | Tăng tốc | Hành động |
|---|---:|---:|---:|---|
| Mock Q06, ngày 6 | 16.296s | 6.360s | 2.56× | Khớp |
| Mock Q05, ngày 2 | 13.284s | 5.469s | 2.43× | Khớp |
| Practice Q01, ngày 0 | 7.077s | 3.597s | 1.97× | Khớp |
| Practice Q10, ngày 3 | 10.457s | 4.337s | 2.41× | Khớp |

Đã tìm kiếm lại 17/17 trận, 164 ngày bằng backend C++; toàn bộ hash quan sát/hành động/kết quả khớp bản Python đối chứng, gồm Q01/Q02 có cấu hình giống nhau. Đây là bằng chứng giữ nguyên chất lượng ở cùng seed/work, tách khỏi những thay đổi thuật toán khác.

Các hệ số ở bảng chỉ áp dụng cho những trạng thái đã đo. Dữ liệu/lệnh tái lập: `artifacts/research-next/native-speed-comparison.json`, `artifacts/research-next/run-paired-native-benchmark.sh`.
