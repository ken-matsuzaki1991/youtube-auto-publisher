# YouTube / SNS Auto Publisher — Production Source Snapshot

実際の投稿運用で使用しているPythonコードの公開用スナップショットです。
ダミー実装ではなく、対象ソースを内容変更なしで抽出しています。
ファイル別SHA-256は `SOURCE_MANIFEST.json` に記録しています。
既存の非公開リポジトリの履歴・認証情報・投稿データ・動画素材は含みません。

## 構成

```mermaid
flowchart LR
  A[動画と個別キャプション] --> B[schedule_shorts_upload.py]
  B --> C[Dropbox]
  C --> D[monitor.py]
  D --> E[YouTube]
  D --> F[Instagram]
  D --> G[Facebook]
  D --> H[ローカル投稿状態]
```

|ファイル|役割|
|---|---|
|monitor.py|Dropbox検知、時刻待機、媒体別処理、状態記録|
|lib_youtube.py|Dropboxから一時取得しYouTubeへ非公開アップロード|
|lib_instagram.py / lib_facebook.py|各媒体の投稿処理とキャプション取得|
|dropbox_sync.py|素材・キャプションのDropbox転送|
|schedule_shorts_upload.py|日時を付けたファイルをDropboxへ転送。既定はドライラン|
|get_youtube_token.py|利用者自身のOAuth初回認証|

## 動作上の重要事項

**`monitor.py` を実行すると複数媒体への実投稿と、完了素材のDropbox削除が発生し得ます。**
`DELETE_AFTER_DAYS`、媒体選択、再試行、キャプション、時刻処理を確認し、専用テストアカウントで検証してください。
この公開作業では実投稿・認証・監視起動を行っていません。

YouTube処理の `PRIVACY_STATUS` は `private` です。アップロード成功と公開成功は異なります。
YouTubeネイティブの `publishAt` 予約ではなく、監視処理がファイル名の日時まで待つ方式です。
APIの監査・権限・公開可否についてソース中の過去コメントは当時の運用記録です。
現在の利用条件は各サービスの公式資料で確認してください。

本コードには運用を重ねた履歴があり、全処理の原子性、送信結果不明時の重複回避、
タイムゾーン、全媒体の障害復旧を保証するものではありません。
アップロード応答から返ったIDは、公開後の実再生を保証しません。

## セットアップの入口

Python 3環境で `pip install -r requirements.txt`。実認証情報は利用者の環境で用意します。
`.env.example` は空の設定例です。実値は `.env` に設定し、Gitへ追加しないでください。
実際に参照する環境変数は各 `lib_*.py` と `monitor.py` を確認してください。
YouTubeのクライアント設定・トークンJSONは同梱していません。
個別キャプション・共通キャプション・紹介文も利用者自身で準備します。
常駐設定、既存アカウント、実投稿予定の移植は含みません。

通信せず構文・スナップショットを確認するには：

```sh
python3 -m unittest discover -s tests -v
```

## 制作・公開範囲

実運用ソースの抽出・公開前の検査・この説明文の作成にはAIアシスタントを使用しています。
元コードの個々の設計・実装の担当範囲は、このスナップショットだけでは確定できません。
ポートフォリオでは本人の担当範囲とAI支援範囲を実際に合わせて説明してください。
ライセンスは未指定です。再配布・改変利用の許諾は別途確認してください。
