"""Prepares each clip, films the whole Short and mixes voice, music and sound effects."""
import config
import media
import stage
from stage import W, H, FPS, BOX_TOP, BOX_H


def is_tall(info):
    return bool(info["h"]) and info["w"] / info["h"] <= 0.72


def shot(clip, start, frames, close, focus, out):
    """One piece of footage, made to fit the tall screen. `close` 1.0 is the whole picture, 1.35 a close-up.
    `focus` says where the subject is, from 0 (left edge) to 1 (right edge)."""
    grade = "eq=contrast=1.05:saturation=1.14"
    even = lambda v: int(round(v / 2)) * 2
    if is_tall(media.probe(clip)):
        w, h = even(W * close), even(H * close)
        look = "[0:v]scale=%d:%d:force_original_aspect_ratio=increase:flags=lanczos,crop=%d:%d,%s,setsar=1" % (w, h, W, H, grade)
    else:
        w, h = even(W * close), even(BOX_H * close)
        look = ("[0:v]split[a][b];"
                "[a]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,gblur=sigma=11,"
                "eq=brightness=-0.06:saturation=1.1,scale=%d:%d:flags=bicubic,setsar=1[bg];"
                "[b]scale=%d:%d:force_original_aspect_ratio=increase:flags=lanczos,"
                "crop=%d:%d:'min(max(iw*%.3f-ow/2,0),iw-ow)':'(ih-oh)/2',%s,setsar=1[fg];"
                "[bg][fg]overlay=0:%d" % (W, H, w, h, W, BOX_H, focus, grade, BOX_TOP))
    media.run(["-stream_loop", "-1", "-ss", "%.2f" % start, "-i", clip, "-filter_complex",
               look + ",fps=%d,format=yuv420p[v]" % FPS, "-map", "[v]", "-an", "-frames:v", frames,
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "15", "-video_track_timescale", "15360", out],
              "Preparing a clip")


def mix(voice, sounds, total, music, volume, work):
    """The music steps back while the voice speaks and comes forward in the pauses."""
    args, parts, names = ["-i", voice], [], []
    if music:
        args += ["-stream_loop", "-1", "-i", music]
    first = 2 if music else 1
    for i, (at, name, vol) in enumerate(sounds):
        args += ["-i", config.APP / "assets" / "sounds" / (name + ".wav")]
        parts.append("[%d:a]aresample=48000,volume=%.2f,adelay=%d:all=1[e%d]" % (first + i, vol, round(at * 1000), i))
        names.append("[e%d]" % i)
    speak = "[0:a]aresample=48000,loudnorm=I=-15:TP=-1.5:LRA=11,aresample=48000,apad=whole_dur=%.3f" % total
    if music:
        parts.append(speak + ",asplit[s][key]")
        parts.append("[1:a]aresample=48000,aformat=channel_layouts=mono,loudnorm=I=-15:TP=-2:LRA=11,aresample=48000,volume=%.3f,"
                     "afade=t=in:d=0.2,afade=t=out:st=%.2f:d=0.5[m]" % (volume / 100.0 * 1.9, max(total - 0.5, 0)))
        parts.append("[m][key]sidechaincompress=threshold=0.02:ratio=4:attack=15:release=350[low]")
        names = ["[s]", "[low]"] + names
    else:
        parts.append(speak + "[s]")
        names = ["[s]"] + names
    parts.append("".join(names) + "amix=inputs=%d:duration=first:normalize=0,alimiter=limit=0.94:level=0[a]" % len(names))
    out = work / "sound.m4a"
    media.run(args + ["-filter_complex", ";".join(parts), "-map", "[a]", "-t", "%.3f" % total,
                      "-c:a", "aac", "-b:a", "192k", "-ar", "48000", out], "Mixing the sound")
    return out


def finish(d, shots, voice, music, volume, work, folder):
    """Writes video.mp4 (YouTube) and, when the ending differs, social.mp4 (Instagram and TikTok)."""
    base = work / "shots.txt"
    base.write_text("".join("file '%s'\n" % s["file"].name for s in shots), "utf-8")
    ends = {"youtube": folder / "video.mp4", "social": folder / "social.mp4"}
    sounds, made = stage.film(d, shots, base, work, {k: work / ("silent_%s.mp4" % k) for k in ends})
    sound = mix(voice, sounds, d["seconds"], music, volume, work)
    for k in made:
        tmp = work / ("done_%s.mp4" % k)
        media.run(["-i", work / ("silent_%s.mp4" % k), "-i", sound, "-map", "0:v", "-map", "1:a", "-c", "copy",
                   "-t", "%.3f" % d["seconds"], "-movflags", "+faststart", tmp], "Saving the video")
        tmp.replace(ends[k])
        (work / ("silent_%s.mp4" % k)).unlink()
    if "social" not in made and ends["social"].exists():
        ends["social"].unlink()
