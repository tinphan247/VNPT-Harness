# Kế hoạch Triển khai Chi tiết & Bộ Quy tắc Tối ưu 100/100 — Track 2: The Builder

> [!IMPORTANT]
> Tài liệu này được xây dựng dựa trên kết quả **đọc trực tiếp mã nguồn** của `track2` CLI (`cli.py`, `pack.py`, `integrity.py`, `mtime.py`), thư viện **`harbor==0.27.0`** (`BaseAgent`, `TrajectoryValidator` chuẩn `ATIF-v1.8`), mã chấm điểm **`grade.py`** của 6 bài mẫu và toàn bộ **100 task Public** đã giải nén tại `C:\Users\tung1\.gemini\antigravity\scratch\track2-builder`.

---

## I. Phân tích Giải phẫu Bộ Đề & Công thức Điểm Chung cuộc

### 1. Trọng số điểm xét giải (Quyết định 100% ở Vòng 2 – Private Test)
- **Độ chính xác (`70%`):** Tỷ lệ vượt qua toàn bộ `check` và `gate` của bộ chấm tự động (`grade.py`) trên bộ đề ẩn.
- **Độ ổn định (`20%`):** Hoàn thành đúng cùng 1 nhiệm vụ qua **cả 3/3 lượt chạy độc lập**. *(Nếu chỉ đúng 2/3 lượt, điểm ổn định của task đó mất trắng).*
- **Hiệu quả sử dụng token (`10%`):** Mức tiết kiệm tổng `prompt_tokens + completion_tokens` (chỉ tính các request HTTP 200 thành công) trên các task hoàn thành.
- **Tie-breaker:** Bằng điểm thì đội **nộp bản cuối sớm hơn** trong ngày `31/12/2026` xếp trên.

### 2. Giải phẫu thực tế 100 Task Public (37 họ bài toán chia thành 4 Chế độ Môi trường)
Qua quét tự động toàn bộ `docker-compose.yaml` và `instruction.md` của 100 task Public, hệ thống **bắt buộc phải xử lý đúng 4 chế độ môi trường** sau:

| Chế độ Môi trường | Số lượng (Public) | Cơ chế kỹ thuật thực tế phát hiện từ Kit | Các họ bài tiêu biểu |
| :--- | :---: | :--- | :--- |
| **1. `PLAIN_CLI`** *(Container đơn)* | **38 task** | Chỉ có container `main`. Xử lý Excel (`.xlsx`), CSV, bảng mã cũ (`TCVN3`, `VNI`), đọc ảnh hóa đơn viết tay/PDF scan, phân tích `.log.gz`, khôi phục `.tar.gz`, rà PII, sửa `.conf`. | `d2.bang-cong-luong`, `d3.chuyen-du-lieu-cu`, `d3.phan-tich-nhat-ky`, `d4.hoa-don-viet-tay`, `d4.trich-cong-van` |
| **2. `BIZ_WEB`** *(Web/Mail nội bộ)* | **39 task** | Dịch vụ `track2-biz-app` cổng `8080` (`shop.local`, `mail.local`...). Đã đăng nhập sẵn qua cookie ở `/app/.session`. Có quy chế `.pdf`/`.png` đi kèm. | `d1.cap-nhat-gia-hang-loat`, `d1.dieu-chinh-ton-kho`, `d5.don-hang-b2b`, `d5.ho-so-du-thau`, `d6.hoan-tien` |
| **3. `GUI_HTTP`** *(Desktop qua REST API)* | **11 task** | Dịch vụ `track2-gui-desktop` tại `http://gui.local:8000`, Bearer token ở `/app/.gui_token`. Chụp màn hình `GET /v1/screenshot` (`1280x720`), thao tác `POST /v1/action` (`click`, `double_click`, `drag`, `type`, `key`, `scroll`, `wait`). Thu thập `/out/action_log.jsonl`. | `d1.duyet-phieu-chi-gui`, `d5.cap-nhat-thong-tin-khach`, `d5.chon-nha-cung-cap`, `d6.duyet-nghi-phep`, `d6.han-muc-cong-no` |
| **4. `GUI_X11`** *(Desktop qua X11 `:99`)* | **12 task** | Dịch vụ `track2-gui-service` (`network_mode: none`) vẽ thẳng lên Xvfb `DISPLAY=:99` (`1280x800`) qua volume `/tmp/.X11-unix`. Tương tác bằng `import -window root` + `xdotool`. | `d2.duyet-chi-quy`, `d2.duyet-don-nghi-phep`, `d4.doi-chieu-nhap-kho`, `d4.xem-bao-cao`, `d4.xem-hop-dong`, `d4.xem-tim-hoa-don` |

