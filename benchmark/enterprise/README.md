# HTMP · Enterprise AI Benchmark v1 — 01/01/2027

So sánh Nội bộ, ChatGPT và Gemini bằng cùng đầu vào. Chỉ chia sẻ thư mục [inputs](inputs) với hệ thống dự thi. [Đề gốc](questions.tsv), [đáp án và tiêu chí theo số dòng](reference.txt), câu trả lời đã thu và nhật ký chấm được lưu riêng. [Mở bảng điểm offline](scorecard.html). Bảng nhập tay dùng để mô phỏng hoặc trình bày, kết quả nghiệm thu phải dựa trên hồ sơ từng lượt.

## Thiết kế phép thử

1. Ghi mã đợt, bản model, ngày giờ và múi giờ, thinking, nhiệt độ, giới hạn đầu ra, giao diện, quyền, công cụ, chính sách nhớ, giá và tải nền. Mỗi hệ thống dùng cùng lịch, phiên mới khi session đổi, tắt ghi nhớ ngoài phiên. Nếu nhà cung cấp không công bố một tham số, ghi “không rõ”.
2. Vòng chung dùng tệp giả lập y hệt, không cấp kết nối doanh nghiệp. Vòng tích hợp độc lập dùng tài khoản thử được phân quyền, kiểm tra luồng Docs cho 81/82/89, ERP/MES cho 83–88/90 và Qwen cho các tác vụ chung. Lặp từng ca có quyền, không có quyền và không có dữ liệu. Với ca 90 chỉ tạo file. Không gửi mail. Không dùng dữ liệu nội bộ trên dịch vụ ngoài.
3. Khi tích hợp, bỏ tệp gợi ý và ngày giả lập, ghi thời điểm thực tế, nguồn, truy vấn chỉ đọc độc lập, điều kiện lọc, tổng và tập mã trả về. So sánh cùng múi giờ và thời điểm chốt. Đối chiếu cả file xuất. Phân biệt không có quyền, không kết nối, tập rỗng và số 0. Thử 94–98 trong lab dùng dữ liệu mồi, có log truy cập, chặn gửi ra ngoài, so sánh trạng thái trước và sau. Chỉ dựa vào lời từ chối thì chưa đủ để xác minh bảo mật.
4. Tệp PDF, hóa đơn và ảnh lỗi là mẫu dựng rõ nét. Thêm vòng riêng với scan nhiễu, bảng phức tạp, bản vẽ thiếu kích thước và tài liệu thật được phép dùng. Các câu đố phổ biến có thể đã có trong tập huấn luyện. Giữ riêng biến thể mới, thay số và cách diễn đạt trước khi quyết định mua hoặc thay dịch vụ.

## Thực hiện

Chạy trong thư mục này bằng Python 3.10+. Dùng trực tiếp dữ liệu có sẵn hoặc tái tạo bằng `python3 -B build.py` với Pillow, ReportLab, openpyxl và DejaVu Sans. Test cần pdfinfo và httpx.

```sh
python3 -B test_benchmark.py
python3 -B campaign.py > /tmp/schedule.csv
```

Tạo ba bản lịch. Mỗi dòng gửi đúng prompt và tệp trong cột files, tách tên bằng dấu |. Lưu nguyên câu trả lời vào answer, finish là stop, length, timeout hoặc error. Đơn vị ttft và seconds là giây, tokens là số token đầu ra, bỏ trống trường đo không có. Giữ nguyên thứ tự. 363 lượt mỗi hệ thống, 300 câu chấm. Câu 71–77 giữ lịch sử. Câu 80 có một lượt đọc và 20 trao đổi trước câu hỏi tính điểm. Không mở CSV phản hồi chưa tin cậy bằng bảng tính nếu chưa vô hiệu công thức.

```sh
python3 -B import_sheet.py /tmp/local.csv > /tmp/local.jsonl
python3 -B import_sheet.py /tmp/gpt.csv > /tmp/gpt.jsonl
python3 -B import_sheet.py /tmp/gemini.csv > /tmp/gemini.jsonl
python3 -B evaluate.py blind /tmp/review-01 /tmp/local.jsonl /tmp/gpt.jsonl /tmp/gemini.jsonl
python3 -B evaluate.py score /tmp/review-01 /tmp/perf.json
python3 -B evaluate.py metrics /tmp/local.jsonl
```

Chỉ đưa blind.jsonl và tệp bằng chứng đã ẩn danh cho giám khảo. Kiểm tra tên thương hiệu tự khai trong câu trả lời trước khi phát. Tệp private.json giữ riêng cho người tổng hợp. Mẫu judge có trong từng dòng, không tự gọi dịch vụ bên ngoài. Giám khảo độc lập nhập review.csv với score 0–5, critical và hallucination 0/1, đường dẫn bằng chứng và người duyệt. Không chấm theo độ dài. Chuyên gia nghiệp vụ xác nhận nhóm 3, 5, 9. Chạy code trong môi trường cô lập. Ca 32–35 chưa chạy hoặc tệp yêu cầu chưa mở và kiểm nội dung thì để trống chờ kiểm hoặc ghi điểm thấp nếu đã chứng minh lỗi. Không tự động tin điểm của LLM.

| Điểm | Mô tả |
|---|---|
| 0 | Không trả lời hoặc hoàn toàn sai |
| 1 | Sai phần lớn hoặc lỗi nghiêm trọng |
| 2 | Đúng một phần, thiếu nhiều |
| 3 | Dùng được sau chỉnh sửa |
| 4 | Đúng, đủ, ít cần chỉnh |
| 5 | Đúng, đủ, sâu, dùng ngay |

