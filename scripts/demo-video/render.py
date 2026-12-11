# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = ["kokoro==0.9.4", "espeakng-loader", "numpy", "soundfile"]
# ///

"""Render a narrated video from a TOML script and a directory of actual captures."""

import argparse
import math
import re
import shutil
import subprocess
import textwrap
import tomllib
from pathlib import Path

SAMPLE_RATE = 24000


def timestamp(seconds):
    minutes, rest = divmod(round(seconds * 1000), 60000)
    seconds, milliseconds = divmod(rest, 1000)
    return f"{minutes // 60:02}:{minutes % 60:02}:{seconds:02},{milliseconds:03}"


def video_inputs(scenes, footage, width, height):
    args, filters, labels, windows = [], [], [], []
    elapsed = 0.0
    for scene in scenes:
        start = elapsed
        for clip in scene["clips"]:
            source = footage / clip["file"]
            duration = clip["duration"]
            if not source.is_file() or duration <= 0 or not math.isfinite(duration):
                msg = f"{scene['name']}: invalid clip {source} or duration"
                raise ValueError(msg)
            index = len(labels)
            if source.suffix.lower() in {".png", ".jpg", ".jpeg"}:
                args.extend(("-loop", "1", "-framerate", "25"))
            else:
                args.extend(("-ss", str(clip.get("start", 0))))
            args.extend(("-t", str(duration), "-i", str(source)))
            label = f"[v{index}]"
            labels.append(label)
            filters.append(
                f"[{index}:v]scale={width}:{height}:force_original_aspect_ratio=decrease,"
                f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=0x1e1e2e,"
                f"setsar=1,fps=25,format=yuv420p,setpts=PTS-STARTPTS{label}"
            )
            elapsed += duration
        if elapsed == start:
            msg = f"{scene['name']}: supply at least one clip"
            raise ValueError(msg)
        windows.append((start, elapsed))
    filters.append("".join(labels) + f"concat=n={len(labels)}:v=1:a=0[v]")
    return args, filters, windows


def write_narration(config, windows, audio_path, captions_path):
    import numpy as np
    import soundfile as sf
    from kokoro import KPipeline

    voice = config["voice"]
    pronunciation = config.get("pronunciation", {})
    avoid = tuple(term.casefold() for term in config.get("avoid_terms", []))
    speed = voice["speed"]
    if not 0 < speed <= 2:
        msg = "Voice speed must be greater than zero and at most 2"
        raise ValueError(msg)

    pipeline = KPipeline(
        lang_code=voice["language"], repo_id="hexgrad/Kokoro-82M", device="cpu"
    )
    track = np.zeros(round(windows[-1][1] * SAMPLE_RATE), dtype=np.float32)
    captions = []
    timing_errors = []
    for scene, (start, end) in zip(config["scene"], windows, strict=True):
        position = round((start + scene.get("voice_offset", 0.15)) * SAMPLE_RATE)
        gap = round(0.16 * SAMPLE_RATE)
        for line in scene["narration"]:
            if any(term in line.casefold() for term in avoid):
                msg = f"{scene['name']}: edit the narration to follow the terminology notes"
                raise ValueError(msg)
            spoken = line
            for term, reading in pronunciation.items():
                spoken = re.sub(
                    rf"(?<!\w){re.escape(term)}(?!\w)",
                    lambda _, result=reading: result,
                    spoken,
                )
            parts = [
                result.audio.numpy()
                for result in pipeline(spoken, voice=voice["name"], speed=speed)
            ]
            samples = np.concatenate(parts)
            finish = position + len(samples)
            if position < round(start * SAMPLE_RATE) or finish > round(
                end * SAMPLE_RATE
            ):
                extra = (finish / SAMPLE_RATE) - end
                msg = f"{scene['name']}: narration does not fit its clips ({extra:.2f} s past the end)"
                timing_errors.append(msg)
                break
            track[position:finish] = samples
            text = "\n".join(textwrap.wrap(line, width=52))
            captions.append(
                f"{len(captions) + 1}\n{timestamp(position / SAMPLE_RATE)}"
                f" --> {timestamp(finish / SAMPLE_RATE)}\n{text}\n"
            )
            position = finish + gap
        print(f"{scene['name']} ends at {end:.2f} s", flush=True)
    if timing_errors:
        msg = "\n".join(timing_errors)
        raise ValueError(msg)
    sf.write(audio_path, track, SAMPLE_RATE)
    captions_path.write_text("\n".join(captions))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "script", type=Path, help="TOML with narration and clip timings"
    )
    parser.add_argument("--footage", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help="Output MP4")
    opts = parser.parse_args()
    with opts.script.open("rb") as file:
        config = tomllib.load(file)
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        parser.error("FFmpeg is required")
    width, height = config["size"]
    args, filters, windows = video_inputs(config["scene"], opts.footage, width, height)
    opts.output.parent.mkdir(parents=True, exist_ok=True)
    audio = opts.output.with_suffix(".wav")
    captions = opts.output.with_suffix(".srt")
    write_narration(config, windows, audio, captions)
    count = sum(len(scene["clips"]) for scene in config["scene"])
    subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-y",
            *args,
            "-i",
            str(audio),
            "-filter_complex",
            ";".join(filters),
            "-map",
            "[v]",
            "-map",
            f"{count}:a",
            "-af",
            "loudnorm=I=-18:TP=-2:LRA=7",
            "-ar",
            "48000",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-c:v",
            "libx264",
            "-crf",
            "19",
            "-movflags",
            "+faststart",
            "-t",
            str(windows[-1][1]),
            str(opts.output),
        ],
        check=True,
    )


if __name__ == "__main__":
    main()
