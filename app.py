import os
import subprocess
from flask import Flask, request, jsonify, Response
import yt_dlp

app = Flask(__name__)


def search_youtube(query: str):
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "default_search": "ytsearch1",
        "skip_download": True,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(f"ytsearch1:{query}", download=False)
        entries = info.get("entries") or []
        if not entries:
            return None
        entry = entries[0]
        return {
            "id": entry.get("id"),
            "title": entry.get("title") or query,
            "artist": entry.get("channel") or entry.get("uploader") or "",
            "duration": entry.get("duration") or 0,
        }


def get_audio_stream_url(video_id: str):
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "format": "bestaudio/best",
        "skip_download": True,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
        return info.get("url")


@app.route("/stream_pcm")
def stream_pcm():
    song = (request.args.get("song") or "").strip()
    artist = (request.args.get("artist") or "").strip()
    if not song:
        return jsonify({"error": "missing song"}), 400

    query = f"{song} {artist}".strip()
    try:
        res = search_youtube(query)
        if not res or not res.get("id"):
            return jsonify({"error": "not found"}), 404
        return jsonify({
            "title": res["title"],
            "artist": res["artist"],
            "audio_url": f"/play?id={res['id']}",
            "lyric_url": "",
            "duration": res["duration"],
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/play")
def play():
    video_id = (request.args.get("id") or "").strip()
    if not video_id:
        return "missing id", 400

    try:
        audio_url = get_audio_stream_url(video_id)
        if not audio_url:
            return "no audio stream", 404
    except Exception as e:
        return str(e), 500

    cmd = [
        "ffmpeg",
        "-reconnect", "1",
        "-reconnect_streamed", "1",
        "-reconnect_delay_max", "5",
        "-i", audio_url,
        "-vn",
        "-acodec", "libmp3lame",
        "-b:a", "96k",
        "-ar", "24000",
        "-ac", "1",
        "-f", "mp3",
        "pipe:1",
    ]

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def generate():
        try:
            while True:
                chunk = proc.stdout.read(8192)
                if not chunk:
                    break
                yield chunk
        finally:
            proc.kill()
            proc.wait()

    return Response(generate(), mimetype="audio/mpeg")


@app.route("/")
def health():
    return jsonify({"status": "ok", "service": "esp32-youtube-music-proxy"})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5005"))
    app.run(host="0.0.0.0", port=port, threaded=True)
