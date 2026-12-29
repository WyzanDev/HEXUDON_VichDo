# HEXA4 – HEXA3 với bộ chọn xe mô phỏng cả trận, lịch hẹn tiếp xăng, kiểu đường đi, chạy thử ngày sau, giá trị brand xa và tìm lộ trình theo chặng

HEXA4 giải từng ngày giống hệt HEXA3 (`hexa3/README.md`): cửa sổ 2 ngày 5:1, tìm 2 pha, ORIENT, POLISH, PARK,
luật xe tiếp xăng, FINALSEL. Lõi `hexa4/core/hexa4.cpp` là bản sao lõi HEXA3 (biến môi trường đổi từ `HEXA3_*`
sang `HEXA4_*`), in đủ thứ hạng mọi đội hình ở vòng 1 của bước chọn xe, và thêm vào lời giải lịch hẹn tiếp xăng
cùng kiểu đường đi của từng xe tuần tra, chọn phương án ngày i bằng cách chạy thử ngày i+1, tính giá trị của
những brand cả trận chưa lấy mà cửa sổ không với tới, luôn để lại một lời giải nộp được khi bị cắt ngang, và tìm
lại thứ tự điểm ngày 0 của từng xe tuần tra bằng mô hình chặng (các mục dưới).

Khác biệt nằm ở cách chọn loại xe (`hexa/fleet.py`):

- Cửa sổ 3 ngày của HEXA3 không thấy tác động của đội hình lên phần còn lại của trận. Khi mọi đội hình đều lấy đủ
  brand trong 3 ngày đầu, thứ hạng được quyết định bởi điểm thưởng "xăng bền vững", nên có lúc chọn thừa xe tiếp
  xăng và mất nhiều bát về sau.
- HEXA4 làm theo 3 bước trong đúng ngân sách thời gian chọn xe:
  1. **Sàng nhanh** (25% ngân sách, `HEXA4_FLEET_SHORT`): chạy bước chọn xe của lõi. Danh sách rút gọn lấy lần
     lượt từng số xe tiếp xăng (số xe của đội hình lõi chọn trước, các số khác theo thứ hạng tốt nhất ở vòng 1),
     để một số xe không bị đánh giá chỉ bằng một lần chạy. Tối đa `HEXA4_FLEET_MAX` (6) đội hình và không quá
     số luồng.
  2. **Chạy cả trận** (55% thời gian còn lại): mỗi đội hình trong danh sách chơi cả trận bằng chính bộ giải ngày
     của HEXA4 (`hexa.offline.play` với loại xe cố định), mỗi ngày dưới 1 s, chia luồng cho các đội hình và chạy
     song song. Mọi đội hình dùng cùng một kịch bản giao thông. Xếp hạng theo luật trận: TC1, TC2, TC3. Nếu không
     đủ thời gian cho cả trận thì rút ngắn số ngày (ít nhất 3 ngày).
  3. **Vòng cuối** (thời gian còn lại): hai đội hình dẫn đầu và đội hình tốt nhất của số xe tiếp xăng xếp thứ
     hai chạy lại với kịch bản khác.
- Lần chạy ngắn chỉ có thể kém hơn trận thật (hụt một brand xa, phục vụ ít bát hơn), không bao giờ ngược lại.
  Vì vậy mỗi đội hình được tính theo lần chạy tốt nhất của nó, và đội hình có điểm đó cao nhất được chọn.
- Bước nào lỗi hoặc quá giờ thì giữ kết quả tốt nhất đã có, cuối cùng là đội hình lõi chọn.
- `HEXA4_FLEET=0` tắt bước 2–3 (chọn giống HEXA3).

## Lịch hẹn tiếp xăng trong lời giải

Ở HEXA3 xe tiếp xăng chỉ phản ứng: mỗi lần rảnh, nó tới phục vụ xe tuần tra được dự đoán cạn xăng sớm nhất, tại ô
rẻ nhất cho nó. Thứ tự phục vụ và chỗ gặp vì vậy không bao giờ được tìm kiếm. HEXA4 đưa chúng vào lời giải:

