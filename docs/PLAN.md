# Kế hoạch & Trạng thái Triển khai Local AI Stack / Chatbot ERP-MES

> **Cập nhật:** 30/11/2026
> **Căn cứ:** [`README.md`](file:///home/admin/ai-stack/README.md), [`RUNBOOK.md`](file:///home/admin/ai-stack/RUNBOOK.md), [`AGENTS.md`](file:///home/admin/ai-stack/AGENTS.md), [`docs/ERP_MES_COVERAGE.md`](file:///home/admin/ai-stack/docs/ERP_MES_COVERAGE.md)
> **Trạng thái hiện tại:** Lab/pilot đang hoạt động (`htmp-erp-agent-staging` + `gpt-5.6-luna`); chưa mở rollout toàn công ty khi các P0 hạ tầng còn `blocked`.

---

## 1. Trạng thái hạ tầng và Production Gate (`Bước 0–9`)

Chi tiết vận hành, backlog P0/P1 và tiêu chí nghiệm thu nằm tại [`RUNBOOK.md`](file:///home/admin/ai-stack/RUNBOOK.md). Tổng hợp hiện trạng:

- **Đã triển khai kỹ thuật nền:**
  - Tách network Compose (`frontend`, `inference`, `ingestion`, `data`, `observability`); chỉ Nginx mở cổng `80/443`.
  - Bật xác thực API nội bộ cho `vLLM` và `Qdrant`, tắt egress Hugging Face mặc định (`HF_HUB_OFFLINE=1` trên vLLM), chuẩn hóa backup mã hóa GPG (`scripts/backup.sh` / `scripts/restore.sh` / `scripts/clean_room_verify.sh`).
  - Với ERP/MES: kết nối DB dùng tài khoản chỉ đọc (`TRANSACTION READ ONLY`, `statement_timeout`), định danh **7 role phòng ban** trong [`config/erp-grant-profiles.json`](file:///home/admin/ai-stack/config/erp-grant-profiles.json) và Pipe trực tiếp [`functions/htmp_erp_agent_pipe.py`](file:///home/admin/ai-stack/functions/htmp_erp_agent_pipe.py) không dùng LLM bọc ngoài.
- **Các gate còn `blocked` trước khi rollout rộng:**
  - **Bước 0–1 (Owner & Supply chain):** chưa ký owner/SLO/RPO/RTO chính thức, chưa hoàn tất SBOM/CVE scan và release manifest cho image Open WebUI tùy biến.
  - **Bước 2 (Secret & Network):** chưa đưa secret ra khỏi `.env` sang secret manager; cần hoàn tất kiểm thử LAN/VPN firewall và lịch xoay khóa định kỳ.
  - **Bước 3 (IAM & RAG ACL):** chưa nối IdP OIDC/SAML + MFA và bài test phân quyền RAG end-to-end qua Open WebUI.
  - **Bước 4–6 (Observability, DR & Capacity):** Langfuse đã chạy nhưng chưa nối trace OTel/SDK end-to-end; chưa có bản backup off-host bất biến + biên bản diễn tập clean-room restore đạt RPO/RTO; chưa chạy benchmark/soak GPU đủ tải sau nâng cấp.
  - **Bước 7–9 (Pilot & Rollout):** chỉ mở rộng từng đợt khi toàn bộ P0 trên được ký duyệt.

Thứ tự đóng gate:

```text
Owner + baseline -> release pinning + secret/network hardening -> IAM + RAG ACL
  -> observability -> backup/restore DR -> benchmark + soak -> pilot -> rollout theo wave
```

---

## 2. Mốc kiến trúc Chatbot ERP/MES hiện hành

> Các nhánh cũ (`htmp-nhanh`, `htmp-ky`, `HTMP Speed`, `htmp_postgres_query.py`, `procedure_catalog.py`, `generic_procedure_executor.py`, `query_htmp_erp` và bộ sinh SQL tự do) đã được gỡ bỏ hoàn toàn và không còn nằm trong runtime.

1. **2026-11-25 — Chuyển `htmp-erp-agent-staging` sang Pipe trực tiếp & dọn nhánh cũ**
   - Thay bộ bọc LLM ngoài và nhánh `htmp-nhanh` / SQL planner tự do bằng Pipe trực tiếp [`functions/htmp_erp_agent_pipe.py`](file:///home/admin/ai-stack/functions/htmp_erp_agent_pipe.py) gọi [`erp_ai/agent_runtime.py`](file:///home/admin/ai-stack/erp_ai/agent_runtime.py), phát Rich UI `embeds` và trả tóm tắt xác định.
   - Đồng bộ runtime qua [`scripts/openwebui_bootstrap_runtime.py`](file:///home/admin/ai-stack/scripts/openwebui_bootstrap_runtime.py) (`htmp_erp_agent_pipe` + `htmp-erp-agent-staging`), xóa fallback mật khẩu cứng trong script cấu hình/runtime.

2. **2026-11-26 — Phủ kín 34/34 chứng từ có dữ liệu (`62` Semantic Contracts + `20` Báo cáo)**
   - Rà soát 202 bảng có dữ liệu trên `3SERP_HTMP_DATA` (`397` bảng rỗng), map nốt `5` chứng từ `sys_dmct` có dữ liệu (`YCN`, `PXC`, `RQ2`, `PD2`, `QLT`), nâng lên **62** semantic contract và **20** báo cáo.
   - Bổ sung `max_date_span_days` cho bảng log kích thước lớn (`intemeerolog` >94M dòng) và chuyển các bảng thiếu index ngày (`data_intem`, `ctlo`...) sang báo cáo tra cứu theo khóa chính/index (`agent-lot-trace.sql`, `agent-label-serial-trace.sql`).

3. **2026-11-27 — Chuẩn hóa Entity-Fact Model (`66` Fact), Qdrant `BAAI/bge-m3` & `7` Role RBAC**
   - Chuyển nguồn sự thật sang [`config/erp-semantic-model.json`](file:///home/admin/ai-stack/config/erp-semantic-model.json) gồm **66 Fact + 15 Entity dùng chung + 224 `field_catalog`** (bổ sung 4 danh mục vận hành `#63 material_master`, `#64 warehouse_master`, `#65 machine_master`, `#66 mes_defect_and_reason_catalog`), biên dịch qua [`erp_ai/semantic_model.py`](file:///home/admin/ai-stack/erp_ai/semantic_model.py) sang [`config/erp-agent.json`](file:///home/admin/ai-stack/config/erp-agent.json).
   - Triển khai hybrid RRF retrieval (`BM25` + metadata 3SERP + tách vế + vector `BAAI/bge-m3` qua Qdrant `htmp_erp_semantic_catalog` via [`scripts/sync_semantic_qdrant.py`](file:///home/admin/ai-stack/scripts/sync_semantic_qdrant.py)), JOIN an toàn 2–3 chiều (`query_semantic_join` + `extra_legs`), nhận diện mã máy `ma_may` trong [`erp_ai/entities.py`](file:///home/admin/ai-stack/erp_ai/entities.py), phân giải ngữ cảnh `resolve_turn_context()` và bộ **7 role phòng ban** tại [`config/erp-grant-profiles.json`](file:///home/admin/ai-stack/config/erp-grant-profiles.json).

4. **2026-11-30 — Siết DSL, khóa vai trò thực thể, cô lập ngữ cảnh & mở rộng Eval 127 ca**
   - **DSL & Đối soát (`semantic_normalizer.py`, `semantic_query.py`):** tách kiểm tra cấu trúc/giới hạn trước chuẩn hóa để không làm mất `any: []` hay đổi nghĩa `OR` lồng nhau; chia sẻ helper `compile_filter_clauses()` giữa truy vấn chính và subplan; nâng cấp chấm holdout đối soát tập dòng theo quyền `scoped_sql_reference`.
   - **Khóa vai trò thực thể & Probe theo ngữ cảnh đầy đủ (`semantic_request.py`, `agent_backend.py`, `agent.py`):** thêm `request_aliases` vào `field_catalog`, khóa vai trò mã thực thể tường minh (`explicit_code_filters`), giữ toàn bộ bộ lọc còn lại (bao gồm nhóm `OR`) khi dò chéo giá trị rỗng và báo mơ hồ để hỏi lại khi khớp nhiều loại mã.
   - **Cô lập ngữ cảnh, xếp hạng cấp dữ liệu & đủ chỉ tiêu (`context_hints.py`, `semantic_retriever.py`, `semantic_request.py`):** cô lập câu hỏi độc lập không có mã thực thể mới khỏi ngày/thực thể lượt trước, nới lỏng bộ lọc hẹp với `"tất cả ..."`, bổ sung `grain_cues` trên Fact `specialized` và kiểm tra đủ cặp chỉ tiêu nhiều vế (`missing_turn_metrics`).
   - **Kiểm thử & Tài liệu:** mở rộng [`scripts/eval_erp_golden.py`](file:///home/admin/ai-stack/scripts/eval_erp_golden.py) từ 70 lên **127 ca** (`17` golden + `64` random + `32` holdout + `14` role RBAC; phủ `66/66` dataset, `20/20` báo cáo, `7/7` role, `23` ca `scoped_sql_reference`), sync lại Qdrant `66` contract, restart `open-webui` và chạy `--suite all --live` qua `vLLM` + ERP DB chỉ đọc đạt **115/127 (`90.6%`)** (`17/17` golden, `14/14` role RBAC, `60/64` random, `24/32` holdout; `16/23` `scoped_sql_reference` đạt); rà soát dọn các mục lỗi thời trong toàn bộ `docs/` + `.agents/skills/`.

---

## 3. Việc còn mở tiếp theo

1. Xử lý các ca trượt từ đợt `--suite all --live` (`12/127`): 2 ca timeout (`rand_warehouse_transfer_oct2026`, `rand_ct70bsp_oct2026`), 2 ca `no_progress` trên báo cáo cũ (`rand_legacy_report_forecast_po`, `rand_legacy_report_mold_profile`), 1 ca `holdout_q2_abs014b_price_and_po` thiếu `purchase_order_lines`, các ca `scoped_sql_reference` lệch dòng/cắt 50 dòng (`holdout_scoped_purchase_receipt_lines`, `holdout_scoped_production_forecast_demand`, `holdout_scoped_mes_downtime_lines`, `holdout_scoped_mes_ng_defects`, `holdout_sales_delivery_qm4_6017`, `holdout_scoped_inventory_movements`) và 1 `ProgrammingError` ở câu SQL tham chiếu `holdout_scoped_mes_defect_catalog`.
2. Đối chiếu trực tiếp trên giao diện trình duyệt 3SERP (`"validation": "pending_ui_validation"`) và trên UI Open WebUI cho 7 vai trò người dùng khi có phiên tunnel UI.
3. Xem xét cơ chế xuất/lấy đủ danh sách vượt giới hạn 50 dòng khi người dùng yêu cầu toàn bộ danh sách lớn (hiện giữ trần 50 dòng hiển thị + báo `partial` + `total_rows` + nút export).
4. Đóng các gate hạ tầng P0 còn mở trong [`RUNBOOK.md`](file:///home/admin/ai-stack/RUNBOOK.md) trước khi rollout ngoài phạm vi pilot.
