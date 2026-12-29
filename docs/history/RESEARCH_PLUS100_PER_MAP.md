# Mục tiêu +100 phần mỗi bài Practice — phân tích, cận trên và thử nghiệm

Cập nhật 12/11/2026. Mốc là phương án offline tốt nhất đã phát lại của từng bản đồ ([summary](../../artifacts/research-practice-goal/summary.json)). Mục tiêu là mỗi bài tăng ít nhất 100 phần, chạy offline, không nộp server.

| Bài | Tốt nhất hiện tại | Mốc +100 |
|---|---:|---:|
| Q01/Q02 | 655 | 755 |
| Q03 | 735 | 835 |
| Q04 | 678 | 778 |
| Q06 | 815 | 915 |
| Q07 | 892 | 992 |
| Q08 | 743 | 843 |
| Q09 | 767 | 867 |
| Q10 | 754 | 854 |

## Kết luận

- **Q07 không thể đạt 992**, với mọi cách chọn vai trò xe. Cận trên chặt là 976 khi có 1 tanker và 870 khi không tanker.
- **7 bài còn lại chưa đạt.** Bằng chứng cho thấy mục tiêu nằm ngoài tầm của họ thuật toán hiện có:
  - Trong ngày, định tuyến đã gần tối ưu.
  - Kho điểm lớn duy nhất còn lại là tắc đường do đội tự gây ra.
  - Với Q01, Q04 và Q06, kể cả trong thế giới giả định không có tắc đường, bộ giải vẫn chưa chạm mốc.
- **Sáu vòng thử nghiệm không tăng điểm** của phương án tốt nhất trên bản đồ nào. Tổng Practice vẫn là 6.039.
- Đợt sau, dùng cột orienteering chính xác, đưa tổng lên **6.089 (+50)**: [Tối đa Practice offline](RESEARCH_PRACTICE_MAX.md).

## Điểm yếu đo được

Script [analyze_best.py](../../experiments/goal2/analyze_best.py) phát lại phương án tốt nhất và tách thời gian của từng patrol.

- **Thời gian chết rất ít.** Patrol chờ dưới 1,5% số bước. Mọi patrol đều kết thúc ngày trên một quán để ăn miễn phí ở bước đầu ngày sau.
- **Ngày dài chạm trần tồn kho, ngày ngắn bị giới hạn thời gian.** Ví dụ Q07 ngày 0 đạt 120/120; Q10 ngày 2 (61 bước) chỉ đạt 29/120.
- **Tồn kho mọi quán ≥ số patrol trên cả 8 bản đồ.** Các patrol không bao giờ tranh tồn kho, nên số phần của đội trong một ngày bị chặn bởi tổng của các bài orienteering một xe độc lập. Giữa các patrol chỉ còn ba ràng buộc chung: phủ đủ loại, tắc đường và lịch tanker.
- **Không thể bỏ tanker.** Phương án hiện tại tiêu 4.300–5.800 nhiên liệu mỗi trận, trong khi không có tanker cả đội chỉ có 800–2.265 ([fuel_budget.py](../../experiments/goal2/fuel_budget.py)). Cận nhiên liệu cho đội không tanker thấp hơn điểm hiện tại ở Q03, Q04, Q06, Q09, Q10 ([no_tanker_bound.py](../../experiments/goal2/no_tanker_bound.py)).

### Tách khoảng trống bằng cận chính xác

[bounds.py](../../experiments/goal2/bounds.py) giải chính xác bài orienteering một xe: tối đa số quán ghé được trong T bước. Thuật toán là branch-and-bound có cận knapsack theo cạnh vào rẻ nhất và bộ nhớ trội theo `(vị trí, tập đã ghé)` ([orienteer_ub2.cpp](../../experiments/goal2/native/orienteer_ub2.cpp)). Bốn cận cho mỗi ngày:

| Cận | Vị trí đầu ngày | Tình trạng đường |
|---|---|---|
| UB_state | thực tế của phương án | thực tế |
| UB_state_clear | thực tế | luôn thông thoáng |
| UB_start | quán tốt nhất | thực tế |
| UB_clear | quán tốt nhất | luôn thông thoáng — cận hợp lệ cho mọi phương án cùng số patrol |

Ngày dài hơn 140 bước dùng trần tồn kho, nên cận vẫn hợp lệ nhưng lỏng. Kết quả nằm trong [artifacts/goal2/bounds](../../artifacts/goal2/bounds).

