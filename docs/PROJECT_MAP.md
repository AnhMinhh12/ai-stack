# BẢN ĐỒ CẤU TRÚC DỰ ÁN (PROJECT CODEBASE MAP)

> **Dành cho:** Thành viên mới tham gia dự án, kỹ sư bảo trì và lập trình viên AI.
> **Cập nhật:** 08/12/2026 (Semantic Layer 69 hợp đồng Fact + 15 Entity + 225 trường, 20 báo cáo tra cứu, 7 role RBAC phòng ban, hybrid Qdrant `BAAI/bge-m3` và bộ kiểm thử chuẩn hóa).
> **Vị trí file:** [`docs/PROJECT_MAP.md`](file:///home/admin/ai-stack/docs/PROJECT_MAP.md)

---

## 1. THƯ MỤC GỐC (ROOT DIRECTORY)

| Tên File / Thư mục | Chức năng & Nội dung chính |
| :--- | :--- |
| [`README.md`](file:///home/admin/ai-stack/README.md) | **Cổng thông tin tổng quan:** Bối cảnh, kiến trúc 8 service Docker + luồng ERP/MES + GPT trên NVIDIA GB10, rủi ro và lộ trình production. |
| [`AGENTS.md`](file:///home/admin/ai-stack/AGENTS.md) | **Hướng dẫn cộng tác cho agent/kỹ sư:** Điểm vào chính, lệnh kiểm thử, ranh giới ERP vs GPT, quy tắc an toàn và đối soát. |
| [`RUNBOOK.md`](file:///home/admin/ai-stack/RUNBOOK.md) | **Sổ tay vận hành:** Bật/tắt container, xử lý sự cố, sao lưu và kiểm tra production gate. |
| [`docker-compose.yml`](file:///home/admin/ai-stack/docker-compose.yml) | **Topology chính:** Nginx, Open WebUI, vLLM (`Qwen2.5-14B-Instruct` FP8), Tika, Qdrant, Redis, Langfuse, PostgreSQL Langfuse và OCI registry nội bộ. |
| [`docker-compose.dev.yml`](file:///home/admin/ai-stack/docker-compose.dev.yml) | Chế độ phát triển live-reload cho frontend Open WebUI. |
| [`Dockerfile.openwebui-speed-runtime`](file:///home/admin/ai-stack/Dockerfile.openwebui-speed-runtime) | Dockerfile build image Open WebUI tùy biến. |

---

## 2. THƯ MỤC TÀI LIỆU (`docs/`)

| Tên File / Thư mục | Chức năng & Nội dung chính |
| :--- | :--- |
| [`docs/ERP_MES_COVERAGE.md`](ERP_MES_COVERAGE.md) | Ma trận độ phủ ERP/MES, gồm 69 hợp đồng semantic, 20 báo cáo, 7 vai trò phòng ban, kiểm kê và đối soát trên 3SERP chính đến ngày 08/12/2026. |
| [`docs/ERP_CHANGE_CHECKLIST.md`](file:///home/admin/ai-stack/docs/ERP_CHANGE_CHECKLIST.md) | **Checklist thay đổi nghiệp vụ ERP:** Quy trình đối chiếu 3SERP, đồng bộ `erp-semantic-model.json` / Qdrant, chạy unit test, `--dry-run`, PostgreSQL test và restart `open-webui`. |
| [`docs/erp.md`](file:///home/admin/ai-stack/docs/erp.md) | **Nguyên tắc kiến trúc truy vấn ERP:** Hợp đồng semantic xác định, guard PostgreSQL chỉ đọc, ràng buộc DSL và tiêu chuẩn regression test. |
| [`docs/PLAN.md`](file:///home/admin/ai-stack/docs/PLAN.md) | Trạng thái gate hạ tầng (`Bước 0–9`) và nhật ký các mốc phát triển kiến trúc ERP/MES. |
| [`docs/ERP-COMPLETE-MAPPING-66-TABLES.md`](file:///home/admin/ai-stack/docs/ERP-COMPLETE-MAPPING-66-TABLES.md) | **Từ điển ánh xạ bảng ERP/MES:** Chi tiết các bảng gốc (`ph64`, `ct64`, `ph81`, `ct81`, `ph91`, `ph94`, `ct00`...), khóa nối và ý nghĩa nghiệp vụ. |
| [`docs/TONG_QUAN_KHAO_SAT_ERP_MES_VA_HUONG_CHATBOT.md`](file:///home/admin/ai-stack/docs/TONG_QUAN_KHAO_SAT_ERP_MES_VA_HUONG_CHATBOT.md) | Khảo sát màn hình 3SERP/MES, đối chiếu số liệu tồn kho và cơ chế phân quyền `sys_getrolerecord`. |
| [`docs/DANH_SACH_CAU_HOI_TEST_ERP_VA_BAO_CAO.md`](file:///home/admin/ai-stack/docs/DANH_SACH_CAU_HOI_TEST_ERP_VA_BAO_CAO.md) | Bộ câu hỏi kiểm thử nghiệp vụ tham chiếu theo 8 phân hệ doanh nghiệp. |
| [`docs/THONG_SO_CAU_HINH_SERVER.md`](file:///home/admin/ai-stack/docs/THONG_SO_CAU_HINH_SERVER.md) | Thông số phần cứng NVIDIA GB10, cấu hình dịch vụ Docker và thông số vận hành cơ bản. |
| [`docs/freecad-mcp-local.md`](file:///home/admin/ai-stack/docs/freecad-mcp-local.md) | Ghi chú tích hợp FreeCAD MCP bridge chạy ngoài repo qua Tailscale. |
| [`docs/knowledge/`](file:///home/admin/ai-stack/docs/knowledge) | Tài liệu nghiệp vụ có metadata nguồn phục vụ tra cứu tri thức nội bộ. |
| [`docs/evidence/`](file:///home/admin/ai-stack/docs/evidence) | Bằng chứng kiểm thử theo ngày, bản đồ màn hình test và [kiểm kê menu 3SERP chính](evidence/ERP-PRIMARY-MENU-AUDIT/README.md). |

---

## 3. MÃ NGUỒN LÕI ERP AI (`erp_ai/`)

| Tên File | Chức năng & Nội dung chính |
| :--- | :--- |
| [`erp_ai/agent_runtime.py`](file:///home/admin/ai-stack/erp_ai/agent_runtime.py) | Nối `QwenClient` (`vLLM`), cấu hình `erp-agent.json`, quyền `role_scope` / `erp_user_id`, adapter PostgreSQL chỉ đọc và truy vấn mở rộng Excel có kiểm tra phạm vi. |
| [`erp_ai/agent.py`](file:///home/admin/ai-stack/erp_ai/agent.py) | Vòng điều phối bounded tool-calling (`run_agent`, `parse_final`, `finish`, `Limits`), chặn lặp, kiểm tra đủ chỉ tiêu theo lượt hỏi và tách bạch trạng thái `empty` / `partial` / `ambiguous` / `insufficient_evidence`. |
| [`erp_ai/agent_backend.py`](file:///home/admin/ai-stack/erp_ai/agent_backend.py) | Thực thi tool/semantic query/join/report tham số hóa, lọc phạm vi `model_specs` theo quyền, dò chéo giá trị bộ lọc có tôn trọng khóa vai trò thực thể + nhóm `OR` và báo mơ hồ khi khớp nhiều loại mã. |
| [`erp_ai/semantic_model.py`](file:///home/admin/ai-stack/erp_ai/semantic_model.py) | Trình biên dịch hợp đồng semantic từ 69 Fact + 15 Entity dùng chung + 225 `field_catalog` trong `erp-semantic-model.json` sang `erp-agent.json` (`sync_model_to_agent_config`). |
| [`erp_ai/semantic_catalog.py`](file:///home/admin/ai-stack/erp_ai/semantic_catalog.py) | Xây dựng & làm giàu catalog từ metadata lưới/báo cáo 3SERP (`erp_metadata_dictionary.json`), khóa join 2–3 chiều và gợi ý tìm kiếm dataset. |
| [`erp_ai/semantic_retriever.py`](file:///home/admin/ai-stack/erp_ai/semantic_retriever.py) | Truy hồi hybrid RRF (`BM25` + metadata 3SERP + `grain_cues` + tách vế câu hỏi + vector `BAAI/bge-m3` qua Qdrant `htmp_erp_semantic_catalog`) chọn top-6 dataset kèm `search_semantic_datasets`. |
| [`erp_ai/semantic_normalizer.py`](file:///home/admin/ai-stack/erp_ai/semantic_normalizer.py) | Kiểm tra cấu trúc DSL & giới hạn nhánh trước chuẩn hóa (`AND`, `OR`/`any`, `not`, chống làm biến đổi nghĩa điều kiện) và chuẩn hóa alias theo metadata hợp đồng. |
| [`erp_ai/semantic_request.py`](file:///home/admin/ai-stack/erp_ai/semantic_request.py) | Kiểm tra hợp đồng yêu cầu ngữ nghĩa: ràng buộc kỳ tháng tường minh (`require_explicit_month`), khóa vai trò mã thực thể (`explicit_code_filters`) và kiểm đủ cặp chỉ tiêu hỏi (`requested_turn_metrics`/`missing_turn_metrics`). |
| [`erp_ai/semantic_query.py`](file:///home/admin/ai-stack/erp_ai/semantic_query.py) | Trình biên dịch SQL tham số hóa an toàn (`compile_query`, `compile_filter_clauses`), JOIN 2–3 chiều (`query_semantic_join` + `extra_legs`), chống tổ hợp chiều sai (`limit<=3`) và giới hạn khoảng ngày `max_date_span_days`. |
| [`erp_ai/semantic_executor.py`](file:///home/admin/ai-stack/erp_ai/semantic_executor.py) | Thực thi truy vấn semantic giới hạn 50 dòng hiển thị, tính tổng trên tập đủ, phát hiện cắt dòng (`has_more`, `total_rows`) và tách biệt trạng thái `empty` / `missing` / `partial`. |
| [`erp_ai/context_hints.py`](file:///home/admin/ai-stack/erp_ai/context_hints.py) | Phân giải ngữ cảnh hội thoại hợp nhất `resolve_turn_context()` (cô lập chủ đề cũ cho câu hỏi độc lập không mang mã/hồi chỉ mới, xử lý `"tất cả ..."`), trích ngày ISO, tháng và thực thể. |
| [`erp_ai/presentation.py`](file:///home/admin/ai-stack/erp_ai/presentation.py) & [`rich_ui.py`](file:///home/admin/ai-stack/erp_ai/rich_ui.py) | Tạo block tóm tắt/bảng/biểu đồ xác định từ kết quả DB, dựng Rich UI HTML embed (`Chart.js`) và Markdown fallback. |
| [`erp_ai/export_files.py`](file:///home/admin/ai-stack/erp_ai/export_files.py) & [`system_dictionary.py`](file:///home/admin/ai-stack/erp_ai/system_dictionary.py) | Xuất file CSV/XLSX tải về từ Rich UI và ánh xạ nhãn cột/trạng thái ERP tiếng Việt. |
| [`erp_ai/entities.py`](file:///home/admin/ai-stack/erp_ai/entities.py), [`validator.py`](file:///home/admin/ai-stack/erp_ai/validator.py), [`identity.py`](file:///home/admin/ai-stack/erp_ai/identity.py), [`incident_log.py`](file:///home/admin/ai-stack/erp_ai/incident_log.py) | Trích xuất thực thể (bao gồm mã máy `ma_may`), kiểm tra toàn vẹn kết quả, ánh xạ danh tính và ghi nhận sự cố UI (`/erp-incidents`). |

---

## 4. PLUGIN & HÀM OPEN WEBUI (`functions/`)

| Tên File | Chức năng & Nội dung chính |
| :--- | :--- |
| [`functions/htmp_erp_agent_pipe.py`](file:///home/admin/ai-stack/functions/htmp_erp_agent_pipe.py) | **Điểm vào duy nhất của `htmp-erp-agent-staging`:** Pipe trực tiếp gọi `erp_ai.agent_runtime.answer`, phát Rich UI `embeds` và trả tóm tắt xác định không qua LLM bọc ngoài. |

---

## 5. CẤU HÌNH, SQL, BẢN VÁ & KIỂM THỬ

- **`config/`**:
  - [`erp-semantic-model.json`](file:///home/admin/ai-stack/config/erp-semantic-model.json): mô hình chuẩn **69 Fact + 15 Entity dùng chung + 225 `field_catalog`**.
  - [`erp-agent.json`](file:///home/admin/ai-stack/config/erp-agent.json): hợp đồng runtime biên dịch từ semantic model (**69 `semantic_contracts`** + **20 `reports`**).
  - [`erp_metadata_dictionary.json`](file:///home/admin/ai-stack/config/erp_metadata_dictionary.json): từ điển metadata lưới/báo cáo 3SERP đồng bộ cho retrieval.
  - [`erp-grant-profiles.json`](file:///home/admin/ai-stack/config/erp-grant-profiles.json): **7 role phân quyền phòng ban** (`sales`, `purchase`, `warehouse`, `planning`, `production_mes`, `qc_mold`, `finance`).
  - [`htmp-erp-agent-profile.json`](file:///home/admin/ai-stack/config/htmp-erp-agent-profile.json) & [`model-picker-policy.json`](file:///home/admin/ai-stack/config/model-picker-policy.json): cấu hình pipe & chính sách model (`htmp-erp-agent-staging`, `gpt-5.6-luna`).
  - `erp-reports/`: **18** file manifest cho các báo cáo tra cứu SQL tham số hóa.
- **`sql/erp-reports/`**: **20** truy vấn SQL tham số hóa phục vụ **20** báo cáo tra cứu (bao gồm `agent-lot-trace.sql` và `agent-label-serial-trace.sql`).
- **`backend-patches/` & `ui-patches/`**: Mount đè vào container `open-webui` để tách luồng GPT (`openai.py`, `images.py`), vá router/middleware (`middleware.py`, `models.py`) và tùy biến Rich UI (`custom.css`, `chart.umd.min.js`, JS bundle).
- **`scripts/`**:
  - [`eval_erp_golden.py`](file:///home/admin/ai-stack/scripts/eval_erp_golden.py): bộ đánh giá **174 ca** (`--dry-run` / `--live` / `--coverage`) phủ 69 dataset, 20 báo cáo và 7 hồ sơ role, gồm các ca `scoped_sql_reference` đối soát tập dòng trên DB thật.
  - [`sync_semantic_qdrant.py`](file:///home/admin/ai-stack/scripts/sync_semantic_qdrant.py): lập chỉ mục 69 hợp đồng (`dim=1024`, `BAAI/bge-m3`) vào Qdrant `htmp_erp_semantic_catalog`.
  - [`generate_erp_grants.py`](file:///home/admin/ai-stack/scripts/generate_erp_grants.py): kiểm tra/biên dịch 7 role phân quyền phòng ban.
  - [`openwebui_bootstrap_runtime.py`](file:///home/admin/ai-stack/scripts/openwebui_bootstrap_runtime.py): đồng bộ & kiểm tra (`--check`) Pipe + profile trong `webui.db`.
  - [`test_erp_agent_postgres.sh`](file:///home/admin/ai-stack/scripts/test_erp_agent_postgres.sh), `backup.sh`, `restore.sh`, `resource_status.sh`.
- **`tests/`**: **8** bộ kiểm thử ERP & UI (`test_erp_agent.py`, `test_erp_semantic_query.py`, `test_erp_semantic_retrieval.py`, `test_erp_export.py`, `test_erp_incident_changes.py`, `test_erp_golden_pipeline.py`, `test_openwebui_speed_selector_patch.py`, `test_erp_canonical_architecture.py`) + fixture PostgreSQL cô lập `erp_agent_postgres_fixture.py`.
