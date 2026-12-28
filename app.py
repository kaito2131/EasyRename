from __future__ import annotations

import queue
import re
import threading
import tkinter as tk
import os
import sys
import json
from dataclasses import dataclass
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from search_tools import SearchToolsWindow
from rename_ops import execute_renames, RenameFailure
from app_info import VERSION, CONTACT_URL, USER_AGENT
from diagnostics import configure_logging, record_failure, user_error
from filenames import invalid_windows_name

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
except ImportError:
    DND_FILES = None
    TkinterDnD = None

from chrome_translate import TranslationError, translate_in_chrome, chrome_path

try:
    from network import ServiceSession, wikipedia_pages
except ImportError:
    ServiceSession = None


def resource_path(relative_path):
    if hasattr(sys, "_MEIPASS"):
        return os.path.join(sys._MEIPASS, relative_path)
    return str(Path(__file__).resolve().parent / relative_path)

INVALID_CHARS = set('<>:"/\\|?*')
WINDOWS_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
TRANSLATION_REPLACEMENTS = str.maketrans(
    {
        "<": "＜",
        ">": "＞",
        ":": "：",
        '"': "”",
        "/": "／",
        "\\": "＼",
        "|": "｜",
        "?": "？",
        "*": "＊",
    }
)
WIKIPEDIA_API_URL = "https://en.wikipedia.org/w/api.php"
WIKIPEDIA_USER_AGENT = USER_AGENT
GAME_DESCRIPTION_KEYWORDS = (
    "video game",
    "game series",
    "media franchise",
    "role-playing game",
    "action game",
    "adventure game",
    "platform game",
    "racing game",
    "fighting game",
    "horror game",
    "visual novel",
    "simulation game",
    "sports game",
    "puzzle game",
    "rhythm game",
    "shoot 'em up",
    "shooter game",
)
NON_GAME_DESCRIPTION_KEYWORDS = (
    "film",
    "movie",
    "novel",
    "manga",
    "anime",
    "character",
    "song",
    "album",
    "tv series",
    "television series",
)


@dataclass
class GameTitleMatch:
    is_game: bool
    japanese_title: str | None = None


@dataclass
class RenameItem:
    source_path: Path
    new_stem: str

    @property
    def extension(self) -> str:
        return self.source_path.suffix

    @property
    def current_name(self) -> str:
        return self.source_path.name

    @property
    def folder(self) -> str:
        return str(self.source_path.parent)

    @property
    def target_name(self) -> str:
        return f"{self.new_stem}{self.extension}"

    @property
    def target_path(self) -> Path:
        return self.source_path.with_name(self.target_name)


