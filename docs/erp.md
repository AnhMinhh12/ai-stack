# Kiến trúc ERP AI Query Engine (HTMP AI Stack)

> **Cập nhật:** 08/12/2026
> **Nguyên tắc cốt lõi:** *AI linh hoạt ở ngôn ngữ, backend cứng ở nghiệp vụ, quyền và dữ liệu.*

---

## 1. Mục tiêu và ranh giới trách nhiệm

Hệ thống chatbot ERP/MES dùng cho **Fast ERP 3S & MES HTMP** (`3SERP_HTMP_DATA`) được thiết kế theo hướng **Semantic Query Engine** có hợp đồng dữ liệu rõ ràng — **không** để LLM viết SQL tự do và **không** nhồi quy tắc nghiệp vụ đặc thù theo từng câu hỏi vào prompt hay code Python.

- **LLM (`qwen2.5-14b` trên vLLM)** chỉ phụ trách:
  - Hiểu câu hỏi tiếng Việt/hội thoại nhiều lượt (`"phiếu này"`, `"kho đó"`, `"tháng trước"`).
  - Gọi tool semantic với tham số có cấu trúc (`dataset`, `filters`, `dimensions`, `metrics`, `limit`) hoặc gọi báo cáo tham số hóa đã duyệt.
  - Trình bày dựa đúng trên kết quả đã kiểm chứng từ backend.
