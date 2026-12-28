# EasyRename 1.0.0

ファイル名の一括変更と、フォルダ内の検索・整理を行うWindows向けGUIツールです。

**[Windows 11 x64 版の配布ページ](https://github.com/kaito2131/EasyRename/releases)** · [仕様書](仕様書.md) · [検証記録](RELEASE_STATUS.md) · [不具合を報告](https://github.com/kaito2131/EasyRename/issues)

リネーム、検索、コピー、移動はオフラインで利用できます。英日翻訳には対応するGoogle Chromeを使用します。公開区分と最新の確認結果は各リリースの説明を参照してください。

## 対応環境と導入

- 対象OS：Windows 11 x64。ARM64・32bit・他OSは対象外です。
- Releases の「Assets」から `EasyRename-v1.0.0.zip` を入手し、展開して `EasyRename.exe` を起動します。Pythonの別途インストールは不要です。
- インストーラー・管理者権限は不要です。ログはユーザーのローカル領域に保存します。
- EXEは未署名です。Windowsの警告が表示された場合は無理に実行せず、入手元とハッシュを確認してください。ZIPのSHA-256は同じページの `.sha256` ファイルで確認できます。

## 基本操作

1. 「ファイルを追加」またはドラッグ＆ドロップでファイルを追加します。フォルダのドロップは無視します。
2. 選択した行の「新しい名前」に、拡張子を除く名前を入力します。最後の拡張子は維持します。
3. Enterまたは「次のファイルへ」で次へ進みます。まだディスク上の名前は変更されません。
4. 「リネーム変更」で入力を検証し、確認ダイアログで許可すると一括変更します。
5. 「選択を削除」「全てクリア」は一覧から外す操作で、ファイル本体は削除しません。「名前を元に戻す」は未実行の入力を現在名へ戻します。

「フォルダ/拡張子検索」には、項目数によるフォルダ検索、複数拡張子検索、空フォルダ検索、内容が同じ重複ファイルの検索があります。
検索結果のCSV保存、Explorer表示、EasyRenameへの追加に対応します。
拡張子の例：`.zip`、`zip`、`*.zip`、`png,jpg,webp`、`*.tar.gz`。
拡張子検索結果は選択分または全件をコピー・移動でき、フォルダ構造の維持を選べます。
同名の保存先は上書きせず `(1)` などを付けます。移動前には確認を表示します。
検索・コピー・移動のキャンセルはファイルとファイルの間で反映されます。処理中の1ファイルは完了まで待ちます。

## 翻訳と外部通信

1. 英字を含む名前を一覧に追加し、「英語を日本語に翻訳」を押します。現在の入力が対象です。
2. 確認後に開くGoogle Chromeで「翻訳を開始」を押します。初回はインターネット経由で英日言語パックを取得するため時間がかかります。
3. 完了したらタブを閉じ、一覧の候補を確認します。必要なら修正し、「リネーム変更」で確定します。

- Google Chrome 138以降の端末内翻訳機能（Translator API）が必要です。標準のインストール先を検出します。更新状況、組織の設定、空き容量等により利用できない場合があります。Google翻訳サイトの自動取得や有料のCloud Translation APIは使いません。
- 既定ではこのPCの中で翻訳します。EasyRenameは処理中だけ127.0.0.1でChromeと通信します。翻訳文をURLに含めません。初回取得等に伴うブラウザ自身の通信はあります。
- 「翻訳設定」→「Wikipediaでゲーム名を照合」をオンにして毎回の確認で許可すると、英語版Wikipediaの https://en.wikipedia.org/w/api.php へ整形した対象名を送信します。ドットや下線は空白に変換し、最後の拡張子は除きます。接続元IPやUser-Agentも伝わります。個人情報や機密を含む場合はオフにしてください。
- ゲームと判定した場合は日本語の項目名を優先します。日本語表記がなければ元の入力を保持します。照合できない名前はChromeで翻訳します。Wikipediaの照合中にエラーが出た場合、残りの照合を止めて端末内翻訳を続けます。
- Wikipediaへの接続は開始間隔1秒以上、接続5秒・読み取り15秒でタイムアウトします。転送先には追従しません。同じ整形名は1回の操作内で再利用します。Chromeの準備に失敗したらネット接続とChromeの更新を確認して再試行してください。
- 「翻訳を中止」で処理を取り消します。通信待ちには時間がかかる場合があります。翻訳中に編集・削除した行は保護し、失敗した行の入力を保持します。翻訳操作だけでは実ファイルを変更しません。
- ファイル本体とフォルダパスは翻訳に渡しません。ローカルの整理操作では外部サービスに接続しません。ネットワークドライブ等を扱う場合はOS側で通信が発生します。

関連資料

- Chrome Translator API：https://developer.chrome.com/docs/ai/translator-api
- Wikimedia利用規約：https://foundation.wikimedia.org/wiki/Policy:Terms_of_Use
- Wikimedia User-Agent方針：https://foundation.wikimedia.org/wiki/Policy:Wikimedia_Foundation_User-Agent_Policy
- MediaWiki API指針：https://www.mediawiki.org/wiki/API:Etiquette
- Google利用規約：https://policies.google.com/terms
- Googleプライバシーポリシー：https://policies.google.com/privacy

## ファイル操作の安全性・制限

- 変更後の重複、既存ファイルとの衝突、禁止文字・制御文字、Windows予約名、末尾の空白・ドット、長すぎる名前を検出します。
- 名前の長さは拡張子を含めUTF-16の255コード単位以内です。OSやファイルシステムのパス長制限も適用されます。
- 一時名へ退避してから確定するため、名前の入れ替え・循環・大小文字だけの変更に対応します。
- 実際の書き込みでも同名ファイルを上書きしません。通常の処理エラー時は元の名前への復元を試みます。
- 復元にも失敗した場合は現在の場所を一覧とエラー画面に表示します。ファイル本体を消さず、他のアプリを閉じて手作業で復元してください。
- 電源断や強制終了には自動復元を保証しません。対象フォルダの `.easyrename_tmp_*` をExplorerで確認し、内容を照合して元の名前に戻してください。再実行前にバックアップを確保してください。
- 別ドライブへの移動はコピー完了後に元を削除します。元の削除に失敗すると両方にファイルが残る場合があります。
- キャンセル前に完了したコピー・移動は取り消しません。シンボリックリンク・ジャンクション・特殊ファイル・ネットワーク切断を伴う操作は一般配布の検証対象外です。
- 検索ではアクセスできない場所をスキップします。読み取れないフォルダを空と判定しません。重複検索はサイズで候補を絞り、SHA-256で比較します。自動削除はしません。
- 複合拡張子のリネームでは最後の拡張子だけを維持します。例：`a.tar.gz` の入力部分は `a.tar`、維持する拡張子は `.gz` です。
- リネーム成功後の自動Undoはありません。重要なファイルは事前にバックアップしてください。

## 問題が起きたとき・問い合わせ

対象ファイルを使っているアプリを閉じ、書き込み権限、保存先の空き容量、ネット接続を確認してください。
翻訳だけが失敗した場合、通常のファイル操作は利用できます。改善しない場合は公式配布元から最新版を入手してください。
配布先は [GitHub Releases](https://github.com/kaito2131/EasyRename/releases)、不具合報告先は [GitHub Issues](https://github.com/kaito2131/EasyRename/issues) です。
「ヘルプ」→「動作確認」で一時ファイルだけを使った8項目のローカルテストができます。自動送信はありません。
報告時にはバージョン、操作、表示内容を添えてください。ファイル本体や個人情報は送らないでください。

診断ログ：`%LOCALAPPDATA%\EasyRename\logs\EasyRename.log`（最大約512KB×3世代）。保存できない場合は一時フォルダに保存を試みます。
ログには操作種別・例外の種類・OSエラー番号だけを記録し、名前・パス・通信本文・URLのクエリは記録しません。ログの自動送信はありません。

## ライセンス・免責

EasyRename本体はMITライセンスです。全文は `LICENSE.txt` を参照してください。
作者は kaito2131 です。Copyright (c) 2026 kaito2131
第三者のコード・ランタイムは各ライセンスに従います。全文は `THIRD_PARTY_LICENSES.txt` に同梱します。
ソフトウェアは無保証で提供します。ファイル操作の結果について作者は責任を負いません。詳細はMITライセンス全文によります。

## 開発・再ビルド

確認済み環境はPython 3.13.16 x64、OpenSSL 3.5.9、Tcl/Tk 8.6.15です。依存は `DEPENDENCIES.json`、ハッシュは `requirements*.txt` に記録します。
標準のPython 3.13.16（Tkinter付き）も使用できます。開発環境に対するコマンドです。

```powershell
powershell -ExecutionPolicy Bypass -File .\build.ps1 -Python C:\path\to\python.exe
```

ビルド用の仮想環境を準備済みの場合は、同じコマンドに `-SkipInstall` を付けると依存のインストールを省略できます。
`build.ps1` はテスト、ライセンス集約、製品情報生成、Onefileビルド、同梱DLLの確認、ZIPとSHA-256作成を行います。
正式公開用の設定確認には `-RequirePublicRelease` を指定します。作者名・連絡先が空ならビルドを止めます。
新環境は `.venv-build313` を使用し、旧 `.venv-build` と旧ソースのバックアップを残します。

```powershell
.\.venv-build313\Scripts\python.exe -B -m unittest -v test_review test_release
.\dist\EasyRename.exe --diagnostics .\build\frozen-diagnostics.json
Get-FileHash .\dist\EasyRename.exe -Algorithm SHA256
```

ZIPのハッシュは隣の `.zip.sha256`、EXEと同梱文書のハッシュは `SHA256SUMS.txt` にあります。
ソースからの起動は、仮想環境へ `python -m pip install --require-hashes -r requirements.txt` を実行後、`python app.py` です。