class EasyRenameApp:
    def __init__(self, root: tk.Misc) -> None:
        self.root = root
        self.root.title(f"EasyRename {VERSION}")
        icon_path = resource_path("EasyRename.png")
        try:
            self.app_icon = tk.PhotoImage(file=icon_path)
            self.root.iconphoto(True, self.app_icon)
        except tk.TclError:
            self.app_icon = None
        self.root.geometry("1100x620")
        self.root.minsize(860, 480)

        self.items: dict[str, RenameItem] = {}
        self.path_index: dict[Path, str] = {}
        self.active_row: str | None = None
        self.dragdrop_enabled = False
        self.translation_in_progress = False
        self.lookup_games = tk.BooleanVar(master=root, value=False)
        self.translation_cancel = threading.Event()
        self.translation_snapshot: dict[str, tuple[Path, str]] = {}
        self.search_tools_window: SearchToolsWindow | None = None
        self.result_queue: queue.Queue[tuple[str, dict[str, str], int, str | None]] = queue.Queue()

        self.status_var = tk.StringVar(value="ファイルを追加してください。")
        self.detail_var = tk.StringVar(value="ファイル選択かドラッグ追加のあと、すぐ下の入力欄で名前を順番に変更できます。")
        self.name_var = tk.StringVar()

        self._build_ui()
        self._bind_events()
        self._setup_drag_and_drop()
        self.poll_job = self.root.after(100, self._poll_background_results)
        self.root.protocol("WM_DELETE_WINDOW", self._close_window)

    def _build_ui(self) -> None:
        menubar = tk.Menu(self.root)
        help_menu = tk.Menu(menubar, tearoff=False)
        help_menu.add_command(label="バージョン・外部通信について", command=self.show_about)
        help_menu.add_command(label="動作確認", command=self.check_installation)
        translation_menu = tk.Menu(menubar, tearoff=False)
        translation_menu.add_checkbutton(label="Wikipediaでゲーム名を照合", variable=self.lookup_games)
        menubar.add_cascade(label="翻訳設定", menu=translation_menu)
        menubar.add_cascade(label="ヘルプ", menu=help_menu)
        self.root.configure(menu=menubar)
        toolbar = ttk.Frame(self.root, padding=(12, 12, 12, 8))
        toolbar.pack(fill="x")

        ttk.Button(toolbar, text="ファイルを追加", command=self.add_files).pack(side="left")
        ttk.Button(toolbar, text="フォルダ/拡張子検索", command=self.open_search_tools).pack(side="left", padx=(8, 0))
        self.translate_button = ttk.Button(toolbar, text="英語を日本語に翻訳", command=self.translate_titles_to_japanese)
        self.translate_button.pack(side="left", padx=(8, 0))
        ttk.Button(toolbar, text="選択を削除", command=self.remove_selected).pack(side="left", padx=(8, 0))
        ttk.Button(toolbar, text="全てクリア", command=self.clear_all).pack(side="left", padx=(8, 0))
        ttk.Button(toolbar, text="名前を元に戻す", command=self.reset_selected).pack(side="left", padx=(8, 0))
        ttk.Button(toolbar, text="リネーム変更", command=self.rename_files).pack(side="right")

        center = ttk.Frame(self.root, padding=(12, 0, 12, 8))
        center.pack(fill="both", expand=True)

        columns = ("current", "extension", "new", "folder")
        self.tree = ttk.Treeview(center, columns=columns, show="headings", selectmode="browse")
        self.tree.heading("current", text="現在の名前")
        self.tree.heading("extension", text="拡張子")
        self.tree.heading("new", text="新しい名前")
        self.tree.heading("folder", text="フォルダ")
        self.tree.column("current", width=240, anchor="w")
        self.tree.column("extension", width=90, anchor="center")
        self.tree.column("new", width=240, anchor="w")
        self.tree.column("folder", width=460, anchor="w")

        y_scroll = ttk.Scrollbar(center, orient="vertical", command=self.tree.yview)
        x_scroll = ttk.Scrollbar(center, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=y_scroll.set, xscrollcommand=x_scroll.set)

        center.columnconfigure(0, weight=1)
        center.rowconfigure(0, weight=1)
        self.tree.grid(row=0, column=0, sticky="nsew")
        y_scroll.grid(row=0, column=1, sticky="ns")
        x_scroll.grid(row=1, column=0, sticky="ew")

        editor_frame = ttk.LabelFrame(self.root, text="名前入力", padding=12)
        editor_frame.pack(fill="x", padx=12, pady=(0, 8))
        editor_frame.columnconfigure(1, weight=1)

        ttk.Label(editor_frame, text="新しい名前").grid(row=0, column=0, sticky="w")
        self.name_entry = ttk.Entry(editor_frame, textvariable=self.name_var)
        self.name_entry.grid(row=0, column=1, sticky="ew", padx=(10, 10))
        ttk.Button(editor_frame, text="次のファイルへ", command=self.apply_current_and_move_next).grid(row=0, column=2, sticky="e")

        ttk.Label(editor_frame, textvariable=self.detail_var).grid(row=1, column=0, columnspan=3, sticky="w", pady=(8, 0))

        status = ttk.Label(self.root, textvariable=self.status_var, anchor="w", padding=(12, 4, 12, 10))
        status.pack(fill="x")

    def _bind_events(self) -> None:
        self.tree.bind("<<TreeviewSelect>>", self.on_selection_changed)
        self.name_entry.bind("<Return>", lambda _event: self.apply_current_and_move_next())
        self.name_entry.bind("<KP_Enter>", lambda _event: self.apply_current_and_move_next())

    def check_installation(self):
        from verification import run_checks
        if self.translation_in_progress:
            self.status_var.set("翻訳の完了後に動作確認を実行してください。")
            return
        result = run_checks(self)
        messagebox.showinfo("EasyRename 動作確認", result, parent=self.root)

    def show_about(self) -> None:
        contact = CONTACT_URL or "未定（一般公開前に設定）"
        messagebox.showinfo("EasyRename", f"EasyRename {VERSION}\nMIT License\n問い合わせ先: {contact}\n\n"
                            "英日翻訳はGoogle Chromeで端末内処理します。初回は言語パックの取得が必要です。\n"
                            "ゲーム名照合をオンにして許可した場合のみ、拡張子を除いた名前をWikipediaへ送信します。\n"
                            "ファイル本体・フォルダパスは送りません。通常のローカル操作では外部通信しません。\n"
                            "ログ: %LOCALAPPDATA%\\EasyRename\\logs\\EasyRename.log\n"
                            "署名: なし", parent=self.root)

    def open_search_tools(self) -> None:
        if self.search_tools_window is not None:
            try:
                if self.search_tools_window.winfo_exists():
                    self.search_tools_window.lift()
                    self.search_tools_window.focus_force()
                    return
            except tk.TclError:
                pass

        self.search_tools_window = SearchToolsWindow(
            self.root,
            on_add_files=lambda paths: self._add_paths(paths, source_label="検索"),
        )

    def add_files(self) -> None:
        selected = filedialog.askopenfilenames(title="リネームしたいファイルを選択")
        if not selected:
            return

        self._add_paths(selected, source_label="選択")

    def _add_paths(self, raw_paths: tuple[str, ...] | list[str], source_label: str) -> None:
        self._commit_active_name()

        added_count = 0
        skipped_dirs = 0
        first_added_row: str | None = None
        for raw_path in raw_paths:
            path = Path(os.path.abspath(raw_path))
            if not path.is_file():
                skipped_dirs += 1
                continue
            if path in self.path_index:
                continue

            item = RenameItem(source_path=path, new_stem=path.stem)
            row_id = self.tree.insert(
                "",
                "end",
                values=(item.current_name, item.extension or "-", item.new_stem, item.folder),
            )
            self.items[row_id] = item
            self.path_index[path] = row_id
            if first_added_row is None:
                first_added_row = row_id
            added_count += 1

        if added_count == 0:
            if skipped_dirs > 0:
                self.status_var.set("フォルダは追加できません。ファイルをドロップしてください。")
            else:
                self.status_var.set("追加済みのファイルだけが選択されました。")
            return

        if first_added_row is not None:
            self._select_row(first_added_row)
            self._focus_name_entry()

        status = f"{source_label}で{added_count}件追加しました。すぐに名前を入力できます。"
        if skipped_dirs > 0:
            status += f" フォルダ{skipped_dirs}件は無視しました。"
        self.status_var.set(status)
        self._update_detail_text()

    def remove_selected(self) -> None:
        selected = self.tree.selection()
        if not selected:
            self.status_var.set("削除する行を選択してください。")
            return

        for row_id in selected:
            item = self.items.pop(row_id)
            self.path_index.pop(item.source_path, None)
            self.tree.delete(row_id)

        remaining = self.tree.get_children()
        if remaining:
            self._select_row(remaining[0])
        else:
            self.active_row = None
            self.name_var.set("")
        self.status_var.set(f"{len(selected)}件削除しました。")
        self._update_detail_text()

    def clear_all(self) -> None:
        if not self.items:
            self.status_var.set("一覧は空です。")
            return

        if not messagebox.askyesno("確認", "一覧を全てクリアしますか？"):
            return

        for row_id in list(self.items):
            self.tree.delete(row_id)

        self.items.clear()
        self.path_index.clear()
        self.active_row = None
        self.name_var.set("")
        self.status_var.set("一覧をクリアしました。")
        self._update_detail_text()

    def reset_selected(self) -> None:
        row_id = self._selected_row()
        if row_id is None:
            self.status_var.set("名前を戻す行を選択してください。")
            return

        item = self.items[row_id]
        item.new_stem = item.source_path.stem
        self._refresh_row(row_id)
        self.name_var.set(item.new_stem)
        self._focus_name_entry()
        self.status_var.set("選択中の名前を元に戻しました。")

    def on_selection_changed(self, _event: tk.Event) -> None:
        selected = self.tree.selection()
        previous_row = self.active_row
        next_row = selected[0] if selected else None
        if previous_row == next_row:
            return

        if previous_row is not None and previous_row in self.items and previous_row != next_row:
            self.items[previous_row].new_stem = self.name_var.get()
            self._refresh_row(previous_row)

        self.active_row = next_row
        if next_row is not None:
            item = self.items[next_row]
            self.name_var.set(item.new_stem)
            self.root.after_idle(self._focus_name_entry)
        else:
            self.name_var.set("")
        self._update_detail_text()

    def apply_current_and_move_next(self) -> None:
        row_id = self._selected_row()
        if row_id is None:
            self.status_var.set("名前を入力する行がありません。")
            return

        item = self.items[row_id]
        item.new_stem = self.name_var.get()
        self._refresh_row(row_id)

        next_row = self.tree.next(row_id)
        if next_row:
            self._select_row(next_row)
            self.status_var.set("名前を保存して次のファイルへ移動しました。")
        else:
            self._focus_name_entry()
            self.status_var.set("最後のファイルまで入力しました。`リネーム変更` で一括実行できます。")

    def translate_titles_to_japanese(self) -> None:
        if self.translation_in_progress:
            self.status_var.set("翻訳を実行中です。完了まで待ってください。")
            return

        if not self.items:
            self.status_var.set("翻訳するファイルがありません。")
            return

        self._commit_active_name()
        targets = [
            (row_id, item.new_stem)
            for row_id, item in self.items.items()
            if self._looks_like_english_title(item.new_stem)
        ]

        if not targets:
            self.status_var.set("英語タイトルらしい名前が見つかりませんでした。")
            return

        if any(invalid_windows_name(text) for _, text in targets):
            messagebox.showwarning("入力を確認してください", "名前に使えない文字や長さなどを修正してから翻訳してください。", parent=self.root)
            return
        use_wikipedia = self.lookup_games.get()
        policy = ("英字を含む入力名（拡張子を除く）を整形して英語版Wikipediaへ送信し、ゲーム名を照合します。\n"
                  "接続元のIPアドレス等も伝わります。個人情報や機密を含む場合は中止してください。\n"
                  "照合を省くには「翻訳設定」の「Wikipediaでゲーム名を照合」をオフにしてください。\n\n"
                  if use_wikipedia else "名前を外部サービスへ送信せず、このPCで翻訳します。\n\n")
        if not messagebox.askokcancel(
                f"英語から日本語へ翻訳（{len(targets)}件）",
                policy + "ファイル本体やフォルダパスは送信しません。\n"
                "Google Chromeが開いたら「翻訳を開始」を押してください。\n"
                "初回は言語パックをダウンロードします。\n\n"
                "翻訳は候補の作成までです。続けますか？",
                parent=self.root, default="cancel" if use_wikipedia else "ok"):
            self.status_var.set("翻訳を中止しました。")
            return
        self.translation_cancel.clear()
        self._set_translation_busy(True)
        self.translation_snapshot = {
            row: (self.items[row].source_path, text) for row, text in targets
        }
        self.status_var.set("Wikipediaでゲーム名を照合しています…" if use_wikipedia
                            else "Chromeで「翻訳を開始」を押してください。")
        threading.Thread(target=self._translate_worker, args=(targets, use_wikipedia), daemon=True).start()

    def _translate_worker(self, targets: list[tuple[str, str]], use_wikipedia: bool = False) -> None:
        translated = {}
        message = None
        groups = {}
        for row_id, text in targets:
            groups.setdefault(self._prepare_text_for_translation(text), []).append((row_id, text))

        try:
            if use_wikipedia and not self.translation_cancel.is_set():
                try:
                    with ServiceSession(self.translation_cancel) as session:
                        for name in list(groups):
                            if self.translation_cancel.is_set():
                                break
                            match = self._resolve_game_title_match(name, session)
                            if match.is_game:
                                for row, original in groups.pop(name):
                                    translated[row] = (self._sanitize_translated_stem(match.japanese_title)
                                                       if match.japanese_title else original)
                except Exception as exc:
                    record_failure("wikipedia", exc)
                    message = "Wikipediaへの照合を中断し、残りは端末内翻訳に切り替えました。"
            if groups and not self.translation_cancel.is_set():
                if use_wikipedia:
                    self.result_queue.put(("progress", {}, 0, "Chromeで「翻訳を開始」を押してください。"))
                results = translate_in_chrome(list(groups), self.translation_cancel)
                for name, rows in groups.items():
                    result = self._sanitize_translated_stem(results.get(name, ""))
                    if not invalid_windows_name(result):
                        translated.update((row, result) for row, _ in rows)
        except TranslationError as exc:
            message = str(exc)
        except Exception as exc:
            record_failure("translation", exc)
            message = "端末内翻訳を開始できません。Chromeとアプリの起動状態を確認してください。"
        self.result_queue.put(("translation", translated, len(targets) - len(translated), message))

    def _finish_translation(
        self,
        translated: dict[str, str],
        failed_count: int,
        error_message: str | None,
    ) -> None:
        self._commit_active_name()
        self._set_translation_busy(False)

        if self.translation_cancel.is_set():
            self.translation_snapshot.clear()
            self.status_var.set("翻訳を中止しました。入力はそのままです。")
            return
        if error_message and not translated:
            self.translation_snapshot.clear()
            messagebox.showerror("翻訳失敗", error_message, parent=self.root)
            self.status_var.set("翻訳できませんでした。入力はそのままです。")
            return

        applied_count = 0
        skipped_count = 0
        for row_id, translated_name in translated.items():
            item = self.items.get(row_id)
            if item is None or self.translation_snapshot.get(row_id) != (item.source_path, item.new_stem):
                skipped_count += 1
                continue
            self.items[row_id].new_stem = translated_name
            self._refresh_row(row_id)
            applied_count += 1
        self.translation_snapshot.clear()

        selected_row = self._selected_row()
        if selected_row is not None and selected_row in self.items:
            self.name_var.set(self.items[selected_row].new_stem)

        summary = f"翻訳処理完了　反映 {applied_count}件"
        if failed_count:
            summary += f"　失敗 {failed_count}件（入力を保持）"
        if skipped_count:
            summary += f"　編集中・削除済み {skipped_count}件を保護"
        self.status_var.set(summary + ("　" + error_message if error_message else ""))

    def _set_translation_busy(self, is_busy: bool) -> None:
        self.translation_in_progress = is_busy
        if is_busy:
            self.translate_button.configure(text="翻訳を中止", command=self.translation_cancel.set)
        else:
            self.translate_button.configure(text="英語を日本語に翻訳", command=self.translate_titles_to_japanese)

    def _poll_background_results(self) -> None:
        try:
            while True:
                job_type, translated, failed_count, error_message = self.result_queue.get_nowait()
                if job_type == "progress":
                    self.status_var.set(error_message)
                elif job_type == "translation":
                    self._finish_translation(translated, failed_count, error_message)
        except queue.Empty:
            pass

        try:
            self.poll_job = self.root.after(100, self._poll_background_results)
        except tk.TclError:
            pass

    def rename_files(self) -> None:
        if self.translation_in_progress:
            self.status_var.set("翻訳の完了後にリネームしてください。")
            return
        self._commit_active_name()
        plans, errors = self._build_plan()
        if errors:
            messagebox.showerror("入力エラー", "\n".join(errors))
            self.status_var.set("入力内容を修正してください。")
            return

        changes = [(row_id, source, target) for row_id, source, target in plans if str(source) != str(target)]
        if not changes:
            self.status_var.set("変更がないため、リネームは実行されませんでした。")
            return

        if not messagebox.askyesno("確認", f"{len(changes)}件のファイル名を変更しますか？"):
            return

        try:
            execute_renames(changes)
        except RenameFailure as exc:
            for row, location in exc.locations.items():
                self.items[row].source_path = location
                self._refresh_row(row)
            self.path_index = {item.source_path: row for row, item in self.items.items()}
            details = "\n元の名前へ復元しました。"
            if exc.recovery_errors:
                details = "\n復元できないファイルがあります。一覧の現在の名前を確認してください。\n" + "\n".join(exc.recovery_errors)
            record_failure("rename", exc.__cause__ or exc)
            messagebox.showerror("リネーム失敗", f"{user_error(exc.__cause__ or exc)}{details}")
            self.status_var.set("リネームに失敗しました。")
            return

        self.path_index.clear()
        for row_id, old_path, new_path in changes:
            item = self.items[row_id]
            if item.source_path == old_path:
                item.source_path = new_path
                item.new_stem = new_path.stem
                self._refresh_row(row_id)

        for row_id, item in self.items.items():
            self.path_index[item.source_path] = row_id

        selected_row = self._selected_row()
        if selected_row is not None and selected_row in self.items:
            self.name_var.set(self.items[selected_row].new_stem)

        self.status_var.set(f"{len(changes)}件のファイル名を変更しました。")
        self._update_detail_text()

    def _build_plan(self) -> tuple[list[tuple[str, Path, Path]], list[str]]:
        errors: list[str] = []
        plans: list[tuple[str, Path, Path]] = []
        planned_targets: dict[Path, str] = {}
        source_paths = {item.source_path for item in self.items.values()}

        for row_id, item in self.items.items():
            new_stem = item.new_stem
            display_name = item.current_name
            if not item.source_path.is_file():
                errors.append(f"ファイルが見つかりません: {item.source_path}")
                continue

            reason = invalid_windows_name(item.target_name)
            if reason:
                errors.append(f"「{display_name}」: {reason}")
                continue
            if not new_stem:
                errors.append(f"「{display_name}」の新しい名前が空です。")
                continue

            if any(char in INVALID_CHARS or ord(char) < 32 for char in new_stem):
                errors.append(f"「{display_name}」の新しい名前に使えない文字が含まれています。")
                continue

            if new_stem.endswith(" ") or new_stem.endswith("."):
                errors.append(f"「{display_name}」の新しい名前は末尾をスペースやドットにできません。")
                continue

            if new_stem.split(".", 1)[0].rstrip(" ").upper() in WINDOWS_RESERVED_NAMES:
                errors.append(f"「{display_name}」の新しい名前は Windows の予約名です。")
                continue

            target = item.source_path.with_name(f"{new_stem}{item.extension}")

            if target in planned_targets:
                errors.append(f"同じ保存先に重複する名前があります: {target.name}")
                continue

            if os.path.lexists(target) and target not in source_paths:
                errors.append(f"既に存在するファイル名と衝突します: {target}")
                continue

            planned_targets[target] = row_id
            plans.append((row_id, item.source_path, target))

        return plans, errors

    def _refresh_row(self, row_id: str) -> None:
        item = self.items[row_id]
        self.tree.item(
            row_id,
            values=(item.current_name, item.extension or "-", item.new_stem, item.folder),
        )

    def _selected_row(self) -> str | None:
        selected = self.tree.selection()
        return selected[0] if selected else None

    def _select_row(self, row_id: str) -> None:
        self._commit_active_name()
        self.tree.selection_set(row_id)
        self.tree.focus(row_id)
        self.tree.see(row_id)
        if row_id in self.items:
            self.active_row = row_id
            self.name_var.set(self.items[row_id].new_stem)

    def _focus_name_entry(self) -> None:
        self.name_entry.focus_set()
        self.name_entry.select_range(0, tk.END)
        self.name_entry.icursor(tk.END)

    def _commit_active_name(self) -> None:
        row_id = self.active_row
        if row_id not in self.items:
            return
        self.items[row_id].new_stem = self.name_var.get()
        self._refresh_row(row_id)

    def _update_detail_text(self) -> None:
        count = len(self.items)
        selected_row = self._selected_row()
        current_name = self.items[selected_row].current_name if selected_row is not None else "なし"
        self.detail_var.set(
            f"一覧: {count}件 / 入力対象: {current_name} / 新しい名前は拡張子を除いた部分だけ入力します。"
        )

    def _looks_like_english_title(self, text: str) -> bool:
        return bool(re.search(r"[A-Za-z]", text))

    def _prepare_text_for_translation(self, text: str) -> str:
        prepared = re.sub(r"[._]+", " ", text)
        prepared = re.sub(r"\s*-\s*", " - ", prepared)
        prepared = re.sub(r"\s+", " ", prepared)
        return prepared.strip()

    def _sanitize_translated_stem(self, text: str) -> str:
        sanitized = text.translate(TRANSLATION_REPLACEMENTS)
        sanitized = re.sub(r"[\r\n\t]+", " ", sanitized)
        sanitized = re.sub(r"\s+", " ", sanitized).strip(" .")
        if sanitized.upper() in WINDOWS_RESERVED_NAMES:
            sanitized = f"{sanitized}_jp"
        return sanitized

    def _resolve_game_title_match(self, title: str, session) -> GameTitleMatch:
        direct_match = self._query_wikipedia_title(title, session)
        if direct_match.is_game:
            return direct_match

        search_match = self._search_wikipedia_game_title(title, session)
        if search_match.is_game:
            return search_match

        return GameTitleMatch(is_game=False)

    def _query_wikipedia_title(self, title: str, session) -> GameTitleMatch:
        params = {
            "action": "query",
            "titles": title,
            "prop": "langlinks|description",
            "lllang": "ja",
            "redirects": "1",
            "format": "json",
            "formatversion": "2",
        }
        pages = wikipedia_pages(session, params)
        if not pages:
            return GameTitleMatch(is_game=False)

        return self._build_game_title_match(title, pages[0])

    def _search_wikipedia_game_title(self, title: str, session) -> GameTitleMatch:
        params = {
            "action": "query",
            "generator": "search",
            "gsrsearch": title,
            "gsrlimit": 5,
            "prop": "langlinks|description",
            "lllang": "ja",
            "format": "json",
            "formatversion": "2",
        }
        pages = wikipedia_pages(session, params)
        if not pages:
            return GameTitleMatch(is_game=False)

        best_page = self._pick_best_game_page(title, pages)
        if best_page is None:
            return GameTitleMatch(is_game=False)

        return self._build_game_title_match(title, best_page)

    def _pick_best_game_page(self, query: str, pages: list[dict[str, object]]) -> dict[str, object] | None:
        best_page: dict[str, object] | None = None
        best_score = 99

        for page in pages:
            description = str(page.get("description", "")).lower()
            if not self._description_looks_like_game(description):
                continue

            title = str(page.get("title", ""))
            score = self._score_game_page_match(query, title, description)
            if score > best_score:
                best_score = score
                best_page = page
            elif score == best_score:
                best_page = None

        return best_page

    def _build_game_title_match(self, query: str, page: dict[str, object]) -> GameTitleMatch:
        description = str(page.get("description", "")).lower()
        if not self._description_looks_like_game(description):
            return GameTitleMatch(is_game=False)

        japanese_title = None
        langlinks = page.get("langlinks", [])
        if isinstance(langlinks, list) and langlinks:
            japanese_title = str(langlinks[0].get("title", "")).strip() or None
            if japanese_title:
                japanese_title = re.sub(r"\s*\((?:\d{4}年の)?(?:コンピュータゲーム|ゲーム)\)$", "", japanese_title)
                if not re.search(r"[\u3040-\u30ff\u3400-\u9fff]", japanese_title):
                    japanese_title = None

        return GameTitleMatch(is_game=True, japanese_title=japanese_title)

    def _description_looks_like_game(self, description: str) -> bool:
        description = description.lower().replace("visual novel", "video game")
        if not description:
            return False
        if any(keyword in description for keyword in NON_GAME_DESCRIPTION_KEYWORDS):
            return False
        return any(keyword in description for keyword in GAME_DESCRIPTION_KEYWORDS)

    def _score_game_page_match(self, query: str, title: str, description: str) -> int:
        normalized_query = self._normalize_title_for_match(query)
        normalized_title = self._normalize_title_for_match(title)
        base_title = normalized_title

        score = 0
        if normalized_title == normalized_query:
            score += 100
        if base_title == normalized_query:
            score += 80
        if normalized_query in normalized_title or normalized_title in normalized_query:
            score += 25
        if any(keyword in description for keyword in GAME_DESCRIPTION_KEYWORDS):
            score += 20
        if "series" in description or "franchise" in description:
            score -= 5

        return score

    def _normalize_title_for_match(self, text: str) -> str:
        normalized = text.lower()
        normalized = re.sub(r"\s*\((?:\d{4} )?(?:video game|game|visual novel)\)\s*$", " ", normalized)
        normalized = re.sub(r"[^a-z0-9]+", "", normalized)
        return normalized

    def _setup_drag_and_drop(self) -> None:
        if TkinterDnD is None or DND_FILES is None:
            self.status_var.set("ドラッグ追加を利用できません。「ファイルを追加」を使うか、最新版を再ダウンロードしてください。")
            return

        try:
            self.root.drop_target_register(DND_FILES)
            self.root.dnd_bind("<<Drop>>", self._handle_file_drop)
            self.dragdrop_enabled = True
        except tk.TclError:
            self.dragdrop_enabled = False
            self.status_var.set("ドラッグ追加の初期化に失敗しました。`ファイルを追加` は使えます。")

    def _handle_file_drop(self, event: tk.Event) -> str:
        try:
            raw_paths = self.root.tk.splitlist(event.data)
        except tk.TclError:
            raw_paths = (event.data,)

        dropped_paths = [str(Path(raw_path)) for raw_path in raw_paths if raw_path]
        if dropped_paths:
            self._add_paths(dropped_paths, source_label="ドラッグ")

        return "break"

    def _close_window(self) -> None:
        self.translation_cancel.set()
        if self.search_tools_window is not None and self.search_tools_window.winfo_exists():
            worker = self.search_tools_window.worker
            if worker is not None and worker.is_alive():
                self.search_tools_window.cancel_event.set()
                self.status_var.set("現在のファイル処理を完了してから閉じます...")
                self.root.after(100, self._close_window)
                return
            self.search_tools_window.destroy()
        self.root.after_cancel(self.poll_job)
        self.root.destroy()


