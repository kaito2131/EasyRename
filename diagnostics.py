"""Local diagnostics. Network URLs and filenames are deliberately not logged."""
import logging
import os
import tempfile
from logging.handlers import RotatingFileHandler
from pathlib import Path

logger = logging.getLogger("EasyRename")
logger.addHandler(logging.NullHandler())
LOG_PATH = None


def configure_logging():
    global LOG_PATH
    for base in (Path(os.environ.get("LOCALAPPDATA", tempfile.gettempdir())), Path(tempfile.gettempdir())):
        try:
            folder = base / "EasyRename" / "logs"
            folder.mkdir(parents=True, exist_ok=True)
            LOG_PATH = folder / "EasyRename.log"
            handler = RotatingFileHandler(LOG_PATH, maxBytes=512_000, backupCount=2, encoding="utf-8")
            handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
            logger.addHandler(handler)
            logger.setLevel(logging.INFO)
            return
        except OSError:
            continue


def record_failure(operation, exc):
    logger.error("%s: %s (errno=%s, winerror=%s)", operation, type(exc).__name__,
                 getattr(exc, "errno", None), getattr(exc, "winerror", None))


def user_error(exc):
    if isinstance(exc, FileExistsError):
        return "保存先に同名のファイルがあります。名前または保存先を変更してください。"
    if isinstance(exc, FileNotFoundError):
        return "対象のファイルまたはフォルダが見つかりません。一覧を再検索・再追加してください。"
    if isinstance(exc, PermissionError):
        return "ファイルが使用中か、アクセス権がありません。使用中のアプリを閉じ、書き込み可能な場所で再試行してください。"
    if getattr(exc, "errno", None) == 28 or getattr(exc, "winerror", None) == 112:
        return "保存先の空き容量が不足しています。空き容量を確保してください。"
    return "処理を完了できませんでした。接続先・空き容量・アクセス権を確認して再試行してください。"
