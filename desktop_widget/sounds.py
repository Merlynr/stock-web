"""A short, quiet two-note chime synthesized locally without system notification sounds."""
import math
import struct
import wave


def chime(folder):
    import winsound
    path = folder / 'soft-chime.wav'
    try:
        if not path.exists():
            rate = 22050
            frames = bytearray()
            for i in range(int(rate * .65)):
                t = i / rate
                value = 0.0
                for start, hz in ((0, 660), (.18, 880)):
                    dt = t - start
                    if 0 <= dt < .45:
                        envelope = min(1, dt / .02) * (1 - dt / .45) ** 2
                        value += .16 * envelope * math.sin(2 * math.pi * hz * dt)
                frames.extend(struct.pack('<h', int(32767 * value)))
            with wave.open(str(path), 'wb') as out:
                out.setparams((1, 2, rate, 0, 'NONE', 'not compressed'))
                out.writeframes(frames)
        winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
    except (OSError, RuntimeError):
        pass