| Bài | Đạt | UB_state | UB_state_clear | UB_start | UB_clear |
|---|---:|---:|---:|---:|---:|
| Q01 | 655 | 760 | 787 | 774 | 831 |
| Q03 | 735 | 926 | 971 | 944 | 1.032 |
| Q04 | 678 | 749 | 777 | 828 | 900 |
| Q06 | 815 | 952 | 996 | 985 | 1.030 |
| Q07 | 892 | 945 | 969 | — | **976** |
| Q08 | 743 | 866 | 917 | 876 | 928 |
| Q09 | 767 | 901 | 954 | 916 | 964 |
| Q10 | 754 | 903 | 956 | 912 | 968 |

Trên các ngày giải chính xác được (≤ 140 bước):
- **Định tuyến** (UB_state − đạt) chỉ còn 0–4 phần mỗi ngày. Q07 ngày 2, 4, 6, 8 đạt đúng tối ưu: 64, 60, 52, 84.
- **Bàn giao** (UB_start − UB_state) là 0–7 phần mỗi ngày.
- **Tắc đường** (UB_state_clear − UB_state) là phần lớn nhất: 4–17 phần mỗi ngày ngắn. Ví dụ Q08 ngày 5 đạt 47, nếu đường thông thoáng thì tối đa 65; Q10 ngày 2 đạt 29, tối đa 45.

### Chứng minh Q07 không đạt 992

Với 4 patrol, cận theo ngày là `min(120, 4 × OP)`:
- Năm ngày dài (233, 170, 201, 220, 175 bước): mỗi ngày tối đa 120, cộng 600.
- Ngày 2, 4, 6 (UB_clear chính xác): 72 + 64 + 60.
- Ngày 8 và 9: giải riêng từng quán xuất phát trên đường thông thoáng, mỗi patrol tối đa 22 và 23 phần ([q07-beststart.log](../../artifacts/goal2/bounds/q07-beststart.log)), tức 88 + 92.

Tổng **976 < 992**. Có từ 2 tanker trở lên thì mọi số hạng đều nhỏ hơn.

Không tanker, mỗi patrol chỉ có 394 nhiên liệu cho cả trận. Cận orienteering hai tài nguyên (thời gian và nhiên liệu, mỗi loại nới riêng) cộng phân bổ nhiên liệu qua các ngày bằng DP cho tối đa 174 phần mỗi xe, tức **870** cho 5 xe ([notanker-Q07.log](../../artifacts/goal2/bounds/notanker-Q07.log)).

### Trần khi không có tắc đường

Cùng bộ tìm kiếm, chạy từ đầu với cùng seed và ngân sách (`width 4, iterations 90, combinations 10`), một lần trên bản đồ thật và một lần trên bản sao có ngưỡng tắc vô hạn ([artifacts/goal2/round4](../../artifacts/goal2/round4)):

| Bài | Từ đầu, đường thật | Từ đầu, không tắc | Tắc làm mất | Mốc +100 |
|---|---:|---:|---:|---:|
| Q01 | 645 | 732 | 87 | 755 |
| Q03 | 707 | 837 | 130 | 835 |
| Q04 | 640 | 706 | 66 | 778 |
| Q06 | 796 | 881 | 85 | 915 |
| Q07 | 875 | 914 | 39 | 992 |
| Q08 | 724 | 849 | 125 | 843 |
| Q09 | 742 | 874 | 132 | 867 |
| Q10 | 729 | 862 | 133 | 854 |

Tắc đường do đội tự gây ra là kho điểm lớn duy nhất còn lại, khoảng 40–130 phần mỗi bài. Riêng Q01, Q04, Q06, Q07 còn thấp hơn mốc ngay cả khi không có tắc đường. Với Q03, Q08, Q09, Q10, muốn đạt mốc phải lấy lại gần như toàn bộ phần tắc.

## Nghiên cứu và mô hình đã áp dụng

