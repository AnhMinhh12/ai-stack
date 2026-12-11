---
name: sql-review
description: "Rà SQL hoặc procedure ERP/MES do chatbot HTMP sinh hay thực thi, tập trung vào nguồn dữ liệu, JOIN, bộ lọc, quyền và tính đầy đủ của kết quả."
---

# Rà SQL và quyền dữ liệu ERP/MES

Mọi đường dẫn tính từ gốc repo. Bắt đầu bằng rà tĩnh và test cục bộ. Áp dụng giới hạn truy cập trong `AGENTS.md`.

1. Xác định đường thực thi hiện hành của profile `htmp-erp-agent-staging`: adapter và giới hạn ở `erp_ai/agent_runtime.py` và `erp_ai/agent_backend.py`; biên dịch & thực thi semantic DSL tại `config/erp-semantic-model.json`, `config/erp-agent.json`, `erp_ai/semantic_model.py`, `erp_ai/semantic_normalizer.py`, `erp_ai/semantic_request.py`, `erp_ai/semantic_query.py`, `erp_ai/semantic_executor.py`; báo cáo tra cứu tại `config/erp-reports/` và `sql/erp-reports/`; phân quyền phòng ban tại `config/erp-grant-profiles.json` và `scripts/generate_erp_grants.py`.
2. Đối chiếu bảng, cột, khóa ghép, grain và cardinality với hợp đồng dữ liệu (`erp-semantic-model.json` / `erp_metadata_dictionary.json`) hoặc màn 3SERP thật đã đối chiếu. Kiểm tra bản ghi nhân lên hoặc biến mất qua JOIN (kể cả `query_semantic_join` 2-3 chiều), điều kiện trên bảng tùy chọn, ngày nghiệp vụ (như `ngay_yc` vs `ngay_ct`), biên kỳ, trạng thái chứng từ, đơn vị và tiền tệ. Kiểm tra chuẩn hóa DSL trước khi chuẩn hóa biểu thức để không làm đổi nghĩa `OR`/`any` hay cắt nhánh. Ghi rõ chỗ thiếu bằng chứng thay vì suy từ tên cột.
3. Kiểm tra định danh cột từ allowlist và tham số giá trị đã bind. Truy nguồn danh tính/vai trò ERP (`role_scope`, `erp-grant-profiles.json`) và kiểm tra phạm vi dataset/report được cấp phép. Rà quyền DB, transaction read-only, statement timeout và giới hạn dòng trong `erp_ai/agent_runtime.py` và `erp_ai/semantic_executor.py`. Đảm bảo dò chéo giá trị (`_probe_distinct_filter_values`) không bỏ sót điều kiện lọc (gồm `any` OR), không phá khóa vai trò thực thể tường minh và không tự chọn ứng viên mơ hồ.
4. Kiểm tra thứ tự/paging, `has_more`/`truncated`/`partial`, `max_date_span_days` cho bảng lớn, và tổng tính trên tập đủ thay vì 50 dòng hiển thị. Phân biệt số 0, NULL, tập rỗng, lỗi, thiếu chỉ tiêu và thiếu quyền. Dùng `tests/test_erp_agent.py`, `tests/test_erp_semantic_query.py`, `tests/test_erp_golden_pipeline.py` và `bash scripts/test_erp_agent_postgres.sh`; xem quy trình tại `docs/ERP_CHANGE_CHECKLIST.md`.
5. Nếu cần đối soát báo cáo ERP thật, đọc định nghĩa hàm từ catalog trước. Hàm báo cáo có thể dùng bảng tạm, DDL hoặc SQL động. Tái hiện công thức bằng SELECT tham số hóa trong giao dịch chỉ đọc với cùng bộ lọc và ngày. Ghi riêng phần công thức đã kiểm và phần phạm vi quyền chưa đối chiếu.
5a. Khi sửa SQL hoặc hợp đồng, kiểm hạt dữ liệu và tập khóa trước và sau JOIN, rồi rà các truy vấn khác dùng cùng cơ chế. Giữ công thức và phạm vi nghiệp vụ trong hợp đồng đã đối chiếu 3SERP. Xem mục [Chống chắp vá](docs/ERP_CHANGE_CHECKLIST.md#chống-chắp-vá).
6. Báo phát hiện kèm file/vị trí, điều kiện kích hoạt, tác động và kết quả test. Nếu chưa có bằng chứng về JOIN, công thức, quyền hoặc kết quả ERP cho cùng bộ lọc, giữ trạng thái chưa xác minh.