- Mỗi ngày, mỗi xe tiếp xăng có tối đa 4 cuộc hẹn (`RDV_K`) theo thứ tự phục vụ trong ngày. Một cuộc hẹn ghi xe
  tuần tra được phục vụ và cách gặp:
  0. ô rẻ nhất cho xe tiếp xăng trên quỹ đạo dự đoán của xe tuần tra (như HEXA3);
  1. ô gặp sớm nhất trên quỹ đạo đó;
  2. ô trên quỹ đạo mà xe tuần tra còn ít xăng nhất khi được đổ (đổ được nhiều nhất);
  3. hai xe cùng đi về phía nhau: xe tuần tra rời lộ trình tới ô ở giữa, được đổ đầy rồi đi tiếp lộ trình.
- Cuộc hẹn trống, hoặc không giữ được (xe tuần tra đã đầy, không kịp gặp, không đủ xăng để đi tới chỗ gặp), thì
  xe tiếp xăng dùng luật phản ứng của HEXA3. Một lời giải không có cuộc hẹn nào chơi y hệt HEXA3.
- Một phần vòng lặp ALNS (`HEXA4_RDV`, mặc định 0.2) đổi một cuộc hẹn thay cho lộ trình: xóa một cuộc hẹn, hoặc
  đặt cuộc hẹn đã dùng hay cuộc hẹn kế tiếp thành một xe tuần tra và một cách gặp ngẫu nhiên. `HEXA4_RDVMODES=m`
  chỉ dùng các cách gặp 0..m−1. Pha 2 của bước tìm ngày thừa hưởng các cuộc hẹn ngày đầu của pha 1.
- Cache dự đoán cạn xăng vẫn chính xác (`HEXA4_SELFTEST=1` so có cache và không cache, kể cả với lịch hẹn ngẫu
  nhiên); kế hoạch nộp vẫn được kiểm bằng replay chung.
- `HEXA4_RDV=0` tắt lịch hẹn.

Lợi ích tập trung ở bản đồ thiếu xăng, nơi thứ tự và chỗ đổ xăng quyết định số brand mỗi ngày; trên bản đồ dư xăng
kết quả chênh trong mức nhiễu của bộ giải ngày.

## Kiểu đường đi của xe tuần tra

HEXA3 chỉ có một bảng đường mỗi ngày: nhanh nhất, sau đó ít xăng nhất. Một ô đường tốn 2 xăng cho 1 bước, còn ô
đồng bằng tốn 1 xăng cho 2 bước, nên đường nhanh nhất có thể làm cạn bình, trong khi một đường dài hơn vài bước
vẫn đi tới nơi. HEXA4 cho mỗi xe tuần tra một kiểu đường đi trong mỗi ngày của cửa sổ:

0. nhanh nhất (như HEXA3);
1. nhanh nhất mà bình còn đủ đi hết chặng: nếu đường nhanh nhất không đủ xăng thì đi đường nhanh nhất trong số
   các đường tốn không quá lượng xăng đang có; nếu không đường nào đủ thì đi đường nhanh nhất;
2. ít xăng nhất nếu vẫn tới trước khi hết ngày, nếu không thì như kiểu 1.

- Bảng đường tính về từng điểm brand:
  - lượng xăng của đường nhanh nhất;
  - đường ít xăng nhất (rồi nhanh nhất);
  - với mỗi mức xăng, đường nhanh nhất không tốn quá mức đó.
- Xăng chỉ phụ thuộc địa hình, nên "đủ xăng" luôn đúng dù giao thông thế nào; thời gian theo tình trạng đường
  mà bảng đã dùng. Bảng được dựng lại cùng bảng đường chính khi tình trạng giao thông thay đổi, tốn vài ms.
- Một hàm chọn bước đi duy nhất (`Sim::pathDir`) dùng cho cả nước đi mô phỏng lẫn dự đoán lúc cạn xăng.
  Kiểm tra đỗ cuối ngày dùng thời gian của đúng con đường được chọn. Xe tiếp xăng và đường tới điểm hẹn giữa
  đường vẫn đi nhanh nhất.
