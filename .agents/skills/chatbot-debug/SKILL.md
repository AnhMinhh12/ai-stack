---
name: chatbot-debug
description: "Truy vết lỗi chatbot HTMP khi trả sai, gọi sai tool, mất ngữ cảnh, truy vấn lỗi hoặc hiển thị thiếu kết quả ERP/MES."
---

# Chẩn đoán chatbot HTMP

Mọi đường dẫn tính từ gốc repo.

1. Ghi câu hỏi và lượt trước cần thiết bằng dữ liệu đã ẩn, profile (`htmp-erp-agent-staging` hoặc GPT), phạm vi quyền người dùng (`role_scope`), kết quả mong đợi và hiện tượng. Khi được phép xem runtime, đối chiếu model thực tế và pipe/profile trong `webui.db` qua `scripts/openwebui_bootstrap_runtime.py --check` với checkout (`functions/htmp_erp_agent_pipe.py`, `config/htmp-erp-agent-profile.json`, `config/model-picker-policy.json`).
2. Với luồng ERP/MES hiện hành (`htmp-erp-agent-staging`), lần từ `functions/htmp_erp_agent_pipe.py` -> `erp_ai/agent_runtime.py` -> `erp_ai/agent.py` -> `erp_ai/agent_backend.py`. Kiểm tra phân giải ngữ cảnh & thực thể trong `erp_ai/context_hints.py` và `erp_ai/entities.py`; truy hồi hybrid BM25 + BGE-M3 Qdrant trong `erp_ai/semantic_retriever.py` và `erp_ai/semantic_catalog.py`; chuẩn hóa, ràng buộc vai trò & biên dịch SQL trong `erp_ai/semantic_normalizer.py`, `erp_ai/semantic_request.py`, `erp_ai/semantic_query.py`, `erp_ai/semantic_executor.py`; với báo cáo tra cứu (20 report), đối chiếu `config/erp-agent.json`, `config/erp-reports/` và `sql/erp-reports/`. Với vấn đề GPT (`gpt-5.6-luna`), xem `backend-patches/openai.py` và `backend-patches/images.py`, giữ phạm vi sửa tách khỏi ERP.
3. Xác định điểm sai đầu tiên theo chuỗi: câu hỏi/lịch sử -> `resolve_turn_context()` -> `retrieve()` -> JSON tool-call từ vLLM -> chuẩn hóa/kiểm tra `semantic_request` & DSL -> SQL tham số hóa hoặc báo cáo & `role_scope` -> kết quả DB (`empty` / `partial` / `ambiguous` / `error`) -> `erp_ai/presentation.py`, `erp_ai/validator.py`, `erp_ai/rich_ui.py`, `erp_ai/export_files.py`. Ghi rõ nếu nhánh thực tế bị cắt dòng, khóa vai trò thực thể, thiếu chỉ tiêu hoặc vấp lỗi quyền.
4. Khi người dùng đã mở 3SERP, kiểm tra tab đăng nhập và tunnel CDP hiện có. Xác nhận môi trường chính/test và bộ lọc. Với báo cáo nạp chậm, theo dõi phản hồi dữ liệu và tổng số sau khi lưới nạp xong. Lưới 0 dòng khi đang tải chưa xác nhận kết quả rỗng.
4a. Trước khi sửa, xác định nhóm yêu cầu cùng nguyên nhân và cơ chế đang xử lý chúng. Rà nơi tái sử dụng cơ chế và chọn tầng sửa theo mục [Chống chắp vá](docs/ERP_CHANGE_CHECKLIST.md#chống-chắp-vá). Nếu mới xác minh một nghiệp vụ, giữ kết luận trong phạm vi đó.
5. Ưu tiên tái hiện bằng fixture cục bộ và unit test trong `tests/`, cộng `python3 -B scripts/eval_erp_golden.py --suite all --dry-run`. Khi nhiệm vụ cho phép kiểm chứng live hay UI, nạp runtime theo checklist nếu đang kiểm chứng thay đổi trong `erp_ai/` hoặc `config/` và đối chiếu với ERP DB chỉ đọc theo đúng bộ lọc và quyền. Báo điểm sai đầu tiên, bằng chứng và lớp chưa xác minh.

Theo giới hạn truy cập và xử lý bí mật trong `AGENTS.md`.
