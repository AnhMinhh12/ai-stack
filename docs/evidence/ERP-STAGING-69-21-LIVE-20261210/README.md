# Đánh giá live ERP staging ngày 10/12/2026 · 21 báo cáo

Chạy đủ 175 ca backend với `qwen2.5-14b` qua vLLM và PostgreSQL ERP chỉ đọc, từ container Open WebUI. Cấu hình có 69 hợp đồng semantic và 21 báo cáo. Các tệp mã, cấu hình và SQL được kiểm SHA-256 giữa workspace và bản mount trước khi chạy. Bộ chấm giữ giới hạn SQL tham chiếu 10 giây ở 174 ca chung, dùng 45 giây cho ca Tồn theo vị trí kho mới. [Dấu phiên bản](version.sha256)

| Nhóm | Bản 20 báo cáo | Bản 21 báo cáo |
| --- | ---: | ---: |
| Golden | 17/17 | 17/17 |
| Random | 63/65 | 62/65 |
| Holdout | 68/78 | 69/79 |
| Role với grant kiểm thử | 14/14 | 14/14 |
| Tổng | 162/174 (93,1%) | **162/175 (92,6%)** |
| SQL tham chiếu | 92/102 | 93/103 |

P50 **25,610 giây**, P95 **73,311 giây** theo thời gian xử lý agent, trước đối soát SQL. Đối soát theo quyền đạt **84/93**, gồm 8 ca không khớp và một ca SQL bị hủy. SQL legacy đạt **9/10**, một ca dừng ở tiêu chí trước bước SQL. Có 72 ca chấm bằng tiêu chí không dùng SQL tham chiếu. [Kết quả từng ca](ket-qua.csv)

Trên 174 ID chung, bản mới đạt **161/174**. Ba ca chuyển sang đạt gồm giá và PO, Top 5 máy dừng kèm OEE và khả dụng, cùng NG và điều chỉnh vật tư MES. Bốn ca chuyển sang trượt gồm hai ca tồn lô, dự báo tồn bán thành phẩm và giá bán hiện hành. Ca tồn lô theo phạm vi đã gọi báo cáo Tồn theo vị trí kho thay cho dataset tồn lô. Kết quả xác nhận lựa chọn nguồn sai trong lượt này. [Mốc so sánh](../ERP-STAGING-69-LIVE/README.md)

| Nhóm cần xử lý | Bằng chứng |
| --- | --- |
| Top 5 MES ba chỉ tiêu | Chatbot báo `answered`. Xếp hạng và OEE có 5 dòng mỗi phần, sản lượng chỉ có 1 dòng. SQL đối chứng xác nhận thiếu sản lượng của một mã trong tập xếp hạng. |
| Tồn lô | Hai ca chọn sai nguồn. Một ca lấy sổ chi tiết tồn kho, một ca gọi báo cáo Tồn theo vị trí kho. |
| Thiếu dòng hoặc cột | Dự báo tồn bán thành phẩm thiếu 9 dòng, giá hiện hành thiếu 3 dòng. Tiêu chí kiểm tra QC thiếu kết quả có đủ cột đối soát hợp lệ. |
| Kết quả bị cắt | QM4 trả 50/133 dòng, phát sinh kho trả 50/53 dòng. |
| Không hoàn thành | Yêu cầu kho và tồn kế hoạch dừng ở `no_progress`. Yêu cầu trả hàng thiếu kết quả semantic. Danh mục lỗi MES trả `partial`. |
| SQL tham chiếu hết thời gian | Ca đếm vị trí kho trống trả `answered`. SQL tham chiếu bị hủy ở ngưỡng 10 giây. Giữ nguyên kết quả này trong điểm lượt chuẩn. |

Ca Tồn theo vị trí kho mới đạt. Truy vấn đối chứng có **9.376 dòng** và bộ chấm đối chiếu 50 dòng xem trước theo mã vật tư, vị trí, ĐVT và bốn chỉ tiêu tồn. Lượt kiểm đầy đủ XLSX có bằng chứng riêng. Công thức OEE và khả dụng trên 3SERP, cùng quyền trên tài khoản phòng ban thật, vẫn mở. [Nghiệm thu XLSX](../ERP-STOCK-BY-LOCATION-20261210/README.md)
