# Lộ trình Kiến trúc AI Local HTMP: Từ Chuyên biệt ERP/MES (A) đến Hệ sinh thái Thống nhất (D)

> **Ngày lập:** 15/12/2026
> **Phạm vi:** `/home/admin/ai-stack` trên NVIDIA GB10
> **Nguyên tắc:** Ưu tiên hoàn thiện **A** (độ đúng và trải nghiệm ERP/MES trên UI thật), tổ chức module theo khung **D** để mở rộng không phải viết lại, học cách giao tiếp tự nhiên từ **B** và kỷ luật thực thi/kiểm chứng từ **C**.

---

## 1. Phân lớp kiến trúc mục tiêu (tận dụng nền tảng `erp_ai/` hiện có)

```mermaid
flowchart TB
    UI["Open WebUI (Pipe trực tiếp, Rich UI, File Export)"]
    UI --> H["Agent Harness dùng chung\n(Loop, Budget, Status, Retry, Delivery Verification)"]
    H --> M["Session & Context Layer\n(resolve_turn_context, result_entities, Long-term Memory sau)"]
    H --> G["Model Gateway\n(vLLM Qwen2.5-14B baseline -> A/B Qwen4 sau)"]
    H --> S["Skill / Tool Registry (có ACL theo role)"]
    S --> S1["Skill 1: ERP/MES Read-Only\n(69 Semantic Contracts + 65 Reports)"]
    S --> S2["Skill 2: Internal Document RAG\n(Qdrant + BGE-M3 + ACL)"]
    S --> S3["Skill 3: Python / Excel / PDF Sandbox\n(cô lập, không mạng)"]
    S --> S4["Skill 4: Web Search / MCP\n(bật theo whitelist & quyền)"]
    S --> V["Verification & Presentation Engine\n(Schema, Grounding, Row/Export Scope, Citation)"]
    V --> O["Observability & Eval\n(Langfuse Traces + Golden/UI Suites)"]
```