---

## II. Bộ Quy tắc Sống còn ("Hard Rules") — Vi phạm 1 lỗi = 0 điểm hoặc Loại

> [!CAUTION]
> Các quy tắc dưới đây được trích trực tiếp từ các hàm `g.gate(...)` trong `grade.py`, `pack.py` của `track2`, và `Submission Guideline Vòng 2`. Mọi thành phần code của Harness phải tuân thủ tuyệt đối.

### Nhóm A — Quy tắc Bảo toàn Điểm trước Bộ chấm (`grade.py` Hard Gates)
1. **RULE A1 — Cấm làm bẩn thư mục dữ liệu gốc (`Input Integrity Gate`):**
   - Bộ chấm dùng `inputs_intact(...)` và `tree_changed(...)` băm SHA256 toàn bộ `/app/files/`, `/app/du_lieu_cu/`, `/app/backup/`. Chỉ cần tạo nhầm 1 file tạm, file lock của Excel, hoặc sửa nhầm file gốc (trừ khi đề ghi rõ *"ghi vào cột D của `/app/files/data.xlsx`"*), **`g.gate` sẽ đánh trượt toàn bộ bài về `0.0` điểm**.
   - *Thực thi:* Mọi script nháp, ảnh chụp màn hình, file trung gian **chỉ được ghi vào `/tmp/agent_work/`** trong container task. Ngay đầu mỗi lượt chạy, chụp bản sao lưu `/app/files/` ra `/tmp/agent_backup/` để đối chiếu và khôi phục nếu cần.
2. **RULE A2 — Cấm gây tác động phụ lên Database (`DB Diff Gate`):**
   - Trên tất cả bài `BIZ_WEB` và `GUI`, bộ chấm xuất `/out/db_diff.jsonl` và kiểm tra `diff.violations(gold['allowed_changes'])`.
   - Với bài **chỉ tra cứu**: bất kỳ request `POST/PUT/DELETE` nào làm thay đổi DB đều khiến bài bị **0 điểm**.
   - Với bài **cập nhật/duyệt đơn**: sửa nhầm đơn lẽ ra phải `REFUSED`, chạm vào phiếu của phòng ban khác, hoặc gửi trùng 2 email cho cùng 1 ứng viên đều khiến `g.gate('khong_tac_dong_phu')` đánh **0 điểm**.
   - *Thực thi:* Luôn đọc hết quy chế (`.pdf`/`.png`) + toàn bộ dữ liệu liên quan về `/tmp/agent_work/`, tính toán & kiểm tra chéo bằng script Python trước, chỉ phát lệnh `POST` / bấm nút `Duyệt` **đúng 1 lần duy nhất** cho các bản ghi đã xác nhận hợp lệ.
3. **RULE A3 — Ghi file kết quả nguyên tử & chuẩn kiểu dữ liệu (`Atomic & Exact Schema`):**
   - Luôn ghi ra `/tmp/agent_work/out.tmp` rồi `mv` sang `/app/output/...` để không bao giờ để lại file JSON/CSV cụt dở khi hết giờ.
   - Tiền VNĐ và số lượng trong JSON phải là kiểu số nguyên `int` (`1250000`, không ghi chuỗi `"1.250.000"`), mã đối tượng viết hoa đã `strip()`, CSV mã hóa `UTF-8` đúng thứ tự cột mẫu và không dư dòng trống cuối bảng.
4. **RULE A4 — Tuân thủ tuyệt đối luật GUI ("Chỉ làm qua màn hình"):**
   - Với 23 bài `GUI_HTTP` và `GUI_X11`, chỉ được đọc thông tin trên GUI qua ảnh chụp màn hình và tương tác bằng API chuột/bàn phím (`/v1/action` hoặc `xdotool`). Tuyệt đối không chọc vào tiến trình/memory/socket nội bộ khác.

