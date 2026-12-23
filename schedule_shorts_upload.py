#!/usr/bin/env python3
"""
ショート予約投稿を、1日1本のペースでDropboxにアップロードするスクリプト。

対象はショートのみ(ロングは今まで通り手動でOK)。

【2026-09-14変更・新方式(標準)】
週次リサーチで作った15本のタイトル案(5ジャンル×AB3案)から、キーワード優先順位
ルールで選んだ**トップ7本**を個別にshorts_edit.pyで編集し、月〜日の7日間、
**毎日19:00**(既定値、--daily-timeで変更可)に1本ずつ投稿する。
1日1〜3本・時間帯もばらばらだった旧パターン(A1〜E3、15本固定)は廃止したが、
コード自体は互換のため残してある(--daily-timeを指定しない場合は旧パターンで動く)。

新方式の使い方:
  # --files-dir 内の *.mp4(ちょうど7本を想定。同名の.txtがあればキャプションとして使う)を
  # ファイル名の昇順で月→火→…→日に割り当て、各日--daily-time(既定19:00)で予約する。
  # まずはドライラン(デフォルト)。
  python3 schedule_shorts_upload.py --monday 2026-09-14 --files-dir ~/Desktop/long_edit_test --daily-time 19:00

  # 内容を確認してから実際にアップロードする
  python3 schedule_shorts_upload.py --monday 2026-09-14 --files-dir ~/Desktop/long_edit_test --daily-time 19:00 --execute

旧方式(15ファイル・A1〜E3・変則ラウンドロビン、2026-09-10〜09-13運用、現在は不使用):
  月      18:00 A1
  火      18:00 B1   23:00 C1
  水      18:00 D1   23:00 E1
  木      18:00 A2   23:00 B2
  金      18:00 C2   23:00 D2
  土 6:00 E2  18:00 A3  23:00 B3
  日 6:00 C3  18:00 D3  23:00 E3
  python3 schedule_shorts_upload.py --monday 2026-09-14 --files-dir ~/Desktop/long_edit_test
  python3 schedule_shorts_upload.py --monday 2026-09-14 --files-dir ~/Desktop/long_edit_test --execute
  (--daily-timeを付けなければ、この旧パターンがそのまま使われる)

monitor.pyの「ファイル名先頭がYYYYMMDD_HHMM_なら、その日時まで投稿を待つ」という
既存の仕組みをそのまま使う。このスクリプトがやることは、
  1. --files-dir にある動画ファイルを探す(新方式: *.mp4を名前順に7本、
     旧方式: A1.mp4〜E3.mp4)
  2. 同じフォルダに同名の.txt(キャプション=実際のタイトル文言)があれば、
     それも一緒にアップロードする(無ければdefault_caption.txtが使われてしまい、
     意味が無くなるので、ドライランで毎回必ず有無を確認できるようにしている)
  3. それぞれに投稿日時を計算し、"YYYYMMDD_HHMM_元のファイル名" という名前で
     Dropboxアップロードする(dropbox_sync.pyのdest_name機能を使用)
の3つ。あとの「予約時刻が来たら投稿する」部分はmonitor.py任せ。

--mondayを省略した場合は、直近(今日を含む)の月曜日を自動計算する。

キャプションファイル(動画と同名の.txt)の中身は、投稿したい実際のタイトル文言を
そのまま1行目に書いたテキストファイル(2026-09-14以降は共通の概要欄定型文も
続けて書く運用。詳細は企画リサーチ/動画指示書テンプレート.md参照)。
"""

import argparse
import datetime
import glob
import os
import sys

from dropbox_sync import upload_video_to_dropbox, upload_caption_to_dropbox


def log(msg):
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)


# 【旧方式】(月曜からの日数オフセット, 時, 分, ジャンル記号, 変数番号)
SCHEDULE_SLOTS = [
    (0, 18, 0, "A", 1),
    (1, 18, 0, "B", 1),
    (1, 23, 0, "C", 1),
    (2, 18, 0, "D", 1),
    (2, 23, 0, "E", 1),
    (3, 18, 0, "A", 2),
    (3, 23, 0, "B", 2),
    (4, 18, 0, "C", 2),
    (4, 23, 0, "D", 2),
    (5, 6, 0, "E", 2),
    (5, 18, 0, "A", 3),
    (5, 23, 0, "B", 3),
    (6, 6, 0, "C", 3),
    (6, 18, 0, "D", 3),
    (6, 23, 0, "E", 3),
]

