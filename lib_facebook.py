"""
Facebook投稿まわりの共通処理。
monitor.py から使う。

Instagramと違い、Facebookはコンテナ方式ではなく1回のPOSTで動画投稿が完了する。
System User(snsautopostbot)経由で発行した「無期限のページアクセストークン」を使うので、
定期的なトークン更新は不要。
"""

import os

import requests
from dotenv import load_dotenv

# lib_instagram.py の Dropbox共有URL変換ロジックを再利用する
from lib_instagram import get_public_video_url  # noqa: F401 (monitor.py 経由で使われる)

load_dotenv()

FB_PAGE_ID = os.environ["FACEBOOK_PAGE_ID"]
FB_PAGE_ACCESS_TOKEN = os.environ["FACEBOOK_PAGE_ACCESS_TOKEN"]

GRAPH_API_VERSION = "v21.0"


class PublishError(Exception):
    pass


def post_video_to_facebook(video_url, caption="", log=print):
    """
    DropboxのraW=1動画URLをFacebookページに投稿する。
    成功したら動画ID(post_id)を返す。
    """
    resp = requests.post(
        f"https://graph-video.facebook.com/{GRAPH_API_VERSION}/{FB_PAGE_ID}/videos",
        data={
            "file_url": video_url,
            "description": caption,
            "access_token": FB_PAGE_ACCESS_TOKEN,
        },
        timeout=60,
    )
    data = resp.json()

    if "id" not in data:
        raise PublishError(f"Facebook投稿に失敗: {data}")

    video_id = data["id"]
    log(f"  ✅ Facebook投稿完了！ 動画ID: {video_id}")
    return video_id
