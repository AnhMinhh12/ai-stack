# Rà soát kiến thức MES vận hành và kế toán GL ngày 14/12/2026

Phạm vi là tra cứu chỉ đọc qua `htmp-erp-agent-staging`. Đợt này đối chiếu catalog hiện hành với [khảo sát 3SERP chính](../ERP-PRIMARY-MENU-AUDIT/README.md) và bộ câu hỏi kiểm thử cục bộ.

[Danh sách lưới ứng viên](grid-candidates.csv) ghi 71 mã tiền tố MES và một mã tiền tố GL từ metadata, kèm cột hiển thị và bảng khai báo nếu có. Biên bản khảo sát 08/12 ghi 72 mã MES từ sys_gridconfig. Đợt này đếm trên tệp metadata trong repo và chưa đối chiếu lại danh mục DB để xác định mã chênh. Một màn có thể dùng nhiều lưới, và một phân hệ có thể dùng mã ngoài tiền tố. `GLCSD` chỉ trỏ `dmcsd`, chưa có bằng chứng đó là màn phát sinh tài khoản. Phiên khảo sát cũ có hai mục gắn module MES là danh mục nhóm quy trình và khai báo quy trình sản xuất. Theo phạm vi người dùng chốt ngày 14/12, mục mà tài khoản IT.ERP được cấp không truy cập được có trạng thái **Không quan trọng, không cần làm**. Ứng dụng MES ở tab riêng `/Solution/MES/` và truy cập được bằng phiên đã cấp. Báo cáo và bảng kê MES mở được thuộc phạm vi khảo sát. Các mục GL ngoài quyền tiếp tục áp dụng trạng thái trên.

## Ma trận báo cáo và phạm vi truy cập

| Màn hoặc nghiệp vụ | Hợp đồng hiện có | Điều kiện và tiêu chí chấm | Trạng thái |
| --- | --- | --- | --- |
| OEE, ứng viên `MESBCOEE1` / `mesbcoee` | `mes_oee_daily` theo máy–ngày, có OEE, khả dụng, hiệu suất và chất lượng | Cùng xưởng, máy, kỳ và ca nếu màn hỗ trợ. So tập máy–ngày, thời gian tải/chạy/dừng, sản lượng OK/NG, mẫu số, xử lý bỏ shot và máy thiếu cycle time. Kiểm thêm kỳ nhiều ngày để chốt cách gộp tỷ lệ. | Đã mở Báo cáo OEE. Có kỳ, dây chuyền, nhóm theo, nhóm dây chuyền ba cấp, ĐVCS và mẫu báo cáo. |
| Năng suất vận hành, ứng viên `MESBCNSVH` / `mesbcnsvh` | `mes_operators_output` dùng sản lượng thực hiện theo phiên đứng máy | Chọn ngày hoặc ca có nhiều người trên một OI. So khóa OI–người–chuyền–công đoạn, giờ vào/ra và sản lượng. Xác nhận quy tắc chia hoặc lặp sản lượng khi nhiều người ghi trên cùng OI. | Đã mở báo cáo nhân sự vận hành. Có kỳ, Work Order, nhân viên, dây chuyền, sản phẩm và nhóm theo phiên. |
| Đăng ký NG, ứng viên `MESBKDangKyNG` / `mesbkdangkyng` | `mes_ng_defects` dùng đăng ký lỗi và lượng NG theo mã lỗi | Chọn OI có nhiều mã lỗi, so danh sách đăng ký và tổng NG theo OI với lưới. Xác nhận thời điểm lọc, trạng thái đăng ký và khả năng một lượng NG đi kèm nhiều mã. | Đã mở bảng kê NG. Có kỳ và giờ, Work Order, sản phẩm, dây chuyền, phiên và ĐVCS. |
| Setup, ứng viên `MESBKSetup` / `mesbksetup` | `mes_setup_and_mold_ops` gộp setup máy và thao tác lên/xuống khuôn, tính phút từ đầu đến cuối | So từng phiên hoàn tất, có tạm dừng và qua ngày. Kiểm phút hiển thị, phút tạm dừng, trạng thái và việc màn có tính thao tác khuôn vào cùng chỉ tiêu hay không. | Đã mở bảng kê setup. Có kỳ và giờ, sản phẩm, dây chuyền và mẫu báo cáo. |
| Phát sinh tài khoản GL | `gl_account_movements` đọc dòng phát sinh khác 0 từ `ct00`, có Nợ/Có VND và nguyên tệ | Xác định route sổ hoặc báo cáo phát sinh từ menu GL. So theo tài khoản, đơn vị, kỳ và tiền tệ, cả khóa chứng từ lẫn tổng Nợ/Có. Cấu hình ghi mốc dữ liệu `ct00` đến 06/09/2024 theo khảo sát trước, nên cần xác nhận kỳ có dữ liệu trước khi chấm. | **Không quan trọng, không cần làm** với màn ngoài quyền IT.ERP. |
| Số dư, công nợ, sổ cái và báo cáo tài chính | Catalog hiện chỉ xác nhận hợp đồng phát sinh GL | Kiểm kê menu, tách phát sinh khỏi số dư đầu/cuối, đối tượng công nợ, tuổi nợ và kỳ tài chính. Chốt chỉ tiêu nào có dữ liệu và quy tắc nghiệp vụ trước khi thiết kế hợp đồng. | **Không quan trọng, không cần làm** với màn ngoài quyền IT.ERP. |

