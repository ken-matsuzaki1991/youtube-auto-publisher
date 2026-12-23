"""
Phase 5: 常時監視 + 予約投稿 (Instagram + Facebook)

Dropboxのアプリフォルダを定期的にチェックし、新しい動画を見つけたら
(予約時刻が指定されていればその時刻まで待って) 自動でInstagramとFacebookの両方に投稿する。

使い方:
  - 動画ファイル(.mp4 / .mov / .m4v)をDropboxのアプリフォルダに入れる
  - 予約投稿したい場合は、ファイル名の先頭に "YYYYMMDD_HHMM_" を付ける
      例: 20260910_1800_旅行動画.mov → 2026年9月10日 18:00に自動投稿
      この形式のプレフィックスが無ければ、検知後まもなく自動投稿される(通常運用)
  - キャプションは default_caption.txt (共通) か、動画と同名の .txt (個別) が使われる
  - Instagram・Facebookそれぞれ個別に成功/失敗を記録する(片方が失敗してももう片方は投稿される)
  - 両プラットフォームへの投稿処理が完了してから1日(DELETE_AFTER_DAYS)経過した動画は、
    自動でDropboxから削除される(SNS側には既に投稿済みなので、元ファイルを残しておく必要が薄いため)

実行方法:
  python3 monitor.py

常時起動させたい場合は launchd に登録する(setup_launchd.sh を参照)。
"""

import json
import os
import time
import datetime
import traceback

import dropbox
from dotenv import load_dotenv

import lib_instagram
import lib_facebook
import lib_youtube

load_dotenv()

DBX_APP_KEY = os.environ["DROPBOX_APP_KEY"]
DBX_APP_SECRET = os.environ["DROPBOX_APP_SECRET"]
DBX_REFRESH_TOKEN = os.environ["DROPBOX_REFRESH_TOKEN"]

VIDEO_EXTENSIONS = (".mp4", ".mov", ".m4v")

POLL_INTERVAL_SEC = 60          # Dropboxを何秒おきに確認するか
MIN_AGE_SEC = 90                # 検知してから何秒待って「安定した」とみなすか(アップロード中の取り込み防止)
MAX_RETRY = 3                   # 投稿失敗時の最大リトライ回数
DELETE_AFTER_DAYS = 1           # 投稿完了から何日後にDropboxから自動削除するか(元素材がローカルに残るため1日に短縮、2026-10-05)

STATE_FILE = "state.json"


def log(msg):
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)


def get_dropbox_client():
    return dropbox.Dropbox(
        oauth2_refresh_token=DBX_REFRESH_TOKEN,
        app_key=DBX_APP_KEY,
        app_secret=DBX_APP_SECRET,
    )


def load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    return {"videos": {}}


def save_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def discover_new_videos(dbx, state):
    result = dbx.files_list_folder("")
    entries = result.entries

    for e in entries:
        if not hasattr(e, "name"):
            continue
        if not e.name.lower().endswith(VIDEO_EXTENSIONS):
            continue

        video_id = e.id  # Dropbox上でのファイルの一意ID(rev変わっても同一ファイルなら不変)
        if video_id in state["videos"]:
            continue  # 既に把握済み

        age_sec = (
            datetime.datetime.now(datetime.timezone.utc) - e.server_modified.replace(tzinfo=datetime.timezone.utc)
        ).total_seconds()
        if age_sec < MIN_AGE_SEC:
            log(f"⏳ {e.name} は更新されたばかりなので少し待ちます(あと約{int(MIN_AGE_SEC - age_sec)}秒)")
            continue  # アップロード直後すぎるので次回に見送る(ファイルが安定するのを待つ)

        parsed = lib_instagram.parse_schedule_from_filename(e.name)
        scheduled_time = parsed.isoformat() if parsed else None

        state["videos"][video_id] = {
            "name": e.name,
            "path_lower": e.path_lower,
            "discovered_at": datetime.datetime.now().isoformat(),
            "scheduled_time": scheduled_time,
            "status": "waiting",  # 全体としての状態(全プラットフォームが完了したら posted/failed になる)
            "platforms": {
                "instagram": {"status": "waiting", "retry_count": 0},
                "facebook": {"status": "waiting", "retry_count": 0},
                "youtube": {"status": "waiting", "retry_count": 0},
            },
        }
        log(f"🆕 新しい動画を検知: {e.name}" + (f" (予約: {scheduled_time})" if scheduled_time else " (即時投稿予定)"))
        save_state(state)


def _post_to_instagram(dbx, info):
    return lib_instagram.post_video_to_instagram(
        dbx, info["name"], info["path_lower"], log=log
    )


def _post_to_facebook(dbx, info):
    video_url = lib_instagram.get_public_video_url(dbx, info["path_lower"])
    caption = lib_instagram.get_caption_for_video(dbx, info["name"], info["path_lower"])
    return lib_facebook.post_video_to_facebook(video_url, caption=caption, log=log)


def _post_to_youtube(dbx, info):
    caption = lib_instagram.get_caption_for_video(dbx, info["name"], info["path_lower"])
    return lib_youtube.post_video_to_youtube(
        dbx, info["name"], info["path_lower"], caption=caption, log=log
    )


