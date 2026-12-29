# Cách tách ảnh hưởng của dự báo và beam

[Xem tiêu chí đã chốt](PLAN.md) · [Mã thử nghiệm](../../experiments/tt_vn26b/) · [Cách tạo đối thủ và chấm điểm gốc](../tt-vn26-20261214/METHOD.md)

## Mỗi cặp dùng cùng điều kiện

Hai vòng chạy lần lượt, mỗi vòng có một đối chứng mới từ [PROCON_TT 09/12](../../deliverables/hexudon-trongtai-20261209/hexudon-tt/trongtai/arbiter.py) với HEXA4U, ALNS và trọng tài. A1 chạy cùng B. A2 chạy cùng C. Mỗi vòng có 15 cặp, 122 ngày mỗi bên. Thứ tự cũ trước hay mới trước đảo theo chỉ số map trong manifest. Các solver dừng theo đồng hồ, nên A1 và A2 có thể chọn khác nhau dù giữ seed. So B và C trực tiếp chỉ để tham khảo. Việc trừ chi phí dự báo và beam khỏi thời gian solver ảnh hưởng cả tuyến gốc sinh ra.

[15 map trong ZIP](../../maps-vn-2026.zip) là cấu hình tĩnh. [Kiểm tra các tệp thi](../tc2-20261214/README.md) chưa tìm được hành động và traffic thật của IUH.Vichdo. Hai vòng dùng lại [vai trò xe](../../experiments/tt_vn26/roles.py) và [đối thủ mô phỏng](../../experiments/tt_vn26/ghosts.py) đã cố định trước. Giữ số bước từng ngày và xe bồn theo map. Riêng M13-G1, cả hai bên bỏ trường tên quán khi gọi solver. Host vẫn đọc map gốc. Dấu vân tay gồm map, đối thủ, vai trò, nguồn, binary và thông số chạy trong manifest từng vòng.

Mỗi sáng, solver chỉ thấy vị trí và vai trò của các xe đối phương mô phỏng tại đầu ngày, không nhận lệnh hay tải đường tương lai. Hành động của chính nhánh quyết định vị trí, xăng và số lượt chiếm đường của mình. Tải đối thủ dùng khi chấm được cố định theo lịch HEXA4U, seed 20261214. Đối thủ không phản ứng với hành động của ta. Dùng quy ước Game.server_stays của gói thi, đối chiếu với khung hình host sau bước đầu. Cách đếm của BTC khi thi thật chưa xác minh được. Dự báo và đối thủ mô phỏng dùng chung họ solver, nên sai số với đội khác có thể cao hơn.

## Thay đổi giữa các bản