Với các màn truy cập được trong phạm vi khảo sát, mỗi ca cần ghi route, cột thực tế, bộ lọc, kỳ, tài khoản hoặc vai trò, nguồn và tập khóa. Lấy kết quả 3SERP và SELECT đối chứng chỉ đọc trong cùng kỳ, sau đó hỏi Open WebUI bằng câu nghiệp vụ tương ứng. Điểm nghiệm thu gồm đúng nội dung, tập dòng, đơn vị, quyền và trạng thái đầy đủ. Với Excel, so số dòng và dữ liệu gốc khi câu hỏi yêu cầu xuất.

## Kiểm chứng tại đợt rà

- Catalog có 69 hợp đồng và 21 báo cáo. Kiểm cấu hình thành công cho 7 role. Chế độ `--coverage` ghi 175 ca và cả 69 dataset lẫn 21 báo cáo đều có ca nêu tường minh.
- Đọc lại [kết quả live ngày 11/12](../ERP-STOCK-ROUTING-20261211/live175.jsonl). Các ca riêng về Top 5 OEE, năng suất vận hành, NG, setup và phát sinh GL đều đạt mức kiểm của bộ chấm backend. Ca ghép dừng máy, sản lượng và OEE trả thiếu hai nguồn, đồng thời thiếu OEE trong kết quả đối chiếu. Giữ ca ghép làm hồi quy sau khi chốt cách tính OEE trên màn vận hành.
- Sau khi tunnel được mở lại, đã kiểm tra trực tiếp 3SERP chính bằng phiên IT.ERP. Tab ERP có 15 mục dashboard và chưa thấy menu GL. Dashboard OEE nạp được 4 chuỗi Availability, Performance, Quality và OEE, có đường mục tiêu và bộ lọc theo dây chuyền, nhóm dây chuyền ba cấp, kỳ mặc định 7 ngày trước. Chưa có bằng chứng nguồn và công thức hoặc đối soát giá trị cùng kỳ. [Quan sát phiên 3SERP](3serp-session-observations.json)
- Đã kiểm tab MES riêng, ghi 114 nhãn điều hướng duy nhất gồm nhóm menu, mục con và mục tài khoản. Menu có Kỹ thuật, Điều hành SX, Chất lượng và Dashboards. Đã mở 4 biểu mẫu báo cáo nêu trên và xác minh đúng route, tiêu đề và bộ lọc. Đã chạy Báo cáo OEE theo kỳ mặc định 01–14/12/2026. Lưới hiện các cột thời gian tiềm năng, thực tế, chuẩn bị, lý thuyết OK/NG, số bỏ shot, A/P/Q/OEE và số lượng đóng thùng OK. Đã đối soát mẫu OEE theo phần dưới. Quyền từng dòng chưa được nghiệm thu. [Menu và biểu mẫu MES](3serp-mes-menu-and-screens.json)


## Đối soát OEE cùng kỳ ngày 14/12/2026

Đọc năm dòng có đủ A/P/Q/OEE từ lưới đã tải, từ DUC-0001 đến DUC-0005. Chạy SQL tham số hóa do hợp đồng `mes_oee_daily` biên dịch, cùng mã dây chuyền và kỳ 01–14/12, với danh tính ERP IT.ERP được xác định từ `userinfo`. Cả năm máy có phút vận hành thực tế trên màn khớp `net_minutes` của hợp đồng trong 0,03 phút. Cả năm lệch tỷ lệ khả dụng và OEE. Ví dụ DUC-0002 trên MES có 10.183,9524 / 19.736,4762 phút, cho khả dụng 51,5996% và OEE 48,6596%. Hợp đồng trả khả dụng 83,9720% và OEE 85,3222%. [Đối chiếu từng máy](oee-screen-vs-contract-20261214.csv)

