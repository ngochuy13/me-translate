# me-translate

Phiên dịch cuộc gọi hai chiều, chạy hoàn toàn trên máy (Windows). Giao diện web hai cột:

| Đối phương (loa/tai nghe) | Tôi (mic) |
|---|---|
| Nghe tiếng đối phương → dịch sang tiếng Việt để đọc | Nghe tiếng mình nói → dịch sang tiếng đối phương để đọc theo hoặc copy vào chat |

Dùng được với Zoom, Meet, Messenger, Discord, video YouTube… vì app nghe thẳng âm thanh hệ thống (WASAPI loopback), không cần cài gì vào app gọi.

## Luồng xử lý

```
loa ──► WASAPI loopback ─┐                     ┌─► SenseVoice (zh/en/ja/ko) ─┐
                         ├─► Silero VAD cắt câu ┤                            ├─► LLM (Ollama) dịch ─► web UI
mic ──► WASAPI input ────┘                     └─► faster-whisper (vi) ──────┘
```

- **Silero VAD** cắt luồng âm thanh thành từng câu (ngừng 0.45 s là hết câu, tối đa 8 s).
- **SenseVoice Small** cho phía đối phương: nhanh (~0.8 s/câu trên CPU), tự nhận ngôn ngữ, nhưng không nghe được tiếng Việt.
- **faster-whisper large-v3-turbo trên GPU** cho mic của mình: nghe tiếng Việt chuẩn, ~0.9 s/câu. Chữ hiện ngay khi đang nói, bản dịch hiện dần từng chữ.
- **LLM qua API kiểu OpenAI**, mặc định `qwen3:4b-instruct-2507-q4_K_M` trên Ollama (vừa GPU 6 GB cùng Whisper turbo; `qwen3:8b` dịch ngang nhưng chậm gấp 2–3 lần). Gửi kèm vài câu gần nhất để dịch đúng ngữ cảnh.
- **Dịch ngay khi đang nói**: cứ ~0.6 s app đọc lại đoạn đang nói và dịch luôn, nên nghĩa hiện ra trước khi hết câu. Hết câu thì bản dịch chính thức thay vào; câu mới tới thì bản dịch tạm bị bỏ ngay để không chặn hàng.

## Cài đặt

Cần Python 3.10+ và [Ollama](https://ollama.com) đã kéo model:

```powershell
ollama pull qwen3:4b-instruct-2507-q4_K_M
```

```powershell
.\install.ps1
```

Venv, model và file tạm đều nằm trong thư mục này (không đụng ổ C:). Lần đầu bấm Bắt đầu sẽ tải SenseVoice (~900 MB) và Whisper large-v3-turbo (~1.6 GB) vào `models/`.

## Chạy

```powershell
.\start.ps1
```

Giao diện mở trong một **cửa sổ riêng** (Chrome, không có thì Edge, chế độ `--app`) với hồ sơ trình duyệt riêng ở `.browser-profile/`. Cửa sổ này chạy tiến trình riêng, không dùng chung bộ nhớ với các tab Chrome khác. Muốn mở thành tab thường như trước thì đặt `server.app_window: false` trong `config.yaml`. Địa chỉ vẫn là `http://127.0.0.1:8790`. Bấm **Bắt đầu**.

Lỡ đóng cửa sổ: bấm **Mở** ở GroupMe Hub, hoặc gửi `POST http://127.0.0.1:8790/api/open_window`.

- **Đeo tai nghe.** Nếu dùng loa ngoài, mic sẽ thu lại tiếng đối phương và dịch hai lần.
- Ô **Đối phương nói** để `Tự nhận diện`: app lấy ngôn ngữ đối phương vừa nói làm ngôn ngữ đích khi dịch lời mình (trước khi họ nói thì dùng tiếng Anh).
- Nút **Copy** ở cột Tôi để dán bản dịch vào khung chat.
- **Cửa sổ nổi**: mở một cửa sổ nhỏ luôn nằm trên Meet/Zoom (cần Chrome hoặc Edge). Đóng nó thì hội thoại quay về trang chính.
- **A− / A+** chỉnh cỡ chữ, nút **Cả câu gốc / Chỉ bản dịch** ẩn hiện câu gốc. Trình duyệt tự nhớ.
- **Bảng thuật ngữ** (trong Cài đặt): mỗi dòng một cặp `Pneumonia = Viêm phổi`, model luôn dịch theo.
- **Bản ghi**: mỗi lần bấm Bắt đầu, app ghi cuộc gọi ra `transcripts/<ngày>_<giờ>.md`. Tắt trong Cài đặt.

## Cấu hình

`config.yaml` là mặc định. Những gì đổi trên web được lưu vào `settings.json` (đè lên `config.yaml`, không commit).

- Đổi model dịch: `llm.model`, hoặc trỏ `llm.api_base` sang bất kỳ endpoint OpenAI-compatible nào (LM Studio, vLLM, OpenRouter…).
- Máy không có GPU NVIDIA: đặt `asr.whisper_device: cpu` và `asr.whisper_model: small` (turbo trên CPU mất ~10 s/câu). App cũng tự quay về small nếu GPU lỗi.
- Đối phương nói tiếng mà SenseVoice không hỗ trợ (Pháp, Thái…): đặt `them.asr: whisper`.

Log nằm ở `logs/me-translate.log`.

## Nguồn tham khảo

Ý tưởng từ app CallReal (hontran.dev). Cách bắt loopback và dùng SenseVoice tham khảo [LiveTranslate](https://github.com/TheDeathDragon/LiveTranslate) (MIT).