- **Orienteering chính xác.** Phát hiện "tồn kho ≥ số patrol" biến bài toán ngày thành các bài orienteering một xe. Hướng giải theo DP có cận và nới không gian trạng thái của [Righini & Salani](https://air.unimi.it/handle/2434/35797), [branch-and-price cho TOP](https://air.unimi.it/bitstream/2434/609523/4/bc_top_reviewed.pdf) và [branch-and-cut cho OP cỡ lớn](https://deepai.org/publication/a-revisited-branch-and-cut-algorithm-for-large-scale-orienteering-problems). Dự án dùng branch-and-bound với cận knapsack, đủ để giải chính xác các ngày ≤ 140 bước.
- **Định giá tắc nghẽn.** Phí biên Pigou và định giá bằng nhân tử Lagrange, trong đó biến đối ngẫu của ràng buộc sức chứa được dùng làm phí theo thời gian ([Lagrangian Road Pricing](https://www.scitepress.org/Papers/2013/42871/42871.pdf), [flows over time và phí](https://arxiv.org/pdf/1912.00082)). Chưa tìm thấy công trình nào gộp đủ orienteering nhiều xe, nhiều ngày và tắc đường nội sinh. Gần nhất là mô hình tắc nghẽn nội sinh của Liu, Mirchandani và Zhou mà dự án đã dùng.
- **Xấp xỉ quy hoạch động.** Dùng giá trị orienteering chính xác của ngày kế tiếp làm hàm giá trị cho vị trí bàn giao.

## Các vòng thử nghiệm

Mọi vòng dùng [trajectory_vfa.py](../../experiments/goal2/trajectory_vfa.py). Đây là bản của `practice_trajectory.py`, thêm bảng giá trị bàn giao, phí đường theo ngày và trọng số tắc. Dữ liệu nằm trong [artifacts/goal2](../../artifacts/goal2).

| Vòng | Phương pháp | Q10 | Q08 | Kết luận |
|---|---|---|---|---|
| 1 | Hàm giá trị bàn giao chính xác, khởi tạo từ phương án tốt nhất | 754 (đối chứng 754) | 743 (743) | Không tăng |
| 2 | Lagrange theo ô đường × ngày, 6 vòng subgradient, khởi tạo từ phương án tốt nhất | 754 ở mọi vòng | 743 ở mọi vòng | Beam luôn giữ quỹ đạo gốc |
| 3 | Phí đường đồng đều 0/6/14/28, chạy từ đầu | 729–734 | 719–724 | Chỉ nhiễu ±5 |
| 4 | Phản thực tế không tắc đường | 862 | 849 | Đo trần, bảng trên |
| 5 | Lagrange chạy từ đầu, 5 vòng, bước 1,5 và 5 | 729–740 (đối chứng 734) | 721–732 (đối chứng 719) | +6 đến +13, ngang nhiễu seed; lượng vượt sức chứa không giảm |
| 6 | Nhân trọng số tắc tương lai ×4, ×10 | 725, 706 (734) | 716, 707 (719) | Xấu đi |

Vòng 3, 5 và 6 cho thấy trọng số tắc của bộ tìm kiếm đã gần cân bằng biên. Bớt đi đường mất đúng bằng phần tắc tiết kiệm được, còn định giá theo ô chỉ dồn tắc sang ô khác.

## Đề xuất

1. **Đặt mốc thực tế.** Mỗi lượt tinh chỉnh trước đây mang lại khoảng +3 đến +26 phần mỗi bài. Q07 chỉ còn tối đa 84 phần trên giấy, dưới mốc +100 kể cả khi mọi patrol ghé được hết quán ở mọi ngày dài.
2. **Nếu muốn khai thác phần tắc đường**, cần một bộ lập kế hoạch khác hẳn. Hướng khả dĩ: lập lịch cho trục đường "nghỉ" 2 ngày trước những ngày cần nó, giải bằng MIP hoặc CP-SAT theo cột tuyến trên cửa sổ 2–3 ngày, có ràng buộc lượt dùng mỗi ô trong cửa sổ hai ngày. Máy hiện chưa cài OR-Tools. Kể cả lấy lại toàn bộ phần tắc, Q01, Q04, Q06, Q07 vẫn không chạm mốc.
3. **Khi thi nhiều đội**, giao thông do đối thủ quyết định một phần, nên giá trị của hướng này trên bảng Practice một đội không chuyển nguyên sang thi thật.

## Tái lập

Chạy từ thư mục dự án; biên dịch kernel trước:

```bash
g++ -O3 -march=native -std=c++17 -o experiments/goal2/native/orienteer_ub2 experiments/goal2/native/orienteer_ub2.cpp
g++ -O3 -march=native -std=c++17 -o experiments/goal2/native/orienteer_fuel experiments/goal2/native/orienteer_fuel.cpp
.venv/bin/python experiments/goal2/bounds.py Q07
.venv/bin/python experiments/goal2/best_start_exact.py Q07 128,134 200000000 2
NT_LIMIT=5000000 NT_STEP=3 .venv/bin/python experiments/goal2/no_tanker_exact.py Q07
sh experiments/goal2/run_round4.sh
```

Các vòng khác: `experiments/goal2/run_round1.sh` … `run_round6.sh`.