PLATFORM_POSTERS = {
    "instagram": _post_to_instagram,
    "facebook": _post_to_facebook,
    "youtube": _post_to_youtube,
}


def process_due_videos(dbx, state):
    now = datetime.datetime.now()

    for video_id, info in state["videos"].items():
        if info["status"] != "waiting":
            continue

        if info["scheduled_time"]:
            scheduled = datetime.datetime.fromisoformat(info["scheduled_time"])
            if now < scheduled:
                continue  # まだ予約時刻に達していない

        # 古い state.json (Facebook/YouTube対応前) にはこのキーが無いので、その場合は補う
        platforms = info.setdefault("platforms", {
            "instagram": {"status": "waiting", "retry_count": 0},
            "facebook": {"status": "waiting", "retry_count": 0},
            "youtube": {"status": "waiting", "retry_count": 0},
        })
        # Explicit companion files: YouTube was already scheduled separately.
        active_posters = PLATFORM_POSTERS
        if "_IGFBONLY_" in info["name"]:
            active_posters = {k: v for k, v in PLATFORM_POSTERS.items() if k != "youtube"}
            platforms.pop("youtube", None)
        for platform_name in active_posters:
            platforms.setdefault(platform_name, {"status": "waiting", "retry_count": 0})

        for platform_name, poster in active_posters.items():
            p = platforms[platform_name]
            if p["status"] != "waiting":
                continue  # このプラットフォームは既に完了(posted/failed)

            log(f"📤 [{platform_name}] 投稿処理を開始: {info['name']}")
            try:
                result_id = poster(dbx, info)
                p["status"] = "posted"
                p["result_id"] = result_id
                p["posted_at"] = datetime.datetime.now().isoformat()
            except Exception as ex:
                p["retry_count"] += 1
                log(f"❌ [{platform_name}] 投稿に失敗しました({p['retry_count']}回目): {ex}")
                traceback.print_exc()
                if p["retry_count"] >= MAX_RETRY:
                    p["status"] = "failed"
                    log(f"⛔ [{platform_name}] {info['name']} はリトライ上限に達したため諦めます。手動確認してください。")
            finally:
                save_state(state)

        # 全プラットフォームが完了(posted か failed)したら、全体のステータスを確定させる
        if all(p["status"] in ("posted", "failed") for p in platforms.values()):
            all_posted = all(p["status"] == "posted" for p in platforms.values())
            any_posted = any(p["status"] == "posted" for p in platforms.values())

            if all_posted:
                # 全プラットフォーム成功 → 削除対象になれる状態
                info["status"] = "posted"
            elif any_posted:
                # 一部だけ成功 → 削除はしない(手動確認が必要な状態として残す)
                info["status"] = "partial_failed"
            else:
                # 全滅
                info["status"] = "failed"

            posted_times = [
                p["posted_at"] for p in platforms.values() if p.get("posted_at")
            ]
            info["posted_at"] = max(posted_times) if posted_times else now.isoformat()

            if info["status"] == "posted":
                log(f"🎉 {info['name']} は全プラットフォームへの投稿が完了しました。")
            elif info["status"] == "partial_failed":
                log(f"⚠️ {info['name']} は一部のプラットフォームで投稿に失敗しました。Dropboxからの自動削除はスキップされます。手動確認してください。")
            save_state(state)


def cleanup_old_posted_videos(dbx, state):
    """
    投稿完了から DELETE_AFTER_DAYS 日以上経過した動画を、Dropboxから削除する。
    (Instagram側には既に投稿済みなので、元ファイルは残しておく必要が薄い)
    """
    now = datetime.datetime.now()

    for video_id, info in state["videos"].items():
        if info["status"] != "posted":
            continue
        if info.get("deleted"):
            continue

        posted_at = datetime.datetime.fromisoformat(info["posted_at"])
        if (now - posted_at).days < DELETE_AFTER_DAYS:
            continue

        try:
            dbx.files_delete_v2(info["path_lower"])
            log(f"🗑️ 投稿から{DELETE_AFTER_DAYS}日以上経過したのでDropboxから削除: {info['name']}")

            # 同名のキャプションファイル(.txt)も一緒にあれば削除しておく(あれば削除、無くてもエラーにしない)
            base_name = os.path.splitext(info["name"])[0]
            dir_path = info["path_lower"].rsplit("/", 1)[0]
            txt_path = f"{dir_path}/{base_name}.txt"
            try:
                dbx.files_delete_v2(txt_path)
            except dropbox.exceptions.ApiError:
                pass

            info["deleted"] = True
            info["deleted_at"] = now.isoformat()
        except dropbox.exceptions.ApiError as ex:
            log(f"⚠️ Dropboxからの削除に失敗しました({info['name']}): {ex}")
        finally:
            save_state(state)


def main():
    log("=== sns_auto_post 監視スクリプト起動 ===")
    dbx = get_dropbox_client()
    state = load_state()

    while True:
        try:
            discover_new_videos(dbx, state)
            process_due_videos(dbx, state)
            cleanup_old_posted_videos(dbx, state)
        except Exception as ex:
            log(f"⚠️ ループ中にエラーが発生しました(続行します): {ex}")
            traceback.print_exc()

        time.sleep(POLL_INTERVAL_SEC)


if __name__ == "__main__":
    main()