def main() -> None:
    configure_logging()
    try:
        root = TkinterDnD.Tk() if TkinterDnD is not None else tk.Tk()
    except tk.TclError as exc:
        record_failure("drag and drop initialization", exc)
        root = tk.Tk()
    def report_callback_exception(kind, value, traceback):
        record_failure("UI callback", value)
        messagebox.showerror("処理エラー", user_error(value), parent=root)
    root.report_callback_exception = report_callback_exception
    style = ttk.Style()
    try:
        style.theme_use("vista")
    except tk.TclError:
        pass
    app = EasyRenameApp(root)
    app._update_detail_text()
    if len(sys.argv) == 3 and sys.argv[1] == "--diagnostics":
        import ssl
        root.withdraw()
        report = {"version": VERSION, "python": sys.version, "openssl": ssl.OPENSSL_VERSION,
                  "tcl": root.tk.call("info", "patchlevel"), "dragdrop": app.dragdrop_enabled,
                  "translation_client": Path(resource_path("translate.html")).is_file(),
                  "chrome_detected": chrome_path() is not None, "wikipedia_client": ServiceSession is not None,
                  "icon_loaded": app.app_icon is not None,
                  "frozen": bool(getattr(sys, "frozen", False)), "contact_configured": bool(CONTACT_URL)}
        Path(sys.argv[2]).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        app._close_window()
        return
    root.mainloop()


if __name__ == "__main__":
    main()