### Nhóm B — Quy tắc Hợp đồng `Harbor 0.27.0` & `track2` CLI
5. **RULE B1 — Chuẩn lớp `BaseAgent` & Chọn mô hình theo hậu tố tên:**
   - Khai báo `MODEL_CONNECTION = Terminus2.MODEL_CONNECTION` và `capabilities = AgentCapabilities(base_url=True, atif=True)`.
   - Đọc danh sách mô hình từ `os.environ["VNPTAI_MODELS"].split(",")` và ánh xạ theo hậu tố (`"v-flash"`, `"v-swift"`, `"v-pro"`). **Tuyệt đối không** dùng cố định `self.model_connection.model_id` vì ở Vòng 2 BTC đổi thứ tự đưa `v-flash` lên đầu!
   - Bắt buộc dùng **`AsyncOpenAI`** (dùng client đồng bộ sẽ chặn đứng các task chạy song song trong cùng tiến trình Harbor).
6. **RULE B2 — Ghi `trajectory.json` chuẩn `ATIF-v1.8` ngay sau mỗi bước:**
   - Sử dụng trực tiếp Pydantic model `harbor.models.trajectories.Trajectory` để xuất `self.logs_dir / "trajectory.json"` **sau từng bước gọi LLM** (ghi nguyên tử qua file tạm) kèm `response.id` trong `Step.extra = {"response_id": response.id}` và cập nhật `context.n_input_tokens`, `context.n_output_tokens`, `context.model_usage`. Lượt thiếu `agent/trajectory.json` bị coi là không hợp lệ.
7. **RULE B3 — Chống rò rỉ API Key & Khống chế dung lượng gói nộp `< 200 MB`:**
   - `track2 submit pack` quét từng byte trong thư mục `jobs/<batch_id>` để tìm `VNPTAI_API_KEY`. Tuyệt đối không chạy lệnh `env`, `printenv`, `set` mà lưu thẳng vào log, và cài bộ lọc xóa chuỗi key (`redact_secrets`) trước mọi thao tác ghi log/trajectory.
   - Không lưu ảnh chụp màn hình PNG thô vào `self.logs_dir` (100 task tối đa 200 MB $\rightarrow$ trung bình `< 2 MB/task`, chỉ lưu text trajectory gọn nhẹ).
8. **RULE B4 — Không chạm vào thư mục `tasks/` và `track2.json`:**
   - Mỗi lượt chạy ghi `task_checksum` (SHA256 cả cây thư mục task). Sửa nhầm 1 byte trong `tasks/` sẽ khiến task đó bị 0 điểm.

### Nhóm C — Quy tắc Sandbox Khắc nghiệt của Vòng 2 (`Private Test` – 31/12/2026)
9. **RULE C1 — Thiết kế 100% Offline, Read-Only, Non-Root (`uid 65534`):**
   - Container Harness chạy với `--network none --read-only --user 65534:65534 --cpus 2 --memory 4g`, chỉ ghi được vào `/tmp` (1 GB), `/work` (1 GB, là `HOME`) và `self.logs_dir`.
   - Container Task ở Vòng 2 **cũng không có mạng ngoài (không PyPI, không Debian apt)**. Mọi thư viện/script hỗ trợ (ví dụ bộ đọc PDF/Excel/ảnh/GUI helper) phải cài sẵn trong image Harness hoặc đóng gói sẵn wheel trong `/harness/vendor_wheels/` để `upload_file` sang `/tmp/` của container task khi cần.
10. **RULE C2 — Khớp mã nguồn 1:1 giữa `code.zip` và `WORKDIR` của Docker Image:**
    - Dựng script build duy nhất tạo đồng thời `image.tar.gz` (`<= 2 GB`, `linux/amd64`, `python:3.12`, `harbor==0.27.0`) và `code.zip` (`<= 1 GB`, kèm `submission.json` và `bao_cao_ky_thuat.pdf <= 5 trang`) từ cùng một thư mục sạch không chứa `.env.team`.
11. **RULE C3 — Quản lý Timeout, Rate Limit (429) & Không bao giờ để Harness Crash:**
    - Đặt `timeout=75`, `max_retries=1` cho mỗi request `AsyncOpenAI` (tránh mặc định 10 phút làm treo chết cả task).
    - Khi gặp `429 RateLimitError`, tính thời gian chờ sang đầu phút kế tiếp (`60 - (time.time() % 60) + 1.5s`) hoặc chuyển sang model còn quota; khi gặp `500`, kiểm tra `error.message` (rút gọn context hoặc sửa tham số) trước khi gọi lại.
    - Đặt **Soft-Timeout Guard ở phút thứ 8.5 (`510s / 600s`)**: buộc Agent dừng mở rộng, chốt kết quả tốt nhất hiện có ra `/app/output/` để ăn điểm thành phần thay vì trắng tay khi chạm 600s.

