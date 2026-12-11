# Đánh giá backend ERP staging ngày 10/12/2026

Bản 69 hợp đồng semantic, 20 báo cáo tại commit `ec59fe1`. Chạy `scripts/eval_erp_golden.py --suite all --live` trong Open WebUI với `qwen2.5-14b` qua vLLM và PostgreSQL ERP chỉ đọc. SHA-256 của `erp_ai/agent.py` và `config/erp-agent.json` trong container khớp repo, lần lượt bắt đầu bằng `fa2bdea7817a` và `e1970a1db460`. Script chấm có SHA-256 bắt đầu bằng `ac1107fd4831`.

| Nhóm | Đạt |
| --- | ---: |
| Golden | 17/17 |
| Random | 63/65 |
| Holdout | 68/78 |
| Role với grant do bộ test tạo | 14/14 |
| Tổng | **162/174 (93,1%)** |

P50 **27,215 giây**, P95 **69,948 giây**. Đối soát SQL theo quyền đạt **84/92**, gồm 7 ca không khớp và 1 ca SQL tham chiếu bị hủy. SQL legacy đạt **8/10**, hai ca dừng ở tiêu chí trước khi chạy SQL. Có **72 ca** chấm bằng tiêu chí không dùng SQL tham chiếu. [Kết quả từng ca](ket-qua.csv)

Trên 173 ID chung với lượt đầu bản 68, **11 ca** đổi từ trượt sang đạt và **5 ca** đổi từ đạt sang trượt. Trong 13 ca từng trượt cả hai lượt trên bản 68, **7 ca** nay đạt và **6 ca** vẫn trượt. Đây là so sánh hai lần chạy trên dữ liệu live. [Kết quả bản 68](../ERP-STAGING-68-LIVE/ket-qua.csv)

| Nhóm lỗi | Ca và bằng chứng |
| --- | --- |
| Xếp hạng MES | Hai ca JOIN dừng máy với OEE, trong đó một ca có thêm sản lượng, trả Top 5 không khớp SQL. Phép chấm kiểm danh sách máy và số phút dừng. OEE và khả dụng được kiểm tra miền giá trị. |
| Kết quả bị cắt | QM4 trả 50/133 dòng và phát sinh kho trả 50/53 dòng. Lượt này chấm kết quả backend. Nghiệm thu xuất Excel qua Open WebUI có bằng chứng riêng. |
| Thiếu dòng | NG và điều chỉnh vật tư thiếu 4 dòng, tiêu chí kiểm tra QC thiếu 21 dòng. |
| Thiếu nguồn hoặc không hoàn thành | Hai ca yêu cầu kho và tồn kế hoạch dừng ở `no_progress`. Ca giá và PO thiếu dataset đơn mua. Ca yêu cầu trả hàng thiếu kết quả semantic. Ca danh mục lỗi MES trả `partial` trong khi tiêu chí yêu cầu `answered`. |
| SQL tham chiếu bị hủy | Ca đếm vị trí kho trống KHOTP00 chạy đúng dataset, trả một dòng tổng với trạng thái `complete`. SQL độc lập bị hủy ở giới hạn 10 giây của bộ chấm. |

Ca vị trí kho trống được chạy lại riêng với giới hạn **45 giây** cho SQL tham chiếu. Lượt chạy lại khớp số đếm, trả một dòng tổng và đạt đối soát. Thời gian chạy agent là **27,381 giây**. Bảng điểm 162/174 giữ kết quả của lượt chuẩn ở ngưỡng 10 giây.

Kiểm thử cục bộ đạt **148/148 unit**, **174/174 dry-run** và kiểm tra cấu hình **7 role** hợp lệ. Unit test PDF cần chạy ngoài sandbox để LibreOffice tạo tệp tạm. Lượt live đánh giá agent backend với danh tính kiểm thử. Kết quả trình duyệt, XLSX và quyền của tài khoản phòng ban thực thuộc các đợt nghiệm thu riêng.