- Một phần vòng ALNS còn lại sau lịch hẹn (`HEXA4_PATH`) đổi kiểu đường của một xe trong một ngày, ngày nộp được
  chọn một nửa số lần. Khởi tạo thử thêm "mọi xe cùng kiểu 1" và "mọi xe cùng kiểu 2". Pha 2 thừa hưởng kiểu
  đường ngày đầu của pha 1. `HEXA4_PATHMODES=m` chỉ dùng các kiểu 0..m−1.
- `HEXA4_PATH=0` (mặc định) tắt hẳn: không dựng bảng, mọi xe đi nhanh nhất. Bật thử bằng `HEXA4_PATH=0.15`.
- `HEXA4_SELFTEST=1` đi thử ngẫu nhiên các đường theo mức xăng: phải tới đích, không âm xăng, đúng thời gian đã
  lưu, không nhanh hơn đường nhanh nhất và không chậm hơn đường ít xăng nhất.

Chưa bật mặc định: so cặp cùng loại xe với `HEXA4_PATH=0.15` chỉ thắng ở một số seed của bản đồ thiếu xăng và thua ở
seed khác, tổng nằm trong mức nhiễu của bộ giải ngày; chỉ dùng kiểu 0–1 còn kém hơn tắt hẳn.

Xe tuần tra đã cạn xăng tại chỗ (không đủ xăng rời ô hiện tại) được coi là cạn từ lúc nó bắt đầu đứng chờ, cho
tới khi được đổ xăng hoặc hết ngày. Trước đây dự đoán tính lại từ đầu trả về "bây giờ" còn dự đoán trong cache trả
về lúc bắt đầu cạn, nên hai cách hiếm khi chọn khác nhau xe được phục vụ. Selftest với lịch hẹn ngẫu nhiên đã tìm
ra chỗ lệch này.

## Chọn phương án ngày i bằng cách chạy thử ngày i+1

Cửa sổ 2 ngày (trọng số 5:1) chỉ dự báo thô ngày i+1. Có ngày, kế hoạch lấy nhiều brand hôm nay lại để xe ở chỗ
xấu hoặc cạn xăng, và ngày sau tụt brand. Khi `HEXA4_ROLL=1`, phương án nộp được chọn bằng cách chạy thử ngày sau
bằng chính bộ giải ngày của HEXA4:

1. **Khi nào chạy:** sau epoch đầu của pha 2, nếu kế hoạch tốt nhất của cửa sổ thiếu brand ở một ngày trong cửa
   sổ (`HEXA4_ROLLRISK=1`). Lúc đó giữ lại `HEXA4_ROLLFRAC` (25%) thời gian của ngày, lấy từ pha 2.
   - Không chạy ở ngày cuối trận (cửa sổ 1 ngày), và khi ngày i một mình đã đạt cận trên ở pha 1.
   - `HEXA4_ROLLRISK=2` chạy thêm khi ngày i+1 hoặc i+2 ngắn hơn ngày i; `0` chạy mọi ngày.
2. **Cửa sổ biến thể:** cùng cửa sổ nhưng trọng số ngày i : ngày i+1 là w : 1, với mỗi w trong `HEXA4_ROLLW`
   (5, 2, 1). Các biến thể chạy song song, mỗi biến thể vài luồng, bắt đầu từ kế hoạch tốt nhất, trong
   `HEXA4_ROLLGEN` (40%) thời gian đã giữ. Biến thể 5:1 tiếp tục cải thiện kế hoạch gốc; 2:1 và 1:1 sẵn sàng nhường
   brand hôm nay để giữ xăng hoặc brand ngày mai, điều mà các luồng cùng một hàm mục tiêu không làm.
3. **Ứng viên:** kế hoạch gốc, kết quả từng biến thể, kế hoạch ngày i một mình của pha 1, rồi kế hoạch tốt nhất
   của các luồng. Bỏ trùng theo hành động ngày i, giữ tối đa `HEXA4_ROLLK` (6).
