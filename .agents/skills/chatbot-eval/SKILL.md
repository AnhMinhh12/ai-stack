---
name: chatbot-eval
description: "Chạy test và đánh giá hồi quy chatbot HTMP, so đáp án ERP/MES trước và sau thay đổi, ghi nhận độ đúng nghiệp vụ và phần chưa kiểm chứng."
---

# Đánh giá chatbot HTMP

Mọi đường dẫn tính từ gốc repo. Chọn model/profile, nhóm câu hỏi và tiêu chí đáp án trước khi chạy.

- Bắt đầu với các lệnh kiểm thử cục bộ trong `AGENTS.md`: các suite unit test (`unittest`), `python3 scripts/generate_erp_grants.py --check` và `python3 -B scripts/eval_erp_golden.py --suite all --dry-run --min-pass-rate 1.0`. Kiểm tra độ phủ dataset/report/role qua `--coverage`. Dùng cùng phạm vi test khi so baseline.
- `scripts/eval_erp_golden.py --suite all --live --model-url http://vllm:8000/v1/` (chạy trong `open-webui` kèm copy `scripts/generate_erp_grants.py` vào `/tmp/` vì `scripts/` không bind-mount) đánh giá backend với vLLM và ERP DB chỉ đọc, đối soát tập dòng `scoped_sql_reference`, khóa thực thể và kiểm tra phân quyền `role_scope`. Chỉ chạy khi được phép dùng endpoint vLLM + DB thật, và xác nhận runtime đang chạy đúng phiên bản cần đánh giá. Khi có thay đổi Python/config, nạp lại Open WebUI theo checklist. Cập nhật chỉ mục Qdrant khi nội dung semantic được lập chỉ mục thay đổi. Chạy benchmark trên runtime hiện có chỉ cần xác nhận phiên bản.
- `bash scripts/test_erp_agent_postgres.sh` (dùng `tests/erp_agent_postgres_fixture.py`) tạo PostgreSQL 15 cô lập trên Docker với DDL/DML tổng hợp và kiểm tra SQL + `EXPLAIN` trên toàn bộ semantic contracts mà không chạm DB thật.
- Danh sách câu hỏi nghiệp vụ trong `docs/DANH_SACH_CAU_HOI_TEST_ERP_VA_BAO_CAO.md` hoặc `docs/evidence/ERP-FULL-20261109/suite.json` chỉ dùng làm nguồn tham khảo câu hỏi; đáp án đúng phải xác lập theo dữ liệu, thời điểm và quyền thực tế của lần chạy, khớp cùng bộ lọc, trạng thái chứng từ, đơn vị, hoặc giữ đúng trạng thái `empty` / `partial` / `ambiguous` / `insufficient_evidence`.
- Chọn ca theo nguyên nhân gồm ca gốc, một biến thể và một luồng khác dùng chung cơ chế nếu có. Với câu ghép nhiều chỉ tiêu, kiểm tập khóa, thứ tự, kỳ và mỗi chỉ tiêu trên tập đầy đủ. Báo riêng các luồng đã đối soát và phần chưa xác minh. Xem mục [Chống chắp vá](docs/ERP_CHANGE_CHECKLIST.md#chống-chắp-vá).
- Ghi rõ từng ca bằng ID, suite (`golden` / `random` / `holdout` / `role`), `role_scope`, kết quả tool, trạng thái đầy đủ (`partial`/`has_more`) và kết luận đối soát; nêu trung thực mọi ca lỗi, bị chặn hoặc chưa kiểm tra (ví dụ kiểm thử trình duyệt thực tế). Báo riêng kết quả fixture/dry-run, backend live, đối soát 3SERP với SQL và câu trả lời Open WebUI. Gắn tổng số ca với phiên bản cấu hình, ghi rõ khi chỉ khớp tổng số hoặc chỉ kiểm một kho.