Trên năm dòng mẫu, khả dụng khớp phút vận hành thực tế chia phút tiềm năng, còn OEE khớp tích A/P/Q sau quy đổi phần trăm. Định nghĩa hàm báo cáo trong catalog dùng thời gian tiềm năng theo kỳ và có nhánh trừ dừng theo mã lỗi hoặc phân bổ giữa hai phiên. Hợp đồng hiện hành tính khả dụng theo phút thực chạy trên phút phiên và khai báo AVG cho tỷ lệ ngày. Đây là khác biệt nghiệp vụ trong hợp đồng. Chưa tái tạo toàn bộ công thức của màn, gồm các nhánh phân bổ, lựa chọn mã lỗi, biên ca và các chỉ tiêu P/Q.

Auto-review từ chối lượt chạy thêm bốn biểu mẫu do định nghĩa các hàm có SQL động và câu lệnh ghi. Phần hoàn tất dùng dữ liệu đã có trong DOM, đọc định nghĩa hàm từ catalog và chạy SELECT tham số hóa trong giao dịch chỉ đọc. Chưa chạy dữ liệu mới của ba báo cáo nhân sự, NG và setup. Chưa kiểm câu trả lời Open WebUI cho mẫu này, chưa sửa hợp đồng và chưa triển khai runtime.

## Báo cáo OEE theo kỳ trong chatbot

- Tái tạo phép tính của năm dây chuyền bằng SELECT độc lập. 50/50 trường khớp với lưới MES đến bốn chữ số thập phân, có quy đổi ô trống của NG và bỏ shot thành 0 khi đối chiếu. Biên ca của mẫu là 08:00 ngày 01/12 đến 08:00 ngày 15/12.
- Tool `query_mes_oee_period` lấy một mã dây chuyền và khoảng ngày tối đa 31 ngày, dùng grant báo cáo đích danh và kiểm đơn vị của dây chuyền theo danh tính ERP. Không gọi hàm báo cáo 3SERP. Truy vấn loại kết quả khi có nhiều mapping khuôn hoặc cavity khác nhau trong dữ liệu được chọn, vì màn legacy có phép cập nhật dựa trên khóa ghép đó.
- SQL mới khớp 20/20 tỷ lệ A/P/Q/OEE của năm máy. Danh tính không hợp lệ trả tập rỗng. Kỳ 01–07/12 của DUC-0002 chạy thành công, chưa có số lưới 3SERP cùng kỳ để chấm độ đúng.
- Hợp đồng `mes_oee_daily` tiếp tục phục vụ tỷ lệ theo ngày và trung bình nhiều ngày. Backend chặn dùng hợp đồng ngày thay cho báo cáo MES theo kỳ khi câu hỏi khớp tên báo cáo. Kết quả báo cáo phải có đúng tham số máy thì mới thỏa kiểm tra thực thể. Qwen live với grant chỉ trong tiến trình thử trả duy nhất báo cáo theo kỳ cho DUC-0002, trạng thái `answered` và OEE 48,6596%. Kiểm thử này tắt truy hồi vector trong tiến trình thử. Chưa có grant đích danh đang hoạt động trong Open WebUI. Ba nhóm nhân sự, NG và setup còn chờ chốt kết quả lưới trước khi thay đổi hợp đồng.
- Sau khi nạp bản cuối, container Open WebUI báo healthy. Golden dry-run đạt 176/176 trong container với truy hồi vector tắt cho lượt kiểm. Test cục bộ riêng về quyền và đúng mã máy đạt, kiểm cấu hình 7 vai trò đạt. Lượt chạy unit rộng ở host bị dừng trước khi có kết quả toàn bộ.


## Ba báo cáo MES được bổ sung

Ba báo cáo chỉ đọc cho một dây chuyền, tối đa 31 ngày, dùng grant đích danh và kiểm tra đơn vị dây chuyền theo danh tính ERP. Phạm vi ngày là cả ngày. Hợp đồng NG theo ngày đăng ký và các hợp đồng sản lượng đứng máy, vận hành khuôn tiếp tục phục vụ yêu cầu tương ứng.

