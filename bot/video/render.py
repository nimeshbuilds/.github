"""Render an offline, narrated SOC briefing from an approved structured storyboard."""

import argparse
from bisect import bisect_right
from datetime import date
from functools import lru_cache
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import wave

from PIL import Image, ImageDraw, ImageFont


W, H = 1280, 720
RATE = 22050
BG = "#101c2a"
PANEL = "#1c2e3f"
LINE = "#364c5d"
INK = "#f3f4ee"
MUTED = "#b6c8d2"
ACCENT = "#71dbc0"
GOLD = "#ffca87"


def plain(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"expected 1–{limit} characters of text")
    if any(ord(c) < 32 and c not in "\n\r\t" for c in value):
        raise ValueError("control characters are unsupported")
    return " ".join(value.split())


def validate(data):
    if not isinstance(data, dict):
        raise ValueError("expected storyboard object")
    out = {key: plain(data.get(key), n) for key, n in (("title", 90), ("coverage", 180))}
    start = date.fromisoformat(data["window_start"])
    end = date.fromisoformat(data["window_end"])
    if end < start:
        raise ValueError("window ends before its start")
    out.update(window_start=start.isoformat(), window_end=end.isoformat())
    raw = data.get("chapters")
    if not isinstance(raw, list) or not 1 <= len(raw) <= 18:
        raise ValueError("expected 1–18 chapters")
    out["chapters"] = []
    for ch in raw:
        if not isinstance(ch, dict):
            raise ValueError("expected chapter object")
        chapter = {"title": plain(ch.get("title"), 90), "narration": plain(ch.get("narration"), 2400)}
        for key, cap in (("metrics", 4), ("timeline", 4), ("bullets", 4), ("sources", 3)):
            items = ch.get(key, [])
            if not isinstance(items, list) or len(items) > cap:
                raise ValueError(f"{chapter['title']}: expected up to {cap} {key}")
            chapter[key] = []
            for item in items:
                if key == "bullets":
                    chapter[key].append(plain(item, 130))
                    continue
                if not isinstance(item, dict):
                    raise ValueError(f"invalid {key} entry")
                if key == "metrics":
                    label = plain(item.get("label"), 54)
                    val = item.get("value")
                    if val is None:
                        continue
                    if type(val) not in (int, float) or not 0 <= val <= 10**15 or not math.isfinite(val):
                        raise ValueError("metric values must be finite nonnegative numbers or null")
                    unit = plain(item["unit"], 26) if item.get("unit") else ""
                    chapter[key].append(dict(label=label, value=val, unit=unit))
                elif key == "timeline":
                    chapter[key].append(dict(label=plain(item.get("label"), 48), detail=plain(item.get("detail"), 120)))
                else:
                    ref = plain(item.get("ref"), 80)
                    if "://" in ref or any(c in ref for c in "<>{}"):
                        raise ValueError("use a sanitized, short source reference, such as Case 014")
                    chapter[key].append(dict(type=plain(item.get("type"), 30), ref=ref))
        if sum(bool(ch.get(k)) for k in ("bullets", "metrics", "timeline")) > 1:
            raise ValueError("select one visual family per chapter")
        out["chapters"].append(chapter)
    return out


@lru_cache(maxsize=100)
def font(size, bold=False):
    suffix = "-Bold" if bold else ""
    for candidate in (f"DejaVuSans{suffix}.ttf", "Arial Bold.ttf" if bold else "Arial.ttf"):
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            pass
    return ImageFont.load_default(size=size)


def wrapped(text, face, width):
    lines, line = [], ""
    for word in text.split():
        try_line = f"{line} {word}".strip()
        if face.getlength(try_line) <= width:
            line = try_line
        else:
            if line:
                lines.append(line)
            line = ""
            for ch in word:
                if line and face.getlength(line + ch) > width:
                    lines.append(line)
                    line = ""
                line += ch
    if line:
        lines.append(line)
    return lines


def block(draw, x, y, width, height, text, size, fill=INK, bold=False):
    """Fit whole text into its allotted rectangle, including long identifiers."""
    for pt in range(size, 10, -1):
        f = font(pt, bold)
        lines = wrapped(text, f, width)
        leading = math.ceil(pt * 1.24)
        if leading * len(lines) <= height:
            break
    for i, line in enumerate(lines):
        draw.text((x, y + leading*i), line, font=f, fill=fill, anchor="lt")
    return leading * len(lines)


