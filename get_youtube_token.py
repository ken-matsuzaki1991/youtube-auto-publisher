"""
YouTube連携の初回認証だけを行う、一回きりのスクリプト。

使い方:
  1. Google Cloud Consoleでダウンロードした「クライアントJSON」を
     このフォルダに `youtube_client_secret.json` という名前で置く
  2. python3 get_youtube_token.py を実行する
  3. ブラウザが開くので、YouTubeチャンネルを管理しているGoogleアカウントでログインし、許可する
     (「このアプリは確認されていません」という警告が出ても、テストユーザーとして
     追加済みの自分のアカウントなら「詳細」→「(アプリ名)に移動」で進んで大丈夫)
  4. 認証が終わると `youtube_token.json` が生成される。これをmonitor.py/lib_youtube.pyが使う。

このスクリプトは最初の1回だけ実行すればよい。
以後はlib_youtube.pyが youtube_token.json を自動でリフレッシュしながら使う。
"""

from google_auth_oauthlib.flow import InstalledAppFlow

CLIENT_SECRET_FILE = "youtube_client_secret.json"
TOKEN_FILE = "youtube_token.json"

# 動画のアップロードに必要な権限
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


def main():
    flow = InstalledAppFlow.from_client_secrets_file(CLIENT_SECRET_FILE, SCOPES)
    # ローカルでブラウザを開き、認証コードを自動で受け取る
    credentials = flow.run_local_server(port=0)

    with open(TOKEN_FILE, "w", encoding="utf-8") as f:
        f.write(credentials.to_json())

    print(f"✅ 認証に成功しました。{TOKEN_FILE} を保存しました。")
    print("これでmonitor.pyからYouTubeへの投稿が使えるようになります。")


if __name__ == "__main__":
    main()