| Báo cáo | Cấp dữ liệu và mẫu 01–14/12/2026 đã kiểm SQL và Qwen backend |
| --- | --- |
| NG theo kỳ phiên | DUC-0002, **8 nhóm phiên/sản phẩm có NG, 20 dòng đăng ký và 158 NG**. Lọc ngày bắt đầu và kết thúc phiên, giữ cả điều chỉnh âm. |
| Thời gian nhân sự vận hành | DUC-0001, **9 phiên, 25 lượt đứng máy, 19.421,11 phút-người**. Giữ dòng nhân sự khớp OI và sản phẩm đã xác nhận, cộng thời lượng đứng máy. |
| Setup và phát sinh | DUC-0233, **27 lần setup, 452,39 phút setup và 206,42 phút xử lý phát sinh**. Chỉ tính setup đã kết thúc và giữ hai chỉ tiêu riêng. |

Cả ba mẫu thử Qwen dùng grant giới hạn trong tiến trình kiểm thử, đúng tool và trạng thái answered. Danh tính ERP không hợp lệ không nhận dữ liệu. Golden dry-run đạt 179/179 trong container, tắt truy hồi vector trong lượt kiểm. Các số trên là đối chứng từ bảng nguồn, chưa có so khớp lưới MES và chưa nghiệm thu bằng tài khoản Open WebUI thật.

## Phạm vi truy cập đã kiểm trên cả menu báo cáo MES

Phiên IT.ERP đã mở **45/45 biểu mẫu báo cáo và bảng kê** đã liệt kê. Mỗi mục có route khớp mã màn và bộ lọc hiển thị. Lượt quét chỉ mở biểu mẫu, không chạy các hàm báo cáo. [Ma trận từng màn](mes-it-erp-report-scope.json)

Bốn mươi bốn trong 45 màn mở được đã có báo cáo chatbot chuyên biệt trong phạm vi đã ghi. Báo cáo OEE có đối chiếu với lưới MES, SQL và Qwen backend. Bốn mươi ba báo cáo còn lại có đối chiếu SQL và Qwen backend, chờ kết quả lưới cùng bộ lọc và nghiệm thu tài khoản Open WebUI thật. Riêng màn `MESBCSoShotBatThuong` (Báo cáo số shot bất thường) bị chặn do hàm gốc `bcsoshotbatthuong` đọc dữ liệu sống từ DB riêng `HTMP_3SIOTHUB_DATA` qua `lib.dblink`, còn bảng `iot_data_production` cục bộ trong `3SERP_HTMP_DATA` đã dừng cập nhật từ `2023-07-17`. Tài khoản chưa có quyền GL theo menu đã quan sát, nên GL giữ trạng thái **Không quan trọng, không cần làm**.

## Đợt bổ sung version OI, điều kiện ép và dừng chuyền

| Màn | Phạm vi báo cáo chatbot và mẫu đã xác minh |
| --- | --- |
| Báo cáo version OI theo mã dây chuyền | Tra phiên bản ghi nhận theo trạm trong một dây chuyền hoạt động, gồm ngày cập nhật. DUC-0002 có một dòng TRAM_DUC, Ver 11.17(07). |
| Bảng kê điều kiện ép | Tra áp lực phun tối đa và thời gian làm nguội ghi nhận theo lần setup, một dây chuyền và kỳ ngày đầy đủ. Mẫu DUC-0202 ngày 24/10/2023 có hai loại điều kiện, một dòng có 67,3 và 4, dòng còn lại giữ NULL. |
| Báo cáo thời gian dừng chuyền theo phiên | Nhóm số lượt và phút dừng theo mã nguyên nhân, một dây chuyền, lọc theo kỳ bắt đầu phiên. Mẫu DUC-0002 kỳ 01–14/12/2026 có bốn nhóm; C15 có 2 lượt và 637,14 phút. |

Cả ba báo cáo chỉ đọc, kiểm quyền đích danh và đơn vị dây chuyền. Không có dòng trả về khi dùng danh tính ERP không hợp lệ. Kiểm Qwen backend theo đúng tool đạt 3/3, với grant trong tiến trình kiểm thử. Golden dry-run đạt 182/182 trong staging, tắt truy hồi vector cho lượt kiểm. Kết quả lưới theo từng mẫu và nghiệm thu tài khoản Open WebUI thật còn mở.

## Đợt bổ sung chuẩn bị sản xuất, phân bổ dừng và NVL theo lô