def split_cues(text):
    cues = []
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        line = []
        for word in sentence.split():
            if line and len(" ".join(line+[word])) > 110:
                cues.append(" ".join(line))
                line = []
            line.append(word)
            if len(" ".join(line)) >= 65 and word.endswith((",", ";", ":")):
                cues.append(" ".join(line))
                line = []
        if line:
            cues.append(" ".join(line))
    return cues


def run(cmd, cwd=None):
    subprocess.run(cmd, cwd=cwd, check=True, stdin=subprocess.DEVNULL)


def select_voice(mode):
    if mode == "off":
        return "off"
    if shutil.which("espeak-ng"):
        return "espeak-ng"
    if shutil.which("espeak"):
        return "espeak"
    filters = subprocess.check_output(["ffmpeg", "-hide_banner", "-filters"], text=True)
    if re.search(r"(?m)^\s*\S+\s+flite\s", filters):
        return "flite-slt"
    if mode == "required":
        raise RuntimeError("Offline narration needs espeak-ng, espeak or FFmpeg with flite")
    return "off"


def synthesize(cue, voice, work):
    if voice == "off":
        return bytes(round(max(1.7, len(cue.split())/2.55) * RATE) * 2)
    (work/"speech.txt").write_text(cue, encoding="utf-8")
    prefix = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-threads", "1", "-filter_threads", "1"]
    if voice.startswith("espeak"):
        run([voice,"-v","en-us","-s","158","-f","speech.txt","-w","raw.wav"],work)
        audio_in = ["-i","raw.wav"]
    else:
        audio_in = ["-f","lavfi","-i","flite=textfile=speech.txt:voice=slt"]
    run(prefix + audio_in + ["-ac","1","-ar",str(RATE),"-c:a","pcm_s16le","cue.wav"], work)
    with wave.open(str(work/"cue.wav"), "rb") as source:
        return source.readframes(source.getnframes())


def build_track(data, voice, work):
    cues, chapters = [], []
    cursor = 0
    with wave.open(str(work/"track.wav"),"wb") as track:
        track.setparams((1,2,RATE,0,"NONE","not compressed"))
        for ch in data["chapters"]:
            chapter_start = cursor
            for i, cue in enumerate(split_cues(ch["narration"])):
                pad = round((0.26 if i == 0 else 0.06)*RATE)
                track.writeframesraw(bytes(2*pad))
                cursor += pad
                pcm = synthesize(cue,voice,work)
                if not pcm:
                    raise RuntimeError("Narration engine produced an empty cue")
                track.writeframesraw(pcm)
                end = cursor + len(pcm)//2
                cues.append((cursor/RATE,end/RATE,cue))
                cursor = end
            pad = round(.38*RATE)
            track.writeframesraw(bytes(2*pad))
            cursor += pad
            chapters.append((chapter_start/RATE,cursor/RATE))
    return cues, chapters


def timestamp(t):
    ms = round(t*1000)
    return f"{ms//3600000:02}:{ms//60000%60:02}:{ms//1000%60:02},{ms%1000:03}"


def write_captions(cues,path):
    path.write_text("\n\n".join(f"{i}\n{timestamp(a)} --> {timestamp(b)}\n{s}" for i,(a,b,s) in enumerate(cues,1))+"\n",encoding="utf-8")