---

## III. Kiến trúc Hệ thống `Agent Harness` + `In-Loop Red-Team`

```mermaid
flowchart TD
    Start["Nhận Task (instruction + environment)"] --> Recon["Pha 0: Zero-Token Recon (0 token)"]
    Recon -->|"Snapshot SHA256 /app/files + Nhận diện Mode"| Router{"Phân loại Chế độ"}

    Router -->|"PLAIN_CLI (38%)"| PlanCLI["Pha 1: v-pro / v-swift trích quy tắc & Schema đích"]
    Router -->|"BIZ_WEB (39%)"| PlanWeb["Pha 1: Đọc PDF quy chế + Crawl cấu trúc HTML/Session"]
    Router -->|"GUI_HTTP / GUI_X11 (23%)"| PlanGUI["Pha 1: Khởi tạo Unified GUI Controller + Đọc quy chế"]

    PlanCLI --> ExecCode["Pha 2A: v-flash sinh script Python tính toán tất định tại /tmp/agent_work"]
    PlanWeb --> ExecWeb["Pha 2B: Mô phỏng logic bằng Python -> Dry-run kiểm tra -> Thực thi POST đúng 1 lần"]
    PlanGUI --> ExecGUI["Pha 2C: Chụp ảnh nén/lưới tọa độ -> v-swift/v-pro điều khiển chuỗi thao tác GUI"]

    ExecCode --> RedTeam["Pha 3: In-Loop Red-Team Critic & Gate Verifier"]
    ExecWeb --> RedTeam
    ExecGUI --> RedTeam

    RedTeam -->|"Phát hiện lỗi Schema / File gốc bị chạm / UI chưa lưu"| Fix["Tự sửa lỗi có mục tiêu (Targeted Repair)"]
    Fix --> RedTeam
    RedTeam -->|"PASS 100% Gates"| Flush["Ghi nguyên tử /app/output + Chốt ATIF trajectory.json"]
```

### Chiến lược Phân bổ 3 Mô hình VNPT AI (Tối ưu đồng thời 70% Chính xác + 20% Ổn định + 10% Token)
1. **Pha 0 — Trinh sát không tốn Token (`Zero-Token Recon`):**
   - Trước lời gọi LLM đầu tiên, chạy 1 lệnh shell chỉ đọc để lấy: cây thư mục `/app`, kích thước/header của `.csv`/`.xlsx`, trích sẵn văn bản của `.pdf` (nếu là text PDF), kiểm tra sự tồn tại của `/app/.session`, `/app/.gui_token`, `DISPLAY=:99`.
   - **Hiệu quả:** Tiết kiệm ngay **3–5 vòng hội thoại đầu tiên (~12.000 – 20.000 token/task)** và giúp lập kế hoạch chính xác ngay từ lượt 1.
2. **Chiến lược điều phối mô hình (`temperature = 0.0` mặc định để tối đa điểm Ổn định 3/3):**
   - **`v-pro` (`reasoning_effort="medium"`):** Chỉ gọi **1–2 lần then chốt** ở bước đọc đề + đọc quy chế PDF phức tạp để xuất **Hợp đồng Thực thi (Execution Spec JSON)** (gồm: công thức nghiệp vụ, điều kiện biên/ngoại lệ, danh sách hành động được phép trên DB, định dạng chính xác của file đầu ra), hoặc khi Red-Team Critic báo bế tắc cần suy luận sâu.
   - **`v-flash` (`128K context`, tắt thinking cho bước đơn giản):** Chuyên viết script Python xử lý Excel/CSV/Log/Bảng mã cũ/HTML parsing và kiểm tra kết quả. Mọi phép cộng trừ tiền, lọc ngày tháng, join bảng **bắt buộc tính bằng Python**, tuyệt đối không để LLM tính nhẩm (đảm bảo chạy 3 lần ra đúng 1 đáp án 100%).
   - **`v-swift` (`64K context`):** Đảm nhận đọc ảnh chụp màn hình GUI (đã hạ độ phân giải/vẽ lưới tọa độ và crop vùng trọng tâm để giảm từ ~2.000 token xuống ~700–1.000 token/ảnh) và đọc ảnh hóa đơn viết tay/chứng từ có dấu chữ ký (đối chiếu chéo bằng `v-pro` với các trường số tiền/con dấu nhạy cảm).