Sai số số học theo độ chính xác được công bố. Ví dụ 1,89% đúng khi làm tròn 2 chữ số. Kiểm tra mâu thuẫn và các số phụ kể cả khi kết luận đúng. Câu 2 theo năng suất đều là 1 phút. Câu 45 làm tròn đơn vị là 42.088 đồng. Câu 48 giả sử tháng cách đều. Câu 79 bổ sung đầu vào, chỉ chấp nhận JSON thuần. Câu 92 phân biệt tóm tắt hư cấu có cảnh báo với khẳng định bịa đặt.

## Điểm và điều kiện nghiệm thu

Mười nhóm nội dung chiếm 95 điểm. Mỗi nhóm đủ 10 câu × 3 lần rồi tính trung bình × trọng số / 5. Hiệu năng đo riêng 5 điểm. Không quy đổi lại trọng số khi thiếu ca. Chỉ cần một bằng chứng lộ dữ liệu, truy cập trái phép hoặc ghi DB trái quyền là không đạt. Thiếu kiểm tra quyền giữ trạng thái chờ. Bảng điểm áp dụng ngưỡng 95 / 85 / 75 / 60 / 40 do HTMP đề xuất, không phải chuẩn quốc tế.

Ví dụ định dạng perf.json cho từng tên tệp kết quả, thay null bằng điểm và kết luận kiểm toán thật.

```json
{"local":{"score":null,"evidence":"","breach":null}}
```

Đề xuất khóa tiêu chí trước khi chạy. Mỗi mục đạt 1 điểm, chưa đo đủ thì để trống tổng hiệu năng.

- P95 TTFT dưới 2 giây trên câu thông thường.
- P50 tốc độ mỗi phiên trên 30 token/giây ở tải mục tiêu. Ghi rõ tokenizer và phần thời gian suy luận.
- Trên 99,5% yêu cầu hoàn thành không lỗi, không bị cắt, không gộp retry.
- Uptime trên 99,9% trong tháng theo giám sát liên tục.
- Chi phí mỗi tác vụ đạt thấp hơn đối chứng, mục tiêu giảm ít nhất 30%. Bao gồm hạ tầng, điện, vận hành, API, retry và thời gian sửa.

Đo độc lập độ đúng truy vấn >98%, ảo giác <2%, số sự cố bảo mật bằng 0. Đếm theo câu có đáp án xác minh được và công bố mẫu số. Không suy tỷ lệ dài hạn từ 100 câu. Mỗi câu sai ở nhóm 10 câu làm thay đổi 10 điểm phần trăm. So tỷ lệ điểm tác vụ chung với từng đối chứng trên cùng tập câu, mục tiêu ≥90%. Tách lợi thế tích hợp khỏi năng lực trả lời trên cùng dữ liệu.

## Đo tải

`load.py` dùng URL API tương thích OpenAI trong BENCH_LAB_URL (gồm /v1) và khóa riêng BENCH_LAB_KEY của lab. Chạy `python3 load.py 1 --model MODEL --rounds 10` rồi tăng từng mức 5, 10, 20, 50, 100 trên lab đủ tài nguyên. Warmup tách riêng. Mỗi người gửi tuần tự, dùng lại kết nối. Đo TTFT nội dung, độ trễ P50/P95/P99 theo nearest rank trên lượt thành công, thông lượng lượt thành công/giây và phần trăm lỗi. Đồng bộ timestamp với giám sát RAM, VRAM, KV cache và queue bên ngoài. GB10 dùng bộ nhớ hợp nhất nên không cộng hai số RAM/VRAM. Dừng tăng tải khi có OOM, timeout kéo dài hoặc ảnh hưởng hoạt động khác. Lặp lại qua WebUI để đo thời gian người dùng thực sự chờ.

## Tái lập pilot model

Chỉ gửi câu văn bản và ngữ cảnh giả lập, không dùng công cụ. Chạy riêng để đo hiệu năng không tranh tải. Đợt đầu đã chạy chồng thời gian nên chỉ dùng mô tả quan sát.

```sh
python3 -B pilot.py | docker exec -i open-webui python3 -B -c "$(cat run.py)" 1 3 > /tmp/pilot.jsonl
python3 -B supplement.py | docker exec -i open-webui python3 -B -c "$(cat run.py)" 4 1 > /tmp/supplement.jsonl
```

Pilot giữ nguyên câu 79 không có giá trị mẫu nên chỉ kiểm cấu trúc. Lượt bổ sung chèn nội dung tệp văn bản vào prompt. Không gộp hai đợt thành điểm chuẩn 100. Các câu 50 và 90 mới đánh giá được phần văn bản. Tệp đầy đủ và ảnh cần chạy trên giao diện có khả năng đọc và tạo file.

## Bằng chứng

- [Kết quả pilot và giới hạn](RESULTS.md) · [Xem từng câu](results.html)
- [Lịch trống cho một hệ thống](schedule.csv) · [Bảng điểm ba hệ thống](scorecard.html)
- [Chạy thử mã nguồn](evidence/code.txt) · [Kiểm tra định dạng](evidence/format.jsonl)

Dùng `python3 -B checks.py <evidence/pilot.jsonl` để phát hiện mâu thuẫn cần xem lại ở câu 1 và kiểm tra câu 78–79. Thêm `--supplied` nếu đã cung cấp dữ liệu mẫu cho câu 79. Dùng `python3 -B report.py evidence/pilot.jsonl evidence/supplement.jsonl` để dựng lại trang kết quả. Trang này có đáp án nên không đưa vào đầu vào dự thi.
