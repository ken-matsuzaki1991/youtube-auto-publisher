"""
Dropboxへの動画アップロード + ローカル自動削除の追跡用の共通処理。

long_edit.py / shorts_edit.py の --upload-to-dropbox オプションから呼ばれる。

仕組み:
  1. .env の DROPBOX_APP_KEY / DROPBOX_APP_SECRET / DROPBOX_REFRESH_TOKEN
     (monitor.pyと同じ認証情報)を使って、Dropboxアプリフォルダの直下へ
     動画をアップロードする。アップロードされたファイルは、常時起動している
     monitor.pyが検知して自動でSNSに投稿する(2)→3)は既存の仕組み)。
  2. アップロードに成功したファイルだけを synced_uploads.json に記録する。
     cleanup_local_outputs.py は、この記録をもとに
     「Dropboxへのアップロードが確認できたファイルだけ」を
     アップロードから数日後にローカルから自動削除する。
     アップロードに失敗した場合はローカルファイルは一切消さない。
"""

import json
import os
import datetime

import dropbox
from dotenv import load_dotenv

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(PROJECT_DIR, ".env"))

DBX_APP_KEY = os.environ.get("DROPBOX_APP_KEY")
DBX_APP_SECRET = os.environ.get("DROPBOX_APP_SECRET")
DBX_REFRESH_TOKEN = os.environ.get("DROPBOX_REFRESH_TOKEN")

SYNCED_LOG_PATH = os.path.join(PROJECT_DIR, "synced_uploads.json")

CHUNK_SIZE = 8 * 1024 * 1024          # 8MB単位でアップロード
SIMPLE_UPLOAD_LIMIT = 140 * 1024 * 1024  # これ以下は一括アップロード、超えたら分割


def _get_dropbox_client():
    if not (DBX_APP_KEY and DBX_APP_SECRET and DBX_REFRESH_TOKEN):
        raise RuntimeError(
            ".envにDROPBOX_APP_KEY / DROPBOX_APP_SECRET / DROPBOX_REFRESH_TOKENが"
            "設定されていません(monitor.pyと同じ.envを参照します)"
        )
    return dropbox.Dropbox(
        oauth2_refresh_token=DBX_REFRESH_TOKEN,
        app_key=DBX_APP_KEY,
        app_secret=DBX_APP_SECRET,
    )


def _load_synced_log():
    if os.path.exists(SYNCED_LOG_PATH):
        with open(SYNCED_LOG_PATH, encoding="utf-8") as f:
            return json.load(f)
    return {}


def _save_synced_log(data):
    with open(SYNCED_LOG_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def upload_video_to_dropbox(local_path, log=print, dest_name=None):
    """
    local_pathの動画をDropboxアプリフォルダのルートへアップロードする。
    dest_nameを指定すると、Dropbox上のファイル名をローカルのファイル名とは別に
    指定できる(予約投稿用に "YYYYMMDD_HHMM_元のファイル名" を付ける場合などに使う)。
    省略時はローカルと同じファイル名でアップロードする。
    成功したら synced_uploads.json に記録してTrueを返す。
    失敗したらFalseを返す(この場合ローカルファイルには一切手を触れない)。
    """
    if not os.path.exists(local_path):
        log(f"❌ アップロード対象が見つかりません: {local_path}")
        return False

    if dest_name is None:
        dest_name = os.path.basename(local_path)
    dropbox_path = f"/{dest_name}"

    try:
        dbx = _get_dropbox_client()
        file_size = os.path.getsize(local_path)

        with open(local_path, "rb") as f:
            if file_size <= SIMPLE_UPLOAD_LIMIT:
                dbx.files_upload(f.read(), dropbox_path, mode=dropbox.files.WriteMode("add"))
            else:
                chunk = f.read(CHUNK_SIZE)
                session_start = dbx.files_upload_session_start(chunk)
                cursor = dropbox.files.UploadSessionCursor(
                    session_id=session_start.session_id, offset=f.tell()
                )
                commit = dropbox.files.CommitInfo(path=dropbox_path, mode=dropbox.files.WriteMode("add"))

                while True:
                    chunk = f.read(CHUNK_SIZE)
                    if f.tell() >= file_size:
                        dbx.files_upload_session_finish(chunk, cursor, commit)
                        break
                    dbx.files_upload_session_append_v2(chunk, cursor)
                    cursor.offset = f.tell()
    except Exception as ex:
        log(f"❌ Dropboxへのアップロードに失敗しました: {ex}")
        return False

    log(f"☁️  Dropboxへアップロード完了: {dest_name}")

    synced = _load_synced_log()
    synced[os.path.abspath(local_path)] = {
        "dropbox_path": dropbox_path,
        "uploaded_at": datetime.datetime.now().isoformat(),
    }
    _save_synced_log(synced)

    return True

def upload_caption_to_dropbox(caption_text, dest_name, log=print):
    """
    キャプション(タイトル文言)をテキストファイルとしてDropboxにアップロードする。
    動画と同じベース名(拡張子だけ.txt)でアップロードしておくと、monitor.pyが
    default_caption.txtより優先してこちらの内容をキャプションとして使う
    (lib_instagram.get_caption_for_video参照)。成功したらTrue、失敗したらFalseを返す。
    """
    try:
        dbx = _get_dropbox_client()
        dbx.files_upload(
            caption_text.encode("utf-8"), f"/{dest_name}",
            mode=dropbox.files.WriteMode("add"),
        )
    except Exception as ex:
        log(f"❌ キャプションのアップロードに失敗しました: {ex}")
        return False

    log(f"☁️  キャプションをアップロード完了: {dest_name}")
    return True