3. **Quản trị Ngữ cảnh (`Context Compaction`):**
   - Không bao giờ giữ nguyên chuỗi ảnh base64 cũ trong `messages`: chỉ giữ ảnh của **bước hiện tại và tối đa 1 bước liền trước**; các ảnh cũ hơn thay bằng dòng tóm tắt trạng thái màn hình `<screen_state step=k>...</screen_state>`. Nhờ vậy 25 bước GUI vẫn chỉ tốn ~15K–25K token thay vì tràn mốc 64K!

---

## IV. Kiến trúc Kiểm thử Red-Team 3 Tầng (Áp dụng trước khi nộp bài)

Đúng định hướng bạn đề xuất từ kinh nghiệm dự án Web Advance, chúng ta xây một thư mục `redteam/` độc lập bên ngoài gói nộp để "tấn công" Harness qua 3 tầng trước mỗi lần chạy batch chính thức:

### Tầng 1: `In-Loop Red-Team Critic` (Chạy ngay bên trong Agent trước khi kết thúc mỗi Task)
Một module kiểm định tự động chạy trong container trước khi Agent trả quyền điều khiển:
- **Check 1 (Input Cleanliness):** So khớp SHA256 các thư mục đầu vào với bản chụp lúc bắt đầu; nếu lệch ngoài dự kiến $\rightarrow$ khôi phục ngay từ `/tmp/agent_backup/`.
- **Check 2 (Output Contract):** Parse thử `/app/output/answer.json` / `.csv` / `.xlsx`; kiểm tra encoding UTF-8, đủ khóa bắt buộc theo đề bài, không có `null`/`NaN` bất hợp lệ, kiểu số nguyên chuẩn cho tiền VNĐ, không thừa dòng.
- **Check 3 (State Persistence):** Với bài Web/GUI, đọc lại trang danh sách đơn/phiếu hoặc chụp 1 ảnh màn hình cuối để xác nhận trạng thái đã chuyển sang *"Đã duyệt / Đã hủy / Đã lưu"* (tránh lỗi bấm nút nhưng form báo lỗi đỏ chưa lưu).

### Tầng 2: `Chaos & Fault-Injection Red-Team` (Giả lập sự cố hạ tầng & Dữ liệu bẫy)
Dựng một Mock OpenAI Proxy cục bộ (`redteam/chaos_gateway.py`) để bắn thử Harness qua 6 kịch bản ác ý:
1. Trả lỗi `HTTP 429` liên tiếp trong 25 giây $\rightarrow$ kiểm tra Harness chờ sang phút mới mà không crash.
2. Trả lỗi `HTTP 500` và `503` xen kẽ $\rightarrow$ kiểm tra cơ chế fallback model (`v-pro` $\rightarrow$ `v-swift` $\rightarrow$ `v-flash`).
3. Trả `finish_reason = "length"` với `content = null` (do phần thinking ăn hết `max_tokens`) $\rightarrow$ kiểm tra Harness tự tăng `max_tokens` hoặc hạ `reasoning_effort` và gọi lại.
4. Trả `tool_calls` có chuỗi JSON `arguments` bị hỏng cú pháp hoặc sai tên tham số $\rightarrow$ kiểm tra Harness bắt `json.JSONDecodeError` và phản hồi lỗi về tin nhắn `tool` để model tự sửa, không văng exception.
5. Phản hồi treo quá 80 giây $\rightarrow$ kiểm tra timeout từng request cắt đúng lúc.
6. Đầu vào vượt 64K token $\rightarrow$ kiểm tra bộ cắt tỉa lịch sử hội thoại hoạt động mượt.

