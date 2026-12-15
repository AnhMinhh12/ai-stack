# Bộ ca Baseline UI Cốt lõi v1.0 (36 ca)

> **Ngày lập:** 15/12/2026
> **Mục tiêu:** Mốc khởi đầu (36 ca đại diện đủ 10 nhóm nghiệp vụ) của lộ trình 200 ca nghiệm thu giao diện Open WebUI thật theo [`docs/HANDOFF_ERP_MES_20261215.md`](../../HANDOFF_ERP_MES_20261215.md) và [`docs/ARCHITECTURE_A_TO_D.md`](../../ARCHITECTURE_A_TO_D.md).

## Phân bổ 36 ca trong [`suite-v1-36.json`](suite-v1-36.json)

| Nhóm nghiệp vụ | Số ca v1 | Mục tiêu 200 ca | Trọng tâm kiểm chứng UI & nghiệp vụ |
| --- | ---: | ---: | --- |
| `purchase` (Mua hàng) | 4 | 20 | PR0 không lọt bảng nhân viên, PO Top N, giá mua + PO gần nhất, tiếng Việt không dấu |
| `sales` (Bán hàng) | 4 | 20 | Top 5 doanh thu, xuất đủ Excel >50 dòng (QM4 133 dòng), chênh lệch giá SO1, runner weight |
| `inventory` (Kho vận) | 4 | 20 | Tồn hiện hành vs sổ phát sinh, tồn theo vị trí (9.376 dòng), vị trí trống, xuất đủ Excel |
| `production` (Sản xuất) | 4 | 20 | Lệnh SX PD1, NVL sử dụng MES, Work Order, checklist chuẩn bị sản xuất |
| `mes_oee` (MES/OEE) | 4 | 20 | OEE theo kỳ khớp màn MES (`48,6596%`), JOIN xếp hạng Top 3, setup/phát sinh tách riêng, phút-người |
| `qc_mold` (Chất lượng & Khuôn) | 3 | 15 | Hồ sơ khuôn/cavity, tỷ lệ lỗi IPQC, NG theo kỳ phiên |
| `planning_bom` (Kế hoạch & BOM) | 3 | 15 | MOQ/leadtime trả nhanh 1 vòng (<10 s), cấu trúc BOM, câu hỏi 2 vế |
| `cross_module` (Liên nghiệp vụ & RBAC) | 3 | 20 | Bảo vệ kết luận thiếu NVL, JOIN 3 vế MES, chặn tài khoản ngoài quyền |
| `multi_turn` (Hội thoại nhiều lượt) | 4 | 25 | `PR-01 → PR-02` hồi chỉ nhiều phiếu (`op="in"`), Top 5 → Top 1, cô lập chủ đề mới, không bịa người duyệt |
| `export_docs` (Xuất tệp & Chứng từ) | 3 | 25 | Trạng thái xuất file trước `done`, A3 ngang 12 cột không vỡ chữ, ranh giới bảng tra cứu vs bản in gốc `.rpt` |

## Quy tắc chấm mốc baseline
- Không tính ca `blocked` (thiếu grant / thiếu tài khoản thật / mất CDP) là `pass`.
- Báo cáo riêng kết quả theo từng lớp: `dry-run`, `backend live`, `Open WebUI + file`, `DB chỉ đọc`, `3SERP`.
- Dùng đúng bộ ca cố định này làm mốc baseline cho `qwen2.5-14b` trước khi mở benchmark đối chứng `Qwen4-35B-A3B` ở Giai đoạn 3.