- **A1 và A2** dùng trọng tài gốc, gồm cả ước lượng tải nền sẵn có.
- **B** dùng [dự báo đối thủ](../../experiments/tt_vn26/forecast.py) khi trọng tài so phương án qua hai ngày. [Bộ nối](../../experiments/tt_vn26b/traffic.py) tắt beam và giữ nguyên cả hai tuyến vừa sinh. Dự báo chạy HEXA4U cho tối đa bốn đội mẫu từ xe đầu ngày, giả định xe tuần tra đầy xăng, nhân theo số đội và trọng số 0,95. Dựa vào mức đường sáng nay và tải đã biết của mình để hiệu chỉnh ước lượng hai ngày gần nhất. Hai solver vẫn sinh tuyến hôm nay bằng mô hình nội bộ của chúng.
- **C** thêm [beam](../../experiments/tt_vn26b/fullbeam.py) và [trọng tài xét tối đa ba phương án](../../experiments/tt_vn26b/position.py). Từ hai tuyến gốc, giữ tối đa bốn nhánh mỗi tầng, sửa tối đa bốn xe khác nhau, gồm cả xe bồn. Mỗi lần xét lại tối đa 28 bước cuối, có thể thay bằng tối đa tám lần di chuyển và thời gian chờ. Giới hạn 84, 54, 36 và 24 lần replay ở bốn tầng, dừng sớm theo thời gian. Sau mỗi lần sửa phải replay hợp lệ và đạt ít nhất mức cao nhất của hai tuyến gốc ở cả hai chỉ số về số loại đã thấy đến hôm nay và số loại hôm nay. Có thể mất số phần. Điều kiện bảo vệ này chỉ áp dụng cho phương án beam so với hai tuyến vừa sinh tại cùng trạng thái.
- Trong beam, mỗi trạng thái vị trí, xăng và traffic được xếp hạng bằng hai lượt lập tuyến tham lam đến hết số bước **ngày kế tiếp**, dùng chung tồn kho, ưu tiên loại chưa có, có xét tiếp xăng ở vị trí xe bồn. Đường đi được dựng trên traffic dự báo của phương án gốc tốt nhất hiện tại, sau đó tính lại thời gian trên các đường này khi tải thay đổi. Đây là ước lượng, có thể bỏ sót đường khác nhanh hơn, coi xe bồn đứng yên và chưa mô phỏng chính xác thứ tự mọi lần ghé quán.
- Phương án tốt nhất cải thiện ước lượng so với nguồn của nó có thể lấy suất thứ ba. Cả HEXA4U và ALNS đều giải lại **đủ ngày kế tiếp** cho mỗi phương án vào vòng xét, với xăng và cả xe bồn di động. Trọng tài replay trên đường dự báo, ưu tiên hợp số loại cả trận đến hết hai ngày, rồi tổng loại hai ngày, tổng phần hai ngày, số loại hôm nay và số phần hôm nay. Khi hòa ưu tiên ALNS. Sáng hôm sau lập kế hoạch lại theo quan sát mới. Ngày cuối trở về gói gốc.

## Thời gian và kiểm tra

TT_SEQ=1, TT_THREADS=1, TT_REAL_DAY=7, mỗi solver một luồng, bốn map đồng thời, timeout 25 giây mỗi lần gọi. 7 giây là tham số danh nghĩa để cấp thời gian cho từng solver. Hai solver hôm nay chạy lần lượt, vì thế thời gian toàn lượt có thể vượt 7 giây. Đã trừ 1 giây cho dự báo ở B và C, thêm 0,75 giây ở C cho beam có ngưỡng dừng mềm 0,70 giây. Chia đều khoản trừ này cho hai solver hôm nay. Tổng thời gian danh nghĩa cho từng engine ở khâu tính ngày sau là 3,2 giây, chia cho hai hoặc ba phương án. Các công việc tính tiếp có thể chạy song song. Đây là thử nghiệm offline, chưa kiểm tra deadline solo hay chạy hai máy.

[Harness](../../experiments/tt_vn26/bench.py) kiểm tra trước và sau khi chạy, tính điểm từ đầu đến cuối ở chế độ server. [Kiểm tra quyết định](../../experiments/tt_vn26b/check_decisions.py) dựng lại lịch sử, tính lại dự báo từ tổng tải mẫu đã lưu, replay cả đề xuất gốc lẫn các tuyến ngày tiếp theo và kiểm tra kết quả trọng tài. Sai số di chuyển tính tổng độ lệch tuyệt đối số bước trên **cùng các lần xe của bản mới rời ô đường** trong ngày sau, đổi giữa mô hình nền và dự báo mới. Đây là sai số giả định trên cùng tập di chuyển, không lấy sai số của hai đội đi hai đường khác nhau trừ nhau.

[Kiểm tra vị trí](../../experiments/tt_vn26b/handoffs.py) là phân tích sau trận. Với mỗi ngày hụt, áp dụng [cận thời gian](../tt-vn26-20261214/BOUNDS.md) cho các vị trí xuất phát cụ thể. Cho xe tuần tra xăng vô hạn, tặng các loại ngay dưới xe, không ràng buộc cuối ngày, giữ nguyên số bước, vai trò và mức đường. Nếu cận vẫn thiếu, phần đó không thể lấy lại chỉ bằng cách đổi tuyến sáng hôm ấy. Bỏ giới hạn xăng có thể làm cận cao hơn mức thực sự lấy được. Giới hạn tính cận là 3 giây CPU cho một trạng thái buổi sáng và 300.000 trạng thái tìm kiếm mỗi điểm xuất phát. Khi chạm giới hạn CPU, chạy lại riêng phép tính cận đó với 15 giây. Bổ sung lần thử lại sau khi gặp giới hạn trên A1, M13-G4 ngày 9. Điều này chỉ ảnh hưởng chẩn đoán sau trận. Trường hợp chưa tính xong ghi dấu ? và không cộng vào số bắt buộc hụt.

