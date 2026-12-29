# Nghiên cứu để vượt Reference trong ngân sách thi

Ngày khảo sát: **09/11/2026**. Mục tiêu người dùng chọn: **ưu tiên điểm cao nhất trong thời gian thi hiện có**, thay vì chốt một tỷ lệ tăng phần tùy ý.

Giới hạn tiếp tục giữ: không huấn luyện mô hình, không sinh môi trường huấn luyện, không rollout ngày tương lai trong planner. Simulator hiện có được dùng để kiểm tra candidate của ngày hiện tại và benchmark trọn trận.

## 1. Điểm xuất phát và ngân sách thật

- Bản chốt dùng làm đối chứng là coordinated-v2; thắng hybrid-v1 trên 17/17 ID đã đo.
- So Reference tốt nhất ở tám Practice có đối chứng: 7 thắng, 1 thua. Q08: v2 666 phần, trial tốt nhất 675, Reference 694; hai tiêu chí loại đều bằng `(15,150)`.
- Trong fixture hiện có, các bài Q01-Q04 dùng **30 giây/ngày**; các bài còn lại dùng **45 giây/ngày**, cho cả Practice và Mock tương ứng. Không giả định mọi bài có cùng deadline.
- `deadline_margin_seconds` của client đang là 2. Prototype ghi thêm phép kiểm tra `planning + validation <= daySeconds - 3`; phần 3 giây là khoảng dự phòng thí nghiệm, không phải bảo đảm latency mạng.
- V2 trung bình khoảng 2,341 giây/ngày trên 328 mẫu, lớn nhất khoảng 9,799 giây. Còn dư địa thử bộ sửa mạnh hơn, nhưng phải đo cả ngày chậm nhất và đủ trận.

Nguồn: [bảng thuật toán/cấu hình](/home/ubuntu/Documents/PROCON/docs/SOLVER_ALGORITHM_AND_CONFIG_COMPARISON.md), fixture đã khóa và [bảng điểm hiện tại](/home/ubuntu/Documents/PROCON/docs/history/CURRENT_BEST_VS_REFERENCE.md).

## 2. Tiêu chí chọn paper

Ưu tiên công trình có công bố ở tạp chí khoa học, nguồn tác giả/nhà xuất bản kiểm chứng được, và cơ chế có thể ghép vào đúng các giới hạn còn lại của HEXUDON. Phân biệt ba mức bằng chứng:

1. Kết quả tác giả công bố trên bài toán của họ.
2. Thiết kế điều chỉnh cho HEXUDON của dự án này.
3. Điểm tăng đã đo bằng chính simulator/fixture của dự án.

Mức 1 không được dùng để khẳng định mức 3. Các số BKS/optimality của paper không phải tỷ lệ tăng điểm dự kiến của chúng ta.

## 3. Các công trình ưu tiên

### P1. Set Team Orienteering Problem - EJOR 2025

