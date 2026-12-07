# Kiểm kê nguồn ERP/MES ngày 05/12/2026

Phạm vi là `htmp-erp-agent-staging` tại `21b1ebb`, gồm 66 hợp đồng semantic và 20 báo cáo. Kiểm kê `3SERP_HTMP_DATA.public` qua kết nối của runtime lúc 08:28 UTC+7, trong giao dịch PostgreSQL `REPEATABLE READ READ ONLY`. Tệp bằng chứng chỉ chứa metadata, tên nguồn và số đếm tổng hợp.

| Phép kiểm | Kết quả |
| --- | --- |
| `SELECT EXISTS` trên từng bảng/view | 475 bảng có dòng, 124 bảng rỗng và 2 view có kết quả. Tất cả 601 phép kiểm có kết quả. |
| Nguồn tham chiếu trực tiếp từ cấu hình và SQL | 139 bảng, đều có dòng. Đã so SQL cấu hình với SQL do loader runtime biên dịch cho 66 hợp đồng. Phạm vi đếm gồm nguồn trực tiếp trong hợp đồng và báo cáo, chưa truy phụ thuộc bên trong hàm SQL. |
| Có dòng nhưng ngoài danh sách nguồn trực tiếp | 336 bảng và 2 view. [Danh sách từng nguồn](unmapped-relations.csv) |
| `pg_stat_user_tables.n_live_tup > 0` | 204 bảng, trong đó 131 bảng được tham chiếu trực tiếp và 73 bảng ngoài cấu hình. Các giá trị này là ước lượng thống kê. Chưa tìm được câu SQL lập mốc 134/202 của tài liệu trước. |
| `sys_dmct` | 55 mục. 30 mục có dòng khớp chính xác `ma_ct` ở bảng đầu phiếu hoặc bảng chi tiết khi thiếu tên bảng đầu phiếu. Hai mục có nguồn đăng ký riêng và có dòng, gồm `CNSetupMay` và `PhanBoTGDung`. 19 mục không khớp mã theo phép kiểm này, có thể dùng chung nguồn hoặc là thao tác trên mã khác. Bốn mục chưa xác định được bảng nguồn đăng ký trong `public`. [Bằng chứng từng mục](document-types.csv) |

Danh sách 338 bảng/view đã được đối chiếu với [danh mục chứng từ](document-types.csv), [metadata lưới 3SERP](../../../config/erp_metadata_dictionary.json) và [bản đồ màn hình tháng 11](../ERP-MAP-20261107/README.md). Mỗi nguồn được xếp vào một nhóm theo thứ tự ưu tiên trong bảng dưới. Các cột bằng chứng của CSV vẫn giữ mọi dấu vết tìm được cho từng nguồn.

| Nhóm rà soát | Số nguồn | Căn cứ |
| --- | ---: | --- |
| `system_review` | 79 | Tên bảng hệ thống, metadata hoặc log. Cần xem phạm vi nghiệp vụ nếu có liên kết màn hình. |
| `snapshot_staging_review` | 32 | Tên có dấu hiệu bảng tạm, thử nghiệm hoặc bản sao theo ngày. Cần xác nhận nguồn hiện hành trước khi loại khỏi phạm vi. |
| `grid_or_document_candidate` | 65 | Có tham chiếu trong `sys_dmct` hoặc có metadata lưới liên quan màn từng mở. |
| `function_candidate` | 19 | Có tên trong phần tham chiếu văn bản của hàm ứng viên, liên quan màn từng mở. |
| `grid_metadata_only` | 76 | Có dấu vết lưới, còn thiếu quan sát màn tương ứng. |
| `purpose_unverified` | 67 | Chưa tìm thấy liên kết đủ rõ trong các nguồn kiểm kê. |

## Sáu mã chứng từ có dữ liệu ngoài cấu hình

Đếm riêng đầu phiếu và dòng chi tiết theo `ma_ct` trong một giao dịch chỉ đọc. Phép kiểm kế tiếp cho thấy mỗi dòng chi tiết đều khớp đúng một đầu phiếu theo `stt_rec` trong cùng mã, và mỗi đầu phiếu có ít nhất một dòng chi tiết. Số đếm gồm mọi trạng thái và mọi đơn vị. Cần xác định bộ lọc hiển thị, quy tắc ghép và quyền trên 3SERP trước khi dùng làm tham chiếu nghiệm thu.