- **Backend Python (`erp_ai/`) & cấu hình (`config/`)** sở hữu hoàn toàn:
  - Nguồn bảng/view/JOIN chuẩn, cột ngày nghiệp vụ (ví dụ `ct91.ngay_yc` *Ngày nhận hàng* khác `ph91.ngay_ct` *Ngày lập*), công thức chỉ tiêu và `non_summable`.
  - Phân quyền dữ liệu theo vai trò (`role_scope` trong [`config/erp-grant-profiles.json`](file:///home/admin/ai-stack/config/erp-grant-profiles.json)) và adapter PostgreSQL chỉ đọc.
  - Chuẩn hóa DSL, ràng buộc ngữ cảnh/thực thể, giới hạn hiệu năng và phát hiện kết quả rỗng/bị cắt/mơ hồ/lỗi.

---

## 2. Pipeline xử lý chuẩn cho `htmp-erp-agent-staging`

```text
Câu hỏi + lịch sử Open WebUI
  -> functions/htmp_erp_agent_pipe.py
  -> erp_ai/agent_runtime.py (vLLM qwen2.5-14b + read-only ERP PG adapter)
  -> context_hints.resolve_turn_context() + entities.py
  -> semantic_retriever.py (Hybrid RRF: BM25 + 3SERP metadata + grain_cues + Qdrant BAAI/bge-m3)
  -> agent.py (bounded tool-calling loop) + agent_backend.py
  -> semantic_normalizer.py + semantic_request.py (DSL validation + khóa vai trò thực thể + đủ chỉ tiêu)
  -> semantic_query.py / sql/erp-reports/ (SQL tham số hóa + allowlist + role_scope)
  -> semantic_executor.py (giới hạn hiển thị 50 dòng, tổng tập đủ, has_more)
  -> validator.py + presentation.py + rich_ui.py + export_files.py
```

---

## 3. Các tầng bảo vệ cốt lõi

### 3.1. Hợp đồng dữ liệu khai báo tập trung

- [`config/erp-semantic-model.json`](file:///home/admin/ai-stack/config/erp-semantic-model.json) định nghĩa **69 Fact**, **15 Entity** dùng chung và **225 trường trong `field_catalog`** (`request_aliases`, `grain_cues`, `dimensions`, `metrics`, `value_aliases`, `alternate_date_field`, `max_date_span_days`), được [`erp_ai/semantic_model.py`](file:///home/admin/ai-stack/erp_ai/semantic_model.py) biên dịch đồng bộ vào [`config/erp-agent.json`](file:///home/admin/ai-stack/config/erp-agent.json).
- Mở rộng nghiệp vụ mới ưu tiên thực hiện bằng khai báo metadata/hợp đồng dữ liệu hoặc báo cáo SQL tham số hóa (`config/erp-reports/` + `sql/erp-reports/`) sau khi đối chiếu màn 3SERP thật; không thêm `if/else` đặc thù theo tên dataset/report trong code Python.

### 3.2. Ngữ cảnh hội thoại, khóa vai trò và tính mơ hồ

- [`erp_ai/context_hints.py`](file:///home/admin/ai-stack/erp_ai/context_hints.py) (`resolve_turn_context()`): câu hỏi độc lập không mang mã thực thể mới hay hồi chỉ không tự kế thừa thực thể/ngày từ lượt trước; cụm `"tất cả ..."` tự động nới lỏng bộ lọc thực thể hẹp trước đó.
- [`erp_ai/semantic_request.py`](file:///home/admin/ai-stack/erp_ai/semantic_request.py): giữ nguyên ràng buộc tháng tường minh (`require_explicit_month`), trích vai trò thực thể tường minh trong câu (`explicit_code_filters`), và kiểm tra đủ cặp chỉ tiêu khi người dùng hỏi nhiều chỉ tiêu cùng lúc (`missing_turn_metrics`).
- [`erp_ai/agent_backend.py`](file:///home/admin/ai-stack/erp_ai/agent_backend.py): dò chéo bộ lọc rỗng luôn giữ nguyên toàn bộ bộ lọc còn lại (bao gồm nhóm `OR`), tôn trọng khóa vai trò thực thể tường minh, và trả gợi ý mơ hồ thay vì tự đổi cột định danh khi mã khớp nhiều loại.

### 3.3. Tính toàn vẹn DSL & SQL Guard

- [`erp_ai/semantic_normalizer.py`](file:///home/admin/ai-stack/erp_ai/semantic_normalizer.py): kiểm tra cấu trúc và giới hạn nhánh DSL (`AND` / `OR` `any` / `not`) **trước** chuẩn hóa; không tự biến đổi hoặc cắt bớt nhánh làm sai nghĩa điều kiện.
- [`erp_ai/semantic_query.py`](file:///home/admin/ai-stack/erp_ai/semantic_query.py): biên dịch SQL thuần parameterized từ allowlist, hỗ trợ JOIN 2–3 chiều an toàn (`query_semantic_join` với `extra_legs`, chống tổ hợp chiều `limit<=3`), giới hạn khoảng ngày cho bảng lớn (`max_date_span_days`) và áp bộ lọc quyền `role_scope`.
- Kết nối DB chỉ dùng tài khoản chỉ đọc, `TRANSACTION READ ONLY`, `statement_timeout` và rollback an toàn.

### 3.4. Chuẩn hóa trạng thái phản hồi

Backend và lớp trình bày ([`erp_ai/presentation.py`](file:///home/admin/ai-stack/erp_ai/presentation.py), [`erp_ai/validator.py`](file:///home/admin/ai-stack/erp_ai/validator.py)) tách biệt rõ các trạng thái:

| Trạng thái | Ý nghĩa |
| --- | --- |
| `complete` / `answered` | Tool semantic đã trả đủ tập theo yêu cầu và agent đã có căn cứ trả lời |
| `missing` | Chỉ tiêu trả NULL hoặc thiếu giá trị, giữ riêng với số 0 |
| `empty` | Truy vấn hợp lệ trả 0 dòng (hiển thị đúng bộ lọc đã áp, không tự bịa số liệu) |
| `partial` | Vượt ngưỡng hiển thị 50 dòng (`has_more=true`, `total_rows`) hoặc thiếu chỉ tiêu |
| `ambiguous` / `insufficient_evidence` | Câu hỏi hoặc mã thực thể khớp nhiều cách hiểu hợp lệ, cần hỏi lại |
| `dataset_forbidden` | Ngoài phạm vi quyền của `role_scope` |
| `db_error` | Lỗi/timeout DB — không bao giờ đánh tráo thành `empty` ("không có dữ liệu") |

---

### 3.5. Phạm vi bảng và file tải xuống

Mỗi bảng semantic trong chat, Word và PDF dùng tối đa 50 dòng xem trước. Với một bảng semantic đã xác minh, Excel mở rộng khi yêu cầu phù hợp và có grant đích danh. Trần thông thường là 200 dòng. Hợp đồng `warehouse_empty_locations` cho phép tối đa 5.000 dòng khi người dùng yêu cầu xuất đầy đủ. Truy vấn lại phải giữ cùng hợp đồng, danh tính, bộ lọc, số dòng và phần xem trước. Bản 08/12 đã khớp Excel 3.390 mã vị trí trống với SQL. [Bằng chứng](ERP_MES_COVERAGE.md)

## 4. Tiêu chuẩn kiểm thử hồi quy tối thiểu

Mọi thay đổi đối với lớp hiểu câu hỏi, DSL hoặc hợp đồng dữ liệu phải kiểm chứng đồng bộ:

1. Biến thể câu hỏi tiếng Việt cho cùng nghiệp vụ và cùng cấp dữ liệu (dòng xuất bán, lô, serial, danh mục, OEE...).
2. Mã vật tư/khách hàng/kho/máy/khuôn chứa chữ, số, dấu `-` và trường hợp 1 mã khớp nhiều vai trò.
3. Nhóm điều kiện `OR` (`any`), nhiều điều kiện trên cùng trường và từ chối nhóm rỗng/vượt giới hạn.
4. Hội thoại đa lượt: kế thừa đúng hồi chỉ, thay đổi thực thể/ngày, mở rộng `"tất cả ..."`, và cô lập hoàn toàn khi đổi sang câu độc lập không có mã mới.
5. Phân quyền `role_scope` (7 phòng ban), trạng thái `0` dòng, lỗi/timeout DB, dữ liệu bị cắt (`partial` > 50 dòng), và đối chiếu tập dòng `scoped_sql_reference` trên DB chỉ đọc.
