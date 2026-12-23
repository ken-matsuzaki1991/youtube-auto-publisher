"""
YouTube Shorts投稿まわりの共通処理。
monitor.py から使う。

【重要】現時点ではGoogle Cloudプロジェクトがまだ「監査(Audit)」を通っていないため、
videos.insertでアップロードした動画は自動的に「非公開(private)」になる。
公開するには、YouTube Studio (https://studio.youtube.com) を開いて、
該当の動画を手動で「公開」に切り替える必要がある。
監査が完了したら、PRIVACY_STATUS を "public" に変更すれば完全自動になる。
"""

import os
import tempfile

import dropbox
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

TOKEN_FILE = os.path.join(os.path.dirname(__file__), "youtube_token.json")

# 監査が完了するまでは "private" のまま。完了したら "public" に変更する。
PRIVACY_STATUS = "private"

# YouTubeのカテゴリID (22 = 「ブログ / 人物」。ライフスタイル系動画で一般的に使われる)
CATEGORY_ID = "22"


class PublishError(Exception):
    pass


def _get_credentials():
    if not os.path.exists(TOKEN_FILE):
        raise PublishError(
            f"{TOKEN_FILE} が見つかりません。先に get_youtube_token.py を実行して初回認証を済ませてください。"
        )

    creds = Credentials.from_authorized_user_file(TOKEN_FILE)

    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        # リフレッシュ後のトークンを保存し直す
        with open(TOKEN_FILE, "w", encoding="utf-8") as f:
            f.write(creds.to_json())

    return creds


def post_video_to_youtube(dbx, name, path_lower, caption="", log=print):
    """
    Dropbox上の動画をダウンロードしてYouTube Shortsとしてアップロードする。
    成功したら動画ID(video_id)を返す。
    """
    creds = _get_credentials()
    youtube = build("youtube", "v3", credentials=creds)

    # タイトルはキャプション(=実際に投稿したいタイトル文言)があればその1行目を使う。
    # キャプションが無い場合だけ、ファイル名(拡張子抜き)をフォールバックにする。
    # (以前はファイル名をそのままタイトルにしていたが、予約投稿用に
    #  "20260910_2300_A1" のような日時プレフィックス付きファイル名を使うようになったため、
    #  ファイル名をタイトルに使うと日時がそのままタイトルになってしまう不具合があった)
    if caption.strip():
        title = caption.strip().splitlines()[0][:100]  # YouTubeのタイトル上限100文字
    else:
        title = os.path.splitext(name)[0]
    # Shorts判定は動画の長さ・アスペクト比だけで自動的に行われ、#Shortsタグは
    # 判定に関与しないため付けない(2026-09調査で確認済み)
    description = caption

    # Dropboxから一時ファイルへダウンロード(YouTube APIはURL指定ではなく実ファイルが必要)
    with tempfile.NamedTemporaryFile(suffix=os.path.splitext(name)[1], delete=False) as tmp:
        tmp_path = tmp.name

    try:
        dbx.files_download_to_file(tmp_path, path_lower)

        media = MediaFileUpload(tmp_path, chunksize=-1, resumable=True, mimetype="video/*")
        request = youtube.videos().insert(
            part="snippet,status",
            body={
                "snippet": {
                    "title": title,
                    "description": description,
                    "categoryId": CATEGORY_ID,
                },
                "status": {
                    "privacyStatus": PRIVACY_STATUS,
                    "selfDeclaredMadeForKids": False,
                },
            },
            media_body=media,
        )

        response = None
        while response is None:
            status, response = request.next_chunk()
            if status:
                log(f"  [YouTube アップロード中] {int(status.progress() * 100)}%")

        video_id = response["id"]

        if PRIVACY_STATUS == "private":
            log(f"  ✅ YouTubeアップロード完了(非公開)！ 動画ID: {video_id}")
            log("  ⚠️ 監査未完了のため非公開です。YouTube Studioで手動公開に切り替えてください。")
        else:
            log(f"  ✅ YouTube投稿完了！ 動画ID: {video_id}")

        return video_id

    except dropbox.exceptions.ApiError as ex:
        raise PublishError(f"Dropboxからのダウンロードに失敗: {ex}")
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
