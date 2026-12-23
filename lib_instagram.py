"""
Instagram投稿まわりの共通処理。
test_instagram_post.py と monitor.py の両方から使う。
"""

import os
import re
import time
import datetime

import dropbox
import requests
from dotenv import load_dotenv

load_dotenv()

IG_ACCOUNT_ID = os.environ["INSTAGRAM_ACCOUNT_ID"]
IG_ACCESS_TOKEN = os.environ["INSTAGRAM_ACCESS_TOKEN"]

DEFAULT_CAPTION_FILE = "default_caption.txt"
ABOUT_BLOCK_FILE = "about_block.txt"

# InstagramのAPIはキャプション2200文字が上限(超えると投稿自体が失敗する)。
INSTAGRAM_CAPTION_MAX_LENGTH = 2200


class PublishError(Exception):
    pass


def load_default_caption():
    if os.path.exists(DEFAULT_CAPTION_FILE):
        with open(DEFAULT_CAPTION_FILE, encoding="utf-8") as f:
            return f.read().strip()
    return ""


def load_about_block():
    """
    チャンネル紹介文(About This Channel等)。動画ごとのタイトルの後ろに
    毎回自動で付け足す共通ブロック。中身を更新したい場合はabout_block.txtを編集する。
    """
    if os.path.exists(ABOUT_BLOCK_FILE):
        with open(ABOUT_BLOCK_FILE, encoding="utf-8") as f:
            return f.read().strip()
    return ""


def get_caption_for_video(dbx, video_name, video_path_lower):
    """
    動画と同じファイル名(拡張子だけ.txt)のテキストファイルがDropbox上にあれば、
    その中身(タイトル)を優先して使う。無ければ default_caption.txt を使う。
    そのタイトルの後ろに、about_block.txt の内容を空行を挟んで自動的に付け足す
    (毎回手入力しなくても、タイトル+チャンネル紹介文が一緒に投稿されるようにするため)。
    """
    base_name = os.path.splitext(video_name)[0]
    dir_path = video_path_lower.rsplit("/", 1)[0]
    txt_path = f"{dir_path}/{base_name}.txt"

    try:
        _, resp = dbx.files_download(txt_path)
        title_text = resp.content.decode("utf-8").strip()
    except dropbox.exceptions.ApiError:
        title_text = load_default_caption()

    # ファイル名に _NOABOUT_ があれば共通ブロックを付けない（Ken指示 2026-11-18：韓国ゴルフのショートは台本の韓国語＋英訳だけ）
    about_block = "" if "_NOABOUT_" in video_name else load_about_block()
    if about_block:
        return f"{title_text}\n\n{about_block}" if title_text else about_block
    return title_text


def truncate_caption(caption, max_length):
    """
    文字数制限を超える場合、末尾(about_blockの後ろの方)から切り詰める。
    途中の単語やハッシュタグを中途半端に千切らないよう、切り詰め位置より前で
    最後の空白・改行があればそこで切る。
    """
    if len(caption) <= max_length:
        return caption

    truncated = caption[:max_length]
    last_break = max(truncated.rfind("\n"), truncated.rfind(" "))
    if last_break > 0:
        truncated = truncated[:last_break]
    return truncated.rstrip()


FILENAME_SCHEDULE_RE = re.compile(r"^(\d{8})_(\d{4})_")


def parse_schedule_from_filename(video_name):
    """
    ファイル名の先頭が "YYYYMMDD_HHMM_" になっていれば、それを予約投稿日時として解釈する。
    例: "20260910_1800_旅行動画.mov" → 2026-09-10 18:00
    該当しなければ None(即時投稿)を返す。
    """
    m = FILENAME_SCHEDULE_RE.match(video_name)
    if not m:
        return None
    date_part, time_part = m.groups()
    try:
        return datetime.datetime.strptime(date_part + time_part, "%Y%m%d%H%M")
    except ValueError:
        return None


def get_public_video_url(dbx, path):
    try:
        link = dbx.sharing_create_shared_link_with_settings(path)
        url = link.url
    except dropbox.exceptions.ApiError as e:
        if e.error.is_shared_link_already_exists():
            links = dbx.sharing_list_shared_links(path=path, direct_only=True).links
            url = links[0].url
        else:
            raise

    if "?dl=0" in url:
        url = url.replace("?dl=0", "?raw=1")
    elif "?dl=1" in url:
        url = url.replace("?dl=1", "?raw=1")
    else:
        url += "&raw=1" if "?" in url else "?raw=1"

    return url


def create_container(video_url, caption=""):
    resp = requests.post(
        f"https://graph.instagram.com/v21.0/{IG_ACCOUNT_ID}/media",
        data={
            "media_type": "REELS",
            "video_url": video_url,
            "caption": caption,
            "share_to_feed": "false",
            "access_token": IG_ACCESS_TOKEN,
        },
        timeout=30,
    )
    data = resp.json()
    if "id" not in data:
        raise PublishError(f"コンテナ作成に失敗: {data}")
    return data["id"]


def wait_until_ready(container_id, timeout_sec=300, interval_sec=15, log=print):
    elapsed = 0
    while elapsed < timeout_sec:
        resp = requests.get(
            f"https://graph.instagram.com/v21.0/{container_id}",
            params={"fields": "status_code", "access_token": IG_ACCESS_TOKEN},
            timeout=30,
        )
        data = resp.json()
        status = data.get("status_code")
        log(f"  [{elapsed}s] ステータス: {status}")

        if status == "FINISHED":
            return True
        if status == "ERROR":
            raise PublishError(f"動画処理エラー: {data}")

        time.sleep(interval_sec)
        elapsed += interval_sec

    raise PublishError("タイムアウト: 動画処理が時間内に終わりませんでした。")


def publish(container_id):
    resp = requests.post(
        f"https://graph.instagram.com/v21.0/{IG_ACCOUNT_ID}/media_publish",
        data={
            "creation_id": container_id,
            "access_token": IG_ACCESS_TOKEN,
        },
        timeout=30,
    )
    data = resp.json()
    if "id" not in data:
        raise PublishError(f"公開に失敗: {data}")
    return data["id"]


def post_video_to_instagram(dbx, video_name, video_path_lower, log=print):
    """
    動画1本をInstagramに投稿する一連の流れ。成功したらメディアIDを返す。
    """
    video_url = get_public_video_url(dbx, video_path_lower)
    caption = get_caption_for_video(dbx, video_name, video_path_lower)
    caption = truncate_caption(caption, INSTAGRAM_CAPTION_MAX_LENGTH)

    log(f"  公開URL: {video_url}")
    container_id = create_container(video_url, caption=caption)
    log(f"  コンテナID: {container_id}")
    wait_until_ready(container_id, log=log)
    media_id = publish(container_id)
    log(f"  ✅ 投稿完了！ メディアID: {media_id}")
    return media_id