### Ánh xạ trực tiếp vào repo hiện hành
| Tầng mục tiêu | Thành phần đang có trong repo | Việc cần tách/chuẩn hóa để mở sang D |
| --- | --- | --- |
| **Agent Harness** | [`erp_ai/agent.py`](file:///home/admin/ai-stack/erp_ai/agent.py), [`functions/htmp_erp_agent_pipe.py`](file:///home/admin/ai-stack/functions/htmp_erp_agent_pipe.py) | Đã có budget vòng/tool/DB, `result_entities`, tách trạng thái truy vấn vs xuất file. Tách dần vòng lặp điều phối + kiểm chứng giao tài liệu khỏi logic đặc thù ERP. |
| **Session & Context** | [`erp_ai/context_hints.py`](file:///home/admin/ai-stack/erp_ai/context_hints.py), `_SESSION_STATE_CACHE` trong [`erp_ai/agent_runtime.py`](file:///home/admin/ai-stack/erp_ai/agent_runtime.py) | Hiện lưu in-memory theo `(user_id, chat_id)`. Khi mở rộng nhiều worker hoặc đa phiên, chuyển sang Redis (đã có trong Compose) kèm TTL và kiểm soát quyền `grant`. |
| **Skill 1 — ERP/MES** | `erp_ai/semantic_*`, `config/erp-agent.json`, `config/erp-semantic-model.json`, `sql/erp-reports/` | Giữ nguyên quy tắc: backend quyết định quyền, công thức và phạm vi; không đặt `if/else` theo tên dataset trong code Python. |
| **Verification** | [`erp_ai/semantic_request.py`](file:///home/admin/ai-stack/erp_ai/semantic_request.py), [`erp_ai/validator.py`](file:///home/admin/ai-stack/erp_ai/validator.py), [`erp_ai/presentation.py`](file:///home/admin/ai-stack/erp_ai/presentation.py) | Mở rộng cơ chế kiểm chứng đầu ra theo loại yêu cầu (danh sách, chi tiết, tổng hợp, file bảng, bản in gốc). |
| **Observability & Eval** | [`erp_ai/observability.py`](file:///home/admin/ai-stack/erp_ai/observability.py) (Langfuse v2), [`scripts/eval_erp_golden.py`](file:///home/admin/ai-stack/scripts/eval_erp_golden.py) | Dùng Langfuse thu thập độ trễ/lỗi thật, mở rộng bộ chấm UI độc lập trước khi đổi model. |

---

## 2. Lộ trình thực thi 3 giai đoạn

### Giai đoạn 1 — Khóa chắc Track A (đang thực hiện)
- **Đã xong (15/12):** chuẩn hóa `limit` tự đoán nhỏ (`e1b04a7`), tách bảng nhân viên trung gian khỏi kết quả cuối, sửa vỡ chữ Word/PDF bảng rộng, sửa hồi chỉ nhiều khóa chứng từ + `op="in"` (`PR-02` live 1 vòng `12,0 s`), tách trạng thái truy vấn vs xuất file trên Pipe (`export_delivery`).
- **Còn mở để đóng Giai đoạn 1:**
  1. Nghiệm thu trên trình duyệt Open WebUI thật (tải file, hồi chỉ nhiều lượt, phân quyền tài khoản phòng ban).
  2. Chốt cơ chế/trạng thái **bản in gốc 3SERP** (có API/mẫu in chỉ đọc hay chỉ xuất bảng tra cứu).
  3. Xử lý các điểm lệch nghiệp vụ đã ghi nhận (SL đóng/còn lại SO, công thức OEE giữa `mes_oee_daily` và màn MES, ổn định 13 ca MES ngày đang chạy bằng kỳ đã chốt).
  4. Dựng mốc baseline UI (bắt đầu từ 30–50 ca cốt lõi có đáp án SQL độc lập, mở rộng dần lên 200 ca theo [HANDOFF_ERP_MES_20261215.md](file:///home/admin/ai-stack/docs/HANDOFF_ERP_MES_20261215.md)).

### Giai đoạn 2 — Mở khung Hệ sinh thái D (không phá vỡ ERP)
- Chuyển `session_state` từ RAM tiến trình sang **Redis** (đã chạy sẵn trong stack), giữ nguyên khóa theo `(user_id, chat_id, grant_hash)`.
- Chuẩn hóa giao diện **Skill Registry** (`name`, `acl_check`, `retrieve`, `execute`, `verify`, `present`) để ERP/MES là Skill đầu tiên; sau đó bổ sung từng Skill độc lập:
  1. **Document RAG có ACL** (tài liệu quy trình nội bộ, ISO, hướng dẫn ERP).
  2. **Python/Excel Analysis Sandbox** (container cô lập không mạng, đọc bảng đã xác minh để tính toán/vẽ biểu đồ nâng cao khi có yêu cầu).
  3. **MCP / Web Search có kiểm soát** (chỉ mở khi có whitelist domain và phân tách rõ nguồn ngoài vs số liệu ERP).

### Giai đoạn 3 — Benchmark đối chứng Model trên GB10 (Qwen2.5-14B vs Qwen4-35B-A3B)
- **Điều kiện tiên quyết:** Chỉ chạy sau khi có mốc baseline cố định từ Giai đoạn 1; **không thay model đang chạy staging** trong quá trình đo.
- **Thứ tự thử nghiệm:**
  1. `Qwen2.5-14B-Instruct` (mốc hiện tại trên vLLM).
  2. `Qwen4-35B-A3B` nguyên bản (đo năng lực nền).
  3. `Qwen4-35B-A3B GSQ-RCO IQ3_XXS` (đo tổng bộ nhớ hợp nhất thực tế trên GB10 gồm cả bảng n-gram BF16 `40,96 GB` + KV cache + dịch vụ nền).
  4. `Qwen4-35B-A3B Uncensored` (chỉ đánh giá khác biệt hành vi, không mặc định dùng cho ERP).
- **Tiêu chí so sánh bắt buộc:**
  - Tỷ lệ đúng trên cùng bộ ca Golden + Holdout + UI (không bịa số, không sai filter/enum).
  - Độ tuân thủ JSON Schema và gọi tool tiếng Việt nhiều bước.
  - Tổng RAM thực tế trên GB10, độ trễ `p50`/`p95` ở 1 luồng và 3–5 luồng đồng thời.
