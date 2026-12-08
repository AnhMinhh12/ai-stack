# THÔNG SỐ CẤU HÌNH MÁY CHỦ AI STACK (NVIDIA GB10)

> **Vị trí file:** [`docs/THONG_SO_CAU_HINH_SERVER.md`](file:///home/admin/ai-stack/docs/THONG_SO_CAU_HINH_SERVER.md)  
> **Cập nhật:** 08/12/2026 | **Máy chủ:** AI Edge Server chuyên dụng nội bộ HTMP

---

## 1. THÔNG SỐ PHẦN CỨNG TIÊU BIỂU (HARDWARE)

| Hạng mục | Thông số kỹ thuật | Ghi chú |
| :--- | :--- | :--- |
| **GPU (Trợ lý AI)** | **NVIDIA GB10** (Kiến trúc **Blackwell**) | Driver `580.173.02`, CUDA `13.0`, kết nối trực tiếp C2C |
| **CPU (Xử lý)** | **20 Cores ARM** (10 nhân Cortex-X925 + 10 nhân A725) | Xung nhịp tối đa 3.9 GHz, 1 Socket |
| **Bộ nhớ RAM/VRAM** | **121.7 GiB Unified Memory** (LPDDR5X) | CPU và GPU dùng chung 1 thanh RAM vật lý |
| **Ổ cứng lưu trữ** | **3.7 TB NVMe PCIe SSD** | Tốc độ cao, phân vùng hệ thống `/` (Ext4) |
| **Hệ điều hành** | **Ubuntu 24.04.4 LTS (Noble Numbat)** | Bản 64-bit ARM64, Kernel `Linux 6.17.0-1031-nvidia` |
| **Mạng nội bộ (LAN)** | **`192.168.31.10`** (Cổng kết nối: `enP7s7`) | Cổng truy cập Web: HTTP (80) & HTTPS (443) |
| **Mạng quản trị VPN** | **`100.112.176.35`** (Tailscale Mesh VPN) | Phục vụ kỹ thuật và quản trị từ xa an toàn |

---

## 2. Ảnh chụp sử dụng tài nguyên ngày 08/12/2026

Số đo lúc 09:11 UTC bằng `free -h`, `df -h /`, `uptime` và `nvidia-smi`.

| Tài nguyên | Đang sử dụng | Còn trống khả dụng | Trạng thái & Đánh giá |
| :--- | :--- | :--- | :--- |
| **RAM hệ thống** | 47 GiB | 73 GiB khả dụng | Tổng 121 GiB theo `free -h`. Swap dùng 3,0/15 GiB. |
| **CPU** | Load average 8,46 / 8,53 / 8,81 | — | Cửa sổ 1, 5 và 15 phút trên máy 20 lõi. |
| **GPU Compute** | 0% tại thời điểm đo | — | 58 °C, 12,51 W. |
| **Phân vùng hệ thống** | 830 GiB, mức sử dụng 24% | 2,7 TiB | `/dev/nvme0n1p2`, tổng 3,7 TiB theo `df -h /`. |

---

## 3. CẤU HÌNH HẠ TẦNG AI & DỊCH VỤ DOCKER

* **Mô hình AI:** `Qwen/Qwen2.5-14B-Instruct` (Lượng tử hóa **FP8**, nạp hết ~17 GiB RAM).
* **Độ dài ngữ cảnh (Context Window):** **32,768 tokens** (~25.000 từ).
* **Engine suy luận:** **vLLM 0.28.0** (`--gpu-memory-utilization 0.25`, KV-Cache ~11.2 GiB, FlashInfer, Prefix Caching).
* **Cổng nghiệp vụ ERP:** Profile **`htmp-erp-agent-staging`** qua Pipe [`functions/htmp_erp_agent_pipe.py`](../functions/htmp_erp_agent_pipe.py) và `erp_ai/` (69 hợp đồng semantic + 20 báo cáo) kết nối PostgreSQL ERP/MES ở chế độ chỉ đọc (`read-only`).
* **Hạ tầng Docker:**
  1. `nginx-gateway`: Reverse proxy, SSL, mở cổng 80/443 ra mạng LAN.
  2. `open-webui`: Giao diện Open WebUI tùy biến LibreOffice (`htmp-erp-agent-staging` và luồng GPT).
  3. `vllm-engine`: LLM Inference Server nội bộ (port 8000).
  4. `qdrant-vector-db`: Vector DB cho tài liệu và chỉ mục semantic `htmp_erp_semantic_catalog` (`BAAI/bge-m3`, port 6333).
  5. `redis-broker-cache`: Hàng đợi WebSocket & session/state Open WebUI (port 6379; không dùng Celery worker hay semantic response cache).
  6. `tika`: Trích xuất nội dung văn bản PDF, Word, Excel (port 9998).
  7. `langfuse-server` & `langfuse-db`: Giám sát và đo lường độ trễ câu trả lời AI.

> **Dịch vụ ngày 08/12:** `docker compose ps` ghi nhận 9 dịch vụ healthy, gồm registry, Nginx, Open WebUI, vLLM, Qdrant, Redis, Tika, Langfuse và DB Langfuse. [Production gate và tiêu chí tải](../RUNBOOK.md)