**Tat Dat Nguyen, Rafael Martinelli, Quang Anh Pham, Minh Hoàng Hà.** *European Journal of Operational Research* 321(1), 75-87. DOI: [10.1016/j.ejor.2024.09.021](https://doi.org/10.1016/j.ejor.2024.09.021).

Đây là liên hệ mô hình gần nhất trong đợt tìm thêm: nhiều xe, ngân sách thời gian, khách hàng thuộc nhóm và chỉ cần ghé một khách để lấy thưởng nhóm. Tác giả dùng branch-and-price và LNS có biểu diễn theo nhóm. Bản công bố báo thí nghiệm trên 2010 instance và 40 lời giải SOP tốt nhất mới trong bộ 612 instance.

**Lấy để áp dụng:** tìm thứ tự nhóm và chọn địa điểm đại diện cùng nhau, thay vì chốt điểm đại diện sớm. **Khác biệt:** HEXUDON còn thưởng số phần khi ghé thêm cùng loại, giới hạn mỗi xe, stock chung, tanker và nhiều ngày.

Đã đọc abstract/metadata bản công bố và thuật toán trong [preprint tác giả tại VIASM](https://viasm.edu.vn/Cms_Data/Contents/viasm/Media/tienanpham2024/9-The_Set_Team_Orienteering_Problem-1.pdf). Preprint báo 43 BKS mới, bản công bố báo 40; không gộp các số liệu hai phiên bản. Ưu tiên **rất cao**.

### P2. Adaptive Memory Matheuristic cho SOP - EJOR 2023

**Michael Dontas, Georgios Sideris, Eleftherios G. Manousakis, Emmanouil E. Zachariadis.** *European Journal of Operational Research* 309(3), 1010-1023. DOI: [10.1016/j.ejor.2023.02.008](https://doi.org/10.1016/j.ejor.2023.02.008).

Kết hợp local search, tối ưu bài toán con bằng lập trình toán và bộ nhớ các đoạn lời giải tốt để tái dựng. Phần giới thiệu mô tả dùng TSP/shortest path để cải thiện thứ tự và địa điểm trong nhóm. Abstract công bố 102 cải thiện trong 612 instance SOP cổ điển.

**Lấy để áp dụng:** lưu những đoạn tuyến tốt, tối ưu đại diện nhóm bằng shortest path, dùng bộ sửa chèn-xóa nhiều mục tiêu. **Khác biệt:** bài gốc một xe, không có lịch tanker hoặc phần thưởng nhiều lượt ghé. Đã xác minh abstract và phần preview giới thiệu của nhà xuất bản; chưa có toàn văn thuê bao. Ưu tiên **cao**.

### P3. HALNS với sub-route optimization và set packing - COR 2020

**Farouk Hammami, Monia Rekik, Leandro C. Coelho.** *Computers & Operations Research* 123, 105034. DOI: [10.1016/j.cor.2020.105034](https://doi.org/10.1016/j.cor.2020.105034).

Paper từng được nhắc trong nghiên cứu cũ, nhưng hai thành phần quan trọng chưa có trong v2: thay một đoạn tuyến bằng nghiệm tối ưu của bài con, và chọn tổ hợp tốt từ kho tuyến đã tìm được bằng set packing. Đã đọc kỹ mục 4.4-4.5 của [working paper CIRRELT](https://www.cirrelt.ca/documentstravail/cirrelt-2019-51.pdf).

**Lấy để áp dụng:** restricted route master và sửa chính xác vùng nhỏ. **Khác biệt:** TOP gốc thường chỉ phục vụ mỗi điểm một lần; HEXUDON có stock và nhiều xe cùng ghé. Các tuyến phải tương thích tanker trước khi ghép. Working paper dùng giới hạn 60 giây cho một số bài con, nên không bê nguyên tham số vào deadline 30/45 giây. Ưu tiên **rất cao**.

### P4. HGS-CVRP và SWAP* - COR 2022

**Thibaut Vidal.** *Computers & Operations Research* 140, 105643. DOI: [10.1016/j.cor.2021.105643](https://doi.org/10.1016/j.cor.2021.105643). [Bản tác giả](https://arxiv.org/abs/2012.10384); [mã nguồn tác giả](https://github.com/vidalt/HGS-CVRP).

SWAP* lấy một khách khỏi mỗi tuyến rồi chèn từng khách vào vị trí mới tốt trong tuyến kia, thay vì đổi nguyên chỗ. Paper có cách khảo sát hiệu quả dựa trên các vị trí chèn tốt nhất và đánh giá trên CVRP.

**Lấy để áp dụng:** neighborhood mạnh hơn phép swap tại chỗ của v2. **Khác biệt:** vị trí chèn tốt theo khoảng cách có thể không tốt theo stock/nhiên liệu/đồng bộ. Prototype hiện khảo sát rõ các slot và chỉ kiểm tra một shortlist; không nhận bảo đảm độ phức tạp hoặc chất lượng của HGS cho HEXUDON. Đã đọc mục SWAP*, định lý và trang PDF tương ứng. Ưu tiên **cao, có thể thử ngay**.

### P5. Cluster/Fragment Optimization cho GTSP - EJOR 2012

**Daniel Karapetyan, Gregory Gutin.** *European Journal of Operational Research* 219, 234-251. DOI: [10.1016/j.ejor.2012.01.011](https://doi.org/10.1016/j.ejor.2012.01.011). [Bản tác giả](https://arxiv.org/abs/1005.5525); [metadata từ đại học](https://pure.royalholloway.ac.uk/en/publications/efficient-local-search-algorithms-for-known-and-new-neighborhoods/).

Cluster Optimization giữ thứ tự nhóm nhưng chọn lại đồng thời địa điểm của từng nhóm bằng shortest path trên mạng phân lớp. Fragment Optimization còn có thể đổi thứ tự một đoạn nhỏ. Đã đọc các mục thuật toán liên quan trong bản arXiv v4.

**Lấy để áp dụng:** DP ngắn để sửa lựa chọn điểm trong chuỗi mục tiêu, rồi tiến tới sửa chính xác đoạn tuyến. **Khác biệt:** GTSP ghé mỗi nhóm một lần; HEXUDON có thể ghé cùng loại nhiều lần. Prototype cố định các lớp có loại lặp, cho đổi đại diện ở loại xuất hiện một lần trên tuyến; simulator kiểm tra phần thưởng và nhiên liệu thật. Ưu tiên **cao, có thể thử ngay**.

### P6. LNS + Constraint Programming cho routing đồng bộ - COR 2018

**Hossein Hojabri, Michel Gendreau, Jean-Yves Potvin, Louis-Martin Rousseau.** *Computers & Operations Research* 92, 87-97. DOI: [10.1016/j.cor.2017.11.011](https://doi.org/10.1016/j.cor.2017.11.011). [Metadata đại học](https://publications.polymtl.ca/39734/); [working paper](https://www.cirrelt.ca/documentstravail/cirrelt-2016-31.pdf).

LNS thay đổi tuyến, còn CP lan truyền ràng buộc để xét tính khả thi khi tuyến xe thường và xe phục vụ phụ thuộc thời gian lẫn nhau. Working paper xét bộ bài suy ra từ VRPTW tới 200 khách.

**Lấy để áp dụng:** gỡ rồi dựng lại một số cuộc hẹn tanker cùng các đoạn patrol liên quan. **Khác biệt:** dịch vụ của paper khác cơ chế nạp tự động, cùng ô, tanker vô hạn nhiên liệu và thứ tự cập nhật theo step của HEXUDON. Chỉ gọi bộ kiểm tra là chính xác khi đã mô hình hóa đúng luật và đối chiếu simulator. Ưu tiên **trung bình-cao**.

### P7. Generic Exact VRP Solver - Mathematical Programming 2020

**Artur Pessoa, Ruslan Sadykov, Eduardo Uchoa, François Vanderbeck.** *Mathematical Programming* 183, 483-523. DOI: [10.1007/s10107-020-01523-z](https://doi.org/10.1007/s10107-020-01523-z). [Bản trên trang tác giả](https://www.math.u-bordeaux.fr/~rsadykov/papers/Pessoa_etall_MPB20.pdf).

Khung branch-cut-and-price tổng quát kết hợp tuyến khả thi, pricing theo tài nguyên và các ràng buộc packing/elementarity. Có đánh giá trên nhiều biến thể VRP.

**Lấy để áp dụng:** tổ chức route pool và restricted master có thể mở rộng bằng pricing. Đây là nền tảng kiến trúc; chưa cần triển khai toàn bộ branch-cut-and-price trong một ngày thi. Đã xác minh metadata và abstract/giới thiệu bản tác giả, chưa nghiên cứu toàn bộ implementation. Ưu tiên **sau restricted master**.

### P8. Survey về đồng bộ xe - Transportation Science 2012

**Michael Drexl.** *Transportation Science* 46(3), 297-316. DOI: [10.1287/trsc.1110.0400](https://doi.org/10.1287/trsc.1110.0400).

Phân loại đồng bộ không gian, thời gian và tài nguyên. Hữu ích để đặt đúng mô hình tanker, nhưng bản survey không phải bằng chứng tăng benchmark. Đã kiểm tra abstract/metadata của nhà xuất bản. Ưu tiên **tài liệu nền**.

### P9. Team Orienteering với lượt ghé lặp - CIE 2024

**Hyun-Bum Jung, Hyeon-Il Kim, Dong-Ho Lee.** *Computers & Industrial Engineering* 190, 110097. DOI: [10.1016/j.cie.2024.110097](https://doi.org/10.1016/j.cie.2024.110097). [Trang nhà xuất bản](https://www.sciencedirect.com/science/article/pii/S0360835224002183).

Paper mô hình hóa một điểm được ghé nhiều lần với thưởng biên giảm dần; so sánh ILS thường, ILS có phép đổi nhiều lượt ghé và bản ghép simulated annealing. Liên hệ có ích hơn TOP chỉ lấy mỗi điểm một lần: lượng stock của HEXUDON cũng làm thưởng biên giảm về 0.

**Lấy để áp dụng:** dùng phần thưởng biên theo số xe đã ghé khi tạo/đổi tuyến, thay vì cấm trùng điểm giữa mọi xe. **Khác biệt:** HEXUDON chỉ cho mỗi patrol lấy một lần mỗi điểm/ngày; không áp dụng tùy ý các vòng lặp có thưởng của bài gốc. Đã xác minh abstract/giới thiệu nhà xuất bản và metadata tác giả từ Crossref, chưa có toàn văn thuê bao. Ưu tiên **cao về mô hình**, chưa gán điểm tăng riêng cho paper này.

### P10. Optimal Split + Adaptive Memory - COR 2020

**Youcef Amarouche, Rym Nesrine Guibadj, Elhadja Chaalal, Aziz Moukrim.** *Computers & Operations Research* 123, 105039. DOI: [10.1016/j.cor.2020.105039](https://doi.org/10.1016/j.cor.2020.105039). [Nhà xuất bản](https://www.sciencedirect.com/science/article/pii/S0305054820301568); [danh mục tác giả tại UTC](https://www.hds.utc.fr/~moukrim/dokuwiki/en/publis_hal).

Chuyển qua lại giữa giant tour và tập tuyến bằng bộ split, đồng thời lưu các tuyến từ nghiệm tốt để tái tổ hợp. Bài công bố báo 57 nghiệm benchmark được cải thiện.

**Lấy để áp dụng:** nhiều điểm khởi đầu phải đóng góp vào một kho tuyến dùng chung, thay vì chỉ chọn cả đội tốt nhất của từng lượt. **Khác biệt:** chưa có lịch tanker và stock như HEXUDON; prototype hiện chỉ vận dụng bộ nhớ tuyến/multi-start, chưa triển khai nguyên thuật toán split của paper. Đã đọc abstract/giới thiệu nhà xuất bản và đối chiếu metadata với trang tác giả; chưa có toàn văn thuê bao. Ưu tiên **cao cho tái tổ hợp**.

## 4. Áp dụng cho HEXUDON: thiết kế của dự án

### A. DP theo lớp và SWAP* - prototype đầu

Mã: [research_v3.py](/home/ubuntu/Documents/PROCON/hexudon/solvers/research_v3.py). Giữ v2 làm incumbent, tạo các phương án DP/SWAP*, giải mã và kiểm tra ngày hiện tại trước khi xét nhận.

- DP chỉ tối ưu chính xác chi phí đường đi trong các lớp được phép, không giải tối ưu toàn bộ lịch đội.
- Với loại lặp trên một tuyến, giữ các điểm gốc để tránh cho cùng xe lấy lại cùng địa điểm.
- SWAP* xét các vị trí chèn mới ở hai tuyến và giữ nhiều cặp xe trong shortlist.
- Phần thưởng dọc đường, stock, nhiên liệu và lịch tanker được quyết định bằng kết quả simulator.

Thử nghiệm đầu, seed `20261108`, cùng fixture và cấu hình nền v2:

| Practice | V2 đã chốt | Prototype SWAP* + DP | Reference tốt nhất |
| --- | --- | --- | --- |
| Q01 | (20,200,609) | (20,200,611) | (20,200,602) |
| Q08 | (15,150,666) | (15,150,672) | (15,150,694) |

Chưa có ngày vượt phép kiểm tra planning+validation trong phần ngân sách được dành. Đây mới là hai trận thử một lượt, chưa phải chứng minh tăng điểm toàn suite hoặc lặp lại được trên mọi bài. Q08 vẫn thua Reference. Không thay solver mặc định hoặc snapshot v2 bằng prototype này.

### B. Restricted route master - đã có prototype, đang kiểm chứng

**Nhận xét riêng từ luật HEXUDON:** khi giữ nguyên hành động của tất cả tanker, tính khả thi nhiên liệu của một patrol không phụ thuộc tuyến các patrol khác: xe được phép cùng ô và tanker không có giới hạn số xe nạp tại một thời điểm. Đã thêm test đồng bộ/nạp chung và kiểm tra lại bằng simulator đầy đủ ở mỗi kết quả ghép.

Với một tập tanker cố định, có thể:

1. Lấy nhiều tuyến patrol từ các candidate đã tìm được.
2. Kiểm tra mỗi tuyến với đúng tanker backbone đó; loại tuyến không đủ nhiên liệu hoặc vượt thời gian.
3. Ghi mọi điểm thực ghé, kể cả dọc đường và điểm xuất phát, chứ không chỉ mục tiêu.
4. Chọn một tuyến cho mỗi patrol để tối ưu độ phủ loại và số phần chung.

Nếu `v[i,r,p]` cho biết tuyến `r` của patrol `i` có ghé điểm `p`, và chọn một tuyến cho mỗi xe, tổng phần ở điểm p là:

```text
parts[p] = min(stock[p], số patrol được chọn có ghé p)
```

Đây là hệ quả của luật mỗi xe lấy một lần mỗi điểm mỗi ngày, không phải công thức sao chép từ TOP cổ điển. Trình tự đến quyết định xe nào nhận suất, nhưng không thay đổi tổng dạng min trên khi các tuyến đã cố định. Brand được tính từ hợp các điểm có lấy được suất. Native master đã được đối chiếu với vét cạn trên năm bài tổ hợp nhỏ; kết quả ghép thực luôn phải khớp simulator.

Nhờ vậy restricted master có thể tối ưu tổ hợp tuyến thay vì chỉ giữ một candidate cả đội. Tuy nhiên:

- Tuyến chỉ tương thích với tanker backbone đã kiểm tra; không trộn tùy ý các tanker khác.
- Tối ưu trên pool hữu hạn không phải tối ưu HEXUDON toàn cục.
- Branch-and-bound bị chặn số node phải báo chưa chứng minh tối ưu khi chạm giới hạn.
- Kết quả chọn phải được chạy lại bằng simulator đầy đủ trước khi nhận.
- Vị trí cuối ngày và traffic sau khi ghép vẫn có thể ảnh hưởng xấu ngày sau; phải đánh giá cả trận.

Mã prototype: [route_master.py](/home/ubuntu/Documents/PROCON/hexudon/cover/route_master.py) và [kernel C++](/home/ubuntu/Documents/PROCON/hexudon/native/src/route_master.cpp). Nó chọn một column mỗi patrol bằng branch-and-bound, theo đúng thứ tự loại toàn trận, loại ngày, phần, rồi nhiên liệu. Bộ sinh column có thêm tiền tố bắt buộc và các tuyến một patrol ưu tiên phần thưởng mềm; đây là sinh tuyến heuristic, không gọi là pricing LP chính xác.

Lần thử route master đầu đưa Q08 tới 687 phần nhưng làm Q01 còn 198 tổng loại theo ngày. Bổ sung tiền tố cứu loại đưa Q01 trở lại `(20,200,615)`, trong khi Q08 chưa vượt Reference. Các kết quả này chưa đủ để thay bản chốt.

Lượt `priced-master-reference01` hoàn thành Q01 `(20,200,616)`, Q03 `(20,200,643)`, Q04 `(20,200,632)`, rồi dừng ở Q06 khi helper vượt ngưỡng bảo vệ 8 giây; không tính lượt này là đã chạy đủ tám bài. Sau khi bổ sung work cap xác định và khóa binary trong tiến trình, `bounded-master-reference01` hoàn thành đủ tám bài, 7 thắng/1 thua Reference, tổng 5.538 phần. Q08 vẫn thua ở mốc đó. Chỉ những lượt hoàn thành, hợp lệ và trong ngân sách mới được xét thăng phiên bản.

### C. DP vùng nhỏ, Beam theo tài nguyên và trạng thái cuối ngày

Đã thử thêm Pareto DP theo subset/điểm cuối/thời gian/nhiên liệu. Bản viết lại cả tuyến đưa Q01 lên 619 nhưng Q08 còn 679. Bản thay đoạn ngắn, giữ điểm cuối/thời điểm nối suffix/nhiên liệu tối thiểu, đạt Q01 612 và Q08 683. Các DP chỉ chính xác trên đồ thị mục tiêu/cạnh được giữ khi không chạm work cap; phần nhặt tình cờ được kiểm tra bằng simulator. Không triển khai toàn bộ CP-LNS của P6.

Những phép thử này chưa cho mức tăng ổn định cả trận. Vì vậy cấu hình kết hợp **tắt DP cả tuyến và DP đoạn**. Thay vào đó, Beam xét toàn bộ điểm ăn, mang bitmask nhặt dọc cạnh và tài nguyên thời gian/nhiên liệu; nó sinh các tuyến mới để kiểm tra, không phải pricing tối ưu toàn cục.

Đã thêm một tiêu chí phụ phân hạng khả năng tiếp cận tĩnh cuối ngày khi điểm thật bằng nhau. Nó dùng khoảng cách hiện tại tới các điểm/nhóm đồ ăn và mức thiếu nhiên liệu; không rollout, không lập phương án hay dự đoán giao thông ngày sau. Đây là thiết kế riêng, không lấy bảo đảm chất lượng từ paper.

### D. Cấu hình kết hợp đang được kiểm chứng đủ bộ

`portfolio-v3` kết hợp hai điểm khởi đầu, kho tuyến chung, SWAP*/cluster DP, hai tanker backbone kiểm tra riêng, restricted master, Beam theo tài nguyên và terminal accessibility. Một cấu hình chung cho mọi ID; không chọn solver sau khi thấy kết quả riêng của bài.

Lượt `portfolio-v3-all01` đã hoàn thành toàn bộ chín Practice: thắng **8/8 Reference**, giữ bằng hai tiêu chí loại ở từng bài. Tổng phần trên tám bài có đối chứng là **5.595 so 5.004**, tăng **591 phần (11,811%)**. Q08 đạt **697 so 694**: đã vượt nhưng khoảng cách chỉ ba phần, chưa gọi là vượt xa trên bài này.

Đã hoàn thành **hai lượt độc lập trên 17 ID: 34 trận, 328 phương án ngày**. Hash toàn bộ quan sát/hành động/kết quả ngày khớp giữa hai tiến trình. So v2 có **16 thắng, 1 thua** ở mỗi lượt. Mock Q18 giảm ba phần, 298 so 301; các tiêu chí loại bằng nhau. Đây là regression phải giữ trong kết luận, không suy từ tám Reference sang việc thắng mọi Mock.

Đối chứng cùng nguồn/seed/fixture với v2 tăng lên 768 vòng ALNS và 36 phương án khởi tạo phủ loại cho Q01 617, bằng bản kết hợp; Q08 675, thấp hơn 697. Đối chứng mới có hai bài và không phải thử mọi cách cấp ngân sách cho v2; chưa tách được đóng góp nhân quả của từng thành phần. Nguồn/config đã khóa tại `versions/portfolio-v3`, 31 tệp có manifest SHA-256.

Bảng tại [kết quả kiểm chứng](/home/ubuntu/Documents/PROCON/docs/history/RESEARCH_V3_RESULTS.md); thuật toán/cấu hình/seed/cutoff tại [portfolio-v3](/home/ubuntu/Documents/PROCON/docs/PORTFOLIO_V3_ALGORITHM.md). Nhật ký giữ cả lượt lỗi: [experiment-ledger.json](/home/ubuntu/Documents/PROCON/artifacts/research-v3/experiment-ledger.json), gồm 67 trận hoàn chỉnh/658 ngày đã phát lại trong toàn bộ quá trình nghiên cứu, có nhiều lượt cùng input/seed.

Các smoke là chuỗi phát triển có thay đổi cả kernel native giữa một số mốc, không phải ablation chỉ thay đúng một biến. Chưa suy ra được đóng góp nhân quả của từng thành phần từ bảng hai bài; cần đối chứng cùng nguồn và ngân sách, gồm cả v2 tăng số vòng.

## 5. Kế hoạch kiểm chứng theo ngân sách người dùng chọn

1. Giữ nguyên seed, fixture, vai trò ban đầu và các snapshot baseline/v1/v2. Đổi thuật toán dùng bundle/source snapshot mới.
2. Thử Q01 và Q08 để phát hiện mất độ phủ và đo chi phí, sau đó chạy đủ 8 bài có Reference và cả 17 ID.
3. Đối chứng ít nhất v2 gốc, v2 tăng ngân sách, từng thành phần DP/SWAP*, route master và bản kết hợp.
4. Chấm lexicographic ở trận đầy đủ. Báo từng ca mất loại, điểm, ngày vượt ngân sách, thời gian planning/validation và hạn chế số node/bộ giải.
5. Tái lập bằng tiến trình mới, cùng nguồn, cấu hình và seed. Nếu dùng cutoff wall-clock thì phải ghi ảnh hưởng tới tái lập, không gọi số vòng cố định khi thực tế dừng theo thời gian.
6. Chỉ chọn bản thay thế khi bằng chứng của cả chất lượng và ngân sách phù hợp. Không ghép best-of theo ID rồi gọi là một solver duy nhất.

Reference chỉ có tám Practice và năm synthetic, không có các ID Mock. Việc vượt Reference được kết luận trên đúng tám ID có đối chứng; Mock dùng để đo regression hiện tại với giả định giao thông đối thủ bằng 0. Các bài này đã được dùng phát triển, không gọi là tập test chưa nhìn thấy.

## 6. Tệp nguồn và tình trạng

- [literature.json](/home/ubuntu/Documents/PROCON/artifacts/research-v3/literature.json): metadata, DOI, mức đọc, giả thiết khác nhau, ưu tiên và hash PDF đã tải.
- [Thư mục paper](/home/ubuntu/Documents/PROCON/docs/papers): năm bản tác giả/working paper công khai, có phân biệt với bản tạp chí.
- [Nguồn planner](/home/ubuntu/Documents/PROCON/hexudon/solvers/research_v3.py): cấu hình kết hợp qua solver `portfolio`, file `configs/portfolio-v3.json`; mặc định dự án vẫn là baseline.
- [Smoke benchmark](/home/ubuntu/Documents/PROCON/artifacts/research-v3/swapco-smoke01/summary.json): phương án, nguồn và cấu hình của hai trận đầu.
- [Harness thử nghiệm](/home/ubuntu/Documents/PROCON/experiments/legacy/evaluate_research_v3.py): đo điểm cả trận và kiểm tra ngân sách từ fixture.

**Kết luận đợt nghiên cứu:** mười công trình có nguồn đối chiếu, cấu hình mới đã đóng băng, kiểm chứng đủ bộ hai lần và không vượt phần ngân sách đo được. Thắng đủ tám Reference, tổng phần hơn 11,811%; riêng Q08 chỉ hơn ba phần. So v2 còn regression Mock Q18. Đây là kết quả thực nghiệm trên bộ phát triển đã biết, không phải chứng minh điểm cao nhất có thể đạt hoặc vượt xa trên mọi bài. Các điểm tốt nhất từ từng trial được ghi riêng, không gọi là một solver duy nhất.