| Mã | Nghiệp vụ | Đầu phiếu / chi tiết | Màn hình và nội dung cần xác nhận |
| --- | --- | ---: | --- |
| `KK0` | Kiểm kê hàng hóa | `phkk` 24.037 / `ctkk` 108.667 | Màn phiếu kiểm kê, bảng kê và báo cáo serial từng được quan sát. Xác nhận kỳ, kho, vị trí, lô/serial và số kiểm đếm. |
| `KK1` | Chênh lệch kiểm kê | `phkk` 118 / `ctkk` 205.884 | Màn chênh lệch từng được quan sát. Dòng KK1 đã đối soát khóa đầu phiếu. Cần kiểm tra cách liên kết với KK0, số tồn sổ, số kiểm, chênh lệch và trạng thái xử lý. |
| `IPL` | Invoice & Packing list | `phinpack` 7 / `ctinpack` 43 | Màn IPL và bảng kê invoice từng được quan sát. Xác nhận vai trò `ctinpackct`, cấp dòng đóng gói, PO, số thùng và trọng lượng. |
| `FA1` | Giao mẫu FA và hàng event | `phgiaomaufa` 5 / `ctgiaomaufa` 5 | Màn FA1 và báo cáo tiến độ NMD từng được quan sát. Xác nhận ngày khách yêu cầu, ngày giao mẫu và kết quả đánh giá. |
| `PSR` | Tuyển chọn hàng hóa | `phtchh` 24 / `cttchh` 45 | Có mã chứng từ và metadata lưới. Cần mở màn PSR để xác nhận số kiểm, OK/NG và quy tắc xác định kho. |
| `QCC` | Phản hồi chất lượng khách hàng | `phqcc` 3 / `ctqcc` 3 | Có mã chứng từ và metadata lưới. Cần mở màn QCC để xác nhận ngày khiếu nại, khách/lô, nguyên nhân và đối sách. |

`inventory_movements` đọc phát sinh kho và `inventory_stock_lots` đọc tồn theo lô. Hai nguồn này chưa thể hiện số kiểm đếm và cách xử lý chênh lệch của KK0/KK1 qua `phkk` / `ctkk`. Hợp đồng xuất bán đọc `ph81` / `ct81`, còn IPL lưu quy cách đóng gói ở nguồn riêng. IQC/PQC hỗ trợ tra kiểm tra chất lượng theo công đoạn; nghiệp vụ khiếu nại QCC và tuyển chọn PSR cần đối chiếu riêng. [Cấu hình semantic](../../../config/erp-semantic-model.json)

## Các nhóm cần xác minh ngoài sáu mã chứng từ

| Nhóm | Bằng chứng hiện có | Câu hỏi nghiệm thu |
| --- | --- | --- |
| Kế hoạch nhu cầu/NVL | `MfDemand` và `MfKHNVL` từng được quan sát. Metadata chỉ đến `mf_demand` và `mf_khnvl`. Nguồn FCST hiện hành dùng snapshot mới nhất của `mfkhsx_po_fc`; danh mục cũ còn chỉ đến `mfdmfc1`. | Người dùng có cần tra ngày/kỳ tính, phiên kế hoạch hoặc lịch sử điều chỉnh FCST mà snapshot mới nhất chưa thể hiện? |
| Kho và vị trí | `DmViTri` và `INBCViTriKhoTrong` từng được quan sát. `dmvitri` có dấu vết ở lưới danh mục và trong ứng viên hàm báo cáo. | Có cần liệt kê vị trí trống hay chỉ tra vị trí đã có tồn? Cần chốt định nghĩa vị trí trống và quyền kho. |
| Danh mục và cấu hình MES | `MfListOperation` và `MfListRouting` từng được quan sát. Có metadata liên quan cấu hình chuyền/trạm và vai trò của `mflist_line_station*`. | Có cần tra máy/trạm theo chuyền và phiên hiệu lực? Cần đối chiếu màn vận hành MES bằng tài khoản có quyền. |
| Tệp đính kèm | `ct91file` có metadata lưới `PR0ct91file`. Các bảng `ctiqc_doc` và `ctpqc_doc` cũng có dòng. | Người dùng cần tra trạng thái có hồ sơ, tên tài liệu, hay nội dung? Mỗi trường hợp cần kiểm quyền chứng từ và quyền tệp. |

## Trạng thái nghiệm thu

