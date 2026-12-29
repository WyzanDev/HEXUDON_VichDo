# Học máy cho HEXUDON: đánh giá giới hạn và thiết kế đề xuất

## Kết luận

Có cơ sở để thử huấn luyện model cho bài này. Hướng tôi ưu tiên là **model đánh giá phương án dài hạn và hướng dẫn tìm kiếm**, kết hợp với decoder và simulator hiện có. Một policy sinh toàn bộ kế hoạch cũng có thể nghiên cứu, nhưng cần thay đổi biểu diễn hành động, dữ liệu và quy trình huấn luyện nhiều hơn.

Chưa có model nào được huấn luyện trong lần đánh giá này. Những kiến trúc và mốc thực nghiệm dưới đây là đề xuất, chưa phải mức tăng điểm đã đo được.

## 1. Giới hạn hiện tại có bằng chứng

| Giới hạn | Biểu hiện trong hybrid-v1 | Khả năng dùng model |
|---|---|---|
| Mục tiêu ngắn hạn | `Decoder.key` xét loại đã có, loại trong ngày, phần trong ngày, rồi tổng nhiên liệu cuối ngày | Học giá trị tương lai của vị trí/nhiên liệu/giao thông kết thúc ngày |
| Beam cắt ứng viên bằng luật cố định | Width 4, depth 6, mỗi node chỉ lấy 6 extension theo rank viết tay | Học rank hoặc proposal để đưa thêm nhánh có triển vọng vào Beam |
| ALNS thích nghi còn thô | Bốn operator; cộng trọng số khi có cải thiện, chưa xét ngữ cảnh quyết định | Học operator, vùng tháo lịch và mức phá theo trạng thái tìm kiếm |
| Lịch nạp có tập điểm hẹn hẹp | Vị trí hai xe, mục tiêu và ô giữa đường tiếp cận | Model đề xuất điểm/vùng hẹn, decoder giải lịch chính xác |
| Oracle đường đi hạn chế | Chỉ nhanh nhất hoặc ít nhiên liệu nhất | Phải mở rộng oracle nếu muốn thêm tuyến khả thi; ranker không tự khôi phục tuyến đã bị loại |
| Cấu hình vai trò cố định | Agent 0 làm xe hỗ trợ, không tìm số lượng/vị trí vai trò theo map | Có thể học chọn vai trò đầu trận sau khi có dataset phù hợp |
| Mô hình đối thủ đơn giản | Benchmark offline cho đối thủ đóng góp lưu lượng bằng 0 | Có thể học/dự báo lưu lượng nếu thu được lịch sử đối thủ; hiện thiếu dữ liệu này |

Hai lượt thua của hybrid-v1 đều tăng phần nhưng giảm tổng loại theo ngày. Ở ngày chỉ số 5, Practice Q01 chỉ lấy 18 loại và Mock Q01 lấy 19 loại. Đây là dấu hiệu đáng khảo sát về tác động nhiều ngày và thứ tự tuyến; chưa chứng minh riêng một nguyên nhân hoặc rằng một model sẽ sửa được hai ca đó.

### Giới hạn của bộ kiểm chứng

- 17 ID chỉ tương ứng 12 nhóm `map + spots`.
- Mỗi solver có 164 trạng thái đầu ngày trong một lượt suite; các trạng thái liên tiếp có tương quan và một số bản đồ lặp cấu trúc.
- 656 ngày trong benchmark gồm hai solver và hai lần lặp giống nhau. Lượt lặp phục vụ kiểm tra tái lập, không tạo dữ liệu độc lập mới.
- Đã dùng các bài này nhiều lần để nghiên cứu và đánh giá. Nên coi chúng là tập regression/phát triển, không tiếp tục gọi là tập test chưa từng xem.
- Log hiện có lưu phương án chọn và tóm tắt cải thiện, chưa lưu mọi candidate với nhãn phản thực dài hạn. Cần pipeline dữ liệu mới nếu huấn luyện ranker tốt.

## 2. Model nên học quyết định nào?

### A. Ranker/value model cho phương án — ưu tiên chất lượng chiến lược

