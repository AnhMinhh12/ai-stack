# Kiến trúc & Lộ trình Trợ lý ERP/MES AI (HTMP AI Stack)

> 29/12/2026 · [Đối chiếu ITG2 và 200 màn hình](evidence/ITG2-20261229/README.md). Phân biệt số LSX, số WO, SL NG và SL đăng ký lỗi. 13 báo cáo tra cứu đã có diễn giải từ dữ liệu xác minh qua `answer_summary`. Golden giả lập đạt 221/221. Kết quả live cũ dùng bộ 219 ca.

> **Cập nhật:** 15/12/2026
> **Nguyên tắc cốt lõi:** *AI linh hoạt ở ngôn ngữ, backend cứng ở nghiệp vụ, quyền và dữ liệu.*

---

## 1. Mục tiêu và ranh giới trách nhiệm

Hệ thống chatbot ERP/MES cho **Fast ERP 3S & MES HTMP** (`3SERP_HTMP_DATA`) vận hành theo mô hình **Semantic Query Engine** có hợp đồng dữ liệu xác định — **không** sinh SQL tự do và **không** nhồi nhánh `if/else` đặc thù theo tên dataset/report trong code Python.

- **LLM (`Qwen/Qwen4-35B-A3B-FP8`, served `qwen4-35b-a3b` trên vLLM):** hiểu câu hỏi tiếng Việt tự nhiên/đa lượt, chọn tool semantic hoặc báo cáo chuyên biệt đã cấp quyền, và tóm tắt dựa đúng trên kết quả đã xác minh.
- **Backend Python (`erp_ai/`) & cấu hình (`config/`):** sở hữu nguồn bảng/JOIN chuẩn, cột ngày nghiệp vụ, công thức chỉ tiêu, phân quyền `role_scope` (**7 role phòng ban** tại [`config/erp-grant-profiles.json`](../config/erp-grant-profiles.json)), adapter PostgreSQL chỉ đọc (`TRANSACTION READ ONLY`, `statement_timeout`), chuẩn hóa DSL `AND`/`OR`, phiên hội thoại trên Redis và xuất tệp XLSX/DOCX/PDF.

---

## 2. Pipeline xử lý hiện hành (`htmp-erp-agent-staging`)

```text
Câu hỏi + lịch sử Open WebUI
  -> functions/htmp_erp_agent_pipe.py (Pipe trực tiếp, title_generation cục bộ, export_delivery)
  -> erp_ai/agent_runtime.py (vLLM qwen4-35b-a3b + Redis SessionStateStore + read-only ERP PG)
  -> erp_ai/context_hints.py (resolve_turn_context, result_entities) + erp_ai/entities.py
  -> erp_ai/semantic_retriever.py (Hybrid RRF: BM25 + 3SERP metadata + Qdrant BAAI/bge-m3)
  -> erp_ai/agent.py + erp_ai/agent_backend.py (bounded tool-calling loop, ACL)
  -> erp_ai/semantic_normalizer.py + erp_ai/semantic_request.py (DSL AND/OR, tháng/kỳ, đa tiền tệ, ĐVT)
  -> erp_ai/semantic_query.py / sql/erp-reports/ (SQL tham số hóa + allowlist + role_scope)
  -> erp_ai/semantic_executor.py (xem trước tối đa 50 dòng, total_rows, has_more)
  -> erp_ai/validator.py + presentation.py + rich_ui.py + export_files.py
  -> erp_ai/observability.py (Langfuse v2 trace)
```

---

## 3. Các tầng bảo vệ cốt lõi

