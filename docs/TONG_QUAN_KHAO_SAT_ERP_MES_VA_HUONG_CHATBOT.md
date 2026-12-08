# KHẢO SÁT HỆ THỐNG ERP/MES & NGUYÊN TẮC ĐỐI SOÁT DỮ LIỆU

> Khảo sát tháng 11 lưu bằng chứng cấu trúc từ môi trường test. Xem [ma trận hiện hành](ERP_MES_COVERAGE.md) để tra kết quả khảo sát và đối soát trên 3SERP chính đến ngày 08/12.

> **Vai trò tài liệu:** Lưu kết quả khảo sát thực nghiệm hệ thống Fast ERP 3S & MES (`3SERP_HTMP_DATA`), phân tích chênh lệch tồn kho và cơ chế phân quyền `sys_getrolerecord`.
> **Kiến trúc chatbot hiện hành (08/12/2026):** Dùng duy nhất profile `htmp-erp-agent-staging` qua Pipe [`functions/htmp_erp_agent_pipe.py`](file:///home/admin/ai-stack/functions/htmp_erp_agent_pipe.py) + Semantic Layer (`69` hợp đồng semantic, `20` báo cáo, `7` role phòng ban). Xem chi tiết tại [`docs/PROJECT_MAP.md`](file:///home/admin/ai-stack/docs/PROJECT_MAP.md) và [`docs/ERP_MES_COVERAGE.md`](file:///home/admin/ai-stack/docs/ERP_MES_COVERAGE.md).

---

## PHẦN I: TỔNG QUAN KHẢO SÁT UI → API → DATABASE (3SERP & MES)

### 1. Kết nối xem báo cáo tồn kho mẫu (`InBCTonTheoKho`)

Quan sát phiên UI `IT.ERP` với vật tư `75577-BZ010` (Tấm ốp bên ngoài phải, đơn vị `SET`) chốt đến **06/11/2026**, kho để trống, đơn vị HTMP QM, trạng thái kho Tất cả, Mẫu in chỉ số lượng:

| Kho | Số hiển thị |
| --- | ---: |
| KHO-LAP-RAP | 14 SET |
| KHOTP00 | 152 SET |
| Tổng | 166 SET |

Các cột `KHO-XHTL`, `KHOTP02`, `KHOTP03` để trống trên UI cho mã này. Một lần xem UI tại thời điểm cụ thể không thay thế cho việc đối chiếu đúng ngày, đúng điều kiện lọc và phân quyền của từng người dùng.

### 2. Khảo sát DOM và metadata bảng/function

Lượt rà soát **196 mục báo cáo/danh mục/chứng từ** trong phiên `IT.ERP` thu thập được bằng chứng UI và cấu hình lưới (`docs/evidence/ERP-UI-20261106/continuation/`). Khi đối chiếu metadata trên DB chỉ đọc, ghi nhận 66 function trùng tên ứng với 64 mã menu và 4.011 dòng cấu hình cột của 158 lưới. Tuy nhiên, ghép tên và cấu hình cột chỉ là manh mối; mỗi hợp đồng chỉ được chốt sau khi đối chiếu nguồn bảng thật, trường ngày nghiệp vụ, điều kiện lọc và phân quyền.

---

## PHẦN II: BẢN ĐỒ 498 MENU & CHUỖI MÀN HÌNH CỐT LÕI

Từ danh mục menu trên 3SERP kết hợp `sys_reports` và `sys_reportparams` trên `3SERP_HTMP_DATA`, các phân hệ chính gồm:

1. **Phân hệ Bán hàng (`SO`):** Kế hoạch & dự báo (`MfDmFc`, `SOBKDuBaoTieuThu`), giá bán (`DmGiaVTSale`, `TGB`), chứng từ (`SQ1`, `SO1`/`ph64-ct64`, `TO2`/`ph96-ct96`, `HDA`/`ph81-ct81`, `IPL`, `HDG`), đổi trả (`RQ1`, `HDF`/`ph76-ct76`, `DX2`), báo cáo (`SOBKDonHang`, `SOBCTienDoGH`, `SOBKHoaDonBH`, `SOBCDSTheoKH`, `SOBCLSGia`).
2. **Phân hệ Mua hàng (`PO`):** Yêu cầu mua (`PR0`/`ph91-ct91`), báo giá NCC (`BG0`), đơn mua & nhập (`PO1`/`ph71-ct71`, `PR1`/`ph77-ct77`, `PNA`/`ph71`, `PND`/`ph74-ct74`, `PXC`/`ph86-ct86`), báo cáo (`POBKDonHang`, `POStatus`, `POBCDSMuaHangNCC`).
3. **Phân hệ Kho vận (`IN`):** `InBCTonTheoKho`, `InBCTHNXT`, `InSO1`, `INBCNhatKyNXT`, `InBCTonTheoLo`, `InBCTonTheoVitri`, `INBCTuoiHangTonKho`, điều chuyển (`TO1`, `PXB`/`PNF` -> `ph85`), kiểm kê (`INBKKiemKe`), in tem barcode (`InTemTP`, `InTemNVL`, `InTemKhuon`).
4. **Phân hệ Sản xuất (`MF` / MES):** Kế hoạch & lệnh SX (`MfTKHSX`, `PD1`, `PD2`, `REW`, `TK1`), theo dõi thực thi & tiêu hao (`MfBcBangTheoDoiSX`, `MfBCNVL`, `MfBCTGDC`, `MfBcTHNXTCD`, `MfBcTieuHaoNVLTheoLSX`), BOM & ECN (`MfBcCauTrucSP`, `MfBKHistoryBomChange`, `BCTDECN`).
5. **Phân hệ Chất lượng (`QC`):** Kiểm tra hàng mua (`QC1`/`phiqc`), lỗi sản phẩm/NVL (`QcBcTHLoiTP`, `QcBcTHLoiNVL`, `QCBCTHSLMLSPTT`, `QCBCTKCDXL`).

```mermaid
flowchart LR
    A["Giao diện 3SERP (AngularJS)"] -->|"POST JSON searchDynamic"| B["API (/INAPI, /SOAPI, /POAPI)"]
    B -->|"PL/pgSQL function"| C["PostgreSQL 3SERP_HTMP_DATA"]
    C -->|"Phân quyền"| D["sys_getrolerecord(userinfo)"]
    C -->|"Tham số & cột"| E["sys_reportparams & sys_gridconfig"]
    C -->|"Bảng gốc"| F["cdvt, ct70, ph64/ct64, ph71/ct71, ph81/ct81"]
```

### Một số màn hình đối chiếu tiêu biểu

- **`SOBKDonHang` (`ph64/ct64`):** phân loại đơn bán thương mại (`ma_gd = 1`) và đơn bù hàng thiếu/lỗi (`ma_gd = 10`); phân quyền ĐVCS qua `sys_getrolerecord`.
- **`SOBCTienDoGH`:** đối chiếu số lượng đặt (`ct64`) với xuất bán (`ct81`) và lệnh giao hàng (`ct96`).
- **`POBKDonHang` (`ph71/ct71`) & `POStatus`:** đối chiếu đơn mua (`ct71`) với nhập mua (`ct72`/`ct74`), hỗ trợ lọc cả ngày lập và ngày kế hoạch giao (`ct91.ngay_yc` *Ngày nhận hàng* khác `ph91.ngay_ct` *Ngày lập*).
- **`InBCTHNXT` & `InSO1`:** lấy dư đầu kỳ từ `cdvt` cộng phát sinh nhập/xuất trong `ct70`, có tham số giờ chốt cuối kỳ `time_to`.

---

## PHẦN III: ĐỐI SOÁT CHÊNH LỆCH TỒN KHO MÃ `75577-BZ010` & PHÂN QUYỀN

Đo kiểm cùng mã `75577-BZ010` tại ngày **06/11/2026** giữa giao diện ERP, stored function và thẻ kho lũy kế cho thấy sự khác biệt do **3 nguyên nhân nghiệp vụ**:

1. **Giờ chốt ca sản xuất (`06:00:00`):** `inbctontheokho` lọc phát sinh đến `06:00:00` sáng của ngày kết thúc kỳ, loại các chứng từ phát sinh sau thời điểm giao ca sáng.
2. **Xuất trước – nhập sau tại kho chờ xuất (`KHOTP03`):** xuất bán lúc `02:35:34` trước khi phiếu điều chuyển ghi sổ khiến tồn lũy kế âm (`-56 SET`), và lưới UI mặc định ẩn/để trống dòng âm.
3. **Điều chuyển nội bộ sau 06:00 sáng:** phát sinh `PXB`/`PNF` trong ngày giữa `KHOTP00` và `KHO25` giải thích chênh lệch giữa số chốt ca trên UI (`152 SET` / `14 SET`) với số lũy kế cuối ngày (`456 SET`).

**Nguyên tắc phân quyền `sys_getrolerecord`:** trong ERP gốc, tài khoản quản trị (`is_super = 1`) xem toàn bộ, còn user thường bị lọc theo `ds_branchs` và `ds_stocks`. Vì adapter kết nối DB chỉ đọc đọc dữ liệu dùng chung ở backend, chatbot áp dụng phân quyền theo **7 role phòng ban** trong [`config/erp-grant-profiles.json`](file:///home/admin/ai-stack/config/erp-grant-profiles.json) (`scripts/generate_erp_grants.py`) và hiển thị rõ phạm vi truy vấn cùng các bộ lọc ngày/kho đã áp dụng.
