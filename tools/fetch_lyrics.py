#!/usr/bin/env python3
"""Download the lyrics of a song (no ASR). Standard library only.

  python3 tools/fetch_lyrics.py <title> <artist> <out-prefix> [--duration SEC | --audio mix.wav]
  python3 tools/fetch_lyrics.py <曲名> <歌手> work/<name>/lyrics --audio work/<name>/mix.wav

Source: LRCLIB (https://lrclib.net/docs) - free, no key, no login; a community database of
plain and line-synced (LRC) lyrics. The lyric TEXTS stay copyrighted by their owners: keep the
files under work/ (git-ignored) and do not redistribute them.

Writes <out-prefix>.txt (plain, one line per lyric line) and, when the entry has line times,
<out-prefix>.lrc ("[mm:ss.xx] text"). Prints the entry used and whether line times exist.
With a duration the entry whose length is closest wins (entries more than --tol seconds off
are rejected: they are other versions, e.g. TV size); synced entries are preferred.
Exit code 1 when nothing is found (the caller may then fall back to ASR).
"""
import argparse, json, sys, urllib.parse, urllib.request, wave

API = "https://lrclib.net/api/search"
UA = "transcript-fetch-lyrics/0.1"


def search(title, artist):
    url = API + "?" + urllib.parse.urlencode({"track_name": title, "artist_name": artist})
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    return json.load(urllib.request.urlopen(req, timeout=30))


def pick(rows, duration=None, tol=3.0):
    rows = [r for r in rows if not r.get("instrumental") and (r.get("plainLyrics") or r.get("syncedLyrics"))]
    if duration is not None:
        rows = [r for r in rows if abs((r.get("duration") or 0) - duration) <= tol]
    key = lambda r: (not r.get("syncedLyrics"), abs((r.get("duration") or 0) - duration) if duration else 0)
    return min(rows, key=key) if rows else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("title"); ap.add_argument("artist"); ap.add_argument("out")
    ap.add_argument("--duration", type=float); ap.add_argument("--audio", help="wav file to take the duration from")
    ap.add_argument("--tol", type=float, default=3.0)
    a = ap.parse_args()
    if a.audio and a.duration is None:
        with wave.open(a.audio) as w: a.duration = w.getnframes() / w.getframerate()
    rows = search(a.title, a.artist)
    r = pick(rows, a.duration, a.tol)
    if r is None:
        sys.exit(f"LRCLIB: no usable entry among {len(rows)} results for {a.title!r} / {a.artist!r}"
                 + (f" within {a.tol:g} s of {a.duration:.1f} s" if a.duration else ""))
    synced = r.get("syncedLyrics") or ""
    plain = r.get("plainLyrics") or "\n".join(l.split("]", 1)[-1].strip() for l in synced.splitlines())
    open(a.out + ".txt", "w", encoding="utf-8").write(plain.strip() + "\n")
    if synced: open(a.out + ".lrc", "w", encoding="utf-8").write(synced.strip() + "\n")
    print(f"source: LRCLIB id {r['id']}  {r['trackName']} / {r['artistName']} / {r.get('albumName')}  "
          f"duration {r.get('duration')} s" + (f" (audio {a.duration:.1f} s)" if a.duration else ""))
    print(f"plain lines: {len([l for l in plain.splitlines() if l.strip()])} -> {a.out}.txt")
    print(f"line timestamps: {'yes -> ' + a.out + '.lrc' if synced else 'no'}")


if __name__ == "__main__":
    main()