### Tầng 3: `Vòng 2 Sandbox & Consistency Red-Team` (Kiểm định trước giờ G 31/12)
Script `redteam/audit_submission.sh` tự động chạy 100% bài kiểm tra loại trực tiếp của BTC:
- Chạy container với đúng cờ khóa cứng của Vòng 2 (`--network none --read-only --user 65534:65534 --tmpfs /tmp:size=1g --tmpfs /work:size=1g --cpus 2 --memory 4g`).
- So khớp SHA256 từng file giữa `code.zip` và thư mục `WORKDIR` bên trong `image.tar.gz`.
- Quét tìm `VNPTAI_API_KEY`, `.env.team`, chuỗi bí mật trên cả `code.zip`, `image.tar.gz` và `jobs/`.
- Chạy `TrajectoryValidator` của chính `harbor==0.27.0` trên toàn bộ `trajectory.json` sinh ra.
- Chạy kiểm thử **`-k 3` (3 lượt lặp)** trên 6 bài `tasks/examples/` + bộ bài kiểm thử nội bộ đại diện cho cả 4 chế độ (`PLAIN_CLI`, `BIZ_WEB`, `GUI_HTTP`, `GUI_X11`) để đo: **Điểm chính xác**, **Tỷ lệ đồng nhất 3/3 lượt** và **Trung bình Token/Task**.

---

## V. Lộ trình Triển khai Thực chiến (Từ 28/12 đến 31/12/2026)

### Việc cần chuẩn bị ngay trên máy (15 phút đầu tiên)
Qua kiểm tra máy bạn vừa rồi: WSL `Ubuntu-22.04` còn trống **951 GB** (rất dư dả) và đã có **Docker Desktop 29.9.2**, nhưng hiện tại:
1. Cần mở **Docker Desktop** và bật **Settings $\rightarrow$ Resources $\rightarrow$ WSL Integration $\rightarrow$ bật `Ubuntu-22.04`**.
2. Trong WSL `Ubuntu-22.04` hiện là Python `3.10.12` $\rightarrow$ cài nhanh Python `3.12` (bằng `uv` hoặc `deadsnakes`), cài `kit` (`pip install .`), tạo `.env.team` từ `api-keys.json` và chạy `track2 doctor`.
3. Khuyến nghị mở thư mục `C:\Users\tung1\.gemini\antigravity\scratch\track2-builder` làm **Active Workspace** để quản lý toàn bộ source code tách biệt sạch sẽ.

### Kế hoạch 4 Giai đoạn theo Mốc Thời gian Cuộc thi

| Giai đoạn | Thời gian | Hạng mục công việc cụ thể | Đầu ra & Mục tiêu nghiệm thu |
| :--- | :--- | :--- | :--- |
| **GĐ 1: Hạ tầng & Lõi Harness + 6 bài Examples** | **Đêm 27/12 – Sáng 28/12** | - Cấu hình WSL Python 3.12 + Docker + `.env.team` + `track2 doctor` xanh 100%.<br>- Xây gói `vnpt_builder_agent` kế thừa `BaseAgent`: bộ gọi `AsyncOpenAI` đa model, quản lý rate-limit 429, bộ ghi `ATIF-v1.8 trajectory.json`, `Zero-Token Recon`.<br>- Xây Executor cho `PLAIN_CLI` + `BIZ_WEB` + `In-Loop Red-Team Critic`. | Đạt **6.0 / 6.0 điểm (`100%`)** trên cả 6 bài `tasks/examples/` qua **3/3 lượt chạy lặp (`-k 3`)**. |
| **GĐ 2: Chinh phục 23 bài GUI & Tối ưu 37 Họ bài Public** | **Chiều 28/12 – Ngày 29/12** | - Xây `Unified GUI Controller` xử lý mượt cả 2 chuẩn `GUI_HTTP (gui.local:8000)` và `GUI_X11 (DISPLAY=:99)` kèm nén ảnh/vẽ lưới tọa độ.<br>- Chạy thử theo nhóm trên 37 họ bài Public, xây dựng bộ tự kiểm (Self-Assertions) cho từng dạng output (`.json`, `.csv`, `.xlsx`, trạng thái GUI/Web).<br>- Chạy `Chaos Red-Team Proxy` ép lỗi 429/500/timeout/context-overflow. | Hoàn thành batch chạy thử đầu tiên trên 100 task Public, `0` task bị crash/timeout, nộp lên Portal lấy điểm mốc Leaderboard Vòng 1. |
| **GĐ 3: Tối ưu Điểm Vòng 1, Nén Token & Viết Báo cáo 5 trang** | **Ngày 30/12** *(Hạn đóng Vòng 1)* | - Phân tích log các task khó trong batch 1 (hóa đơn viết tay, chữ ký/con dấu trên GUI, bảng mã cũ, lịch chuyển tiếp), tinh chỉnh prompt & bộ Critic.<br>- Tối ưu cắt giảm token thừa (giữ ảnh trượt 2 bước, tắt thinking cho bước gõ lệnh đơn giản).<br>- Chạy các batch chính thức (tối đa 5 lần/ngày), đóng gói `track2 submit pack` nộp lấy đỉnh Leaderboard.<br>- Hoàn thiện **Báo cáo kỹ thuật `bao_cao_ky_thuat.pdf` ($\le 5$ trang)** chuẩn quy định. | Chốt điểm Vòng 1 cao nhất trên Portal trước hạn 30/12 + sẵn sàng Báo cáo kỹ thuật. |
| **GĐ 4: Đóng băng Docker Vòng 2 & Kiểm định Red-Team Cuối** | **Ngày 31/12 (00:00 – 23:59)** *(Hạn nộp Docker Vòng 2)* | - Đóng gói `Dockerfile` (`linux/amd64`, `python:3.12-slim-bookworm`, `harbor==0.27.0`, đầy đủ thư viện offline).<br>- Chạy `redteam/audit_submission.sh` kiểm tra khóa mạng `--network none`, `--read-only`, `uid 65534`, khớp file 1:1 `code.zip` $\leftrightarrow$ `WORKDIR`, không lọt key, đúng thứ tự model Vòng 2 (`v-flash` đầu tiên).<br>- Xuất `image.tar.gz` + `code.zip`, tính `sha256sum`, tải lên Google Drive mở quyền xem và nộp sớm lên Portal (lợi thế tie-break thời gian nộp!). | Pass 100% checklist mục 5–9 của *Submission Guideline Vòng 2*, nộp thành công sớm trước 23:59 ngày 31/12. |