| Màn | Phần chatbot hỗ trợ và mẫu kiểm |
| --- | --- |
| Thống kê chuẩn bị sản xuất | Phiên bản mới nhất của mỗi hồ sơ, số mục của checklist tài liệu/công cụ/NVL và phút đến bản ghi phiên bản đó. DUC-0002 ngày 01/12/2026 có một hồ sơ phiên bản 1, hai mục NVL. Số mục là kích thước checklist, không diễn giải thành số mục hoàn tất. |
| Phân bổ thời gian dừng chuyền giữa hai phiên | Tổng số dòng và phút phân bổ đã lưu theo mã nguyên nhân, lọc ngày bắt đầu phân bổ. DUC-0263 ngày 16/06/2026 có hai dòng mã A1, tổng 1.608,75 phút. Phần tính khoảng dừng chưa phân bổ của màn legacy chưa được triển khai. |
| NVL sử dụng theo kỳ phiên và theo lô | Lượng dùng/thu hồi ghi nhận, tách theo vật tư, lô, lô NCC và ĐVT. DUC-0233 ngày 14/12/2026 có hai nhóm, trong đó ABS5130 lô NS-101226 dùng 17,22 và thu hồi 7,78. Mẫu thiếu ĐVT được giữ rỗng. Chỉ tiêu định mức và cách ghép lô khách hàng ngoài hai trường lô nguồn chưa được nghiệm thu. |

Cả ba báo cáo áp dụng cho một dây chuyền và kỳ ngày đầy đủ tối đa 31 ngày, dùng grant đích danh và phạm vi đơn vị. SQL và Qwen staging khớp ba mẫu, danh tính ERP không hợp lệ không nhận dòng. Golden dry-run đạt 185/185 với truy hồi vector tắt trong tiến trình kiểm. Chưa đối chiếu lưới MES của ba báo cáo hoặc gọi qua tài khoản Open WebUI thật.

## Đợt 10 màn MES

Đã thêm 10 báo cáo chỉ đọc cho một dây chuyền và kỳ ngày đầy đủ tối đa 31 ngày, trên các màn IT.ERP mở được.

| Màn | Phạm vi truy vấn chatbot |
| --- | --- |
| Bảng kê lên khuôn | Lượt lên khuôn, ngày bắt đầu, WO, mã khuôn và kết quả đánh giá nguồn. |
| Chi tiết bỏ shot | Số shot và số sản phẩm quy đổi đã ghi nhận theo ngày, sản phẩm, mã lỗi. |
| Bổ sung shot | Dòng số lượng bổ sung theo ngày, Work Order và sản phẩm. |
| Thay đổi cavity | Phiên ghi nhận, mã khuôn, cavity gốc, cavity thay đổi và chu kỳ. |
| NG linh kiện | Lượng NG theo linh kiện, loại và lỗi, lọc theo kỳ phiên đã kết thúc. |
| Đóng gói, đóng thùng | Số dòng đóng thùng, số serial thùng khác nhau và lượng ghi nhận theo sản phẩm. |
| Nhân viên đứng máy | Mã nhân viên và số lượt/phiên theo ngày. Không xuất tên hoặc thông tin liên hệ. |
| Bảng kê Work Order | Dòng kế hoạch theo ngày bắt đầu, mã sản phẩm, lệnh, đơn vị, lượng và mã trạng thái. |
| Cấp NVL | Phạm vi cấp giai đoạn chuẩn bị. Gộp ghi nhận trùng theo tem trong phạm vi này. |
| Thu hồi NVL | Từng dòng lịch sử với lượng cần thu hồi và lượng sau cân. Không cộng chồng lịch sử thành tổng thu hồi. |

Mười mẫu Qwen backend đã khớp toàn bộ tập dòng SQL. Danh tính không hợp lệ không nhận dòng. SQL đóng thùng giới hạn trước vào tập phiên rồi tra theo chỉ mục id_oi. Mẫu DUC-0233 ngày 14/12 có 15 serial thùng và lượng đóng ghi nhận 600. Golden dry-run 195/195 với truy hồi vector tắt ở tiến trình thử. [Kết quả 10 ca](mes-batch-10-live.json)

Các công cụ dùng grant đích danh và kiểm đơn vị dây chuyền. Chưa có so khớp giá trị lưới MES hoặc nghiệm thu Open WebUI bằng tài khoản thật. Không gọi hàm báo cáo 3SERP.

## Đợt 10 màn MES và QC

Bảy báo cáo MES hỗ trợ một dây chuyền, kỳ ngày đầy đủ tối đa 31 ngày. Ba báo cáo QC hỗ trợ một đơn vị và mã vật tư hoặc sản phẩm cùng kỳ ngày chứng từ. Tất cả dùng SELECT và quyền đích danh.

