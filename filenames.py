"""Windows filename rules, shared by previews and the filesystem boundary."""
RESERVED = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$",
            *(f"{prefix}{number}" for prefix in ("COM", "LPT") for number in "123456789¹²³")}


def invalid_windows_name(name):
    if not name or not name.strip() or name in (".", ".."):
        return "新しい名前が空です。"
    if any(c in '<>:"/\\|?*' or ord(c) < 32 for c in name):
        return "名前に使えない文字が含まれています。"
    if name.endswith((" ", ".")):
        return "名前の末尾にスペースやドットは使えません。"
    if name.split(".", 1)[0].rstrip(" ").upper() in RESERVED:
        return "Windowsの予約名は使えません。"
    try:
        if len(name.encode("utf-16-le")) // 2 > 255:
            return "名前が長すぎます（拡張子を含め255文字相当以内）。"
    except UnicodeEncodeError:
        return "名前に使えないUnicode文字が含まれています。"
    return None
