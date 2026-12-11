# Báo cáo tồn kho sổ sách

## Nguồn và dữ liệu
Tồn kho sổ sách được tính từ tồn đầu kỳ năm trong public.cdvt (ton00) cộng với tổng phát sinh nhập xuất luỹ kế từ đầu năm đến ngày chỉ định trong public.ct70 (sum(sl_nhap - sl_xuat)).
Báo cáo `query_inventory_balance` phục vụ tồn sổ sách của một mã hàng theo `material` và `date_as_of`. Lấy chỉ tiêu từ `so_luong_ton`.

## Quy tắc nghiệp vụ
Tồn kho sổ sách (ledger stock) là số dư tồn tại thời điểm chỉ định (date_as_of).
Dòng phiếu xuất kho bán hàng (sales issues) là dòng luân chuyển (flow), không phải là số lượng tồn kho (stock). Phân biệt rõ giữa tồn kho sổ sách kế toán trong cdvt và tồn kho tem thực tế quét trong intem_log.

## Vị trí kho trống, tồn theo vị trí và tuổi lô

- Số dư tồn hiện hành theo kho và ĐVT dùng `inventory_stock_lots.stock_qty` từ `cdvt13`. Sổ chi tiết `warehouse_stock_detail_ledger` dùng phát sinh `ct70bsp` theo kỳ.
- `warehouse_empty_locations` dùng `dmvitri`, tồn đầu năm `cdbsp` và phát sinh `ct70bsp`. Mỗi dòng là vị trí hoạt động trong một kho, giữ vị trí có tồn dưới 1 đến ngày hiện tại. Đã kiểm qua Open WebUI trên hai kho, gồm một Excel đủ 3.390 mã.
- Tồn theo vị trí gồm tồn đầu, nhập, xuất và tồn cuối theo vật tư, vị trí và ĐVT. Báo cáo được đề xuất khi có cụm nhận diện vị trí đã khai báo và mã kho. Mẫu KHOTP00 kỳ 01–07/12 khớp 9.376/9.376 dòng. Ngày 10/12 đã xác nhận SQL và 3SERP khớp 9.376 dòng, rồi kiểm Excel đủ 9.376 dòng do Open WebUI tạo với grant đích danh. [Kết quả tối ưu](../evidence/ERP-STOCK-BY-LOCATION-20261210/README.md)
- Tuổi lô dùng ngày nhập từ hậu tố DDMMYY hoặc từ danh mục lô. Mẫu KHOTP00 đã kiểm 6.709 dòng cho nhánh hậu tố, còn nhánh danh mục và biên giờ.

[Bằng chứng ngày 08/12](../ERP_MES_COVERAGE.md)
