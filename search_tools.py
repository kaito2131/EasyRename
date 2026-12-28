from __future__ import annotations

import csv
import hashlib
import os
import queue
import shutil
import subprocess
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Callable, Iterable

from file_ops import transfer_file
from diagnostics import record_failure, user_error


class SearchToolsWindow(tk.Toplevel):
    """EasyRename 用のファイル・フォルダ整理ツール。"""

    def __init__(
        self,
        master: tk.Misc,
        on_add_files: Callable[[list[str]], None] | None = None,
    ) -> None:
        super().__init__(master)
        self.title("検索 / 整理ツール")
        self.geometry("1180x760")
        self.minsize(900, 620)

        self.on_add_files = on_add_files
        self.worker: threading.Thread | None = None
        self.cancel_event = threading.Event()
        self.result_queue: queue.Queue[tuple[str, object]] = queue.Queue()

        self.folder_results: list[tuple[int, str]] = []
        self.extension_results: list[str] = []
        self.empty_results: list[str] = []
        self.duplicate_results: list[tuple[int, str, list[str]]] = []
        self.duplicate_path_by_iid: dict[str, str] = {}

        self.folder_min_count = tk.IntVar(value=5)
        self.folder_count_files = tk.BooleanVar(value=True)
        self.folder_count_dirs = tk.BooleanVar(value=True)
        self.folder_recursive = tk.BooleanVar(value=True)
        self.folder_include_root = tk.BooleanVar(value=True)

        self.extension_text = tk.StringVar(value=".zip")
        self.extension_recursive = tk.BooleanVar(value=True)
        self.extension_preserve_structure = tk.BooleanVar(value=False)

        self.empty_recursive = tk.BooleanVar(value=True)
        self.empty_include_root = tk.BooleanVar(value=True)

        self.duplicate_recursive = tk.BooleanVar(value=True)

        self.status_var = tk.StringVar(value="検索対象フォルダを追加してください。")

        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.poll_job = self.after(100, self._poll_queue)

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        roots_frame = ttk.LabelFrame(self, text="検索対象フォルダ", padding=10)
        roots_frame.pack(fill="x", padx=12, pady=(12, 8))
        roots_frame.columnconfigure(0, weight=1)

        self.root_list = tk.Listbox(roots_frame, height=4, selectmode="extended")
        self.root_list.grid(row=0, column=0, rowspan=3, sticky="nsew")

        root_scroll = ttk.Scrollbar(roots_frame, orient="vertical", command=self.root_list.yview)
        root_scroll.grid(row=0, column=1, rowspan=3, sticky="ns")
        self.root_list.configure(yscrollcommand=root_scroll.set)

        ttk.Button(roots_frame, text="フォルダ追加", command=self._add_root).grid(
            row=0, column=2, padx=(10, 0), sticky="ew"
        )
        ttk.Button(roots_frame, text="選択を削除", command=self._remove_roots).grid(
            row=1, column=2, padx=(10, 0), pady=4, sticky="ew"
        )
        ttk.Button(roots_frame, text="全てクリア", command=self._clear_roots).grid(
            row=2, column=2, padx=(10, 0), sticky="ew"
        )

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, padx=12, pady=(0, 8))

        folder_tab = ttk.Frame(self.notebook, padding=10)
        extension_tab = ttk.Frame(self.notebook, padding=10)
        empty_tab = ttk.Frame(self.notebook, padding=10)
        duplicate_tab = ttk.Frame(self.notebook, padding=10)

        self.notebook.add(folder_tab, text="項目数でフォルダ検索")
        self.notebook.add(extension_tab, text="拡張子検索 / コピー / 移動")
        self.notebook.add(empty_tab, text="空フォルダ検索")
        self.notebook.add(duplicate_tab, text="重複ファイル検索")

        self._build_folder_tab(folder_tab)
        self._build_extension_tab(extension_tab)
        self._build_empty_tab(empty_tab)
        self._build_duplicate_tab(duplicate_tab)

        ttk.Label(
            self,
            textvariable=self.status_var,
            anchor="w",
            padding=(12, 4, 12, 10),
        ).pack(fill="x")

    def _build_folder_tab(self, parent: ttk.Frame) -> None:
        options = ttk.Frame(parent)
        options.pack(fill="x", pady=(0, 8))

        ttk.Label(options, text="最低項目数").pack(side="left")
        ttk.Spinbox(
            options,
            from_=1,
            to=1_000_000,
            textvariable=self.folder_min_count,
            width=8,
        ).pack(side="left", padx=(6, 14))

        ttk.Checkbutton(options, text="ファイルを数える", variable=self.folder_count_files).pack(side="left")
        ttk.Checkbutton(options, text="フォルダを数える", variable=self.folder_count_dirs).pack(side="left", padx=(10, 0))
        ttk.Checkbutton(options, text="サブフォルダも検索", variable=self.folder_recursive).pack(side="left", padx=(14, 0))
        ttk.Checkbutton(options, text="指定ルート自体も判定", variable=self.folder_include_root).pack(side="left", padx=(10, 0))

        buttons = ttk.Frame(parent)
        buttons.pack(fill="x", pady=(0, 8))

        self.folder_search_button = ttk.Button(buttons, text="検索開始", command=self._start_folder_search)
        self.folder_search_button.pack(side="left")
        self.folder_cancel_button = ttk.Button(buttons, text="キャンセル", command=self._cancel_search, state="disabled")
        self.folder_cancel_button.pack(side="left", padx=(8, 0))
        ttk.Button(buttons, text="選択フォルダを開く", command=self._open_selected_folder_result).pack(side="left", padx=(8, 0))
        ttk.Button(buttons, text="CSV出力", command=self._export_folder_csv).pack(side="right")

        result_frame = ttk.Frame(parent)
        result_frame.pack(fill="both", expand=True)

        self.folder_tree = ttk.Treeview(result_frame, columns=("count", "path"), show="headings", selectmode="browse")
        self.folder_tree.heading("count", text="項目数")
        self.folder_tree.heading("path", text="フォルダ")
        self.folder_tree.column("count", width=100, anchor="center", stretch=False)
        self.folder_tree.column("path", width=900, anchor="w")
        self._attach_tree_scrollbars(result_frame, self.folder_tree)
        self.folder_tree.bind("<Double-1>", lambda _event: self._open_selected_folder_result())

    def _build_extension_tab(self, parent: ttk.Frame) -> None:
        options = ttk.Frame(parent)
        options.pack(fill="x", pady=(0, 6))

        ttk.Label(options, text="拡張子").pack(side="left")
        ttk.Entry(options, textvariable=self.extension_text, width=32).pack(side="left", padx=(6, 8))
        ttk.Label(options, text="例: .zip / png,jpg,webp / *.tar.gz").pack(side="left")
        ttk.Checkbutton(options, text="サブフォルダも検索", variable=self.extension_recursive).pack(side="right")

        action_options = ttk.Frame(parent)
        action_options.pack(fill="x", pady=(0, 8))
        ttk.Checkbutton(
            action_options,
            text="コピー/移動時に元のフォルダ構造を維持",
            variable=self.extension_preserve_structure,
        ).pack(side="left")
        ttk.Label(
            action_options,
            text="※OFFの場合は1フォルダへ集約。同名は (1), (2)... を付けて保護します。",
        ).pack(side="left", padx=(10, 0))

        buttons = ttk.Frame(parent)
        buttons.pack(fill="x", pady=(0, 6))

        self.extension_search_button = ttk.Button(buttons, text="検索開始", command=self._start_extension_search)
        self.extension_search_button.pack(side="left")
        self.extension_cancel_button = ttk.Button(buttons, text="キャンセル", command=self._cancel_search, state="disabled")
        self.extension_cancel_button.pack(side="left", padx=(8, 0))
        ttk.Button(buttons, text="選択をEasyRenameへ追加", command=self._add_selected_extension_results).pack(side="left", padx=(8, 0))
        ttk.Button(buttons, text="全件EasyRenameへ追加", command=self._add_all_extension_results).pack(side="left", padx=(8, 0))
        ttk.Button(buttons, text="ファイルの場所を開く", command=self._open_selected_extension_result).pack(side="left", padx=(8, 0))
        ttk.Button(buttons, text="CSV出力", command=self._export_extension_csv).pack(side="right")

        file_ops = ttk.Frame(parent)
        file_ops.pack(fill="x", pady=(0, 8))
        ttk.Label(file_ops, text="検索結果を整理:").pack(side="left")
        self.copy_selected_button = ttk.Button(file_ops, text="選択をコピー", command=lambda: self._start_file_operation("copy", False))
        self.copy_selected_button.pack(side="left", padx=(8, 0))
        self.copy_all_button = ttk.Button(file_ops, text="全件コピー", command=lambda: self._start_file_operation("copy", True))
        self.copy_all_button.pack(side="left", padx=(8, 0))
        self.move_selected_button = ttk.Button(file_ops, text="選択を移動", command=lambda: self._start_file_operation("move", False))
        self.move_selected_button.pack(side="left", padx=(8, 0))
        self.move_all_button = ttk.Button(file_ops, text="全件移動", command=lambda: self._start_file_operation("move", True))
        self.move_all_button.pack(side="left", padx=(8, 0))

        result_frame = ttk.Frame(parent)
        result_frame.pack(fill="both", expand=True)

        self.extension_tree = ttk.Treeview(
            result_frame,
            columns=("name", "ext", "size", "folder"),
            show="headings",
            selectmode="extended",
        )
        self.extension_tree.heading("name", text="ファイル名")
        self.extension_tree.heading("ext", text="拡張子")
        self.extension_tree.heading("size", text="サイズ")
        self.extension_tree.heading("folder", text="フォルダ")
        self.extension_tree.column("name", width=290, anchor="w")
        self.extension_tree.column("ext", width=100, anchor="center", stretch=False)
        self.extension_tree.column("size", width=110, anchor="e", stretch=False)
        self.extension_tree.column("folder", width=570, anchor="w")
        self._attach_tree_scrollbars(result_frame, self.extension_tree)
        self.extension_tree.bind("<Double-1>", lambda _event: self._open_selected_extension_result())

    def _build_empty_tab(self, parent: ttk.Frame) -> None:
        options = ttk.Frame(parent)
        options.pack(fill="x", pady=(0, 8))

        ttk.Checkbutton(options, text="サブフォルダも検索", variable=self.empty_recursive).pack(side="left")
        ttk.Checkbutton(options, text="指定ルート自体も判定", variable=self.empty_include_root).pack(side="left", padx=(14, 0))
        ttk.Label(options, text="空 = 直下にファイルもフォルダも存在しないフォルダ").pack(side="left", padx=(18, 0))

        buttons = ttk.Frame(parent)
        buttons.pack(fill="x", pady=(0, 8))
        self.empty_search_button = ttk.Button(buttons, text="検索開始", command=self._start_empty_search)
        self.empty_search_button.pack(side="left")
        self.empty_cancel_button = ttk.Button(buttons, text="キャンセル", command=self._cancel_search, state="disabled")
        self.empty_cancel_button.pack(side="left", padx=(8, 0))
        ttk.Button(buttons, text="選択フォルダを開く", command=self._open_selected_empty_result).pack(side="left", padx=(8, 0))
        ttk.Button(buttons, text="CSV出力", command=self._export_empty_csv).pack(side="right")

        result_frame = ttk.Frame(parent)
        result_frame.pack(fill="both", expand=True)
        self.empty_tree = ttk.Treeview(result_frame, columns=("path",), show="headings", selectmode="extended")
        self.empty_tree.heading("path", text="空フォルダ")
        self.empty_tree.column("path", width=1000, anchor="w")
        self._attach_tree_scrollbars(result_frame, self.empty_tree)
        self.empty_tree.bind("<Double-1>", lambda _event: self._open_selected_empty_result())

    def _build_duplicate_tab(self, parent: ttk.Frame) -> None:
        options = ttk.Frame(parent)
        options.pack(fill="x", pady=(0, 8))
        ttk.Checkbutton(options, text="サブフォルダも検索", variable=self.duplicate_recursive).pack(side="left")
        ttk.Label(
            options,
            text="サイズが同じファイルだけSHA-256で比較するため、同名・別内容は重複扱いしません。",
        ).pack(side="left", padx=(18, 0))

        buttons = ttk.Frame(parent)
        buttons.pack(fill="x", pady=(0, 8))
        self.duplicate_search_button = ttk.Button(buttons, text="検索開始", command=self._start_duplicate_search)
        self.duplicate_search_button.pack(side="left")
        self.duplicate_cancel_button = ttk.Button(buttons, text="キャンセル", command=self._cancel_search, state="disabled")
        self.duplicate_cancel_button.pack(side="left", padx=(8, 0))
        ttk.Button(buttons, text="選択をEasyRenameへ追加", command=self._add_selected_duplicate_results).pack(side="left", padx=(8, 0))
        ttk.Button(buttons, text="全重複ファイルをEasyRenameへ追加", command=self._add_all_duplicate_results).pack(side="left", padx=(8, 0))
        ttk.Button(buttons, text="ファイルの場所を開く", command=self._open_selected_duplicate_result).pack(side="left", padx=(8, 0))
        ttk.Button(buttons, text="CSV出力", command=self._export_duplicate_csv).pack(side="right")

        result_frame = ttk.Frame(parent)
        result_frame.pack(fill="both", expand=True)
        self.duplicate_tree = ttk.Treeview(
            result_frame,
            columns=("size", "hash", "path"),
            show="tree headings",
            selectmode="extended",
        )
        self.duplicate_tree.heading("#0", text="グループ")
        self.duplicate_tree.heading("size", text="サイズ")
        self.duplicate_tree.heading("hash", text="SHA-256")
        self.duplicate_tree.heading("path", text="ファイル")
        self.duplicate_tree.column("#0", width=110, anchor="w", stretch=False)
        self.duplicate_tree.column("size", width=110, anchor="e", stretch=False)
        self.duplicate_tree.column("hash", width=170, anchor="w", stretch=False)
        self.duplicate_tree.column("path", width=650, anchor="w")
        self._attach_tree_scrollbars(result_frame, self.duplicate_tree)
        self.duplicate_tree.bind("<Double-1>", lambda _event: self._open_selected_duplicate_result())

    @staticmethod
    def _attach_tree_scrollbars(parent: ttk.Frame, tree: ttk.Treeview) -> None:
        y_scroll = ttk.Scrollbar(parent, orient="vertical", command=tree.yview)
        x_scroll = ttk.Scrollbar(parent, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=y_scroll.set, xscrollcommand=x_scroll.set)
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(0, weight=1)
        tree.grid(row=0, column=0, sticky="nsew")
        y_scroll.grid(row=0, column=1, sticky="ns")
        x_scroll.grid(row=1, column=0, sticky="ew")

    # ------------------------------------------------------------------
    # Search roots
    # ------------------------------------------------------------------

    def _add_root(self) -> None:
        path = filedialog.askdirectory(parent=self, title="検索対象フォルダを選択")
        if not path:
            return
        normalized = str(Path(path))
        existing = {self.root_list.get(i) for i in range(self.root_list.size())}
        if normalized not in existing:
            self.root_list.insert("end", normalized)
            self.status_var.set(f"検索対象を追加しました: {normalized}")

    def _remove_roots(self) -> None:
        for index in reversed(self.root_list.curselection()):
            self.root_list.delete(index)

    def _clear_roots(self) -> None:
        self.root_list.delete(0, "end")

    def _get_roots(self) -> list[str]:
        roots: list[str] = []
        seen: set[str] = set()
        for index in range(self.root_list.size()):
            raw = self.root_list.get(index)
            if not os.path.isdir(raw):
                continue
            key = os.path.normcase(os.path.abspath(raw))
            if key in seen:
                continue
            seen.add(key)
            roots.append(raw)
        return roots

    # ------------------------------------------------------------------
    # Folder count search
    # ------------------------------------------------------------------

    def _start_folder_search(self) -> None:
        if self._is_busy():
            return
        roots = self._require_roots()
        if not roots:
            return
        if not self.folder_count_files.get() and not self.folder_count_dirs.get():
            messagebox.showinfo("検索", "「ファイルを数える」か「フォルダを数える」を有効にしてください。", parent=self)
            return
        try:
            minimum = max(1, int(self.folder_min_count.get()))
        except (ValueError, tk.TclError):
            messagebox.showerror("入力エラー", "最低項目数を確認してください。", parent=self)
            return

        self._clear_tree(self.folder_tree)
        self.folder_results.clear()
        self._begin_worker(
            "フォルダを検索中...",
            self._folder_search_worker,
            roots,
            minimum,
            self.folder_count_files.get(),
            self.folder_count_dirs.get(),
            self.folder_recursive.get(),
            self.folder_include_root.get(),
        )

    def _folder_search_worker(
        self,
        roots: list[str],
        minimum: int,
        count_files: bool,
        count_dirs: bool,
        recursive: bool,
        include_root: bool,
    ) -> None:
        results: list[tuple[int, str]] = []
        visited: set[str] = set()
        try:
            for root in roots:
                if self.cancel_event.is_set():
                    break
                if recursive:
                    stack: list[tuple[str, bool]] = [(root, include_root)]
                    while stack and not self.cancel_event.is_set():
                        folder, should_count = stack.pop()
                        key = os.path.normcase(os.path.abspath(folder))
                        if key in visited:
                            continue
                        visited.add(key)
                        count, children = self._scan_one_folder(folder, count_files, count_dirs, True)
                        if should_count and count >= minimum:
                            results.append((count, folder))
                        for child in reversed(children):
                            stack.append((child, True))
                else:
                    targets = [root] if include_root else self._safe_child_dirs(root)
                    for folder in targets:
                        if self.cancel_event.is_set():
                            break
                        count, _ = self._scan_one_folder(folder, count_files, count_dirs, False)
                        if count >= minimum:
                            results.append((count, folder))
            results.sort(key=lambda item: (-item[0], item[1].lower()))
            self.result_queue.put(("folder_done", results))
        except Exception as exc:
            self.result_queue.put(("error", f"フォルダ検索中にエラーが発生しました。\n{exc}"))

    def _scan_one_folder(
        self,
        folder: str,
        count_files: bool,
        count_dirs: bool,
        collect_children: bool,
    ) -> tuple[int, list[str]]:
        count = 0
        children: list[str] = []
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    if self.cancel_event.is_set():
                        break
                    try:
                        is_dir = entry.is_dir(follow_symlinks=False)
                        is_file = entry.is_file(follow_symlinks=False)
                    except OSError:
                        continue
                    if is_dir:
                        if count_dirs:
                            count += 1
                        if collect_children:
                            children.append(entry.path)
                    elif is_file and count_files:
                        count += 1
        except (PermissionError, FileNotFoundError, OSError):
            pass
        return count, children

    # ------------------------------------------------------------------
    # Extension search + file operations
    # ------------------------------------------------------------------

    def _start_extension_search(self) -> None:
        if self._is_busy():
            return
        roots = self._require_roots()
        if not roots:
            return
        extensions = self._parse_extensions(self.extension_text.get())
        if not extensions:
            messagebox.showinfo("検索", "検索する拡張子を入力してください。\n例: .zip または png,jpg,webp", parent=self)
            return

        self._clear_tree(self.extension_tree)
        self.extension_results.clear()
        self._begin_worker(
            "拡張子検索中: " + ", ".join(extensions),
            self._extension_search_worker,
            roots,
            extensions,
            self.extension_recursive.get(),
        )

    def _extension_search_worker(self, roots: list[str], extensions: tuple[str, ...], recursive: bool) -> None:
        try:
            results = [
                path
                for path in self._iter_files(roots, recursive)
                if self._matches_extensions(os.path.basename(path), extensions)
            ]
            results.sort(key=str.lower)
            self.result_queue.put(("extension_done", results))
        except Exception as exc:
            self.result_queue.put(("error", f"拡張子検索中にエラーが発生しました。\n{exc}"))

    @staticmethod
    def _parse_extensions(text: str) -> tuple[str, ...]:
        normalized = text.replace(";", ",").replace(" ", ",")
        result: list[str] = []
        for raw in normalized.split(","):
            value = raw.strip().lower()
            if not value:
                continue
            if value.startswith("*"):
                value = value[1:]
            if not value.startswith("."):
                value = "." + value
            if value not in result:
                result.append(value)
        return tuple(result)

    @staticmethod
    def _matches_extensions(filename: str, extensions: tuple[str, ...]) -> bool:
        lower_name = filename.lower()
        return any(lower_name.endswith(extension) for extension in extensions)

    def _start_file_operation(self, action: str, all_results: bool) -> None:
        if self._is_busy():
            return
        if action not in {"copy", "move"}:
            return

        if all_results:
            paths = [p for p in self.extension_results if os.path.isfile(p)]
        else:
            paths = [
                p for row_id in self.extension_tree.selection()
                if (p := self._path_from_extension_row(row_id)) and os.path.isfile(p)
            ]

        if not paths:
            self.status_var.set("コピー/移動する検索結果を選択してください。")
            return

        destination = filedialog.askdirectory(parent=self, title="コピー/移動先フォルダを選択")
        if not destination:
            return

        action_jp = "移動" if action == "move" else "コピー"
        if action == "move":
            ok = messagebox.askyesno(
                "移動の確認",
                f"{len(paths)}件のファイルを移動します。\n元の場所からファイルがなくなります。\n\n続行しますか？",
                parent=self,
                icon="warning",
            )
            if not ok:
                return

        roots = self._get_roots()
        preserve = self.extension_preserve_structure.get()
        self._begin_worker(
            f"{len(paths)}件を{action_jp}中...",
            self._file_operation_worker,
            paths,
            destination,
            action,
            preserve,
            roots,
        )

    def _file_operation_worker(
        self,
        paths: list[str],
        destination: str,
        action: str,
        preserve_structure: bool,
        roots: list[str],
    ) -> None:
        completed: list[tuple[str, str]] = []
        failures: list[tuple[str, str]] = []
        try:
            for source in paths:
                if self.cancel_event.is_set():
                    break
                try:
                    target = self._build_destination(source, destination, preserve_structure, roots)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target = self._unique_destination(target)
                    transfer_file(Path(source), target, move=action == "move")
                    completed.append((source, str(target)))
                except (OSError, shutil.Error) as exc:
                    record_failure("file transfer", exc)
                    failures.append((source, user_error(exc)))
            self.result_queue.put((
                "file_operation_done",
                {
                    "action": action,
                    "completed": completed,
                    "failures": failures,
                    "cancelled": self.cancel_event.is_set(),
                },
            ))
        except Exception as exc:
            self.result_queue.put(("error", f"ファイル操作中にエラーが発生しました。\n{exc}"))

    @staticmethod
    def _build_destination(
        source: str,
        destination: str,
        preserve_structure: bool,
        roots: list[str],
    ) -> Path:
        src = Path(source)
        dest = Path(destination)
        if not preserve_structure:
            return dest / src.name

        source_abs = os.path.abspath(source)
        matching_roots: list[tuple[int, str]] = []
        for root in roots:
            root_abs = os.path.abspath(root)
            try:
                if os.path.commonpath([source_abs, root_abs]) == root_abs:
                    matching_roots.append((len(root_abs), root_abs))
            except ValueError:
                continue

        if not matching_roots:
            return dest / src.name

        _, best_root = max(matching_roots, key=lambda item: item[0])
        relative = Path(os.path.relpath(source_abs, best_root))
        root_name = Path(best_root).name or "root"
        return dest / root_name / relative

    @staticmethod
    def _unique_destination(path: Path) -> Path:
        if not os.path.lexists(path):
            return path
        parent = path.parent
        name = path.name
        suffixes = "".join(path.suffixes)
        stem = name[:-len(suffixes)] if suffixes else name
        counter = 1
        while True:
            candidate = parent / f"{stem} ({counter}){suffixes}"
            if not os.path.lexists(candidate):
                return candidate
            counter += 1

    # ------------------------------------------------------------------
    # Empty folder search
    # ------------------------------------------------------------------

    def _start_empty_search(self) -> None:
        if self._is_busy():
            return
        roots = self._require_roots()
        if not roots:
            return
        self._clear_tree(self.empty_tree)
        self.empty_results.clear()
        self._begin_worker(
            "空フォルダを検索中...",
            self._empty_search_worker,
            roots,
            self.empty_recursive.get(),
            self.empty_include_root.get(),
        )

    def _empty_search_worker(self, roots: list[str], recursive: bool, include_root: bool) -> None:
        results: list[str] = []
        visited: set[str] = set()
        try:
            for root in roots:
                if self.cancel_event.is_set():
                    break
                if recursive:
                    stack: list[tuple[str, bool]] = [(root, include_root)]
                    while stack and not self.cancel_event.is_set():
                        folder, should_check = stack.pop()
                        key = os.path.normcase(os.path.abspath(folder))
                        if key in visited:
                            continue
                        visited.add(key)
                        children, is_empty = self._inspect_empty_folder(folder)
                        if should_check and is_empty:
                            results.append(folder)
                        for child in reversed(children):
                            stack.append((child, True))
                else:
                    targets = [root] if include_root else self._safe_child_dirs(root)
                    for folder in targets:
                        if self.cancel_event.is_set():
                            break
                        _children, is_empty = self._inspect_empty_folder(folder)
                        if is_empty:
                            results.append(folder)
            results.sort(key=str.lower)
            self.result_queue.put(("empty_done", results))
        except Exception as exc:
            self.result_queue.put(("error", f"空フォルダ検索中にエラーが発生しました。\n{exc}"))

    def _inspect_empty_folder(self, folder: str) -> tuple[list[str], bool]:
        children: list[str] = []
        try:
            with os.scandir(folder) as entries:
                found_any = False
                for entry in entries:
                    if self.cancel_event.is_set():
                        break
                    found_any = True
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            children.append(entry.path)
                    except OSError:
                        continue
                return children, not found_any
        except (PermissionError, FileNotFoundError, OSError):
            # 読み取れないフォルダを「空」と誤判定しない。
            return children, False

    # ------------------------------------------------------------------
    # Duplicate file search
    # ------------------------------------------------------------------

    def _start_duplicate_search(self) -> None:
        if self._is_busy():
            return
        roots = self._require_roots()
        if not roots:
            return
        self._clear_tree(self.duplicate_tree)
        self.duplicate_results.clear()
        self.duplicate_path_by_iid.clear()
        self._begin_worker(
            "重複候補を列挙中...",
            self._duplicate_search_worker,
            roots,
            self.duplicate_recursive.get(),
        )

    def _duplicate_search_worker(self, roots: list[str], recursive: bool) -> None:
        try:
            size_groups: dict[int, list[str]] = {}
            for path in self._iter_files(roots, recursive):
                if self.cancel_event.is_set():
                    break
                try:
                    size = os.path.getsize(path)
                except OSError:
                    continue
                size_groups.setdefault(size, []).append(path)

            candidates = [(size, paths) for size, paths in size_groups.items() if len(paths) > 1]
            total_candidates = sum(len(paths) for _size, paths in candidates)
            self.result_queue.put(("status", f"重複候補 {total_candidates}件をSHA-256で確認中..."))

            hash_groups: dict[tuple[int, str], list[str]] = {}
            for size, paths in candidates:
                for path in paths:
                    if self.cancel_event.is_set():
                        break
                    digest = self._sha256_file(path)
                    if digest is not None:
                        hash_groups.setdefault((size, digest), []).append(path)
                if self.cancel_event.is_set():
                    break

            results: list[tuple[int, str, list[str]]] = []
            for (size, digest), paths in hash_groups.items():
                if len(paths) > 1:
                    paths.sort(key=str.lower)
                    results.append((size, digest, paths))
            results.sort(key=lambda item: (-item[0], item[1]))
            self.result_queue.put(("duplicate_done", results))
        except Exception as exc:
            self.result_queue.put(("error", f"重複ファイル検索中にエラーが発生しました。\n{exc}"))

    def _sha256_file(self, path: str) -> str | None:
        hasher = hashlib.sha256()
        try:
            with open(path, "rb") as file:
                while True:
                    if self.cancel_event.is_set():
                        return None
                    chunk = file.read(1024 * 1024)
                    if not chunk:
                        break
                    hasher.update(chunk)
            return hasher.hexdigest()
        except (PermissionError, FileNotFoundError, OSError):
            return None

    # ------------------------------------------------------------------
    # Shared file enumeration
    # ------------------------------------------------------------------

    def _iter_files(self, roots: Iterable[str], recursive: bool) -> Iterable[str]:
        visited_dirs: set[str] = set()
        yielded_files: set[str] = set()

        for root in roots:
            if self.cancel_event.is_set():
                break

            if recursive:
                stack = [root]
                while stack and not self.cancel_event.is_set():
                    folder = stack.pop()
                    key = os.path.normcase(os.path.abspath(folder))
                    if key in visited_dirs:
                        continue
                    visited_dirs.add(key)
                    try:
                        with os.scandir(folder) as entries:
                            for entry in entries:
                                if self.cancel_event.is_set():
                                    break
                                try:
                                    if entry.is_dir(follow_symlinks=False):
                                        stack.append(entry.path)
                                    elif entry.is_file(follow_symlinks=False):
                                        file_key = os.path.normcase(os.path.abspath(entry.path))
                                        if file_key not in yielded_files:
                                            yielded_files.add(file_key)
                                            yield entry.path
                                except OSError:
                                    continue
                    except (PermissionError, FileNotFoundError, OSError):
                        continue
            else:
                try:
                    with os.scandir(root) as entries:
                        for entry in entries:
                            if self.cancel_event.is_set():
                                break
                            try:
                                if entry.is_file(follow_symlinks=False):
                                    file_key = os.path.normcase(os.path.abspath(entry.path))
                                    if file_key not in yielded_files:
                                        yielded_files.add(file_key)
                                        yield entry.path
                            except OSError:
                                continue
                except (PermissionError, FileNotFoundError, OSError):
                    continue

    @staticmethod
    def _safe_child_dirs(root: str) -> list[str]:
        result: list[str] = []
        try:
            with os.scandir(root) as entries:
                for entry in entries:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            result.append(entry.path)
                    except OSError:
                        continue
        except (PermissionError, FileNotFoundError, OSError):
            pass
        return result

    # ------------------------------------------------------------------
    # Queue / result display
    # ------------------------------------------------------------------

    def _poll_queue(self) -> None:
        try:
            while True:
                event_type, payload = self.result_queue.get_nowait()

                if event_type == "status":
                    self.status_var.set(str(payload))

                elif event_type == "folder_done":
                    self.folder_results = list(payload) if isinstance(payload, list) else []
                    for count, folder in self.folder_results:
                        self.folder_tree.insert("", "end", values=(count, folder))
                    self._finish_status("フォルダ検索", len(self.folder_results))

                elif event_type == "extension_done":
                    self.extension_results = [str(path) for path in payload] if isinstance(payload, list) else []
                    self._refresh_extension_tree()
                    self._finish_status("拡張子検索", len(self.extension_results))

                elif event_type == "empty_done":
                    self.empty_results = [str(path) for path in payload] if isinstance(payload, list) else []
                    for path in self.empty_results:
                        self.empty_tree.insert("", "end", values=(path,))
                    self._finish_status("空フォルダ検索", len(self.empty_results))

                elif event_type == "duplicate_done":
                    self.duplicate_results = list(payload) if isinstance(payload, list) else []
                    self._refresh_duplicate_tree()
                    duplicate_file_count = sum(len(paths) for _size, _digest, paths in self.duplicate_results)
                    cancelled = self.cancel_event.is_set()
                    prefix = "検索をキャンセルしました。" if cancelled else "重複検索完了:"
                    self.status_var.set(f"{prefix} {len(self.duplicate_results)}グループ / {duplicate_file_count}ファイル")
                    self._set_busy(False)

                elif event_type == "file_operation_done":
                    data = payload if isinstance(payload, dict) else {}
                    action = str(data.get("action", "copy"))
                    completed = list(data.get("completed", []))
                    failures = list(data.get("failures", []))
                    cancelled = bool(data.get("cancelled", False))

                    if action == "move" and completed:
                        mapping = {str(src): str(dst) for src, dst in completed}
                        self.extension_results = [mapping.get(path, path) for path in self.extension_results]
                        self.extension_results = [path for path in self.extension_results if os.path.isfile(path)]
                        self._refresh_extension_tree()

                    action_jp = "移動" if action == "move" else "コピー"
                    cancel_text = "（途中でキャンセル）" if cancelled else ""
                    self.status_var.set(
                        f"{action_jp}完了{cancel_text}: 成功 {len(completed)}件 / 失敗 {len(failures)}件"
                    )
                    self._set_busy(False)
                    if failures:
                        preview = "\n".join(f"・{src}\n  {reason}" for src, reason in failures[:5])
                        if len(failures) > 5:
                            preview += f"\n...ほか {len(failures) - 5}件"
                        messagebox.showwarning(
                            f"{action_jp}時のエラー",
                            f"{len(failures)}件を処理できませんでした。\n\n{preview}",
                            parent=self,
                        )

                elif event_type == "error":
                    self._set_busy(False)
                    messagebox.showerror("処理エラー", "検索・整理処理を完了できませんでした。対象フォルダが利用できるか、アクセス権を確認して再試行してください。", parent=self)
                    self.status_var.set("処理中にエラーが発生しました。")

        except queue.Empty:
            pass

        try:
            exists = self.winfo_exists()
        except tk.TclError:
            exists = False
        if exists:
            self.poll_job = self.after(100, self._poll_queue)

    def _finish_status(self, label: str, count: int) -> None:
        if self.cancel_event.is_set():
            self.status_var.set(f"検索をキャンセルしました。表示結果 {count}件")
        else:
            self.status_var.set(f"{label}完了: {count}件")
        self._set_busy(False)

    def _refresh_extension_tree(self) -> None:
        self._clear_tree(self.extension_tree)
        for index, path_text in enumerate(self.extension_results):
            path = Path(path_text)
            try:
                size_text = self._format_size(path.stat().st_size)
            except OSError:
                size_text = "-"
            self.extension_tree.insert(
                "",
                "end",
                iid=f"ext-{index}",
                values=(path.name, self._display_extension(path), size_text, str(path.parent)),
            )

    def _refresh_duplicate_tree(self) -> None:
        self._clear_tree(self.duplicate_tree)
        self.duplicate_path_by_iid.clear()
        for group_index, (size, digest, paths) in enumerate(self.duplicate_results, start=1):
            group_iid = f"dup-group-{group_index}"
            self.duplicate_tree.insert(
                "",
                "end",
                iid=group_iid,
                text=f"グループ {group_index}",
                values=(self._format_size(size), digest[:16] + "…", f"{len(paths)}件"),
                open=True,
            )
            for file_index, path in enumerate(paths):
                iid = f"dup-{group_index}-{file_index}"
                self.duplicate_path_by_iid[iid] = path
                self.duplicate_tree.insert(
                    group_iid,
                    "end",
                    iid=iid,
                    text="",
                    values=(self._format_size(size), digest[:16] + "…", path),
                )

    @staticmethod
    def _display_extension(path: Path) -> str:
        suffixes = "".join(path.suffixes)
        return suffixes or "-"

    # ------------------------------------------------------------------
    # EasyRename integration / opening results
    # ------------------------------------------------------------------

    def _add_selected_extension_results(self) -> None:
        paths = [
            p for row_id in self.extension_tree.selection()
            if (p := self._path_from_extension_row(row_id)) and os.path.isfile(p)
        ]
        if not paths:
            self.status_var.set("EasyRenameへ追加するファイルを選択してください。")
            return
        self._send_to_easyrename(paths)

    def _add_all_extension_results(self) -> None:
        paths = [path for path in self.extension_results if os.path.isfile(path)]
        if not paths:
            self.status_var.set("EasyRenameへ追加できる検索結果がありません。")
            return
        self._send_to_easyrename(paths)

    def _add_selected_duplicate_results(self) -> None:
        paths = self._selected_duplicate_paths()
        if not paths:
            self.status_var.set("EasyRenameへ追加する重複ファイルを選択してください。")
            return
        self._send_to_easyrename(paths)

    def _add_all_duplicate_results(self) -> None:
        paths: list[str] = []
        for _size, _digest, group_paths in self.duplicate_results:
            paths.extend(path for path in group_paths if os.path.isfile(path))
        if not paths:
            self.status_var.set("EasyRenameへ追加できる重複ファイルがありません。")
            return
        self._send_to_easyrename(paths)

    def _send_to_easyrename(self, paths: list[str]) -> None:
        if not paths:
            return
        unique = list(dict.fromkeys(paths))
        if self.on_add_files is None:
            self.status_var.set("EasyRenameへの追加コールバックが設定されていません。")
            return
        self.on_add_files(unique)
        self.status_var.set(f"{len(unique)}件をEasyRenameの一覧へ送りました。")
        try:
            self.master.lift()
        except tk.TclError:
            pass

    def _open_selected_folder_result(self) -> None:
        selected = self.folder_tree.selection()
        if not selected:
            return
        values = self.folder_tree.item(selected[0], "values")
        if len(values) >= 2:
            self._open_folder(str(values[1]))

    def _open_selected_extension_result(self) -> None:
        selected = self.extension_tree.selection()
        if not selected:
            return
        path = self._path_from_extension_row(selected[0])
        if path:
            self._select_file_in_explorer(path)

    def _open_selected_empty_result(self) -> None:
        selected = self.empty_tree.selection()
        if not selected:
            return
        values = self.empty_tree.item(selected[0], "values")
        if values:
            self._open_folder(str(values[0]))

    def _open_selected_duplicate_result(self) -> None:
        paths = self._selected_duplicate_paths()
        if paths:
            self._select_file_in_explorer(paths[0])

    def _selected_duplicate_paths(self) -> list[str]:
        result: list[str] = []
        for iid in self.duplicate_tree.selection():
            path = self.duplicate_path_by_iid.get(iid)
            if path and os.path.isfile(path):
                result.append(path)
        return list(dict.fromkeys(result))

    def _path_from_extension_row(self, row_id: str) -> str | None:
        try:
            if not row_id.startswith("ext-"):
                return None
            index = int(row_id.split("-", 1)[1])
        except (ValueError, IndexError):
            return None
        if 0 <= index < len(self.extension_results):
            return self.extension_results[index]
        return None

    # ------------------------------------------------------------------
    # Worker state
    # ------------------------------------------------------------------

    def _require_roots(self) -> list[str]:
        roots = self._get_roots()
        if not roots:
            messagebox.showinfo("検索", "検索対象フォルダを追加してください。", parent=self)
        return roots

    def _begin_worker(self, status: str, target: Callable[..., None], *args: object) -> None:
        self.cancel_event.clear()
        self._set_busy(True)
        self.status_var.set(status)
        self.worker = threading.Thread(target=target, args=args, daemon=True)
        self.worker.start()

    def _set_busy(self, busy: bool) -> None:
        normal_or_disabled = "disabled" if busy else "normal"
        cancel_state = "normal" if busy else "disabled"

        for button in (
            self.folder_search_button,
            self.extension_search_button,
            self.empty_search_button,
            self.duplicate_search_button,
            self.copy_selected_button,
            self.copy_all_button,
            self.move_selected_button,
            self.move_all_button,
        ):
            button.configure(state=normal_or_disabled)

        for button in (
            self.folder_cancel_button,
            self.extension_cancel_button,
            self.empty_cancel_button,
            self.duplicate_cancel_button,
        ):
            button.configure(state=cancel_state)

    def _is_busy(self) -> bool:
        return self.worker is not None and self.worker.is_alive()

    def _cancel_search(self) -> None:
        if self._is_busy():
            self.cancel_event.set()
            self.status_var.set("キャンセル要求を送信しました...")

    @staticmethod
    def _clear_tree(tree: ttk.Treeview) -> None:
        children = tree.get_children()
        if children:
            tree.delete(*children)

    # ------------------------------------------------------------------
    # CSV
    # ------------------------------------------------------------------

    def _export_folder_csv(self) -> None:
        if not self.folder_results:
            self.status_var.set("出力できるフォルダ検索結果がありません。")
            return
        path = self._ask_csv_path("フォルダ検索結果をCSV保存", "folder_search_results.csv")
        if not path:
            return
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as file:
                writer = csv.writer(file)
                writer.writerow(["Count", "Folder"])
                writer.writerows(self.folder_results)
            self.status_var.set(f"CSVを保存しました: {path}")
        except OSError as exc:
            record_failure("CSV export", exc)
            messagebox.showerror("CSV保存エラー", user_error(exc), parent=self)

    def _export_extension_csv(self) -> None:
        if not self.extension_results:
            self.status_var.set("出力できる拡張子検索結果がありません。")
            return
        path = self._ask_csv_path("拡張子検索結果をCSV保存", "extension_search_results.csv")
        if not path:
            return
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as file:
                writer = csv.writer(file)
                writer.writerow(["Name", "Extension", "SizeBytes", "Folder", "FullPath"])
                for path_text in self.extension_results:
                    item = Path(path_text)
                    try:
                        size = item.stat().st_size
                    except OSError:
                        size = ""
                    writer.writerow([item.name, self._display_extension(item), size, str(item.parent), path_text])
            self.status_var.set(f"CSVを保存しました: {path}")
        except OSError as exc:
            record_failure("CSV export", exc)
            messagebox.showerror("CSV保存エラー", user_error(exc), parent=self)

    def _export_empty_csv(self) -> None:
        if not self.empty_results:
            self.status_var.set("出力できる空フォルダ検索結果がありません。")
            return
        path = self._ask_csv_path("空フォルダ検索結果をCSV保存", "empty_folder_results.csv")
        if not path:
            return
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as file:
                writer = csv.writer(file)
                writer.writerow(["Folder"])
                for folder in self.empty_results:
                    writer.writerow([folder])
            self.status_var.set(f"CSVを保存しました: {path}")
        except OSError as exc:
            record_failure("CSV export", exc)
            messagebox.showerror("CSV保存エラー", user_error(exc), parent=self)

    def _export_duplicate_csv(self) -> None:
        if not self.duplicate_results:
            self.status_var.set("出力できる重複ファイル検索結果がありません。")
            return
        path = self._ask_csv_path("重複ファイル検索結果をCSV保存", "duplicate_file_results.csv")
        if not path:
            return
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as file:
                writer = csv.writer(file)
                writer.writerow(["Group", "SizeBytes", "SHA256", "FullPath"])
                for group_no, (size, digest, paths) in enumerate(self.duplicate_results, start=1):
                    for item in paths:
                        writer.writerow([group_no, size, digest, item])
            self.status_var.set(f"CSVを保存しました: {path}")
        except OSError as exc:
            record_failure("CSV export", exc)
            messagebox.showerror("CSV保存エラー", user_error(exc), parent=self)

    def _ask_csv_path(self, title: str, initialfile: str) -> str:
        return filedialog.asksaveasfilename(
            parent=self,
            title=title,
            defaultextension=".csv",
            filetypes=[("CSV", "*.csv")],
            initialfile=initialfile,
        )

    # ------------------------------------------------------------------
    # Explorer / formatting
    # ------------------------------------------------------------------

    @staticmethod
    def _open_folder(path: str) -> None:
        if not os.path.isdir(path):
            return
        try:
            os.startfile(path)  # type: ignore[attr-defined]
        except (AttributeError, OSError):
            try:
                subprocess.Popen(["explorer.exe", path])
            except OSError:
                pass

    @staticmethod
    def _select_file_in_explorer(path: str) -> None:
        if not os.path.exists(path):
            return
        try:
            subprocess.Popen(["explorer.exe", "/select,", os.path.normpath(path)])
        except OSError:
            SearchToolsWindow._open_folder(str(Path(path).parent))

    @staticmethod
    def _format_size(size: int) -> str:
        value = float(size)
        units = ("B", "KB", "MB", "GB", "TB")
        for unit in units:
            if value < 1024 or unit == units[-1]:
                if unit == "B":
                    return f"{int(value):,} {unit}"
                return f"{value:,.1f} {unit}"
            value /= 1024
        return f"{size:,} B"

    def _on_close(self) -> None:
        self.cancel_event.set()
        if self.worker is not None and self.worker.is_alive():
            self.status_var.set("現在のファイル処理を完了してから閉じます...")
            self.after(100, self._on_close)
            return
        self.destroy()

    def destroy(self) -> None:
        self.cancel_event.set()
        if getattr(self, "poll_job", None):
            try:
                self.after_cancel(self.poll_job)
            except tk.TclError:
                pass
            self.poll_job = None
        super().destroy()