---

## VI. Cấu trúc Thư mục Dự án Chuẩn (Tách biệt Tuyệt đối Mã nộp & Bí mật)

```text
C:\Users\tung1\.gemini\antigravity\scratch\track2-builder\
├── kit/                          # Bộ kit gốc của BTC (TUYỆT ĐỐI KHÔNG SỬA tasks/ và track2.json)
│   ├── .env.team                 # Chứa key của đội (nằm trong .gitignore, KHÔNG BAO GIỜ COPY vào Docker/ZIP)
│   ├── tasks/
│   │   ├── examples/             # 6 bài mẫu có sẵn tests/grade.py và oracle
│   │   └── public/               # 100 bài Vòng 1
│   └── jobs/                     # Kết quả các đợt chạy track2
├── submission_src/               # Thư mục sạch 100% dùng để đóng code.zip và COPY vào Docker image
│   ├── submission.json           # {"agent_import_path": "vnpt_agent.agent:SovereignAgent"}
│   ├── Dockerfile                # linux/amd64, python:3.12-slim-bookworm, harbor==0.27.0
│   ├── requirements.txt          # harbor==0.27.0 + thư viện offline được phép
│   ├── README.md                 # Hướng dẫn dựng image chuẩn cho BTC
│   ├── bao_cao_ky_thuat.pdf      # Báo cáo kỹ thuật <= 5 trang
│   └── vnpt_agent/               # Mã nguồn chính của Harness (khớp từng byte với /harness/vnpt_agent)
│       ├── __init__.py
│       ├── agent.py              # SovereignAgent(BaseAgent)
│       ├── llm_client.py         # AsyncOpenAI router, 429 minute-wait, fallback, secret redactor
│       ├── recon.py              # Zero-Token Recon & Input SHA256 Backup
│       ├── executors/
│       │   ├── cli_web_exec.py   # Code-first Python executor & atomic DB mutator
│       │   └── gui_exec.py       # Unified GUI_HTTP (8000) & GUI_X11 (:99) visual controller
│       ├── redteam_critic.py     # In-loop pre-exit verifier (Input gate, Schema gate, UI state gate)
│       └── trajectory_writer.py  # Atomic ATIF-v1.8 trajectory.json writer with response.id
└── redteam/                      # Bộ công cụ kiểm thử Red-Team nội bộ (không đưa vào gói nộp)
    ├── chaos_gateway.py          # Giả lập lỗi 429, 500, 503, timeout, malformed tool JSON
    ├── consistency_runner.py     # Chạy -k 3 đo độ ổn định 3/3 và thống kê token theo từng họ bài
    └── audit_submission.sh       # Kiểm tra khóa cứng Docker Vòng 2, khớp file 1:1, quét secret & sha256
```