def paint(data, index, elapsed, duration, cue, whole_progress):
    im=Image.new("RGB",(W,H),BG)
    d=ImageDraw.Draw(im)
    c=data["chapters"][index]
    d.rectangle((0,0,W,6), fill=ACCENT)
    for j in range(3):
        d.rounded_rectangle((58+j*9,44-j*4,63+j*9,57),radius=2,fill=ACCENT)
    block(d,102,35,700,32,data["title"],22,INK,True)
    period=f"{data['window_start']}  —  {data['window_end']}  CT"
    d.text((1220,45),period,font=font(18),fill=MUTED,anchor="rm")
    d.line((60,77,1220,77),fill=LINE,width=1)
    label=f"CHAPTER {index+1:02} / {len(data['chapters']):02}"
    d.text((62,94),label,font=font(15,True),fill=ACCENT,anchor="lt")
    block(d,60,126,1158,86,c["title"],39,INK,True)
    top,bottom=224,472
    enter=min(1.0, elapsed/.9)
    ease=1-(1-enter)**3
    if c["metrics"]:
        rows=c["metrics"]
        maximum=max(m["value"] for m in rows)
        compare=len(rows)>1 and len({m["unit"] for m in rows})==1
        height=(bottom-top)//len(rows)
        for n,m in enumerate(rows):
            y=top+n*height
            d.rounded_rectangle((60,y,1220,y+height-8),radius=11,fill=PANEL)
            center=y+(height-8)//2
            block(d,83,y+10,431,height-20,m["label"],23)
            if compare and maximum:
                d.rounded_rectangle((556,center-4,824,center+4),radius=3,fill=LINE)
                length=round(268*ease*m["value"]/maximum)
                if length:
                    d.rounded_rectangle((556,center-4,556+length,center+4),radius=3,fill=ACCENT)
            number = format(m["value"],",") + (f" {m['unit']}" if m["unit"] else "")
            block(d,857 if compare else 607,y+8,341 if compare else 590,height-16,number,27,GOLD,True)
    elif c["timeline"]:
        rows=c["timeline"]
        height=(bottom-top)//len(rows)
        first=top+18
        last=first+(len(rows)-1)*height
        if last>first:
            d.line((85,first,85,last),fill=LINE,width=4)
            d.line((85,first,85,first+int((last-first)*min(1.0,elapsed/max(0.1,duration*.85)))),fill=ACCENT,width=4)
        for n,step in enumerate(rows):
            y=top+n*height
            d.ellipse((77,y+10,93,y+26),fill=ACCENT if n<=elapsed/max(.1,duration)*len(rows) else MUTED)
            block(d,118,y+2,365,height-9,step["label"],23,INK,True)
            block(d,506,y+1,697,height-9,step["detail"],22,MUTED)
    elif c["bullets"]:
        rows=c["bullets"]
        height=(bottom-top)//len(rows)
        for n,row in enumerate(rows):
            y=top+n*height
            d.rounded_rectangle((60,y,1220,y+height-8),radius=10,fill=PANEL)
            d.rounded_rectangle((77,y+14,82,y+max(16,int((height-21)*ease))),radius=2,fill=ACCENT)
            block(d,108,y+10,1093,height-23,row,23)
    else:
        quote=split_cues(c["narration"])[0]
        d.rounded_rectangle((60,top,1220,bottom-8),radius=10,fill=PANEL)
        block(d,93,top+30,1080,155,quote,33,INK)
    if c["sources"]:
        width=1160//len(c["sources"])
        for k,src in enumerate(c["sources"]):
            x=62+k*width
            d.text((x,481),src["type"].upper(),font=font(13,True),fill=ACCENT,anchor="lt")
            block(d,x,501,width-17,34,src["ref"],17)
    d.line((60,542,1220,542),fill=LINE,width=1)
    d.text((62,553),"COVERAGE",font=font(13,True),fill=GOLD,anchor="lt")
    block(d,166,550,1040,42,data["coverage"],17,MUTED)
    d.rectangle((0,601,W,707),fill="#09131d")
    if cue:
        block(d,62,617,1156,78,cue,26,INK)
    d.rectangle((0,708,W,H),fill=LINE)
    d.rectangle((0,708,round(W*whole_progress),H),fill=ACCENT)
    return im