WEEKDAY_JP = ["月", "火", "水", "木", "金", "土", "日"]


def most_recent_monday(today=None):
    today = today or datetime.date.today()
    return today - datetime.timedelta(days=today.weekday())


def _load_caption(local_caption):
    if os.path.exists(local_caption):
        with open(local_caption, encoding="utf-8") as f:
            return f.read().strip()
    return None


def build_plan(monday, files_dir):
    """【旧方式】A1.mp4〜E3.mp4(15本固定)を、SCHEDULE_SLOTSの変則パターンで割り当てる。"""
    plan = []
    for day_offset, hour, minute, genre, variant in SCHEDULE_SLOTS:
        publish_date = monday + datetime.timedelta(days=day_offset)
        publish_dt = datetime.datetime.combine(
            publish_date, datetime.time(hour=hour, minute=minute)
        )
        base_name = f"{genre}{variant}"
        local_video = os.path.join(files_dir, f"{base_name}.mp4")
        local_caption = os.path.join(files_dir, f"{base_name}.txt")
        caption_text = _load_caption(local_caption)

        plan.append({
            "weekday_jp": WEEKDAY_JP[day_offset],
            "publish_dt": publish_dt,
            "base_name": base_name,
            "local_video": local_video,
            "local_caption": local_caption,
            "dest_video": f"{publish_dt:%Y%m%d_%H%M}_{base_name}.mp4",
            "dest_caption": f"{publish_dt:%Y%m%d_%H%M}_{base_name}.txt",
            "video_exists": os.path.exists(local_video),
            "caption_text": caption_text,
        })
    return plan


def build_daily_plan(monday, files_dir, daily_time_str):
    """
    【新方式・2026-09-14〜、2026-09-28に7本上限を撤廃】
    --files-dir内の*.mp4をファイル名の昇順で並べ、monday起点から1日1本、
    毎日daily_time_str(例: "19:00")で割り当てる。本数に上限は無く、7本を超える
    場合はmondayの翌週以降にもそのまま連続して割り当てられる(曜日ラベルは
    7日周期で繰り返すのみで、日付自体は正しく連続計算される)。

    ファイル名は週次リサーチでの選定順そのままとは限らないため、
    「ファイル名の昇順」を採番ルールとする(例: 01_〜31_のような連番プレフィックスを
    付けて保存しておくと、意図した順番で投稿されて分かりやすい)。
    """
    try:
        hour, minute = (int(x) for x in daily_time_str.split(":", 1))
    except ValueError:
        log(f"❌ --daily-timeはHH:MM形式で指定してください(例: 19:00)。指定値: {daily_time_str}")
        sys.exit(1)

    video_paths = sorted(glob.glob(os.path.join(files_dir, "*.mp4")))
    if len(video_paths) == 0:
        log("⚠️  --files-dir内に.mp4が見つかりませんでした。")
    else:
        log(f"ℹ️  --files-dir内の.mp4は{len(video_paths)}本です。monday起点から{len(video_paths)}日間、1日1本で割り当てます。")

    plan = []
    for day_offset, local_video in enumerate(video_paths):
        publish_date = monday + datetime.timedelta(days=day_offset)
        publish_dt = datetime.datetime.combine(
            publish_date, datetime.time(hour=hour, minute=minute)
        )
        base_name = os.path.splitext(os.path.basename(local_video))[0]
        local_caption = os.path.join(files_dir, f"{base_name}.txt")
        caption_text = _load_caption(local_caption)

        plan.append({
            "weekday_jp": WEEKDAY_JP[day_offset % 7],
            "publish_dt": publish_dt,
            "base_name": base_name,
            "local_video": local_video,
            "local_caption": local_caption,
            "dest_video": f"{publish_dt:%Y%m%d_%H%M}_{base_name}.mp4",
            "dest_caption": f"{publish_dt:%Y%m%d_%H%M}_{base_name}.txt",
            "video_exists": os.path.exists(local_video),
            "caption_text": caption_text,
        })
    return plan


