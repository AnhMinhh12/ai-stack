# Đối chiếu ITG2 ngày 29/12/2026

Bản sao ITG2 lúc 15h02 ngày 23/12 theo giờ Việt Nam. [Chỉ mục](screens.csv) ghép đúng khóa ứng dụng và route của 200 màn theo BUSINESS_MAPPING.md, audit_state_200.json và các tệp HTTP 1002 ngày 25/12. Có lời gọi HTTP chỉ cho biết đã thu được lưu lượng. Không cấp quyền hoặc định tuyến chatbot từ chỉ mục này.

| Mức bằng chứng | Số màn | Diễn giải |
|---|---:|---|
| reference | 34 | Mã màn khớp reference_screen trong manifest, chưa bảo đảm cùng bộ lọc và số liệu |
| table_only | 126 | Chỉ có bảng chung sau khi loại năm bảng phổ biến, gồm 69 báo cáo |
| unmapped | 40 | 37 danh mục, thẻ kho InSO1, tài liệu và phiếu QCC. Cần truy tiếp hàm và SQL động |

## Từ điển nghiệp vụ

| Khái niệm | Nguồn | Cách dùng |
|---|---|---|
| LSX | production_order | work_order trong semantic MES |
| Số WO | mes_scheduling_code | schedule_code trong semantic, một số báo cáo cũ dùng khóa work_order cho WO. Ưu tiên nhãn báo cáo |
| SL NG | mes_oi_confirm.ng | Lượng trên xác nhận, nhóm theo phiên, sản phẩm, lịch |
| SL đăng ký lỗi | mes_oi_ng_confirm.ng_qty | Cộng các dòng đăng ký theo phiên và sản phẩm, không cộng lại sau khi nối tem |
| Dòng giao SO | ct96 | Kiểm tra stt_rec_so1, ln_so1, vật tư, khách và đơn vị theo pgMesTrace.js |
| Nhu cầu SO | mfkhsx_po_fc | Tách lần tính. Chưa chứng minh quan hệ trực tiếp tới LSX |
| Nhập thành phẩm | ph74, ct74 | Kiểm tra PND, đơn vị, phiên, sản phẩm, stt_rec_pd1. Đối chiếu ct70 và ct70bsp riêng |

Ba dòng cuối là hướng kiểm chứng từ ITG2, chưa bổ sung hợp đồng chatbot. Không suy ra số sản phẩm lỗi duy nhất từ số lượt đăng ký.

## Kiểm chứng

Đọc sys_gridconfig, định nghĩa mesbcdangkyngbyidoi và bằng chứng 3SERP trong [ma trận lưới](../ERP-MES-GL-COVERAGE-20261214/3serp-ui-grid-reconciliation-20261214.json). Lưới gốc dùng thời điểm bắt đầu cùng bộ lọc giờ. Hai báo cáo chatbot giới hạn cả ngày bắt đầu và kết thúc. Ca cũ lưới 4 dòng và chatbot 1 dòng còn mở, không dùng kết quả test dưới đây để nghiệm thu lưới.

Trên 259.851 xác nhận, mã lịch khác số LSX ở cả 259.851 dòng. Nối NG bằng phiên và sản phẩm cho 252.395 dòng, tổng 3.805.559, trùng khi thêm máy và LSX. Tính riêng mỗi nguồn rồi so 87.107 nhóm phiên và sản phẩm có cả hai bên, 47 nhóm NG xác nhận lớn hơn đăng ký và 76 nhóm nhỏ hơn. Có 3.090 nhóm có NG xác nhận khác 0 thiếu đăng ký và một nhóm đăng ký thiếu xác nhận. Chưa xác định nguyên nhân nghiệp vụ từng nhóm.

Chạy tại ai-stack với bản sao cục bộ. Script SQL chỉ dùng danh tính giả lập trong câu SELECT. Hai chiều EXCEPT ALL kiểm tra toàn bộ cột và số lần lặp.

```sh
python3 -B scripts/audit_itg2_mapping.py ../itg2 /tmp/screens.csv
python3 -B scripts/check_itg2_ng.py | docker exec -i itg2-full-db psql -X -v ON_ERROR_STOP=1 -U postgres -d erp_full
```

DUC-0002 từ 01–14/12 trả 158, ngày 08/12 trả 12. Hai lần ngoài quyền không có dòng. Cả bốn phép so có 0 dòng lệch. Chưa nghiệm thu tài khoản thật.
