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

- **Silero VAD** cắt luồng âm thanh thành từng câu (ngừng 0.6 s là hết câu, tối đa 12 s).
- **SenseVoice Small** cho phía đối phương: nhanh (~0.8 s/câu trên CPU), tự nhận ngôn ngữ, nhưng không nghe được tiếng Việt.
- **faster-whisper** cho mic của mình: nghe được tiếng Việt, chậm hơn.
- **LLM qua API kiểu OpenAI**, mặc định `qwen3:8b` trên Ollama. Gửi kèm vài câu gần nhất để dịch đúng ngữ cảnh.
- Nhận giọng chạy CPU, GPU để dành cho Ollama.

## Cài đặt

Cần Python 3.10+ và [Ollama](https://ollama.com) đã kéo model:

```powershell
ollama pull qwen3:8b
```

```powershell
.\install.ps1
```

Venv, model và file tạm đều nằm trong thư mục này (không đụng ổ C:). Lần đầu bấm Bắt đầu sẽ tải SenseVoice (~900 MB) và Whisper small (~480 MB) vào `models/`.

## Chạy

```powershell
.\start.ps1
```

Trình duyệt mở `http://127.0.0.1:8790`. Bấm **Bắt đầu**.

- **Đeo tai nghe.** Nếu dùng loa ngoài, mic sẽ thu lại tiếng đối phương và dịch hai lần.
- Ô **Đối phương nói** để `Tự nhận diện`: app lấy ngôn ngữ đối phương vừa nói làm ngôn ngữ đích khi dịch lời mình (trước khi họ nói thì dùng tiếng Anh).
- Nút **Copy** ở cột Tôi để dán bản dịch vào khung chat.

## Cấu hình

`config.yaml` là mặc định. Những gì đổi trên web được lưu vào `settings.json` (đè lên `config.yaml`, không commit).

- Đổi model dịch: `llm.model`, hoặc trỏ `llm.api_base` sang bất kỳ endpoint OpenAI-compatible nào (LM Studio, vLLM, OpenRouter…).
- Whisper chưa nghe tiếng Việt tốt: đổi `asr.whisper_model` sang `medium` hoặc `large-v3-turbo` (chính xác hơn, chậm hơn nhiều trên CPU).
- Đối phương nói tiếng mà SenseVoice không hỗ trợ (Pháp, Thái…): đặt `them.asr: whisper`.

Log nằm ở `logs/me-translate.log`.

## Nguồn tham khảo

Ý tưởng từ app CallReal (hontran.dev). Cách bắt loopback và dùng SenseVoice tham khảo [LiveTranslate](https://github.com/TheDeathDragon/LiveTranslate) (MIT).