4. **Chạy thử:** với mỗi ứng viên, dựng bài toán ngày i+1 một mình như lần gọi ngày mai sẽ thấy:
   - vị trí và xăng cuối ngày i, các brand đã lấy;
   - giao thông ngày i+1 mà cửa sổ dự báo từ đường mình đi hôm nay;
   - trọng số giá trị xăng cuối ngày như pha 1 của ngày mai;
   - các điểm ngày i+1 của chính ứng viên làm warm start.

   Mỗi ứng viên được giải 1 luồng, mọi ứng viên cùng seed. Luồng còn thừa chạy thêm seed khác, lấy kết quả tốt
   nhất.
5. **Chọn:** theo số brand khác nhau của trận sau ngày i+1, rồi tổng brand ngày i và i+1. Một ứng viên chỉ thay kế
   hoạch gốc khi hơn ít nhất `HEXA4_ROLLMARGIN` (1) brand-ngày. Giữa các ứng viên như vậy, servings quyết định,
   servings ngày i+1 tính trọng số `HEXA4_ROLLSERVW` (0,5).

Ghi chú:

- Giới hạn điểm của cửa sổ (dừng sớm) giờ tính theo từng bài toán, không còn là biến toàn cục, để các tìm kiếm
  song song của các bài toán khác nhau không ghi đè nhau.
- `HEXA4_ROLLDUMP=1` in trạng thái bắt đầu chạy thử của phương án được chọn. Test so nó với replay chung: vị trí,
  xăng, và số lần đứng trên đường theo cách server BTC đếm.
- Ngày mà cửa sổ đã đủ mọi brand thì không chạy: khi đo với điều kiện cũ (kích hoạt cả khi ngày sau ngắn hơn),
  những ngày đó chưa lần nào đổi lựa chọn, chỉ mất thời gian tìm kiếm (servings trên bản đồ dư xăng).
- `HEXA4_ROLLMIN` (1 s): thời gian giữ lại phải đủ ngần này, nếu không thì không chạy thử. Các lần chơi thử ngắn
  của bước chọn xe (dưới 2 s mỗi ngày) vì vậy chạy y như trước.

Bật mặc định (`HEXA4_ROLL=1`; `HEXA4_ROLL=0` quay về bước 3). So cặp cùng loại xe, cùng lúc, 15 s/ngày:

- Trên các bản đồ thiếu xăng, tổng brand/ngày tăng ở đa số cặp. Lợi rõ và đều nhất ở bản đồ mà cửa sổ ngày nào
  cũng dự báo thiếu brand cho ngày sau. Vẫn có cặp thua, có một lần tụt hạng.
- Trên các bản đồ ngày nào cũng đủ brand thì gần như không kích hoạt, nên chạy như bước 3.
- Ablation giữ nguyên mọi tìm kiếm nhưng không cho đổi khỏi kế hoạch gốc: việc chọn bằng chạy thử mang lại phần
  lợi chính ở bản đồ kể trên, còn ở một bản đồ thiếu xăng khác thì lại thua.
- Đã đo với 6 luồng mỗi tiến trình. Với 24 luồng (host thật) chỉ mới chạy thử để kiểm tra thời gian.
- Chưa thử: các bộ trọng số biến thể khác, ngưỡng đổi khác.

Chạy thử 2 ngày (đã thử ngày 23/11, rồi gỡ khỏi mã):

- Sau lần tìm ngày i+1, mỗi ứng viên chạy thêm ngày i+2 một mình, từ vị trí, xăng và giao thông mà kế hoạch ngày
  i+1 để lại. Mỗi ngày được một nửa thời gian chạy thử. Giao thông của đội khác ngày i+1 lấy bằng ngày i.
- So cặp cùng loại xe với chạy thử 1 ngày, trên các bản đồ thiếu xăng: thắng thua gần ngang nhau, tổng brand/ngày
  trong mức nhiễu. Phần lớn lần đổi phương án đến từ riêng ngày i+2, nghĩa là một lần tìm ngắn không có warm start
  quyết định lựa chọn. Bản đồ mà chạy thử 1 ngày lợi nhất thì lại thua ở đa số cặp.
