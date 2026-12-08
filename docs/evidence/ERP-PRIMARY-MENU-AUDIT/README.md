# Đối chiếu menu 3SERP chính với nguồn dữ liệu chatbot

> Cập nhật 08/12/2026. Lượt kiểm kê menu dùng bản 68 hợp đồng. Bản staging hiện hành có 69 hợp đồng và bổ sung `cdbsp` vào nguồn trực tiếp. [Ma trận hiện hành](../../ERP_MES_COVERAGE.md)

Phạm vi là menu được cấp cho phiên 3SERP chính trên cổng 1002 và profile chatbot `htmp-erp-agent-staging` với 68 hợp đồng semantic và 20 báo cáo. Kiểm kê giữ một dòng cho mỗi cặp mã màn hình và route. Hai menu ngang và dọc cùng render các mục nên được gộp theo cặp này. [Đối chiếu từng mục](screen-source-crosswalk.csv)

| Phép kiểm | Kết quả |
| --- | ---: |
| Mục menu theo mã màn hình và route | 122 |
| Tab dashboard dưới mục Dashboards | 15 |
| Mục điều hướng và thao tác tem/thùng/pallet được loại khỏi lượt rà tra cứu | 9 |
| Mục đưa vào đối chiếu nguồn | 128 |
| Màn báo cáo xác nhận được tiêu đề hoặc bộ lọc | 56/57 |
| Có dấu vết nguồn và các nguồn tìm được đều thuộc danh sách trực tiếp | 16 |
| Có cả dấu vết nguồn trực tiếp và ngoài danh sách trực tiếp | 65 |
| Các dấu vết nguồn tìm được đều ngoài danh sách trực tiếp | 17 |
| Chưa tìm được dấu vết theo phương pháp đối chiếu này | 30, gồm 15 dashboard |
| Nguồn ngoài danh sách trực tiếp có dấu vết ở các mục trên | 47, trong đó 41 từng có dữ liệu ở mốc kiểm kê 05/12 |

Tập nguồn trực tiếp được tính từ SQL semantic đã biên dịch, SQL của các báo cáo đang chạy và khai báo bảng báo cáo, sau đó đối chiếu tên với catalog PostgreSQL. Kết quả vẫn là **142 bảng**. Mốc **475 bảng có dòng và 2 view có kết quả** lấy từ phép kiểm `EXISTS` trước đó. Lượt này đọc tên quan hệ trong catalog và không đếm lại dữ liệu từng bảng. [Kiểm kê nguồn trước đó](../ERP-COVERAGE-20261205/README.md)

## Phương pháp đối chiếu

- CSV lưu riêng dấu vết từ mã chứng từ, metadata lưới trùng mã, báo cáo chatbot trùng tên và nguồn xuất hiện trong văn bản hàm cùng tên màn. Cột `assets_sharing_source_candidates` liệt kê các hợp đồng hoặc báo cáo có chung bảng nguồn. Từ các dấu vết này cần xác minh thêm quan hệ giữa giao diện, endpoint, hàm và công thức trước khi bổ sung nghiệp vụ. [CSV](screen-source-crosswalk.csv)
- Đã đọc định nghĩa **44 chữ ký hàm** cùng tên màn từ catalog. Trong đó **41** có dấu hiệu SQL động và **43** có mẫu câu lệnh DML/DDL trong định nghĩa, có thể gồm thao tác trên bảng tạm. Đợt rà ghi tiêu đề hoặc bộ lọc của 56/57 màn báo cáo và hai màn danh mục sản xuất. Màn `INBCTrangThaiKho` vào đúng route nhưng chưa ghi nhận được tiêu đề hoặc bộ lọc trước khi tunnel ngắt. Phần catalog chỉ đọc định nghĩa hàm. [Quan sát màn hình](screen-observations.json)
- Các mô-đun ngoài menu của phiên đang mở, đặc biệt phần vận hành MES và kế toán GL, cần thêm phiên 3SERP được cấp quyền tương ứng để hoàn thiện danh mục. 15 dashboard có mặt trong danh mục của phiên hiện tại, còn nguồn và công thức KPI cần truy theo từng widget.