| Màn | Phần đã triển khai và kiểm |
| --- | --- |
| Phát sinh sản xuất | Sự kiện dừng theo ngày ghi nhận, Work Order, mã lý do và thời lượng. |
| Các lần thay khuôn | Lượt thay khuôn có hồ sơ chuẩn bị, khuôn lên/xuống, mã đánh giá và thời lượng. |
| Thử khuôn | Phiên của lệnh loại thử khuôn có Work Order và mã khuôn. Mẫu trực tiếp rỗng. |
| Tổng hợp NG theo phiên | Lượng NG và số đăng ký theo phiên, Work Order và sản phẩm. |
| Kết quả vận hành theo phiên | Hoàn thành, NG ghi nhận và số ghi chú theo phiên/sản phẩm. |
| NVL theo từng phiên | Lượng dùng và thu hồi ghi nhận theo phiên, mã NVL, ĐVT. |
| Tổng hợp lỗi dừng chuyền | Số sự kiện và phút dừng có mốc kết thúc theo mã nguyên nhân, không tính KPI. |
| Lỗi sản phẩm sản xuất | Đếm dòng lỗi IPQC theo công đoạn và chỉ tiêu. |
| Lỗi nguyên vật liệu | Đếm dòng lỗi IQC theo chỉ tiêu. |
| Chi tiết lỗi IQC/IPQC | Lấy trực tiếp dòng lỗi theo chứng từ và nguồn IQC/IPQC. Mẫu trực tiếp rỗng. |

Qwen backend khớp SQL **10/10 mẫu**, gồm tám mẫu có dữ liệu và hai mẫu rỗng. Danh tính không hợp lệ không nhận dữ liệu. Golden dry-run **205/205**, dùng staging với truy hồi vector tắt trong tiến trình kiểm. [Kết quả từng ca](mes-qc-batch-10-live.json)

Auto-review chặn cập nhật grant mặc định của vai trò Sản xuất và QC. Đợt này chỉ kiểm bằng grant IT.ERP trong tiến trình thử, không đổi grant mặc định hoặc grant Open WebUI. Mười báo cáo còn chờ so kết quả với lưới 3SERP; riêng thử khuôn và chi tiết lỗi IQC/IPQC cần thêm ca có dữ liệu trong phạm vi được cấp.

## Đợt 10 màn khuôn, sản lượng và chất lượng

- Hồ sơ khuôn tra theo một đơn vị và một mã khuôn. Tổng kết sản lượng tra một dây chuyền theo ngày bắt đầu phiên, gồm hoàn thành, NG trong sản xuất và bỏ shot. Chưa bao gồm NG sau sản xuất của báo cáo tổng kết gốc.
- Tuyển chọn gồm lỗi phát sinh theo ngày ghi nhận, số chưa xử lý và kết quả theo phiếu, cùng lượng NG nhóm theo tháng tạo phiếu. Báo cáo chưa xử lý trừ lượng OK và lượng NG đã xử lý theo phiếu và vật tư. Các báo cáo tuyển chọn giới hạn một đơn vị, mã hàng và kỳ.
- IQC và IPQC gồm bảng kê đầu phiếu và tỷ lệ dòng lỗi mã 3 theo chỉ tiêu. Tử số và mẫu số tính trong cùng đơn vị, mã hàng và kỳ yêu cầu. Đây là tỷ lệ dòng kiểm tra, không quy đổi thành tỷ lệ số sản phẩm lỗi. Báo cáo bài kiểm tra trả cấu hình và giới hạn chỉ tiêu theo mã hàng và đơn vị.
- SQL và Qwen backend khớp 10/10 mẫu, 44 dòng ở tám ca có dữ liệu và hai ca lỗi tuyển chọn rỗng. Golden dry-run đạt 215/215 với truy hồi vector tắt trong tiến trình thử. [Kết quả từng ca](mes-qc-batch-10-third-live.json)
- Giữ quyền vai trò và tài khoản Open WebUI. Báo cáo mới đòi hỏi quyền đích danh và kiểm đơn vị từ danh tính ERP. Chưa so giá trị cùng kỳ trên lưới 3SERP và chưa kiểm tài khoản Open WebUI thật.

## Đợt 4 màn đóng thùng/tem còn lại và chốt màn số shot bất thường