Với B và C, thay lần lượt phương án kết thúc hôm trước bằng từng phương án khác mà trọng tài đã xét. Tính lại xăng, vị trí và mức đường theo tải thực của phương án đó cộng tải đối thủ mô phỏng. So **số loại hôm trước cộng cận sáng hôm sau** để tránh bỏ qua phần hy sinh hôm trước. Chênh lệch cận chưa chứng minh có tuyến hợp lệ tăng điểm. Thử lại riêng các tuyến ngày sau đã lưu, chỉ sửa chờ cuối tuyến cho khớp thời lượng. Lỗi vượt bước khi dùng lại không phải lỗi replay của lệnh đã nộp trong trận mô phỏng.

## Lệnh tái lập

Chạy ở thư mục dự án, giữ nguyên thư mục map và đối thủ đã lưu trong [lần đo trước](../tt-vn26-20261214/METHOD.md). Chọn một thư mục kết quả mới cho mỗi lần đo.

```bash
D=artifacts/tt-vn26b-repeat
E=experiments/tt_vn26b
P=.venv/bin/python
mkdir "$D"
for k in traffic beam
do
  timeout 800 "$P" -B "$E/run_$k.py" --out "$D/$k" > "$D/$k.log" 2>&1 || exit 1
  "$P" -B "$E/run_$k.py" --out "$D/$k" --verify || exit 1
  "$P" -B "$E/check_decisions.py" "$D/$k" > "$D/audit-$k.json" || exit 1
  "$P" -B "$E/handoffs.py" "$D/$k" > "$D/handoffs-$k.jsonl" || exit 1
  "$P" -B "$E/recheck.py" "$D/$k" "$D/handoffs-$k.jsonl" > "$D/recheck-$k.jsonl" || exit 1
done
"$P" -B "$E/handoffs.py" "$D/beam" --after-beam > "$D/after-beam.jsonl"
"$P" -B "$E/recheck.py" "$D/beam" "$D/after-beam.jsonl" > "$D/selected-beam.jsonl"
"$P" -B "$E/compare.py" "$D" "$D/RESULTS.md" > "$D/comparison.json"
"$P" -B -m pytest -q
```

Để kiểm tra hồ sơ sẵn có, dùng D=artifacts/tt-vn26b-20261214 và chỉ gọi lệnh --verify cho hai vòng. Với biến thể qua sàng lọc, chạy lại lệnh đo tương ứng trong một thư mục mới, thêm --maps M15-G3 M20-G3, rồi kiểm tra lại replay.

## Ghép cặp sau lỗi kỹ thuật và kiểm tra lại hai ngày

Lượt C đầu tiên dừng hai cặp do thiếu một phương án tiếp theo. Ở M19-G3 ngày 6 và M15-G3 ngày 1, khi xét tiếp từ đề xuất ALNS, bộ giải ALNS ghi toàn lệnh chờ rồi kết thúc mà không gửi ứng viên. Cả hai lần đều xét ba phương án, mỗi tác vụ được cấp 1,067 giây danh nghĩa. Bộ chuyển tiếp còn trừ thời gian dự phòng và khởi động. Log ghi 0,30 và 0,32 giây. Chưa xác định được đóng góp riêng của tải CPU và trạng thái bài toán. Không có lý do để xem đây là lỗi của map. Giữ nguyên toàn bộ [log gốc](../../artifacts/tt-vn26b-20261214/beam.log).