- Lý do gỡ: ngày i+2 dựng trên một kế hoạch ngày i+1 tìm vội và một giao thông đoán, trong khi lời gọi ngày mai
  đã tự nhìn thấy ngày i+2 bằng cửa sổ 2 ngày, với thông tin tốt hơn. Ngày i chỉ cần không làm hỏng ngày i+1.

## Giá trị brand cả trận chưa lấy ngoài cửa sổ

Cửa sổ 2 ngày chỉ đếm brand lấy được trong 2 ngày. Khi bản đồ lớn mà ngày ngắn, brand ở xa nằm ngoài tầm cửa sổ:
không kế hoạch nào của cửa sổ lấy được nó, nên tìm kiếm không có lý do đi về phía đó, và trận có thể hụt brand
toàn trận (tiêu chí điểm cao nhất). `HEXA4_FRONT=w` cộng vào điểm của kế hoạch giá trị của những brand đó (ý tưởng
từ NOVA1):

1. **Dòng `final`** của HEXA4 có thêm số thứ ba: tổng số bước của mọi ngày sau cửa sổ.
2. **Lộ trình tham lam của cả đội** từ trạng thái kế hoạch để lại: lặp lại, xe tuần tra nào tới sớm nhất một quán
   của brand chưa lấy thì đi tới đó, cộng dồn thời gian và xăng. Chặng nào cần nhiều xăng hơn xe đang có thì cộng
   quãng đường xe tiếp xăng gần nhất đi tới xe và coi như đầy bình; không có xe tiếp xăng thì coi là không tới được.
3. **Mỗi brand** tính sigmoid((số bước còn lại − thời điểm tới − `HEXA4_FRONTM` ngày) / (`HEXA4_FRONTT` ngày)), mặc
   định 0,5 và 0,25 ngày, một ngày là độ dài trung bình của các ngày trong cửa sổ.
4. **Số brand dự kiến của trận** = brand đã lấy tới lúc đó + tổng trên, tính ở cuối cửa sổ và cuối ngày i, lấy
   trung bình, cộng vào điểm với trọng số w brand-ngày của ngày i mỗi brand (luôn nhỏ hơn một brand thật).
5. **Nước tìm kiếm:** 5% vòng lặp (`HEXA4_FRONTMOVE`) gắn một quán của brand chưa lấy vào cuối lộ trình một xe, thay
   cho các điểm xe chưa tới.

Không chạy ở cửa sổ cuối trận, khi không có xe tuần tra, và khi mọi brand đã lấy. Lấy brand sớm không bao giờ làm
giảm giá trị; khi mọi brand chắc chắn còn với tới được thì giá trị như nhau với mọi kế hoạch, nên nó chỉ kéo kế
hoạch khi có brand bắt đầu có rủi ro.

Ghi chú cài đặt:

- Mỗi bảng đường đi lưu thêm thời gian và xăng của đường nhanh nhất từ mọi ô tới mọi quán, xếp theo hàng của ô.
- Mỗi luồng có cache 1024 ô theo trạng thái cuối (vị trí, xăng, brand đã lấy, số bước còn lại, bảng): tính lộ trình
  tốn hơn cả bộ mô phỏng, cache đưa tốc độ tìm kiếm về gần mức khi tắt.
- `HEXA4_SELFTEST=1` so mọi giá trị (kể cả lấy từ cache) với cách quét thẳng bảng gốc.
- Test: trên bàn một hàng ô, xe đi về phía brand ngoài tầm cửa sổ thay vì đứng lấy lại brand cũ.

Bật mặc định (`HEXA4_FRONT=6`; `HEXA4_FRONT=0` quay về bước 4). Đo trên bản đồ tổng hợp tự sinh (tường chắn với một
lối qua ở xa, ít xe) và trên các bản đồ luyện tập, so cặp cùng loại xe, cùng lúc, 15 s/ngày. Các so sánh với bản tắt
dùng trọng số 10 (mặc định ban đầu):