def print_plan(plan, expected_count=None):
    log("=== 予約投稿スケジュール(計画) ===")
    for item in plan:
        video_mark = "✅" if item["video_exists"] else "❌ 動画が見つかりません"
        if item["caption_text"]:
            preview = item["caption_text"].splitlines()[0][:40]
            caption_mark = f'✅ 「{preview}...」' if len(item["caption_text"]) > 40 else f'✅ 「{preview}」'
        else:
            caption_mark = "⚠️  キャプション無し(default_caption.txtが使われます。ABテストとしては要注意)"
        log(
            f"  {item['weekday_jp']} {item['publish_dt']:%Y-%m-%d %H:%M}  "
            f"{item['base_name']} → {item['dest_video']}  {video_mark}"
        )
        log(f"       タイトル: {caption_mark}")
    if expected_count is not None and len(plan) != expected_count:
        log(f"⚠️  投稿予定本数が{len(plan)}本です(想定{expected_count}本)。")


def main():
    parser = argparse.ArgumentParser(description="ショートの予約投稿アップロード")
    parser.add_argument(
        "--files-dir", default=os.path.expanduser("~/Desktop/long_edit_test"),
        help="動画ファイル(および同名の.txtキャプション)が置いてあるフォルダ",
    )
    parser.add_argument(
        "--monday", default=None,
        help="対象週の月曜日(YYYY-MM-DD)。省略時は直近の月曜日を自動計算",
    )
    parser.add_argument(
        "--daily-time", default=None, metavar="HH:MM",
        help="【新方式・2026-09-14〜】指定すると、--files-dir内の*.mp4(7本想定)を"
             "ファイル名昇順で月〜日に1本ずつ、毎日この時刻で予約する"
             "(例: --daily-time 19:00)。省略時は旧方式(A1〜E3、15本固定の"
             "変則ラウンドロビン)で動作する",
    )
    parser.add_argument(
        "--execute", action="store_true",
        help="実際にDropboxへアップロードする。付けない場合は計画を表示するだけ(ドライラン)",
    )
    args = parser.parse_args()

    if args.monday:
        try:
            monday = datetime.datetime.strptime(args.monday, "%Y-%m-%d").date()
        except ValueError:
            log("❌ --mondayはYYYY-MM-DD形式で指定してください")
            sys.exit(1)
        if monday.weekday() != 0:
            log(f"⚠️  {monday}は月曜日ではありません(念のため確認してください)。処理は続行します。")
    else:
        monday = most_recent_monday()

    files_dir = os.path.expanduser(args.files_dir)
    log(f"対象週の月曜日: {monday}")
    log(f"素材フォルダ: {files_dir}")

    if args.daily_time:
        log(f"モード: 新方式(トップ7個別編集・毎日{args.daily_time}投稿)")
        plan = build_daily_plan(monday, files_dir, args.daily_time)
        print_plan(plan, expected_count=7)
    else:
        log("モード: 旧方式(A1〜E3・15本固定の変則ラウンドロビン)")
        plan = build_plan(monday, files_dir)
        print_plan(plan, expected_count=15)

    missing_video = [item for item in plan if not item["video_exists"]]
    missing_caption = [item for item in plan if not item["caption_text"]]
    if missing_video:
        log(f"⚠️  {len(missing_video)}件の動画が見つかりませんでした。ファイル名・フォルダを確認してください。")
    if missing_caption:
        log(
            f"⚠️  {len(missing_caption)}件にキャプション(タイトル)ファイルがありません。"
            "このままだとdefault_caption.txtが使われ、ABテストの意味が薄れます。"
        )

    if not args.execute:
        log("")
        log("ℹ️  ドライランのため、まだ何もアップロードしていません。")
        log("   内容(特にタイトルの有無)に問題なければ、末尾に --execute を付けて再実行してください。")
        return

    log("")
    log("☁️  Dropboxへのアップロードを開始します...")
    success = 0
    failed = 0
    for item in plan:
        if not item["video_exists"]:
            log(f"⏭️  スキップ(動画が見つからないため): {item['dest_video']}")
            failed += 1
            continue

        ok = upload_video_to_dropbox(item["local_video"], log=log, dest_name=item["dest_video"])
        if not ok:
            failed += 1
            continue
        success += 1

        if item["caption_text"]:
            upload_caption_to_dropbox(item["caption_text"], item["dest_caption"], log=log)
        else:
            log(f"   → キャプション無しのため、default_caption.txtが使われます: {item['base_name']}")

    log("")
    log(f"=== 完了: 動画アップロード成功 {success}件 / 失敗・スキップ {failed}件 ===")
    if success:
        log("monitor.pyが各予約時刻を検知し、自動でSNSに投稿します。")


if __name__ == "__main__":
    main()