- Đóng thùng theo serial sản phẩm (`MESBKDTDG` -> `mes_packing_serials_period`): nối `mes_oi_confirm -> mes_oi_dong_thung -> mes_oi_dong_thung_eero` theo một dây chuyền và kỳ tối đa 31 ngày, khử trùng lặp `serial_tem_thung` trước khi nối bảng 40M dòng và kiểm đơn vị qua `mflist_line.branch_code` (không đoán dây chuyền từ serial). Mẫu `DC_SXLT_EERO_57` kỳ `03–04/12/2026`: 2 ngày (`131` thùng / `3.133` serial và `137` thùng / `3.278` serial).
- Gộp, tách thùng (`MESBKGopTachThung` -> `mes_carton_merge_split_period`): đọc `intem_carton_log` theo đơn vị, mã sản phẩm và kỳ tối đa 31 ngày, kiểm phạm vi đơn vị qua `mes_oi_dong_thung -> phlsx.ma_dvcs` bằng `EXISTS` để không nhân dòng. Mẫu `001` / `QC7-6447-000` kỳ `10–14/12/2026`: ngày `12/12` có `21` lượt gộp/tách, `7` tem thùng cũ sang `21` tem thùng mới.
- Đóng thùng theo nhân viên đứng máy (`MESBKDongThung` -> `mes_packing_by_operator_period`): tái hiện đúng quy tắc gán theo khoảng thời gian đứng máy trong cùng phiên OI (`mes_oi_dong_thung` + `mes_oi_nv_dung_may`), chỉ xuất `operator_code` (không xuất họ tên/PII) và tách riêng cột `shared_carton_count` cho các thùng có nhiều nhân viên đứng chung cùng thời điểm để tránh cộng nhầm giữa các nhân viên. Mẫu `DUC-0233` ngày `14/12/2026`: 5 dòng nhân viên/sản phẩm, trong đó 3 nhân viên đứng chung 2 thùng (`308` SP) được gắn cờ `shared_carton_count = 2`.
- Tem theo tình trạng phiếu tuyển chọn (`QCBKTemTheoPhieuTCHH` -> `mes_qc_sort_labels_period`): đọc `phtchh -> cttchhct`, đối chiếu `cttchhok` (`OK`), `cttchhsering` (`NG`, sửa lỗi điều kiện `stt_rec` trên hàm gốc) và `CHUA_PHAN_LOAI` theo một đơn vị, mã hàng và kỳ ngày tạo phiếu tối đa 31 ngày. Mẫu `001` / `RC4-4320-000` ngày `25/07/2025`: phiếu `001-2507-000001`, `CHUA_PHAN_LOAI`, `331` tem, tổng lượng `1.655`.
- Báo cáo số shot bất thường (`MESBCSoShotBatThuong`): **bị chặn do kiến trúc đa DB** — hàm `bcsoshotbatthuong` gọi `lib.dblink` sang DB riêng `HTMP_3SIOTHUB_DATA` (`iothub_check_data_production`), còn bảng `iot_data_production` cục bộ trong `3SERP_HTMP_DATA` đã dừng cập nhật từ `2023-07-17`. Không triển khai truy vấn xuyên DB khi chưa có kết nối/bảng chỉ đọc được cấp phép cho `HTMP_3SIOTHUB_DATA`.
- Kiểm chứng: SQL chỉ đọc + Qwen backend khớp **4/4 mẫu** (**9/9 dòng**), danh tính ERP không hợp lệ trả `0` dòng trên cả 4 báo cáo, `supersedes_semantic_datasets` chặn gọi nhầm hợp đồng semantic cũ, Golden dry-run đạt **219/219**, kiểm cấu hình **7 role** đạt với **69 hợp đồng + 65 báo cáo**, đã `docker compose restart open-webui` (`healthy`). Giữ nguyên quyền vai trò mặc định và grant Open WebUI. [Kết quả từng ca](mes-qc-batch-4-final-live.json)

## Đối chiếu trực tiếp lưới 3SERP UI (nhóm hàm an toàn không ghi bảng thường)

Đã rà `pg_proc` cho toàn bộ 44 hàm ứng viên trước khi chạy UI: **31/44** hàm chỉ dùng bảng tạm/đọc, **13/44** hàm có câu lệnh ghi ngoài bảng tạm (`tmp_saveparam`...) nên giữ nguyên không chạy trên UI. Qua tunnel CDP (`127.0.0.1:19224`) trên tab `/Solution/MES/` với tài khoản `IT.ERP`, đã đối chiếu trực tiếp lưới jqGrid cho thêm **7 màn** (cùng OEE là **8/44** màn đã đối chiếu lưới 3SERP trực tiếp):

