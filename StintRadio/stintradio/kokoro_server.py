"""Kokoro speech worker that stays running. Started by radio.KokoroVoice with the Python of Kokoro's own environment (this
file imports only kokoro_onnx, nothing of StintRadio); it loads the model once and then makes one WAV per request.

Arguments: model file, voices file, CPU threads. Requests: one JSON object per line on stdin {"id", "text", "out", "voice",
"speed"}. Answers: as chatterbox_server.py, a line that starts with @@ then JSON, after a first {"ready": true}."""
import json
import sys
import time
import wave


def reply(obj: dict) -> None:
    print("\n@@" + json.dumps(obj), flush=True)


def save(path: str, audio, rate: int) -> None:
    import numpy as np
    pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype("<i2")
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())


def style(kokoro, voice: str):
    """A voice by name, or a blend: "bm_george+am_fenrir:0.35" is George with 35 percent Fenrir."""
    name, _, more = voice.partition("+")
    out = kokoro.voices[name]
    if more:
        other, _, part = more.partition(":")
        out = (1 - float(part)) * out + float(part) * kokoro.voices[other]
    return out


def main(model: str, voices: str, threads: int) -> int:
    t0 = time.time()
    try:
        import onnxruntime as rt
        from kokoro_onnx import Kokoro
        o = rt.SessionOptions()
        o.intra_op_num_threads, o.inter_op_num_threads = max(1, threads), 1
        o.add_session_config_entry("session.intra_op.allow_spinning", "0")      # idle threads sleep: the game gets the CPU
        kokoro = Kokoro.from_session(rt.InferenceSession(model, o, providers=["CPUExecutionProvider"]), voices)
    except Exception as e:
        reply({"ok": False, "error": f"{type(e).__name__}: {e}"[:300]})
        return 1
    reply({"ready": True, "secs": round(time.time() - t0, 1)})
    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        job = json.loads(raw)
        t = time.time()
        try:
            voice = job["voice"]
            audio, rate = kokoro.create(job["text"], voice=style(kokoro, voice), speed=job.get("speed", 1.0),
                                        lang="en-gb" if voice.startswith("b") else "en-us")
            save(job["out"], audio, rate)
            reply({"id": job["id"], "ok": True, "secs": round(time.time() - t, 2)})
        except Exception as e:                       # one bad sentence must not end the worker
            reply({"id": job.get("id"), "ok": False, "error": f"{type(e).__name__}: {e}"[:300]})
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2], int(sys.argv[3])))
