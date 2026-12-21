# 配布 ZIP の内容確認

配布前に、承認済みのファイル一覧と ZIP の内容が一致するかを確認します。
一覧は配布物から自動生成せず、リリース担当者が別途確認した UTF-8 の JSON 配列を使用します。

```powershell
python support_tools/python/upd_commander_checker/scripts/verify_release_zip.py package.zip inventory.json
```

一覧の例は `["bin/app.exe", "LICENSE"]` です。パスは ZIP 内の相対パスを `/` で区切ります。
ファイルの欠落、追加、大小文字の重複、危険なパス、リンク、暗号化、CRC 不一致を拒否します。
展開は行いません。展開後の合計サイズは 512 MiB、ファイル数は 10,000 までです。
保存形式と Deflate のみ対応します。追加フィールド、データ記述子、ZIP64 は拒否します。
ローカルヘッダーと圧縮データ全体を検査し、実際の展開サイズと CRC を照合します。

この検査は署名や発行元を検証しません。配布物の真正性と Windows 署名の確認には
[配布セキュリティ設計](release-security-design.md)の手順も必要です。
検証中の ZIP と一覧を変更できない環境で実行してください。成功後の公開時には
検証した ZIP と公開するバイト列の一致を別途確認します。