Cho một trạng thái đầu ngày, tạo nhiều phương án hợp lệ bằng Beam/ALNS. Model đánh giá tác động của từng phương án tới những ngày còn lại.

Ví dụ quyết định: hai phương án đều lấy đủ loại hôm nay; phương án A lấy thêm vài phần nhưng đưa các xe xa chuỗi hiếm của ngày mai; phương án B để xe/nhiên liệu ở vị trí thuận lợi cho ngày mai ngắn. Model cần học sự đánh đổi này.

Đầu vào đề xuất:

- Bản đồ và đặc trưng điểm udon; chi phí thời gian/nhiên liệu theo mạng đường.
- Vị trí, nhiên liệu và vai trò từng xe ở cuối candidate.
- Loại đã có trong trận, số ngày còn lại, lịch step các ngày tới.
- Lịch sử lưu lượng đã biết và lưu lượng của candidate hôm nay.
- Khả năng tiếp cận các chuỗi hiếm, độ dư thời gian và các lịch hẹn dự kiến.

Nhãn cần được tạo bằng rollout từ **chính trạng thái kết thúc candidate**, ít nhất qua ngày tiếp theo, tốt hơn qua phần trận còn lại. Mỗi candidate tự sinh lịch sử tiếp theo. Không lấy `day06.json` của một lượt khác làm quan sát tương lai của candidate.

Có thể huấn luyện dự đoán nhiều đầu: khả năng phủ từng loại, tổng loại tương lai và phần tương lai; hoặc học xếp hạng cặp candidate theo bộ điểm cuối trận của rollout. Rollout dùng một teacher cố định chỉ là nhãn theo teacher đó, không phải nghiệm tối ưu thật.

Một ranker chỉ học bắt chước `Decoder.key` hiện tại sẽ kế thừa mục tiêu ngắn hạn. Muốn khắc phục điểm yếu nhiều ngày, nhãn phải chứa thông tin kết quả nhiều ngày hoặc teacher có khả năng nhìn trước.

### B. Learned ALNS controller — ưu tiên hiệu quả tìm kiếm

Model chọn:

- Operator nào nên thử ở bước hiện tại.
- Cụm điểm/xe/lần nạp nào nên tháo khỏi lịch.
- Mức phá và việc chấp nhận một bước tạm thời kém.

Đầu vào có thể là độ phủ loại, mức thiếu nhiên liệu, bước tìm kiếm, thời gian trì trệ, phân bố thời gian chờ và lịch sử hiệu quả của operator. Nhãn ban đầu có thể đo bằng việc chạy thử nhiều operator trên cùng trạng thái với cùng số bước, rồi lưu mức cải thiện và CPU thực tế.

