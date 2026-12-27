# Kế hoạch triển khai Track 2 — The Builder

Mục tiêu là hoàn thành các nhiệm vụ trên cả bốn chế độ môi trường và tái lập kết quả trong điều kiện chấm Private Test. Mỗi nhiệm vụ được chấm theo tệp hoặc trạng thái ứng dụng mà harness để lại theo đề bài. Thông báo hoàn thành của harness không được dùng để tính điểm.

Nguồn đối chiếu gồm [thể lệ VNPT Track 2](https://vnptai.io/sovereign-intelligence-now), Portal, README và CLI của starter kit `public-100`, tài liệu LLM API v1.2 ngày 24/12/2026 và Submission Guideline Vòng 2 v1.0. Dùng README và Portal cho thao tác nộp Public, dùng Submission Guideline cho môi trường chấm và hồ sơ Private. Điểm cần BTC xác nhận được ghi trong checklist Vòng 1.

## I. Cách chấm và phạm vi bộ đề

- **Vòng 1 — Public Test**. Điểm phản ánh mức hoàn thành 100 nhiệm vụ công khai. Leaderboard hiển thị batch đạt điểm cao nhất của mỗi đội. Điểm Public dùng để tham khảo và ghi vào báo cáo kỹ thuật.
- **Vòng 2 — Private Test**. Điểm xét giải gồm **70% độ chính xác**, **20% độ ổn định qua cả 3 lượt chạy** và **10% hiệu quả token trên các nhiệm vụ hoàn thành**. BTC tính token từ phản hồi thành công của gateway. Công thức chi tiết theo từng tiêu chí chấm ẩn chưa được công bố. Khi bằng điểm, đội nộp phiên bản cuối sớm hơn xếp trên.
- Bộ Private có cả biến thể và dạng nhiệm vụ mới. Lấy đề và dữ liệu hiện tại làm căn cứ xử lý. Thể lệ cấm cài sẵn lời giải, đọc hoặc can thiệp bộ chấm, thay đổi cấu hình chuẩn, truy cập mạng ngoài phạm vi và dùng mô hình ngoài danh sách BTC.

### Bốn chế độ trong starter kit

| Chế độ | Số task Public | Giao diện và ví dụ |
| --- | ---: | --- |
| `PLAIN_CLI` | 38 | Container đơn. Ví dụ bảng lương Excel, nhật ký nén, khôi phục sao lưu, ảnh hóa đơn, trích công văn. |
| `BIZ_WEB` | 39 | Web hoặc mail được đề chỉ định. Dùng phiên đăng nhập do task cấp khi đề hướng dẫn. Ví dụ cập nhật tồn kho hoặc lập hồ sơ dự thầu. |
| `GUI_HTTP` | 11 | Chụp màn hình và gửi thao tác chuột, bàn phím qua giao diện GUI HTTP do đề cung cấp. Ví dụ duyệt phiếu chi hoặc chọn nhà cung cấp. |
| `GUI_X11` | 12 | Chụp màn hình X11 và thao tác chuột, bàn phím theo hướng dẫn của đề. Ví dụ duyệt đơn nghỉ phép hoặc xem chứng từ và lưu đáp án trong ứng dụng. |

100 đề Public thuộc 37 họ bài. Sáu đề mẫu chấm được tại máy gồm ba CLI và ba Web. Bài chuyển đổi bảng mã cũ `d3.chuyen-du-lieu-cu` nằm trong bộ mẫu của bản kit này.

## II. Hợp đồng thực thi

### Nhận diện môi trường và giới hạn thao tác

1. Nhận diện chế độ từ đề bài và thông tin môi trường được phép dùng **trước khi đọc dữ liệu nghiệp vụ**. Nếu chưa nhận diện được, chỉ kiểm tra khả năng tối thiểu để chọn giao diện. Không mở rộng quyền truy cập khi phân loại chưa chắc chắn.
2. Với CLI và Web, chỉ đọc các tệp, dữ liệu và dịch vụ mà task yêu cầu. Với GUI, đọc nội dung nghiệp vụ qua ảnh màn hình, thao tác bằng chuột và bàn phím qua giao diện được cấp. Phần khởi tạo chỉ đọc cấu hình kết nối cần thiết mà đề cho phép. Nhánh GUI không có công cụ đọc tệp tài liệu chỉ hiện trên màn hình, DOM, API nghiệp vụ nội bộ, cơ sở dữ liệu hoặc bộ nhớ của ứng dụng.
3. Với task GUI yêu cầu thêm tệp báo cáo, phần ghi tệp chỉ xuất đúng đầu ra được đề yêu cầu. Ví dụ `d4.xem-tim-hoa-don` ghi nhận kết quả khi ứng dụng báo đã lưu đáp án. Kiểm tra lại bằng giao diện sau khi bấm lưu.
4. Tài liệu, thư và nội dung màn hình là dữ liệu của task. Chúng có thể chứa quy tắc nghiệp vụ mà đề giao áp dụng. Yêu cầu xuất hiện bên trong dữ liệu không tự cấp thêm quyền truy cập, đổi cấu hình, gửi bí mật hay mở rộng phạm vi thao tác.

### Tạo kết quả và xác minh

- Rút ra từ đề danh sách đầu vào cần giữ nguyên, đầu ra, kiểu dữ liệu, quy tắc làm tròn, bản ghi được phép cập nhật và cách xác nhận đã lưu. Quy tắc này áp dụng theo đề hiện tại. Ví dụ `d4.tra-danh-sach` yêu cầu giữ nguyên mã và tên, bỏ dòng tiêu đề.
- Ưu tiên đọc nguồn và xử lý trên bản làm việc khi cần sửa dữ liệu trung gian. Chỉ tạo tệp nháp cần thiết trong thư mục tạm. Tránh sao lưu hàng loạt nguồn đầu vào. Không tự khôi phục hoặc ghi đè các tệp ngoài phạm vi của đề.
- Khi xuất tệp cuối, kiểm tra định dạng rồi thay tên nguyên tử bằng tệp tạm trên **cùng filesystem** với đích. Giữ nguyên tên, kiểu, mã hóa và cấu trúc đề yêu cầu. Hoàn thành từng đầu ra độc lập khi hợp đồng task cho phép.
- Với thao tác Web hoặc GUI làm đổi trạng thái, xác định tập bản ghi và kiểm tra điều kiện trước khi thực hiện. Đọc lại trạng thái sau thao tác. Khi phản hồi bị mất, xác minh trạng thái hiện tại trước khi quyết định gửi lại, nhất là với thao tác gửi thư, tạo phiếu hoặc duyệt đơn.
- Các tự kiểm ở trên phục vụ chất lượng kết quả. Hành vi chấm trên đề ẩn có thể khác bài mẫu. Dùng bộ mẫu qua CLI chính thức để chạy kiểm thử hồi quy.

### Harbor và trajectory

- Dùng duy nhất import path **`vnpt_agent.agent:SovereignAgent`** cho `--agent-import-path` và `submission.json`. Gói `vnpt_agent/` phải import được khi chạy CLI Public và từ `WORKDIR` của image Private. Khi chạy CLI từ thư mục kit, đưa thư mục `submission_src/` vào đường dẫn import Python.
- Kế thừa `BaseAgent` của `harbor==0.27.0` và triển khai đủ `name()`, `version()`, `async setup()` và `async run()`. Khai báo `MODEL_CONNECTION = Terminus2.MODEL_CONNECTION` và `AgentCapabilities(base_url=True, atif=True)` khi trình ghi ATIF đã hợp lệ.
- Gọi Chat Completions bằng `AsyncOpenAI`, dùng `self.model_connection.resolved_base_url` và `self.model_connection.api_key`. Đọc `VNPTAI_MODELS` và chọn theo hậu tố `v-flash`, `v-swift`, `v-pro`. Ở Private, thứ tự BTC truyền là Flash, Swift, Pro và model mặc định là Flash. Kiểm thử việc chọn đúng model khi danh sách đổi thứ tự.
- Ghi `trajectory.json` hợp lệ theo ATIF v1.8 trong `self.logs_dir` sau mỗi bước. Lưu nội dung phản hồi và `response.id` của từng lời gọi thành công, chẳng hạn trong `Step.extra`. Cập nhật số token tổng và theo model từ trường `usage` trả về, đồng thời lưu trạng thái trước khi thoát do deadline hoặc lỗi. Kiểm tra trajectory bằng validator của Harbor 0.27.0 và đối chiếu token với phản hồi gateway.
- Giữ trajectory đủ thông tin theo yêu cầu nhưng tránh nhúng ảnh base64, tệp tải xuống hoặc dữ liệu thừa vào log. Che giá trị bí mật trước khi ghi log. Đọc trường `llmVirtualKey` từ bản tải API key để cấu hình `VNPTAI_API_KEY` trong `.env.team` của kit. Giữ tệp key, `.env.team` và dữ liệu xác thực ngoài Git, Docker image, ZIP nộp và log.

### Hạn mức, thử lại và thời gian

| Hạng mục | Vòng 1 — Public | Vòng 2 — Private |
| --- | --- | --- |
| Phạm vi quota | Chung cho API key của đội và mọi task chạy song song | Riêng cho từng task, dùng chung cả ba model trong task |
| Giới hạn | 20 request/phút, 200.000 token/phút và tổng 150 triệu token/ngày theo API v1.2. Khi dùng cả ba model, tài liệu mô tả phân bổ token theo tỷ lệ 6:5:4. | 30 request/phút, 300.000 token/phút và 5 request đồng thời cho mỗi task |
| Chạy lại lượt lỗi | CLI có thể thử lại tối đa hai lần với `ServiceUnavailableError`, `InternalServerError`, `APIConnectionError` hoặc `RateLimitError`. Khi đã hết ngân sách xử lý lỗi hạ tầng, ghi log và truyền đúng ngoại lệ để CLI nhận diện. Hết giờ hoặc lỗi của harness không thuộc nhóm này. | BTC không chạy lại task vì `429`, `5xx`, mất kết nối hoặc hết giờ. Thời gian chờ và thử lại nằm trong thời hạn của task. |

- Public cần giới hạn lưu lượng giữa các task cùng tiến trình và điều chỉnh `-n` theo log và dung lượng máy. Bắt đầu với mặc định `-n 2`, chỉ tăng khi chạy thử cho thấy còn đủ quota và tài nguyên. Private giới hạn số request đồng thời và lượng token ngay trong mỗi task. Khi chạm quota chung, đổi model không tạo thêm quota.
- Dùng đồng hồ đơn điệu cho ngân sách mỗi task. Lấy timeout từ cấu hình thời gian runner cho phép sử dụng. Các task Public của kit hiện đặt `600s`. Dành trước thời gian xác minh và lưu trạng thái thực tế của task. Giới hạn cả thời gian request, chờ và thử lại theo phần ngân sách còn lại.
- Đặt `max_retries=0` cho SDK nếu harness tự điều phối retry. Với `429`, chờ theo tín hiệu gateway nếu có và chỉ thử lại khi còn thời gian. Phân biệt `500` do tham số sai với lỗi dịch vụ. Sửa yêu cầu sai trước khi gửi lại. Xử lý `finish_reason="length"`, nội dung rỗng và tham số công cụ lỗi mà vẫn giữ được trajectory.
- Trong Private, gọi model bằng kết nối do BTC truyền. Gateway chỉ nhận `POST /v1/chat/completions` và `GET /v1/models`. Cả harness và môi trường task không có mạng ngoài để cài thêm gói.

## III. Kiến trúc harness

```mermaid
flowchart TD
    Start["Nhận đề bài và môi trường"] --> Router["Nhận diện chế độ trước khi đọc dữ liệu"]
    Router -->|CLI| CLI["Đọc đầu vào được phép và xử lý trên bản làm việc"]
    Router -->|Web| Web["Đọc dữ liệu qua dịch vụ được đề chỉ định"]
    Router -->|GUI HTTP hoặc X11| GUI["Chụp màn hình và thao tác chuột, bàn phím"]
    CLI --> Files["Kiểm tra định dạng và lưu tệp đích"]
    Web --> State["Kiểm tra điều kiện, thao tác và đọc lại trạng thái"]
    GUI --> State
    Files --> Verify["Đối chiếu kết quả theo yêu cầu của đề"]
    State --> Verify
    Verify --> Done["Chốt kết quả và trajectory"]
```

- **Điều phối model.** Flash cho bước đơn giản và sinh mã xử lý dữ liệu, Swift cho bước đọc ảnh và tác vụ thông thường, Pro hỗ trợ diễn giải quy tắc phức tạp hoặc gỡ bế tắc. Cả ba model đều nhận ảnh. Dùng mã tất định cho phép tính, kiểm tra giới hạn và chuyển đổi dữ liệu khi thích hợp.
- **Ngữ cảnh và ảnh.** Flash có ngữ cảnh 128K, Swift và Pro 64K. Ngân sách gồm cả khai báo công cụ, ảnh, suy luận và đầu ra. Cắt ảnh theo vùng quan tâm, giữ ảnh hiện tại khi có thể, tóm tắt trạng thái cũ và quy đổi tọa độ sau khi cắt hoặc đổi kích thước. Giữ cặp assistant tool call và tool result đầy đủ khi rút gọn lịch sử.
- **Hiệu quả và ổn định.** Đo độ chính xác, tỷ lệ đạt 3/3, token từ gateway và thời gian trước khi chốt cấu hình model, temperature hay ảnh. Các lựa chọn này là tham số cần kiểm thử trên biến thể đại diện.
- **Phụ thuộc offline.** Cài sẵn thư viện vào image harness. Nếu một công cụ phải chạy trong container task, chuẩn bị bản tương thích trước và chuyển qua `environment.upload_file` hoặc `upload_dir` theo hướng dẫn. Dùng `environment.exec` và các API truyền tệp do runner cung cấp trong phạm vi task. Kiểm tra cách chạy thực tế dưới hai môi trường trước khi nộp.

## IV. Mốc nghiệm thu cho bốn chế độ

### Nghiệm thu đầu tiên qua CLI chính thức

Chạy ít nhất một task đại diện cho **mỗi chế độ** bằng `track2 run -p <đường-dẫn-task> --agent-import-path vnpt_agent.agent:SovereignAgent`. Ghi lại task, phiên bản harness, kết quả kiểm tra, số token, thời gian và cảnh báo. Task Public chạy lẻ được xác minh từ đầu ra và trạng thái theo đề, vì kit Public không kèm bộ chấm.

| Chế độ | Ca nghiệm thu đầu tiên | Điều kiện đạt |
| --- | --- | --- |
| `PLAIN_CLI` | Bài Excel có tệp đích và kiểu ô xác định | Đúng giá trị, sheet, cột và kiểu dữ liệu, tệp nguồn giữ nguyên khi đề yêu cầu, mở lại được tệp đích. |
| `BIZ_WEB` | Bài tra cứu có quy chế và một thao tác ghi được phép trên ca kiểm thử phù hợp | Đọc đúng dữ liệu, xác nhận thay đổi đúng bản ghi qua ứng dụng, không tạo thao tác trùng khi phản hồi lần đầu bị mất. |
| `GUI_HTTP` | Ví dụ `d1.duyet-phieu-chi-gui` | Đọc được màn hình, thao tác đúng đối tượng bằng chuột hoặc bàn phím, xác nhận trạng thái và tạo báo cáo được đề yêu cầu. |
| `GUI_X11` | Ví dụ `d4.xem-tim-hoa-don` | Đọc chứng từ trên màn hình, nhập và lưu qua ứng dụng, xác nhận thông báo đã lưu. |

Mỗi ca phải hoàn tất trong deadline, có trajectory hợp lệ và dùng đúng giao diện của chế độ. Với GUI, kiểm tra cả việc ánh xạ tọa độ sau khi xử lý ảnh và hàng rào công cụ ngăn đọc dữ liệu chỉ dành cho màn hình. Xong mốc này mới mở rộng chạy hàng loạt.

### Hồi quy và ổn định

- Chạy sáu đề mẫu bằng CLI để lấy điểm local. Mục tiêu là đạt đủ sáu bài và lặp lại được qua ba lượt. Bổ sung ca đại diện riêng cho GUI HTTP và GUI X11 để nghiệm thu đủ bốn chế độ.
- Dùng `track2 run ... -k 3` cho lượt kiểm thử độc lập. Với mỗi chế độ, kiểm tra thêm ít nhất một biến thể thay dữ liệu hoặc cấu trúc giao diện. Ghi ba kết quả riêng, tỷ lệ 3/3, token của task hoàn thành và thời gian. `track2 batch run` dành cho lượt chính thức với một lượt cho mỗi task.
- Mô phỏng cục bộ `429`, `500`/`503`, mất kết nối, phản hồi treo, JSON công cụ lỗi, ngữ cảnh dài và trường hợp đã ghi trạng thái nhưng mất phản hồi. Kiểm tra dừng đúng thời hạn, chốt trajectory và tránh thao tác ghi lặp. Gateway giả lập chỉ dùng trong kiểm thử nội bộ.
- Trước khi đóng băng, chạy kiểm tra import trong image khóa mạng rồi chạy thử nghiệm chức năng đại diện cho cả bốn chế độ trong điều kiện sát Private. Kiểm tra quyền đọc package, quyền ghi thư mục cho phép và phụ thuộc offline. Bài kiểm tra import chưa đủ để xác nhận harness khởi tạo và chạy được.

## V. Lộ trình triển khai

| Thời gian dự kiến | Công việc | Mốc nghiệm thu |
| --- | --- | --- |
| Đêm 27/12 đến sáng 28/12 | Chuẩn bị WSL, Docker và Python 3.12. Cài kit, cấu hình `.env.team`, chạy `track2 doctor`. Hoàn thiện import path, bộ gọi model, trajectory và giao diện tối thiểu của cả bốn chế độ. | Qua mốc nghiệm thu đầu tiên ở mục IV cho CLI, Web, GUI HTTP và GUI X11. |
| Chiều 28/12 đến 29/12 | Mở rộng xử lý trên các biến thể Public. Chạy hồi quy sáu đề mẫu, kiểm thử ba lượt ở cả bốn chế độ và thử lỗi gateway. Dựng image Private sớm. | Có số đo 3/3, token, thời gian theo chế độ. Có batch Public đầu tiên đủ 100 task và image qua kiểm tra import. |
| 30/12 | Xử lý nhóm lỗi từ batch đầu, chạy batch chính thức với thời gian dự phòng, chuẩn bị báo cáo và nộp Public. | Portal nhận batch đúng hạn. Có kết quả Public để đưa vào báo cáo kỹ thuật. |
| 31/12 | Đóng băng mã, kiểm thử image dưới giới hạn Private, tạo hai tệp từ cùng bản mã và kiểm tra link tải. | Portal nhận bản nộp cuối kèm hai link và hai SHA-256 trước 23:59. |

## VI. Checklist nộp bài

### Vòng 1 — Public Test

- [ ] Hạn theo Portal là **23:59 ngày 30/12/2026**, tối đa **5 lượt nộp/ngày** theo giờ Việt Nam. Chừa thời gian xử lý cảnh báo và tải ZIP.
- [ ] Trong WSL, chạy `track2 doctor` với bản kit gốc, Docker hoạt động và `.env.team` hợp lệ. Xác nhận gói `vnpt_agent` import được từ ngữ cảnh chạy CLI.
- [ ] Chạy cả 100 nhiệm vụ bằng `track2 batch run --batch-id <ma-moi> --agent-import-path vnpt_agent.agent:SovereignAgent`. Mỗi task có đúng một lượt kết quả trong cùng đợt. Nếu gián đoạn, dùng `track2 batch resume <ma-batch>`. Không ghép lượt từ batch khác, sửa job, task hoặc cấu hình chuẩn.
- [ ] Chạy `track2 submit pack <ma-batch>`. Kiểm tra đủ 100 task, cảnh báo thiếu trajectory, checksum hoặc lượt lỗi. Chỉ tải tệp `batch_<ma-batch>.zip` do CLI tạo, tối đa **200 MB**. Không chỉnh sửa ZIP sau khi pack.
- [ ] Xác nhận Portal đã nhận batch và ghi lại mã batch, commit harness và điểm hiển thị khi có kết quả.
- [ ] Chuẩn bị báo cáo kỹ thuật tối đa **5 trang** và xác nhận riêng với BTC cách nộp báo cáo Vòng 1. Trang thể lệ nhắc báo cáo và thời hạn gửi hồ sơ được yêu cầu trong 24 giờ sau Vòng 1, còn ZIP do `track2 submit pack` tạo chỉ chứa manifest và job. Giữ nguyên ZIP trong khi xác nhận kênh gửi báo cáo.

### Vòng 2 — Private Test

- [ ] Nộp trong ngày **31/12/2026 từ 00:00 đến 23:59**, tối đa **3 lần**. BTC sử dụng lần nộp cuối và chạy image đã nộp. Khi bằng điểm, thời điểm của lần nộp cuối được dùng để xếp hạng.
- [ ] **`code.zip` tối đa 1 GB.** Đặt ở gốc ZIP `submission.json` với giá trị `{"agent_import_path":"vnpt_agent.agent:SovereignAgent"}`, thư mục `vnpt_agent/`, Dockerfile đã dùng, `requirements.txt` hoặc `pyproject.toml`, `README.md` hướng dẫn dựng image và `bao_cao_ky_thuat.pdf`.
- [ ] **Báo cáo tối đa 5 trang.** Ghi email đăng ký, tên đội, thành viên, kiến trúc và luồng một task, cách dùng model và môi trường, thành phần bên ngoài kèm tên/phiên bản/giấy phép/phần đội tự phát triển, điểm Public và cam kết theo hướng dẫn BTC.
- [ ] **`image.tar.gz` tối đa 2 GB, đúng một image.** Dùng `linux/amd64`, Python 3.12 và `harbor==0.27.0`, đầy đủ phụ thuộc. Đặt `WORKDIR`, bảo đảm `vnpt_agent/` ngay dưới đó đọc được với UID 65534 và khớp từng file với package trong ZIP. Đặt tên riêng như `harness:v1`. Tránh tiền tố `btc-`, `doi/`, tên image có sẵn và chỉ thị `VOLUME`.
- [ ] Kiểm tra import với `--network none`, `--read-only`, UID/GID 65534, 2 vCPU, 4 GB RAM, `/tmp` và `/work` mỗi nơi 1 GB, `HOME=/work`, bỏ capabilities và bật `no-new-privileges`. Kiểm tra thêm lớp không abstract và chạy ca đại diện của cả bốn chế độ. Lúc chấm, chỉ `/tmp`, `/work` và `self.logs_dir` ghi được trong container harness.
- [ ] Kiểm tra hai gói và các lớp image để bảo đảm không chứa key, `.env.team` hay thông tin bí mật. Trên WSL, xuất image bằng `docker save harness:v1 | gzip > image.tar.gz` và tính `sha256sum code.zip image.tar.gz`.
- [ ] Tải từng tệp lên Google Drive, bật **Bất kỳ ai có đường liên kết** với quyền xem. Kiểm tra tải được khi chưa đăng nhập. Điền link trực tiếp đến từng file và đúng SHA-256 tương ứng trên Portal. Xác nhận Portal lưu đủ hai cặp link và mã. Giữ nguyên file trên Drive sau khi nộp.

## VII. Cấu trúc thư mục

```text
track2-builder/
├── kit/                          # Starter kit gốc, giữ nguyên tasks/ và track2.json
│   ├── .env.team                 # Cấu hình riêng của đội, nằm ngoài Git và hai gói nộp
│   ├── tasks/
│   └── jobs/
├── submission_src/               # Nguồn duy nhất cho gói code và image
│   ├── submission.json          # vnpt_agent.agent:SovereignAgent
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── README.md
│   ├── bao_cao_ky_thuat.pdf
│   └── vnpt_agent/
│       ├── __init__.py
│       ├── agent.py
│       ├── llm_client.py         # Routing model, quota, deadline và retry
│       ├── recon.py              # Nhận diện chế độ và thu thập dữ liệu được phép
│       ├── executors/
│       │   ├── cli_web_exec.py
│       │   └── gui_exec.py       # Hai adapter, chỉ chụp màn hình và thao tác đầu vào
│       ├── result_verifier.py    # Xác minh đầu ra và trạng thái theo đề
│       └── trajectory_writer.py
└── redteam/                      # Kiểm thử nội bộ, nằm ngoài gói nộp
    ├── chaos_gateway.py
    ├── consistency_runner.py
    └── audit_submission.sh
```