def make_frames(data, cues, chapters, work):
    seq=[]
    cue_starts=[a for a,b,s in cues]
    total=chapters[-1][1]
    for index,(a,b) in enumerate(chapters):
        length=b-a
        events={a,b}
        events.update(a+i/12 for i in range(1,13) if i/12 < length)
        if data["chapters"][index]["timeline"]:
            events.update(a+length*i/28 for i in range(1,28))
        local=[(x,y,s) for x,y,s in cues if a<=x<b]
        events.update(x for x,y,s in local)
        events.update(y for x,y,s in local if y+.25<b)
        points=sorted(events)
        for t,next_t in zip(points,points[1:]):
            if next_t<=t:
                continue
            pos=bisect_right(cue_starts,t)-1
            cue=cues[pos][2] if pos>=0 and t<cues[pos][1] else ""
            dur=next_t-t
            # Avoid flashing the caption off during tiny pauses between spoken chunks.
            if not cue and pos>=0 and t>=a+.26 and t-cues[pos][1]<.15:
                cue=cues[pos][2]
            frame=paint(data,index,t-a,length,cue,t/total)
            name=f"frame-{len(seq):05}.png"
            frame.save(work/name,compress_level=1)
            seq.append((name,dur))
    lines=["ffconcat version 1.0"]
    for name,dur in seq:
        lines.extend((f"file {name}",f"duration {dur:.6f}"))
    lines.append(f"file {seq[-1][0]}")
    (work/"frames.ffconcat").write_text("\n".join(lines)+"\n")


def render(data, output, captions, voice_mode="auto"):
    data=validate(data)
    if not shutil.which("ffmpeg"):
        raise RuntimeError("FFmpeg is required")
    voice=select_voice(voice_mode)
    output,captions=Path(output).resolve(),Path(captions).resolve()
    if output==captions:
        raise ValueError("MP4 and caption destinations must differ")
    output.parent.mkdir(parents=True,exist_ok=True)
    captions.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="soc-video-",dir=output.parent) as tmp:
        work=Path(tmp)
        cues, spans=build_track(data,voice,work)
        write_captions(cues,work/"subtitles.srt")
        make_frames(data,cues,spans,work)
        meta=[";FFMETADATA1"]
        for ch,(a,b) in zip(data["chapters"],spans):
            title=re.sub(r"([\\=;#])",r"\\\1",ch["title"])
            meta+=["[CHAPTER]","TIMEBASE=1/1000",f"START={round(a*1000)}",f"END={round(b*1000)}","title="+title]
        (work/"chapters.ffmeta").write_text("\n".join(meta)+"\n",encoding="utf-8")
        duration=spans[-1][1]
        cmd=["ffmpeg","-nostdin","-hide_banner","-loglevel","error","-y","-f","concat","-safe","1","-i","frames.ffconcat",
             "-i","track.wav","-f","srt","-i","subtitles.srt","-f","ffmetadata","-i","chapters.ffmeta","-map","0:v:0"]
        if voice!="off":
            cmd+=["-map","1:a:0","-c:a","aac","-b:a","96k"]
        cmd+=["-map","2:s:0","-map_metadata","3","-map_chapters","3","-vf","fps=24,format=yuv420p","-filter_threads","2",
              "-c:v","libx264","-threads","3","-preset","veryfast","-crf","22","-c:s","mov_text","-metadata:s:s:0","language=eng",
              "-disposition:s:0","0","-movflags","+faststart","-t",f"{duration:.6f}","film.mp4"]
        run(cmd,work)
        with tempfile.NamedTemporaryFile(dir=captions.parent,prefix=".captions-",delete=False) as f:
            staged_caption=Path(f.name)
        try:
            shutil.copyfile(work/"subtitles.srt",staged_caption)
            (work/"film.mp4").replace(output)
            staged_caption.replace(captions)
        finally:
            staged_caption.unlink(missing_ok=True)
    return {"duration_seconds":round(duration,2),"chapters":len(spans),"voice":voice,
            "mp4":str(output),"captions":str(captions)}


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("input",type=Path)
    ap.add_argument("output",type=Path)
    ap.add_argument("--captions",type=Path)
    ap.add_argument("--voice",choices=("auto","off","required"),default="auto")
    args=ap.parse_args()
    captions=args.captions or args.output.with_suffix(".srt")
    if args.input.resolve() in (args.output.resolve(),captions.resolve()):
        ap.error("the storyboard must differ from the outputs")
    if args.input.stat().st_size>512000:
        ap.error("storyboard exceeds 512 KB")
    print(json.dumps(render(json.loads(args.input.read_text(encoding="utf-8")),args.output,captions,args.voice)))


if __name__ == "__main__":
    main()