Mỗi map lỗi được chạy lại **cả hai bên** ở thư mục riêng, không điều chỉnh mã hoặc tham số. Mỗi lệnh một map nên đối chứng chạy trước, khác với lượt chính của M19-G3. Bắt đầu các lệnh này khi đã kết thúc 12 và 13 cặp theo thứ tự, kể cả cặp lỗi, để giữ tổng số map đang chạy không quá bốn. Chạy lại diễn ra lúc tải máy giảm dần. [Bộ ghép](../../experiments/tt_vn26b/assemble.py) chỉ cho thay các cặp lỗi thiếu tuyến tiếp theo, kiểm tra nguồn và môi trường rồi trỏ đến nguyên thư mục của từng cặp. Đối chiếu lại toàn bộ sau khi ghép.

Lệnh cho trường hợp cụ thể của lượt đo này, chạy từ thư mục dự án. Nếu đã có các cặp đo lại và thư mục beam-final, bắt đầu từ lệnh kiểm tra có --verify.

```bash
D=artifacts/tt-vn26b-20261214
E=experiments/tt_vn26b
P=.venv/bin/python
for m in M19-G3 M15-G3
do
  timeout 280 "$P" -B "$E/run_beam.py" --out "$D/repair-$m" --maps "$m" || exit 1
done
"$P" -B "$E/assemble.py" --base "$D/beam" --repairs "$D/repair-M19-G3" "$D/repair-M15-G3" --out "$D/beam-final"
"$P" -B "$E/run_beam.py" --out "$D/beam-final" --verify
"$P" -B "$E/check_decisions.py" "$D/beam-final" > "$D/audit-beam.json"
"$P" -B "$E/handoffs.py" "$D/beam-final" > "$D/handoffs-beam.jsonl"
"$P" -B "$E/recheck.py" "$D/beam-final" "$D/handoffs-beam.jsonl" > "$D/recheck-beam.jsonl"
"$P" -B "$E/handoffs.py" "$D/beam-final" --after-beam > "$D/after-beam.jsonl"
"$P" -B "$E/recheck.py" "$D/beam-final" "$D/after-beam.jsonl" > "$D/selected-beam.jsonl"
"$P" -B "$E/recheck.py" "$D/traffic" "$D/handoffs-traffic.jsonl" > "$D/recheck-traffic.jsonl"
"$P" -B "$E/compare.py" "$D" "$D/RESULTS.md" > "$D/comparison.json"
```

Sau ba thử nghiệm không qua tiêu chí, kiểm tra thêm gợi ý của Astra High bằng [recheck.py](../../experiments/tt_vn26b/recheck.py). Với từng ngày hụt có ngày liền trước, xuất phát từ cùng vị trí, xăng, đường và các loại đã lấy đến sáng hôm trước. Phát lại từng đề xuất đã lưu, tính lại đường của riêng đề xuất đó và phát lại tuyến tiếp theo đã lưu, chỉ co giãn thời gian chờ cuối. Đối chiếu với kết quả handoffs.py rồi so TC1 từ đầu trận đến hết hai ngày đang xét, TC2 và TC3 của hai ngày. Đọc lại khung hình để xác định lần tiếp xăng đầu và số lần di chuyển của các xe tuần tra cạn bình đầu ngày. Đánh số xe từ 1 theo thứ tự trong replay. Phép kiểm tra này dùng dữ liệu sau trận, không huấn luyện hay đổi solver. Hai tuyến thay thế tốt hơn trên cùng hai ngày là hai lựa chọn loại trừ nhau, không cộng dồn điểm.

Để tránh chỉ xem những lần dùng beam rồi hụt điểm, tùy chọn `--after-beam` lặp lại phép kiểm tra cho mọi lần trọng tài chọn beam, kể cả khi ngày sau lấy đủ loại. [Cận của từng phương án](../../artifacts/tt-vn26b-20261214/after-beam.jsonl) lưu riêng với [điểm và nhiên liệu phát lại](../../artifacts/tt-vn26b-20261214/selected-beam.jsonl). Kiểm tra danh sách map, ngày và phương án đã chọn khớp 13 dòng cuối của [bảng kết quả](RESULTS.md). Với mỗi quyết định, so TC2 thực tế hai ngày của phương án beam với số loại ngày đầu cộng cận trên ngày sau của từng phương án gốc. Chỉ kết luận có lợi cục bộ so với cả hai nếu điểm thực tế lớn hơn cả hai cận và TC1 đã đủ.