- **Bản đồ có brand ngoài tầm cửa sổ** (ngày ngắn, nhiều ngày): lấy thêm nhiều brand toàn trận ở đa số cặp, lặp lại
  trên bộ seed thứ hai. Đổi lại mất brand-ngày ở các trận đó. Vẫn có cặp hụt một brand.
- **Bản đồ luyện tập** (mọi bản đều lấy đủ brand): brand-ngày và servings trong mức nhiễu.
- **Bản đồ tổng hợp mà cửa sổ vẫn thấy hết** (trận 4–6 ngày): thua nhẹ brand-ngày ở đa số cặp, lặp lại trên seed
  thứ hai. Ước lượng có khi coi brand là có rủi ro dù bản tắt vẫn lấy kịp.
- **Trọng số:** 6 so với 10 thắng ở đa số cặp. Nó giữ số brand toàn trận lấy thêm, và trên bản đồ chỉ có một xe tuần
  tra thì lấy thêm brand mà 10 hụt. Nó cũng ít thiệt brand-ngày hơn, nhưng trên bộ seed thứ hai phần lợi này nhỏ hơn
  hẳn bộ đầu. Trên bản đồ luyện tập và trận ngắn, 6 và 10 chênh trong mức nhiễu, hơi nghiêng về 6. Trọng số 3 ít
  thiệt brand-ngày nhưng mất phần lớn số brand toàn trận lấy thêm. Hai mức sát bên đều kém hơn 6: 4 hụt brand toàn
  trận, 8 lấy cùng số brand nhưng mất thêm brand-ngày. So thẳng với bản tắt, 6 lấy thêm brand toàn trận ở đa số cặp
  (gần bằng 10) và mất brand-ngày ít hơn hẳn 10.
- **Tắt riêng nước tìm kiếm:** brand toàn trận như nhau, brand-ngày thấp hơn nhẹ, nên giữ nước tìm kiếm.
- Hai bản đầu thua và đã bỏ:
  - Tính từng brand riêng (thời gian ít nhất để một xe tới): giữ xe ở giữa để mọi brand đều với tới được, và hụt
    brand.
  - Chỉ đếm brand chưa lấy: được cộng điểm khi để dành brand sang ngày i+1 thay vì lấy ngay, nên mất brand-ngày ở
    khắp nơi.
- Nhiễu số brand toàn trận trên bản đồ tổng hợp rất lớn: cùng một bản, cùng seed, có trận hụt vài brand, có trận
  đủ. Đã đo 4 seed trên 8 bản đồ sâu, 2 seed trên 8 bản đồ ngắn, và 2–6 seed trên 10 bản đồ luyện tập.
- Chưa thử: lề và độ dốc sigmoid khác, bản đồ có đối thủ.

## Lời giải dần và watchdog

Trước đây một lần gọi lõi bị treo, chạy quá giờ hay sập thì không để lại gì: `solver.run` chờ thêm 30 giây rồi báo
lỗi, host không in hành động nào, `play` và `offline` dừng. Bước này (ý tưởng từ ALPHA) làm cho lúc nào cũng có
một lời giải để nộp:

1. **Lõi in lời giải dần** (`HEXA4_ANYTIME`, bật mặc định): mỗi khi tìm kiếm cấp trên cải thiện, lõi in một khối
   `RESULT … END` đầy đủ: sau các phương án khởi tạo và sau mỗi epoch có cải thiện, ở cả hai pha của tìm kiếm ngày;
   ở bước chọn xe, sau vòng 1 (đội hình dẫn đầu với một phương án nhanh) và sau mỗi ứng viên vòng 2 tốt hơn. Khối
   cuối vẫn là kết quả như trước. Mỗi khối được flush trọn vẹn.
2. **Watchdog trong lõi** (`HEXA4_WATCHDOG`, mặc định 0,5 s; 0 = tắt): một luồng kết thúc tiến trình với mã 3 khi
   đã quá giới hạn thời gian của đầu vào chừng ấy giây.