Hướng này có paper rất sát: DR-ALNS học chọn operator, tham số và tiêu chí chấp nhận trên một biến thể orienteering. [Reijnen và cộng sự, ICAPS 2024](https://arxiv.org/abs/2211.00759). Đây là cơ sở cho cách tích hợp, không phải bảo đảm tăng điểm HEXUDON.

Nếu chỉ muốn một pilot ít thay đổi kiến trúc, có thể bắt đầu bằng contextual bandit hoặc model tabular nhỏ cho lựa chọn operator. Nó không tự giải quyết điểm yếu đánh giá nhiều ngày.

### C. Policy học trực tiếp cách dựng tuyến — hướng mở rộng

Policy chọn các hành động macro như:

```text
Visit(agent, spot)
Refuel(patrol, tanker, rendezvous)
FinishRoute(agent)
```

Có thể huấn luyện bằng imitation trước, sau đó reinforcement learning trong simulator. Cần action mask, decoder và kiểm tra lịch đồng bộ; không yêu cầu model sinh đúng chuỗi hàng trăm hướng di chuyển ngay từ đầu.

Các Agent trong đội có thể được điều khiển tập trung vì chương trình biết trạng thái chung. Một policy tập trung có biểu diễn từng Agent là điểm khởi đầu hợp lý; chưa cần mô hình mỗi xe là một learner độc lập. Policy song song nhiều Agent là hướng sau nếu chi phí quyết định trở thành nút thắt.

## 3. Kiến trúc model phù hợp

### Pilot với dữ liệu có cấu trúc

Tạo feature cho từng cặp `(trạng thái, candidate)` và so một ranker tabular/MLP nhỏ với ranker viết tay. Đây là phép kiểm tra xem thông tin và nhãn có giá trị hay không trước khi tăng độ phức tạp của mạng.

Feature có thể gồm tổng/nhỏ nhất khoảng cách tới các chuỗi chưa có, số xe có thể chạm chuỗi hiếm trong ngân sách ngày sau, nhiên liệu dư, phần trùng loại, độ tập trung vị trí và chi phí hỗ trợ. Không đưa game ID hoặc số hiệu chuỗi có ý nghĩa cố định vào model để học thuộc bài.

### GNN / attention khi mở rộng

Dùng các token/node có kiểu: điểm udon, Agent tuần tra, Agent hỗ trợ, ngữ cảnh ngày. Các quan hệ chứa thời gian đi, nhiên liệu cần, thuộc cùng chuỗi, khả năng hẹn gặp và trạng thái đường.

Cần biểu diễn được các ô/địa hình hoặc chi phí đường thật; tọa độ Euclid đơn thuần không diễn tả ao, núi và đường vòng. Cần xử lý số điểm/Agent thay đổi và tính tương đương khi đổi nhãn chuỗi. Chuỗi 18 chỉ là nhãn, không nên được học là một loại luôn quan trọng.

Các biến thể routing đã được nghiên cứu bằng attention và reinforcement learning, bao gồm Orienteering: [Kool, van Hoof & Welling, ICLR 2019](https://arxiv.org/abs/1803.08475). Để xử lý nhiều Agent, có thể tham khảo [PARCO](https://arxiv.org/abs/2409.03811). Các mask xử lý xung đột của bài gốc cần điều chỉnh: HEXUDON cho phép cùng ô và nhiều xe lấy cùng điểm tới giới hạn tồn kho.

## 4. Model và bộ giải chính xác chia việc như thế nào?

```text
Trạng thái hiện tại
   → model gợi ý/xếp hạng mục tiêu, vùng sửa hoặc phương án
   → Beam/ALNS sinh và cải thiện phương án
   → decoder lập tuyến và lịch tiếp nhiên liệu
   → simulator kiểm tra chính xác
   → chọn phương án hợp lệ, lưu đầy đủ dữ liệu và nộp
```

Simulator bảo vệ tính hợp lệ, không bảo đảm model xếp hạng đúng hay điểm không giảm. Vì vậy vẫn cần đối chứng và kiểm tra rủi ro mất độ đa dạng. Model cũng không thay thế các điều kiện logic hoặc mở rộng oracle một cách tự động.

Sự kết hợp học máy và tìm kiếm truyền thống có tiền lệ rõ ở [NeuroLKH, NeurIPS 2021](https://proceedings.neurips.cc/paper_files/paper/2021/hash/3d863b367aa379f71c7afc0c9cdca41d-Abstract.html): mạng hướng dẫn bộ tìm kiếm. Với HEXUDON, phần được học và các ràng buộc phải được thiết kế lại.

## 5. Dữ liệu huấn luyện

### Sinh bản đồ và tình huống

Cần sinh nhiều map mới theo luật và kiểm tra tính liên thông, vị trí điểm/Agent hợp lệ, giới hạn map, số xe/ngày, tồn kho và nhiên liệu. Phân phối cần có cả cụm chuỗi hiếm, đường vòng, ngày ngắn, xe gần cạn nhiên liệu và lịch tiếp nhiên liệu khó.

Biến đổi nhẹ một map cũ không tạo một nhóm test độc lập. Mọi biến thể, ảnh phản chiếu hoặc bản đổi nhãn của cùng một map phải nằm trong cùng nhóm khi chia dữ liệu. Nên bổ sung nhiều cấu trúc địa hình mới thay vì chỉ đổi seed tuyến trên 12 nhóm hiện tại.

Đối thủ phải được xử lý thành các kịch bản riêng: lưu lượng thấp/cao, tập trung quanh nút cổ chai hoặc tạo bởi policy đối thủ được mô phỏng. Tình huống giả lập không được trình bày là hành vi đối thủ thật. Hiện chưa có cơ sở huấn luyện một predictor đối thủ đáng tin chỉ từ benchmark lưu lượng đối thủ bằng 0.

### Tạo nhãn bằng teacher

1. Dùng nguồn teacher đã đóng băng, chạy nhiều seed và ngân sách lớn hơn bản chạy thi.
2. Lưu cả candidate tốt, trung bình, kém và các trường hợp thất bại; không chỉ giữ phương án cuối.
3. Với mỗi candidate cần đánh giá dài hạn, rollout từ kết thúc của nó bằng cùng bộ kịch bản đối thủ.
4. Gắn nhãn theo bộ điểm thực của rollout và nguồn teacher. Không gọi nhãn này là tối ưu nếu chưa có chứng minh.
5. Khi model được dùng để chọn phương án, thu thập thêm trạng thái nó thực sự tạo ra để giảm chênh lệch phân phối với dữ liệu teacher ban đầu.

Huấn luyện supervised từ lời giải không tối ưu vẫn có thể hữu ích khi model học cách chọn phần cần cải thiện và giao lại cho subsolver. [Learning to Delegate, Li, Yan & Wu, NeurIPS 2021](https://papers.nips.cc/paper/2021/hash/dc9fa5f217a1e57b8a6adeb065560b38-Abstract.html) là một ví dụ nghiên cứu theo hướng này.

### Hồ sơ dữ liệu tối thiểu

```text
map_family, map_seed, scenario_seed, teacher_version, teacher_seed
trạng thái đầu vào hợp lệ, chỉ dùng thông tin có thể biết khi ra quyết định
candidate hoặc hành động macro, decoder_version
kết quả mô phỏng, vi phạm nếu có
return nhiều ngày, chất lượng teacher, kịch bản giao thông
nhóm train/validation/test và hash dữ liệu
```

## 6. Reward/loss phải giữ đúng thứ tự chấm điểm

Không đặt tùy ý các trọng số như `100×loại + phần`; tổng phần đủ lớn có thể làm một loại bị đánh đổi sai luật.

Với supervised ranking, so cặp nhãn theo bộ `(loại toàn trận, tổng loại theo ngày, phần)`. Với RL, có thể dùng mục tiêu nhiều đầu hoặc biểu diễn scalar bằng các cơ số dựa trên cận trên đã chứng minh. Dù cách mã hóa đúng về mặt số học, độ khó tối ưu và sai số dự đoán vẫn phải được đo.

Lợi ích giảm nhiên liệu/đi lại chỉ nên dùng làm tín hiệu hỗ trợ hoặc shaping được thiết kế cẩn thận; không để nó làm lệch mục tiêu thi. Khi học dự báo tương lai, thứ tự của các đại lượng dự báo không bảo đảm thứ tự điểm thật. Cần đánh giá riêng tỷ lệ mất loại ở hai tiêu chí ưu tiên.

## 7. Kiểm chứng công bằng và tái lập

Giữ nguyên bundle v1 hiện có. Dataset, model và solver học máy được phiên bản hóa mới, không sửa snapshot baseline để làm mốc yếu đi.

Đối chứng nên có:

- Hybrid-v1 gốc.
- Hybrid + ranker viết tay có thêm feature nhìn trước.
- Hybrid + ranker tabular nhỏ.
- Hybrid + GNN/attention ranker.
- Hybrid chỉ tăng ngân sách tìm kiếm, để tách lợi ích model với lợi ích thêm CPU.
- Phiên bản chỉ chọn ALNS operator nếu muốn tách đóng góp từng thành phần học.

Chạy hai chế độ: cùng số candidate/số vòng để chẩn đoán cơ chế; cùng ngân sách thời gian để kiểm tra thực dụng. Tính cả inference, decoder, route oracle và simulator vào thời gian online. Báo riêng chi phí tạo dữ liệu và huấn luyện.

Đo thắng/hòa/thua theo bộ điểm, độ phủ loại, trường hợp không hợp lệ, p95 thời gian, mức cải thiện trên mỗi lần mô phỏng và khả năng tổng quát theo kích thước map/Agent/fuel/traffic. Đánh giá trọn trận từ đầu; không chỉ chấm lại cùng vài snapshot đã có.

Đóng băng:

- Nguồn teacher, nguồn solver và generator; toàn bộ seed.
- Dataset/split theo nhóm bản đồ; normalization chỉ fit trên train.
- Checkpoint, feature schema, decode policy và hash của chúng.
- Phiên bản Python/framework và chế độ inference; dùng tie-break ổn định.

Seed cố định giúp tái lập nhưng không tự bảo đảm training bitwise giống nhau trên mọi GPU/framework. Đối với thi đấu, nên triển khai checkpoint đã đóng băng với inference xác định và kiểm tra lặp lại đúng môi trường đích; đo nhiều training seed riêng khi đánh giá độ bền của phương pháp.

## 8. Lộ trình đề xuất

### Thử nghiệm đầu tiên tôi chọn

**Learned plan ranker cho giá trị nhiều ngày, giữ decoder/simulator hiện có.**

Lý do: nó tác động trực tiếp tới khoảng trống của `Decoder.key` và hai ca mất độ đa dạng; có thể học từ rollout do hệ thống hiện có tạo ra; chưa đòi hỏi học mọi bước điều khiển.

Các mốc nên đạt trước khi đi tiếp:

1. Generator sinh tình huống hợp lệ và môi trường rollout nhiều ngày nhất quán.
2. Nhãn phản thực đủ đa dạng; pipeline không rò thông tin tương lai vào feature.
3. Ranker nhỏ vượt đối chứng viết tay trên nhóm map mới, không chỉ giảm training loss.
4. GNN/attention chỉ được giữ nếu cải thiện bộ điểm hoặc hiệu quả tìm kiếm với chi phí inference chấp nhận được.
5. Sau đó mới mở rộng sang learned ALNS controller hoặc policy macro học bằng RL.

Nếu ưu tiên một PoC rẻ hơn để kiểm tra hạ tầng học máy trước, chọn model điều khiển ALNS operator. Cần ghi rõ nó chủ yếu giải bài toán phân bổ ngân sách tìm kiếm, chưa sửa mục tiêu dài hạn.

## 9. Paper để đọc tiếp

| Công trình | Liên hệ với dự án |
|---|---|
| [Attention, Learn to Solve Routing Problems!, ICLR 2019](https://arxiv.org/abs/1803.08475) | Policy attention cho routing/orienteering, huấn luyện bằng RL |
| [Online Control of ALNS using Deep RL, ICAPS 2024](https://arxiv.org/abs/2211.00759) | Model điều khiển operator và tham số ALNS |
| [Learning to Delegate, NeurIPS 2021](https://papers.nips.cc/paper/2021/hash/dc9fa5f217a1e57b8a6adeb065560b38-Abstract.html) | Học chọn subproblem rồi dùng solver truyền thống cải thiện |
| [NeuroLKH, NeurIPS 2021](https://proceedings.neurips.cc/paper_files/paper/2021/hash/3d863b367aa379f71c7afc0c9cdca41d-Abstract.html) | Mô hình hướng dẫn tìm kiếm thay vì sinh toàn bộ lời giải |
| [Learning to Perform Local Rewriting, NeurIPS 2019](https://proceedings.neurips.cc/paper/2019/file/131f383b434fdf48079bff1e44e2d9a5-Paper.pdf) | Học vùng và phép sửa của lời giải đang có |
| [PARCO, bản tác giả](https://arxiv.org/abs/2409.03811) | Xây policy phối hợp nhiều Agent; cần thêm logic nạp/tồn kho cho HEXUDON |

Các paper cung cấp bằng chứng khả thi trên bài toán của họ. Chưa có bằng chứng thực nghiệm rằng model đề xuất ở đây sẽ vượt hybrid-v1 trên HEXUDON; cần các thí nghiệm và đối chứng nêu trên.
