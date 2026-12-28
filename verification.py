"""Local checks on isolated disposable samples. No user files or network requests."""
from pathlib import Path
import sys
import tempfile

from app_info import VERSION
from chrome_translate import chrome_path
from rename_ops import execute_renames
from search_tools import SearchToolsWindow


def run_checks(ui):
    results = []

    def check(label, passed):
        results.append(f"{label}　{'OK' if passed else 'NG'}")

    def result(key):
        while True:
            kind, payload = window.result_queue.get_nowait()
            if kind == key:
                return payload
            if kind != "status":
                raise ValueError("unexpected search result")

    window = None
    step = "初期化"
    try:
        check("ドラッグ＆ドロップ初期化", ui.dragdrop_enabled)
        window = SearchToolsWindow(ui.root)
        window.withdraw()
        with tempfile.TemporaryDirectory(prefix="EasyRename-check-") as folder:
            base = Path(folder)
            empty = base / "空のフォルダ"
            empty.mkdir()
            a, b = base / "Summer vacation.txt", base / "Family photo.txt"
            a.write_bytes(b"sample")
            b.write_bytes(b"sample")
            roots = [str(base)]
            step = "フォルダ検索"
            window._folder_search_worker(roots, 2, True, False, True, True)
            check(step, result("folder_done") == [(2, str(base))])
            step = "拡張子検索"
            window._extension_search_worker(roots, (".txt",), True)
            check(step, set(result("extension_done")) == {str(a), str(b)})
            step = "空フォルダ検索"
            window._empty_search_worker(roots, True, True)
            check(step, result("empty_done") == [str(empty)])
            step = "重複検索"
            window._duplicate_search_worker(roots, True)
            matches = result("duplicate_done")
            check(step, len(matches) == 1 and set(matches[0][2]) == {str(a), str(b)})
            step = "一括リネーム"
            x, y = base / "夏休み.txt", base / "家族写真.txt"
            execute_renames([("a", a, x), ("b", b, y)])
            check(step, not a.exists() and not b.exists() and x.read_bytes() == y.read_bytes() == b"sample")
            for action, step, path in (("copy", "コピー", x), ("move", "移動", y)):
                window._file_operation_worker([str(path)], str(empty), action, False, roots)
                transfer = result("file_operation_done")
                check(step, not transfer["failures"] and path.exists() == (action == "copy")
                      and (empty / path.name).read_bytes() == b"sample")
            step = "一時ファイルの後片付け"
    except Exception as exc:
        results.append(f"{step}　NG（{type(exc).__name__}）")
    finally:
        if window is not None:
            window.destroy()
    summary = "全項目OK" if len(results) == 8 and all(r.endswith("OK") for r in results) else "要確認"
    source = "EXE" if getattr(sys, "frozen", False) else "Python"
    browser = "あり" if chrome_path() else "未検出（翻訳のみ必要）"
    return (f"EasyRename {VERSION} / {source}　{summary}\n\n" + "\n".join(results)
            + f"\n\nGoogle Chrome　{browser}\n実際のドロップと英日翻訳は別途お試しください。")