## Phát hiện ưu tiên

| Màn | Đã xác minh | Cần chốt trước khi đưa vào chatbot |
| --- | --- | --- |
| `INBCViTriKhoTrong` – Vị trí kho chưa có hàng | Đã đối chiếu từng mã ngày 08/12 giữa 3SERP và SQL chỉ đọc. KHOTP00 khớp **3.385/3.385**, KHOTP01 khớp **1.878/1.878**. Công thức tham chiếu gồm vị trí hoạt động, tồn đầu năm và nhập trừ xuất đến ngày chốt, giữ vị trí có tồn dưới 1. Lượt sau đã đối chiếu ba câu hỏi qua Open WebUI với SQL mới của cùng kỳ. | Nghiệm thu chức năng đếm, liệt kê giới hạn và Excel theo kho trong phạm vi mẫu. [Kết quả chatbot](../../ERP_MES_COVERAGE.md#mốc-chốt-độ-phủ-trên-3serp-chính-ngày-08122026) |
| `InBCTonTheoVitri` – Tồn theo vị trí | Đã chạy qua `TonTheoViTriAPI/GetData`, kho KHOTP00, trạng thái vị trí *Tất cả*, nhóm theo vật tư. Bỏ dòng tổng và dòng nhóm khỏi phép so chi tiết. Kỳ 01–07/12/2026 khớp **9.376/9.376 dòng** theo vật tư–vị trí, ĐVT, tồn đầu, nhập, xuất và tồn cuối. Kỳ 01–08/12 khớp **9.691/9.691 khóa**, **9.690/9.691 dòng** khớp cả bốn chỉ tiêu. Một dòng tồn cuối chênh 15, nguyên nhân chưa xác định. | Đưa kỳ đã khớp vào ca tham chiếu cho chatbot và giữ ca chênh ngày 08/12 để điều tra. Giữ riêng tồn đầu kỳ, phát sinh trong kỳ và tồn cuối kỳ. |
| `INBCTuoiThoTheoLo` – Tuổi hàng theo lô | `INBCTuoiThoTheoLoAPI/GetData` tại KHOTP00, kỳ 01–07/12/2026 và giờ 00:00–23:59. SQL chỉ đọc khớp **6.709/6.709 dòng** theo vật tư–kho–lô–vị trí, số tồn, ĐVT, ngày nhập và tuổi lô. Hàm lấy tồn đầu `cdbsp` và phát sinh `ct70bsp` từ đầu năm tài chính, giữ nhóm có tồn khác 0. Toàn bộ mẫu khớp dùng hậu tố DDMMYY của mã lô. | Kiểm tra nhánh dùng `dmlo.ngay_nhap`, lô thiếu ngày và ca thay đổi giờ chốt. SQL trên KHOTP01 cũng chỉ gặp nhánh hậu tố trong kỳ này. Truy vấn tìm mẫu có tồn trên mọi kho hết thời gian, nên chưa có mẫu UI cho nhánh danh mục. |
| `SOBCTienDoGH` – Tiến độ giao hàng | `SOBCTienDoGHAPI/GetData`, mẫu 01–07/12/2026. Sau khi lấy mã vật tư hiển thị từ dòng đơn gốc `ct64` qua `ctkhgh.ln_item`, SQL khớp **11.363/11.363 khóa** và số đặt/số đã giao trên 2.587 chứng từ trả về. Số giao tổng hợp `ct81` theo liên kết lịch giao và trạng thái chứng từ xuất. | SL đóng và SL còn lại khớp **11.128/11.363 dòng**. 235 dòng lệch thuộc nhóm SQL thấy đơn trạng thái 13 và dòng đóng. Cần đối soát lại trạng thái và quy tắc đóng trước khi cam kết SL còn lại. Chưa đối soát lượng lên lệnh TO2. |
| `POStatus` – Tình trạng đơn hàng mua | `POStatusAPI/GetData`, mẫu ngày chứng từ 01–07/12/2026, ngày yêu cầu nhận 01–08/12 và giờ đầu/cuối 00:00. SQL khớp **118/118 dòng** trên 40 chứng từ trả về về số đặt, nhập, đóng và còn phải nhận. Hàm dùng `ph94.date0` cộng giờ để lọc chứng từ, `ctkhnh.ngay_hua_nh` cho kỳ nhận, nối `ct77.ln_po1` với dòng lịch nhận và áp biên thời gian nhập. Bỏ biên giờ làm lệch 8 dòng. | Lấy mẫu có SL đóng khác 0, thay lịch, nhận nhiều đợt và trả hàng trước khi mở rộng phạm vi. Dòng hóa đơn là chỉ tiêu khác và chưa được đối soát. |
| `MfBKHistoryBomChange` – Lịch sử thay đổi BOM | Màn có kỳ, mã sản phẩm và mẫu báo cáo. Metadata và hàm cùng tên đều trỏ `history_bom_change`, một bảng đã được dùng trực tiếp trong cấu hình. | Đối chiếu thời điểm thay đổi, phiên bản và công thức khác biệt trước/sau. Ca này cần xác minh nghĩa và tập kết quả dù bảng nguồn đã có. |
| `MfListOperation`, `MfListProcessGroup` – Danh mục công đoạn và nhóm quy trình | Đã mở cả hai màn. Metadata lần lượt trỏ `mflist_operation` và `mflist_process_group`, ngoài nguồn trực tiếp. | Đối chiếu trạng thái hoạt động, quan hệ nhóm–công đoạn và mã dùng thực tế trong màn MES vận hành. |

Kiểm kê bổ sung từ `sys_gridconfig` tìm thấy **72 mã lưới** có tiền tố MES, gồm `MESBCOEE1`, `MESBCNSVH`, `MESBKDangKyNG` và `MESBKSetup`. Có một mã tiền tố GL. Tiền tố chỉ tạo đầu mối tìm màn hình, vì một màn có thể có nhiều lưới và mã nghiệp vụ kế toán có thể dùng tiền tố khác. Cần gắn mã lưới với route, bộ lọc và truy vấn thực tế trước khi đưa vào ma trận nghiệm thu.

### Đầu mối đối chiếu MES vận hành

| Nghiệp vụ | Lưới và hàm ứng viên | Việc cần kiểm trên màn vận hành |
| --- | --- | --- |
| OEE | `MESBCOEE1` / `mesbcoee` có thời gian tải, hoạt động thực, chuẩn bị, OK, NG, performance, quality và OEE. | Đối chiếu `mes_oee_daily` về ngày và máy, mẫu số thời gian, nguồn dừng máy, bỏ shot và NG. Hàm ứng viên có thêm nguồn cấp phát dừng và bỏ shot. |
| Năng suất | `MESBCNSVH` / `mesbcnsvh` có OI, người vận hành, chuyền, lịch, công đoạn, ngày và giờ bắt đầu/kết thúc. | So riêng năng suất theo người vận hành với sản lượng theo máy. Lần theo quan hệ xác nhận OI và `mes_oi_nv_dung_may` trước khi dùng `mes_operators_output` hoặc `mes_production_output`. |
| NG | `MESBKDangKyNG` / `mesbkdangkyng` có OI, ca/kỳ thực hiện, lượng hoàn thành và lượng NG. | So tổng NG theo OI với từng đăng ký theo mã lỗi từ `mes_oi_ng_confirm`. `mes_ng_defects` đang tính ở cấp đăng ký lỗi. |
| Setup | `MESBKSetup` / `mesbksetup` có thời điểm bắt đầu/kết thúc, thời gian setup, phát sinh và xử lý. | Kiểm tra thời gian tạm dừng từ `mes_oi_setup_may_pause` và ý nghĩa của phút trên lưới trước khi chốt `mes_setup_and_mold_ops`. |

Các cặp lưới và hàm trên lấy từ metadata và catalog. Cần chạy màn vận hành để xác nhận endpoint và công thức trước khi nghiệm thu.
