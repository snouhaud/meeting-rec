import sys


def say(msg: str) -> None:
    """Messages pour l'utilisateur : sur stderr, pour garder stdout libre (status --json)."""
    print(msg, file=sys.stderr, flush=True)


def fmt_ts(sec: float) -> str:
    s = int(sec)
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def fmt_dur(sec: float) -> str:
    s = int(round(sec))
    if s >= 3600:
        return f"{s // 3600} h {s % 3600 // 60:02d} min"
    return f"{s // 60} min {s % 60:02d} s" if s >= 60 else f"{s} s"