3. **Watchdog phía Python** (`hexa/solver.py`, `HEXA_GRACE`, mặc định 1,5 s): mọi driver (offline, play, host,
   chọn xe) cho lõi thời gian của nó cộng 1,5 s rồi kill (trước đây cộng 30 s). Câu trả lời luôn là khối hoàn chỉnh
   cuối cùng; khối dở dang sau nó bị bỏ. `res["cut"]` ghi lý do (watchdog, mã thoát lỗi, bị kill) và các driver ghi
   lại. Áp dụng cho mọi engine (lõi HEXA–HEXA3 chỉ in một khối, ở cuối).
4. **Khi không có khối nào** (lõi chết trước phương án đầu tiên): host nộp đứng chờ cả ngày, như khi lời giải trượt
   kiểm tra replay, và cho mọi xe làm xe tuần tra nếu bước chọn xe hỏng, để client luôn có câu trả lời; `play` dừng
   và không gửi gì; `offline` báo lỗi.

Lời giải lấy từ khối giữa chừng vẫn qua kiểm tra replay như mọi lời giải. `HEXA4_TESTHANG=k` (chỉ cho test) làm luồng
chính treo sau k khối.

So cặp bật/tắt in dần (cùng binary, cùng lúc, 15 s/ngày, map tổng hợp): trong mức nhiễu, không thấy tốn thêm; không
ngày nào của cả hai nhánh bị cắt. Test: `test_parse_output_takes_the_last_complete_block`,
`test_hexa4_last_plan_answers_when_the_core_is_cut_short` (watchdog, kill, không có khối, bước chọn xe),
`test_hexa4_host_answers_when_the_core_gives_no_plan`.

## Tìm thứ tự điểm ngày 0 theo chặng (OPOL)

Tìm kiếm ALNS đánh giá mỗi ứng viên bằng mô phỏng đầy đủ từng bước, nên mỗi giây chạy được ít vòng. Trên những
bảng mà mỗi xe tuần tra tự thu một mình (hàng đủ cho mọi xe), nó ngừng cải thiện sớm và bỏ sót một hai điểm mỗi xe
mỗi ngày, trong khi một tìm kiếm theo chặng vẫn tìm ra. Ý tưởng lấy từ bộ giải của đội ALPHA; chủ dự án cho phép
đọc mã của họ.

- `HEXA4_OPOL=p` (mặc định 0,05): tỉ lệ p vòng ALNS chọn ngẫu nhiên một xe tuần tra và tìm lại các điểm nó ghé
  trong ngày 0 của cửa sổ:
  - **Mô hình chặng:** một chặng là đường nhanh nhất mà mô phỏng thật sự đi, từ một điểm (hoặc ô xuất phát) tới một
    điểm, kèm thời gian, xăng và các điểm đi ngang. Dựng một lần cho bảng đường ngày 0.
  - **SA** `HEXA4_OPOLIT` vòng (mặc định 20000), bắt đầu từ thứ tự hiện tại. Nước đi: chèn (phần lớn vào chỗ rẻ
    nhất), bỏ, dời, thay (một nửa số lần bằng điểm cùng brand), đổi chỗ, 2-opt, or-opt 1–3 điểm.
  - **Thứ tự so:** brand mới của trận, brand mới của ngày (so với các xe khác, theo cùng mô hình), servings (điểm
    còn hàng sau các xe khác), rồi ít bước hơn.
  - Chặng nào không vừa ngày hoặc bình xăng thì dừng ở đó; các điểm sau không tính.
  - Thứ tự tốt hơn hẳn thay các điểm ngày 0 (phần đi được; điểm của ngày sau giữ nguyên). Sau đó repair và mô phỏng
    đầy đủ quyết định giữ hay bỏ như mọi nước đi khác.
  - Bỏ qua khi mô hình không đi tới được các điểm ngày 0 hiện tại: xe cần tiếp xăng giữa ngày, đi kiểu đường khác
    (`HEXA4_PATH`), hoặc đi dở.