- **Hợp đồng dữ liệu khai báo tập trung:** [`config/erp-semantic-model.json`](../config/erp-semantic-model.json) định nghĩa **69 Fact + 15 Entity + 225 trường `field_catalog`**, biên dịch qua [`erp_ai/semantic_model.py`](../erp_ai/semantic_model.py) sang [`config/erp-agent.json`](../config/erp-agent.json) cùng **65 báo cáo tra cứu** (bao gồm 44 màn MES/QC trong phạm vi `IT.ERP`).
- **Ngữ cảnh hội thoại & Redis Session State:** [`erp_ai/session_store.py`](../erp_ai/session_store.py) lưu trạng thái phiên (`result_entities`, `top_rows`, TTL 2 giờ) vào Redis, khóa cô lập theo `(user_hash, chat_hash, grant_hash)` có fallback RAM; hỗ trợ hồi chỉ nhiều chứng từ (`op="in"` trên `document_key_filters`).
- **Tính toàn vẹn DSL & SQL Guard:** [`erp_ai/semantic_normalizer.py`](../erp_ai/semantic_normalizer.py) và [`erp_ai/semantic_query.py`](../erp_ai/semantic_query.py) kiểm tra DSL `AND`/`OR` (`any`), tự bơm `unit_dimension` chống cộng gộp lệch ĐVT, khóa `material_role` (`product` vs `component`), hỗ trợ JOIN 2–3 chiều (`query_semantic_join` + `extra_legs`), và giới hạn khoảng ngày (`max_date_span_days`).
- **Chuẩn hóa trạng thái phản hồi:** tách rõ `answered`, `partial` (vượt 50 dòng xem trước hoặc thiếu vế đối chiếu), `empty` (0 dòng — giữ riêng với lỗi và số 0), `missing` (NULL), `insufficient_evidence`, `forbidden`, `db_error` / `backend_error`.
- **Phạm vi bảng & xuất tệp:** bảng xem trước trong chat, Word và PDF tối đa 50 dòng (Word/PDF tự chọn trang ngang A4 từ 7 cột, A3 ngang từ 10 cột). Với 1 bảng semantic đã xác minh và có grant đích danh, Excel mở rộng tối đa 200 dòng (riêng `warehouse_empty_locations` tối đa 5.000 dòng). Tách biệt rõ giữa bảng tra cứu và bản in gốc 3SERP (Crystal Reports `.rpt` server-side).

---

## 4. Lộ trình mở rộng kiến trúc (A → D)

Khung mở rộng ưu tiên hoàn thiện độ đúng ERP/MES (**Track A**) trên cấu trúc module sẵn sàng cho hệ sinh thái đa kỹ năng (**Track D**):

```mermaid
flowchart TB
    UI["Open WebUI (Pipe trực tiếp, Rich UI, File Export)"]
    UI --> H["Agent Harness (agent.py, Budget, Delivery Verification)"]
    H --> M["Redis Session & Context Layer (session_store.py, context_hints.py)"]
    H --> G["Model Gateway (vLLM Qwen4-35B-A3B-FP8)"]
    H --> S["Skill Registry có ACL (skill_registry.py)"]
    S --> S1["Skill 1: ERP/MES Read-Only (69 Contracts + 65 Reports) — Đang chạy"]
    S --> S2["Skill 2: Internal Document RAG (Qdrant open-webui_knowledge + ACL) — Đang chạy"]
    S --> S3["Skill 3: Python / Excel Sandbox (cô lập, env rỗng, rlimit) — Đang chạy"]
    S --> S4["Skill 4: Web Search (Serper.dev + SearXNG fallback + nguồn xác minh) — Đang chạy"]
    S --> V["Verification & Presentation Engine"]
    V --> O["Observability & Eval (Langfuse v2 + Golden 219 + UI Baseline)"]
```

- **Giai đoạn 1 (Đã khóa nền 15/12):** chuẩn hóa Pipe, hồi chỉ nhiều chứng từ (`PR-01 → PR-02`), tách trạng thái `export_delivery`, nghiệm thu UI thật 6/6 tệp XLSX/DOCX/PDF, chốt ranh giới bản in gốc `.rpt`, dựng bộ 36 ca Baseline UI ([suite-v1-36.json](evidence/UI-BASELINE-V1/suite-v1-36.json)).
- **Giai đoạn 2 (Đã hoàn tất nối runtime 15/12):** hoàn thành `SessionStateStore` trên Redis, [`erp_ai/skill_registry.py`](../erp_ai/skill_registry.py) (`build_platform_skill_registry()`), Skill #2 [`erp_ai/doc_rag_skill.py`](../erp_ai/doc_rag_skill.py) (`search_internal_docs` nối trực tiếp kho 1.577 tài liệu `open-webui_knowledge` với ACL đọc từ `webui.db`) và Skill #3 [`erp_ai/python_sandbox_skill.py`](../erp_ai/python_sandbox_skill.py) (`run_python_analysis` cô lập AST + subprocess `env={}` + rlimit chạy trên bảng ERP đã xác minh). Cả 3 Skill đã kiểm chứng live trên `qwen4-35b-a3b`.
- **Giai đoạn 3 (Đã hoàn tất chuyển đổi 15/12):** benchmark A/B `Qwen2.5-14B` vs `Qwen4-35B-A3B-FP8` trên GB10, chuyển chính thức staging sang `Qwen4-35B-A3B-FP8` (`87/121 GiB` RAM, trống `34 GiB`), gỡ bỏ workaround cũ của 14B giúp đạt **27/36 (`75,0%`)**, `p50 = 12,16 s`, `p95 = 35,63 s`.