| Màn (`menu_id`) | Bộ lọc 3SERP | Kết quả lưới 3SERP | Kết quả chatbot SQL / Qwen | Kết luận |
| --- | --- | --- | --- | --- |
| `BKCTQCDmvt` | `001`, `4FF006101` | `1` dòng: `CD_DUC`, `BKT-4FF006101`, `D1`, Min `99,2000`, Max `99,4000` | `1` dòng: `CD_DUC`, `BKT-4FF006101`, `D1`, `99,2` – `99,4` | **Khớp 100%** |
| `MESBKDangKyNG` | `DUC-0002`, `01–14/12/2026` (`00:00–23:59`) | `8` nhóm có NG, tổng `158` NG (`14` dòng phiên) | `8` nhóm có NG, tổng `158` NG | **Khớp 100%** |
| `MESBKSetup` | `DUC-0233`, `01–14/12/2026` (`00:00–23:59`) | Tổng `tg_setup = 452,39`, tổng `tg_phatsinh = 206,42` (`33` dòng gồm dòng phát sinh tách) | `setup_minutes = 452,39`, `incident_minutes = 206,42` (`27` lượt setup) | **Khớp 0,00 phút** |
| `MfBCTGDC` | `DUC-0002`, `01–14/12/2026` (`00:00–23:59`) | `8` sự kiện, `1.533,9528` phút (`C15`: 2 / `637,14`, `A1`: 4 / `423,52`, `C17`: 1 / `362,37`, `C25`: 1 / `110,92`) | `8` sự kiện, `1.533,95` phút, khớp cả 4 nhóm lý do | **Khớp 100%** |
| `MESBCNSVH` | `DUC-0001`, `01–14/12/2026` | `25` lượt đứng máy trên `9` phiên (`tg` trên lưới làm tròn số nguyên từng dòng) | `25` lượt đứng máy trên `9` phiên (`19.421,11` phút chính xác) | **Khớp 100% số phiên & lượt** |
| `MESBKDongThung` | `DUC-0233`, `14/12/2026` (`00:00–23:59`) | `22` dòng chi tiết (`18` thùng): `HP0207`: 1, `HP3188`: 2, `HP3267`: 15, `HP4312`: 2, `HP4322`: 2 | `22` dòng: khớp đủ 5 mã NV và cờ `shared_carton_count = 2` cho 3 NV đứng chung | **Khớp 100%** |
| `QCBKTemTheoPhieuTCHH` | `001`, `RC4-4320-000`, `25/07/2025` (`00:00–23:59`) | `totalItems = 331` tem | `label_count = 331`, tổng lượng `1.655` | **Khớp 331/331 tem** |

Ghi nhận biên kỳ trên `BKDGDT` (`DUC-0233`, `14/12/2026`): lưới trả `18` thùng (gồm 3 thùng đóng ngày `14/12` thuộc phiên bắt đầu ngày `13/12`), trong khi `mes_packing_cartons_period` lọc theo ngày bắt đầu phiên (`mes_oi_confirm.create_date = 2026-12-14`) trả `15` thùng.

Đợt đối chiếu lưới 3SERP tiếp theo trên nhóm hàm an toàn xác nhận thêm **13 màn** (nâng tổng lên **21/44** màn đã đối chiếu trực tiếp lưới 3SERP gồm OEE): `MESBCThuHoiNVL` (`1` dòng), `MESBKNGLinhKien` (`7` dòng), `MESBKCBSX` (`1` hồ sơ `A1000000030069713OIP`), `MESBKWO` (`1` dòng `HF9C529` / `1.920`), `MESBKBoSungShot` (`3` dòng), `MESBKCTBoShot` (`1` dòng), `QCBCTKCDXL` (`1` phiếu `001-2507-000001` / tồn chưa xử lý `1.655`), `QcBcTLLoiNVL` (`16/16` chỉ tiêu; lưu ý ở chỉ tiêu `A9` lưới 3SERP lấy `so_lan_loi = 2 / tong_so = 1 = 200%`, còn báo cáo chatbot ghi rõ tính tỷ lệ dòng lỗi `1/1 = 100%`), `QCBCTHSLMLSPTT` (`0/0` rỗng), `QcBcTLLoiTP` (`20/20` chỉ tiêu, `tong_so = 2`), `QcBcTHLoiTP` (`1/1`), `QcBcTHLoiNVL` (`1/1`) và `QcBkctloi` (`0/0` rỗng). Ghi nhận khác biệt phạm vi/biên kỳ trên `MESBCDangKyNGByIdOI` (`4` dòng gồm phiên kéo qua ngày `08–10/12` vs `1` dòng lọc đúng ngày `08/12`) và `BCTKHSX` (lưới gốc là bảng pivot 8 chỉ tiêu KPI theo tháng). [Bằng chứng đối chiếu lưới](3serp-ui-grid-reconciliation-20261214.json)