- **Kết quả:**
  - So cặp cùng loại xe trong cùng trận trên các bảng BTC: thắng phần lớn các cặp về servings, không cặp nào thua
    quá một bát, đứng nhất mọi trận (brand toàn trận và brand/ngày đã tối đa ở mọi cặp).
  - Khi HEXA4 tự chọn loại xe, lợi ích nhỏ hơn và nhiễu hơn.
  - Trên bản đồ tổng hợp thiếu xăng, kết quả nằm trong mức nhiễu, vì ở đó OPOL ít khi chạy.
  - Lộ trình mới kết thúc ngày sớm hơn chứ không muộn hơn: lợi ích là đi được nhiều điểm hơn trong cùng số bước.
- **Kiểm tra:** `HEXA4_SELFTEST=1` so thời gian mỗi chặng với bảng đường (dòng `selftest opol legs bad`). Test
  `test_hexa4_day0_leg_search_matches_the_tables_and_replays`. Log mỗi epoch có dòng `opol searches … skipped …
  better … wins …`.
- `HEXA4_OPOL=0` tắt.

Đã thử nhưng không bật:

- `HEXA4_OPOLX=p` (mặc định 0): tìm chung hai xe tuần tra, thêm các nước đi giữa hai xe như ALPHA (dời một điểm
  sang xe kia, đổi hai điểm, đổi đuôi lộ trình ngày 0). So cặp cùng loại xe trên các bảng BTC: thắng và thua gần
  ngang nhau. Tăng số vòng của OPOL cũng không đổi kết quả trên các ngày đã lưu.
- `HEXA4_OPOLF=w` (mặc định −1, đang thử): trên một số bảng BTC, xe tuần tra bắt đầu ngày với bình chưa đầy và phải
  tiếp xăng giữa ngày, nên OPOL bị bỏ qua khoảng một nửa số lần. Với núm này, chặng thiếu xăng được coi như đổ đầy
  bình ở đầu chặng, tính thêm w bước chờ; dòng log có thêm `refill`. So cặp cùng loại xe trên các bảng đó, nó thắng
  nhiều cặp hơn thua, nhưng không lợi khi một xe tiếp xăng phải phục vụ các xe tuần tra nhiều lần mỗi ngày. Trên
  bản đồ tổng hợp thiếu xăng, kết quả nằm trong mức nhiễu.
- `HEXA4_POSV=w` (mặc định 0): giá trị vị trí cuối cửa sổ. Trước khi tìm, mỗi điểm được gán số điểm nhiều nhất một
  xe tuần tra đi được trong ngày sau cửa sổ nếu xuất phát ở đó (orienteering bằng tìm kiếm cục bộ lặp trên bảng
  đường nhanh nhất, bỏ qua xăng, brand và các xe khác); ô khác lấy giá trị điểm tốt nhất trừ phần ngày phải đi tới.
  Mỗi xe tuần tra cộng w lần giá trị ô nó đứng cuối cửa sổ vào phần servings, theo trọng số ngày sau cửa sổ, như giá
  trị xăng của `HEXA4_TFUEL`. Khi bật, cửa sổ đạt cận servings không dừng sớm. `HEXA4_POSVT` (giây cho bảng) và
  `HEXA4_POSVIT` (số vòng mỗi điểm). Bảng tính mất vài phần trăm giây. So cặp cùng loại xe trong cùng trận trên các
  bảng BTC: thắng và thua ngang nhau, có lợi rõ trên một bảng (ở các ngày ngắn sau ngày dài) và thua trên bảng
  khác. Trên bản đồ tổng hợp thiếu xăng, brand/ngày thấp hơn một chút. Ở ngày ngắn, các xe phải chia nhau phủ đủ
  brand, điều bảng tính riêng từng xe không thấy.

Chạy:

```powershell
python -m hexa4.offline --question .local/questions/m28_Q1.json --seconds 15 --types-seconds 12
```

```powershell
python -m hexa4.play --game <question id> --seconds 15
```

Host client: truyền `hexa4/hexa4_host.cmd` (hoặc `hexa4_host.sh`) làm đường dẫn solver. Trạng thái và log nằm
trong `.local/hexa4/` (không commit).
