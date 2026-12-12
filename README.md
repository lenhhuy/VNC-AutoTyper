<div align="center">

<img src="icon.ico" width="72" alt="icon">

# VNC AutoTyper

**Gõ tự động nội dung vào TigerVNC khi không copy‑paste được với server.**
*Auto‑type text into TigerVNC (or any window) when clipboard sync with the remote server doesn't work.*

[![Build](https://github.com/lenhhuy/VNC-AutoTyper/actions/workflows/build.yml/badge.svg)](https://github.com/lenhhuy/VNC-AutoTyper/actions/workflows/build.yml)
![Platform](https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-blue)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)

[**⬇ Tải bản mới nhất (.exe)**](../../releases/latest)

<img src="docs/screenshot.png" width="900" alt="screenshot">

</div>

## Vì sao cần?

Khi làm việc trên server qua TigerVNC (ví dụ chạy ICC2 / Innovus / Genus), clipboard thường không đồng bộ được, nên không dán script `.tcl` / `.sdc` vào được. VNC AutoTyper **giả lập bàn phím**: gõ lần lượt từng ký tự vào cửa sổ VNC, giống như bạn tự gõ tay nhưng nhanh và chính xác hơn.

## Tính năng

| | |
|---|---|
| ⌨️ **Engine SendInput** | Gõ bằng Win32 `SendInput`, tự xử lý Shift, gõ đúng `[ ] { } $ " \|` … |
| 🇻🇳 **Xử lý bộ gõ tiếng Việt** | 3 chế độ: **Tự động** (tắt UniKey/EVKey/OpenKey khi gõ rồi bật lại) · **Thủ công** (nút ⏻ Tắt / ↺ Bật lại) · **Bỏ qua**. Gõ thử trước khi gõ thật, phím còn bị đổi thì không gõ. Ép cửa sổ VNC dùng bàn phím English để chặn cả Telex của Windows |
| 🎯 **Chọn cửa sổ đích** | Tự tìm cửa sổ TigerVNC, tự chuyển sang đó để gõ, hoặc dùng chế độ đếm ngược |
| ⚡ **Phím tắt toàn cục** | Đang ở trong VNC, bấm `Ctrl+Alt+V` để gõ ngay nội dung trong editor |
| 🛡️ **An toàn** | `Esc` để dừng · rê chuột lên góc trên‑trái để dừng khẩn · tự dừng nếu cửa sổ đích mất focus · **Gõ tiếp** từ chỗ dừng · tự xử lý Caps Lock |
| 🔍 **Kiểm tra ký tự** | Đỏ = không gõ được (chữ có dấu) · Vàng = tự đổi sang ASCII (`“ ” – …` copy từ PDF) |
| 📌 **Ghim cửa sổ** | Luôn nằm trên cùng (`Ctrl+P`) |
| 🗂️ **Tiện ích** | Số dòng, lịch sử, chọn sẵn tốc độ, Dark/Light, lưu cài đặt |

## Cài đặt

**Cách 1 – Dùng file .exe (khuyên dùng):** tải `VNC AutoTyper.exe` ở trang [Releases](../../releases/latest), chạy luôn, không cần cài Python.

> Windows SmartScreen có thể cảnh báo vì file chưa có chữ ký số → bấm **More info → Run anyway**.

**Cách 2 – Chạy từ mã nguồn:**

```bat
git clone https://github.com/lenhhuy/VNC-AutoTyper.git
cd VNC-AutoTyper
run.bat
```

`run.bat` tự tìm Python và tự cài thư viện (`customtkinter`, `psutil`) ở lần chạy đầu.

**Tự build .exe:** chạy `build_exe.bat`, file sẽ nằm ở `dist\VNC AutoTyper.exe`.

## Cách dùng

1. Dán script vào editor, hoặc **Mở file** (`.tcl`, `.sdc`, `.sh`, …).
2. Chọn **Cửa sổ đích** (TigerVNC thường được chọn sẵn).
3. Bấm **▶ Gõ vào VNC** (`Ctrl+Enter`).
   Hoặc click vào terminal trong VNC rồi bấm `Ctrl+Alt+V`.

**Mẹo**

- Bị mất ký tự → chọn tốc độ **An toàn** hoặc tăng *Delay mỗi ký tự*.
- Dán vào shell ICC2/Innovus → tăng *Delay mỗi dòng* (200–500 ms).
- vim/gedit tự thụt dòng làm thụt dòng bị cộng dồn → bật **Bỏ thụt đầu dòng**, hoặc gõ `:set paste` trong vim trước khi dán.
- Nếu UniKey hoặc TigerVNC đang chạy bằng quyền Admin → chạy AutoTyper bằng quyền Admin (có nút ở góc dưới bên trái).
- Có quyền trên server? Thử `vncconfig -nowin &` trong phiên VNC: clipboard có thể dùng lại được.

## Phát hành phiên bản mới

GitHub Actions tự build `.exe` trên Windows mỗi lần push. Để tạo Release có file `.exe` đính kèm:

```bash
git tag v2.0
git push origin v2.0
```

## Nhật ký thay đổi

**v2.2**
- Thêm chế độ xử lý bộ gõ **Thủ công**: nút ⏻ Tắt bộ gõ / ↺ Bật lại, giữ tắt suốt phiên làm việc.
- Gõ thử “aa a6” trước mỗi lượt gõ: nếu phím vẫn bị đổi thì **không gõ** và hướng dẫn cách xử lý, thay vì gõ ra ký tự sai.
- Ép cửa sổ VNC dùng bàn phím English (US) trong lúc gõ, chặn bộ gõ Telex có sẵn của Windows và layout Vietnamese.

**v2.1**
- Sửa lỗi UniKey tự bật lên giữa lúc gõ làm sai ký tự: bộ gõ được bật lại trễ 2.5 s và không bật lại nếu có lượt gõ mới ngay sau.
- Thêm watchdog theo dõi suốt lúc gõ: nếu bộ gõ xuất hiện lại thì dừng ngay, tắt nó đi rồi gõ tiếp, và báo dòng cần kiểm tra.
- Nhận diện được cả bộ gõ có tên file lạ (vd. `unikey43RC5-win64.exe`).
- Chỉ cho chạy 1 cửa sổ AutoTyper cùng lúc.

**v2.0**: giao diện mới, tự tắt bộ gõ, chọn cửa sổ đích, phím tắt toàn cục, ghim cửa sổ, build `.exe` bằng GitHub Actions.

## Giấy phép

[MIT](LICENSE) © lenhhuy