- Docker báo Open WebUI đang chạy và healthy. Kiểm tra grant trong runtime trả `blocked / shared_fallback_active`. Nghiệm thu Open WebUI theo đúng vai trò đang chờ danh tính có ánh xạ ERP được duyệt.
- Kết quả cục bộ gồm 137/137 unit test, 171/171 dry-run, 13/13 kiểm thử PostgreSQL cô lập, và kiểm cấu hình 7 vai trò với 66 dataset và 20 báo cáo. Các phép kiểm này ghi nhận trạng thái kỹ thuật trước khi mở rộng nghiệp vụ.
- Ưu tiên KK0/KK1, tiếp đến IPL, FA1, PSR và QCC. Mỗi ca cần một màn 3SERP với bộ lọc xác định, SQL tham chiếu độc lập theo cùng phạm vi, câu trả lời Open WebUI bằng tài khoản đúng quyền và xác nhận của người phụ trách nghiệp vụ. [Checklist ERP](../../ERP_CHANGE_CHECKLIST.md)

## Đối chiếu trực tiếp KK0 sau khi mở tunnel

| Phạm vi | Kết quả |
| --- | --- |
| Danh sách 3SERP `#/IN/KK0` | Đối soát trang đang hiển thị. **50/50 phiếu** trùng khóa `stt_rec` trong `phkk` của mã KK0, không có khóa trùng. Số chứng từ, mã kỳ, mã kho, ngày chứng từ, ngày bắt đầu và ngày kết thúc đều khớp 50/50. |
| Bảng kê `#/IN/Report/INBKKiemKe` | Bộ lọc gồm khoảng ngày chứng từ, khoảng số phiếu, kỳ kiểm kê, kho, vật tư/nhóm vật tư, trạng thái, đơn vị cơ sở và tùy chọn nhóm theo phiếu. Ca thử dùng ngày 01/09/2026, một số phiếu ở cả hai đầu khoảng, tùy chọn “Nhóm theo phiếu” = “Không”. |
| Dòng chi tiết bảng kê | **4/4 dòng** khớp tập kết quả SQL độc lập theo khóa phiếu, số chứng từ, kỳ, mã vật tư, kho, lô, vị trí và số lượng. Không có dòng thừa hoặc thiếu. Dòng tổng của mẫu khớp với tổng lượng trong DB. Kết quả này chứng minh một mẫu đối soát, chưa xác nhận cách tổng hợp khi dữ liệu chứa nhiều đơn vị tính. |
| Khóa tham chiếu KK1 → KK0 trong DB | Trong **205.884** dòng KK1, **14.916** có cả `stt_rec_kk0` và `ln_kk0`; **14.702** dòng khớp một dòng KK0 theo cặp khóa này, **214** dòng có khóa nhưng không tìm thấy đích. Còn **190.968** dòng thiếu ít nhất một phần khóa. Vì vậy, phép nối bắt buộc theo cặp này sẽ làm mất phần lớn dòng KK1. |

Mã KK1 và báo cáo chênh lệch kiểm kê chưa xuất hiện trong menu của phiên 3SERP được cấp. Định nghĩa hàm báo cáo chênh lệch cho thấy có nhiều cách lấy tồn đối chiếu, gồm sổ phát sinh/tồn đầu và nguồn theo kỳ. Cần đối chiếu màn được cấp quyền và một ca thực tế trước khi chốt công thức chatbot. Đợt này chỉ điều hướng danh sách và xem báo cáo, giữ nguyên chứng từ, hợp đồng chatbot và cấu hình runtime.

## Đối soát báo cáo vị trí kho chưa có hàng

Trên 3SERP chính, dùng kho `KHOTP00` và mẫu **Vị trí kho trống**. Yêu cầu `INBCViTriKhoTrongAPI/GetData` trả HTTP 200 sau **24,482 giây**. Lưới nạp **3.451 dòng**, gồm **3.451 mã vị trí duy nhất**, tất cả thuộc kho đã lọc. Giá trị 0 ở lần quan sát trước xuất hiện khi lưới đang chờ dữ liệu.

Đọc định nghĩa hàm `inbcvitrikhotrong` trong PostgreSQL. Hàm lấy vị trí đang hoạt động từ `dmvitri`, cộng tồn đầu năm từ `cdbsp` theo năm do `sys_getstartdate(current_date)` xác định, cộng nhập trừ xuất đến ngày hiện tại từ `ct70bsp`, rồi giữ vị trí có tồn **< 1** ở mẫu vị trí trống. SQL độc lập chạy trong giao dịch chỉ đọc với đúng kho cho **3.451 vị trí trống / 5.634 vị trí đang hoạt động**. Đã khớp tổng số giữa UI và DB. Đối chiếu từng mã, kho thứ hai và câu trả lời chatbot còn mở.

Menu của phiên 3SERP này chưa có KK1 và Báo cáo chênh lệch kiểm kê. Kết quả báo cáo vị trí trống được dùng làm mốc đối soát khi mở rộng chatbot. Hợp đồng `warehouse_location_master` hiện phục vụ danh mục đã khai báo.
