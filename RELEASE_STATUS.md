# ER-FIX-001 修正対応・配布前検証記録

更新日：2026年10月16日。対象：EasyRename 1.0.0。

判定：確認用ビルド。一般公開の必須条件はまだすべて満たしていません。
利用者の指定により本体はMITライセンス、作者名・問い合わせ先・配布URLは未定です。

| ID | 実施内容 | 判定・残項目 |
| --- | --- | --- |
| ER-01 | 新規Python 3.13.16 x64環境へ移行 | ソース・EXE起動成功。独立クリーン環境は未実施 |
| ER-02 | OpenSSL 3.5.9、実行時9依存を更新・ハッシュ固定 | Wikipedia HTTPS成功。GoogleはCAPTCHA転送で成功未確認 |
| ER-03 | README・初回同意・ヘルプで目的と送信内容を説明 | 実装済み。拒否時に送信しないことを検証 |
| ER-04 | 版付きUA、タイムアウト、maxlag、1秒間隔、キャッシュ、応答検証 | 連絡先未定。公開前にUAへ実在する連絡先を設定 |
| ER-05 | 上書き防止・退避・復元を維持、予約名と計画検証を強化 | 自動テスト成功。権限不足・別ドライブは模擬、ファイルロックはWindows実機 |
| ER-06 | pip案内除去、日本語対処案内、内容を記録しないローカルログ | 実装・回帰確認済み |
| ER-07 | 公式hookでWindows x64/Tcl8のみ、UPX無効、未使用のビルド用モジュールを除外 | アーカイブ検査・DND初期化成功。Onefile維持。Onedir比較は未実施 |
| ER-08 | VERSIONINFOと単一の版設定を追加 | Windowsの製品情報から版・製品名を確認。作者名未定、CompanyNameはUnspecified |
| ER-09 | MIT、README、依存・ランタイムのライセンス全文 | 同梱処理整備。公開URL・問い合わせ先・サービス利用方式の最終確認は残る |
| ER-10 | 依存監査、Defender、EXE・ZIP整合性、起動検証 | 実施結果は下記。独立クリーン環境・パケット監視は未実施 |
| ER-11 | 確認版を未署名として説明 | 証明書・署名者未提供。一般公開時の署名採否とSmartScreen実機確認は未完了 |
| ER-12 | 説明書・仕様書・ライセンス・ハッシュ付きZIP作成 | review版。公開・アップロードは行わない |

## 検証記録

- OS：Windows 11 x64系、build 26300（Pythonのplatform文字列はWindows-10-10.0.26300-SP0）。
- Python 3.13.16、OpenSSL 3.5.9、Tcl/Tk 8.6.15。
- 回帰テスト：37件成功（最終実行5.135秒）。`build/test-results.txt`。
- 依存脆弱性照会：`build/pip-audit.json`。2026年10月16日、実行時依存9件に検出0件。これはすべての脆弱性が存在しない保証ではありません。
- HTTPS実接続：`build/network-check.json`。Wikipedia成功。GoogleはCAPTCHA画面への転送を拒否し安全に失敗。別回線での実翻訳の受入確認が必要です。
- ビルド用依存も脆弱性照会済み：16件に検出0件。`build/pip-audit-build.json`。
- Defender：サービス有効、定義更新2026年10月15日。最終EXEのカスタムスキャンは脅威検出なし・終了コード0。`build/defender-exe-scan.txt`。自動修復・削除は無効にして検査。
- ZIPのDefender最終検査：結果は `build/defender-final-scan.txt` と `build/security-check.json` に保存する。配布時はこの証跡と最終ZIPのハッシュを合わせて確認する。
- EXE製品情報：FileDescription／ProductName=EasyRename、FileVersion=1.0.0.0、ProductVersion=1.0.0、CompanyName=Unspecified、署名=NotSigned。`build/product-info.json`。
- 最終EXE：14,507,393バイト（約13.84MiB）。`python313.dll` とOpenSSL 3系DLLのみ。旧OpenSSL 1.1と他OS・他アーキテクチャのtkdndデータなし。`dist/ARCHIVE_CHECK.json`。
- `win-x64` 内のtkdnd_macosx.tcl・tkdnd_unix.tcl等は共通ローダーの一式として保持。他OSのネイティブDLLやデータディレクトリは含めない。
- EXE診断起動：Python 3.13.16、OpenSSL 3.5.9、Tcl 8.6.15、DND有効、翻訳クライアント有効、アイコン読込成功。`build/frozen-final-diagnostics.json`。
- ZIPを別フォルダへ展開し、PATHからPythonを除去、PYTHONHOME／PYTHONPATHを解除、空の作業フォルダから起動。診断成功、通常GUIタイトル確認、通常終了成功。`build/zip-frozen-diagnostics.json`、`build/zip-smoke-result.json`。これはPythonをアンインストールした独立環境の代替とはしない。
- ZIP CRC・全同梱ファイルのSHA-256一致を自動確認。最終ハッシュは `dist/SHA256SUMS.txt` と `dist/EasyRename-v1.0.0-review.zip.sha256` に保存。

## 既知の修正・実装上の補足

- 元のEasyRename.pngは拡張子と異なりICOコンテナだったため、内包する256px PNGを画素変更なしで取り出して修復。EXEのICOは維持。
- 検索画面の終了時に定期コールバックを解除し、破棄済みウィジェットへの呼び出しを防止。
- uv作成の仮想環境にpipがない場合、build.ps1はPython同梱のensurepipで補い、ハッシュ固定の依存を導入する。

## 一般公開前の残項目

1. 作者名・問い合わせ先／配布URLを決め、release.jsonとREADMEを更新して再ビルドする。
2. Google翻訳が利用できる回線での実翻訳成功と、サービス利用条件に沿う配布方法を確認する。
3. Python未導入の独立したWindows 11 x64環境でZIPを展開し、通常起動、ExplorerからのDND、各検索・コピー・移動、オフライン操作を確認する。
4. パケット監視で起動・通常操作の意図しない通信がないことを確認する（現状はソース調査と要求呼び出しの自動テストまで）。
5. コード署名の採否を決める。署名する場合は署名後にDefender検査とハッシュを更新する。SmartScreen表示も実機確認する。
6. 正式公開対象ファイルでDefender、ZIP展開、SHA-256照合を再確認し、公開する。

原本と旧ソースは `backups/before-ER-FIX-001-*` に保存。旧 `.venv-build` は変更せず、新環境 `.venv-build313` を使用しています。
