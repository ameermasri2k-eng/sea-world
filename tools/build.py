#!/usr/bin/env python3
"""Build the Essences of Jannah site with editorial photos.

Reads tools/manifest.json plus the original downloads in tools/originals/,
writes optimized WebP files to images/, patches src/index.src.html into
index.html, writes images/CREDITS.txt, a deploy ZIP and a standalone HTML.

Usage: python3 -I tools/build.py
"""
import base64, html, json, re, sys, zipfile
from pathlib import Path
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent.parent
SRC_HTML = ROOT / "src" / "index.src.html"
ORIG = ROOT / "tools" / "originals"
IMG = ROOT / "images"
DIST = ROOT / "dist"
QUALITY = 80
SMALL = 800

SIZES = {  # rendered width hints per slot kind
    "hero": "(max-width: 880px) 90vw, 500px",
    "inset": "(max-width: 880px) 40vw, 220px",
    "portrait": "(max-width: 880px) 80vw, 45vw",
    "card": "(max-width: 640px) 92vw, (max-width: 1000px) 46vw, 30vw",
    "cardfeat": "(max-width: 1000px) 92vw, 30vw",
    "brow": "(max-width: 880px) 80vw, 40vw",
    "thumb": "96px",
    "hm": "(max-width: 880px) 92vw, 30vw",
    "tile": "(max-width: 880px) 46vw, 30vw",
    "tilewide": "(max-width: 880px) 92vw, 60vw",
}

EXTRA_CSS = """
/* Editorial photos */
.ph>img,.ph>picture>img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}
.ph>picture>img{opacity:1}
.ph>picture{position:absolute;inset:0}
.ph.has-photo{background:var(--paper)}
.ph .sample{position:absolute;left:12px;bottom:12px;z-index:2;font:600 9.5px/1 var(--sans);letter-spacing:.2em;text-transform:uppercase;color:var(--ink2);background:rgba(250,247,243,.86);padding:6px 8px;pointer-events:none}
.tile .ph .sample{left:12px;top:12px;bottom:auto}
.portrait{position:relative}
.portrait .tempcap{position:absolute;left:14px;top:14px;z-index:3;width:max-content;max-width:calc(100% - 28px);font:500 11.5px/1.35 var(--sans);letter-spacing:.04em;color:rgba(48,39,37,.78);background:rgba(250,247,243,.86);padding:6px 10px;backdrop-filter:blur(4px);-webkit-backdrop-filter:blur(4px)}
.menu a.has-thumb{grid-template-columns:auto minmax(0,auto) minmax(20px,1fr) auto}
.menu .thumb{grid-row:span 2;align-self:center;width:84px;aspect-ratio:4/5;border-radius:999px 999px 2px 2px;margin-right:8px}
.menu .thumb .sample{left:0;right:0;bottom:0;text-align:center;font-size:7.5px;letter-spacing:.12em;padding:4px 2px}
.menu a.has-thumb .inc{grid-column:2/-1}
@media(max-width:600px){.menu a.has-thumb{grid-template-columns:64px minmax(0,auto) minmax(20px,1fr) auto}.menu a.has-thumb h4{grid-column:1/3;grid-row:1}.menu a.has-thumb .lead{grid-column:3;grid-row:1}.menu a.has-thumb .amt{grid-column:4;grid-row:1}.menu .thumb{grid-row:2;grid-column:1;width:64px;margin:6px 0 0}.menu a.has-thumb .inc{grid-row:2;grid-column:2/-1;align-self:center}.menu .thumb .sample{font-size:6.5px;letter-spacing:.08em}}
"""


def webp(src: Path, stem: str, long_side: int, crop=None):
    """Write <stem>-<w>.webp files (large + 800) and return [(path, w, h)]."""
    im = Image.open(src)
    im = ImageOps.exif_transpose(im).convert("RGB")
    if crop:  # [left, top, right, bottom] as fractions
        W, H = im.size
        im = im.crop((int(crop[0] * W), int(crop[1] * H), int(crop[2] * W), int(crop[3] * H)))
    out = []
    W, H = im.size
    targets = sorted({min(long_side, max(W, H)), min(SMALL, long_side, max(W, H))}, reverse=True)
    for t in targets:
        scale = t / max(W, H)
        w, h = round(W * scale), round(H * scale)
        r = im if scale == 1 else im.resize((w, h), Image.LANCZOS)
        p = IMG / f"{stem}-{w}.webp"
        r.save(p, "WEBP", quality=QUALITY, method=6)
        out.append((p, w, h))
    return out


def img_tag(files, alt, sizes, pos, eager=False, high=False):
    big = files[0]
    srcset = ", ".join(f"images/{p.name} {w}w" for p, w, h in sorted(files, key=lambda f: f[1]))
    attrs = [f'src="images/{big[0].name}"', f'srcset="{srcset}"', f'sizes="{sizes}"',
             f'width="{big[1]}" height="{big[2]}"', f'alt="{html.escape(alt)}"', 'decoding="async"',
             'loading="eager"' if eager else 'loading="lazy"']
    if high:
        attrs.append('fetchpriority="high"')
    if pos:
        attrs.append(f'style="object-position:{pos}"')
    return f'<picture><source type="image/webp" srcset="{srcset}" sizes="{sizes}"><img {" ".join(attrs)}></picture>'


def main():
    man = json.loads((ROOT / "tools" / "manifest.json").read_text())
    IMG.mkdir(exist_ok=True)
    for old in IMG.glob("*.webp"):
        old.unlink()
    doc = SRC_HTML.read_text()
    doc = doc.replace("</style>\n</head>", EXTRA_CSS.strip() + "\n</style>\n</head>", 1)
    credits = ["Essences of Jannah — image credits", "",
               "Photographs were supplied by the site owner as Unsplash downloads, to be used under the Unsplash License",
               "(https://unsplash.com/license). They are editorial stand-ins, not Jannah's work or client results.",
               "Where photographer or photo URL says NOT PROVIDED, the source has not been verified yet:",
               "confirm each one on unsplash.com (and that it is not an Unsplash+ or iStock image) before launch.", ""]
    used_src = set()
    filled = 0
    for s in man["slots"]:
        if not s["source"]:
            if s["kind"] == "thumb":  # keep the row rhythm with an empty placeholder arch
                anchor = f'aria-label="{s["row"]}"><h4>'
                assert doc.count(anchor) == 1, anchor
                doc = doc.replace(anchor, f'aria-label="{s["row"]}" class="has-thumb"><span class="ph thumb t2" aria-hidden="true"></span><h4>')
            credits += [f"{s['slot']}", "  (placeholder — no photo yet)", ""]
            continue
        filled += 1
        if s["source"] in used_src:
            sys.exit(f"duplicate source image: {s['source']}")
        used_src.add(s["source"])
        files = webp(ORIG / s["source"], s["stem"], s.get("long", 1800), s.get("crop"))
        tag = img_tag(files, s["alt"], SIZES[s["kind"]], s.get("pos"), s.get("eager", False), s.get("high", False))
        sample = '<span class="sample" aria-hidden="true">Editorial sample</span>' if s.get("sample") else ""
        if s["kind"] == "thumb":
            # new thumbnail inside an existing brow menu row
            anchor = f'aria-label="{s["row"]}"><h4>'
            assert doc.count(anchor) == 1, anchor
            doc = doc.replace(anchor, f'aria-label="{s["row"]}" class="has-thumb"><span class="ph thumb has-photo">{tag}{sample}</span><h4>')
        else:
            pat = re.compile(r'<div class="ph([^"]*)" data-photo="" role="img" aria-label="' + re.escape(s["label"]) + r'">(.*?)</div>', re.S)
            m = list(pat.finditer(doc))
            assert len(m) == 1, (s["label"], len(m))
            m = m[0]
            inner = m.group(2)  # keep sprig/cap placeholders (hidden by .has-photo)
            new = f'<div class="ph{m.group(1)} has-photo" data-photo="">{tag}{inner}{sample}</div>'
            if s.get("tempcap"):
                new += f'<span class="tempcap">{html.escape(s["tempcap"])}</span>'
            doc = doc[:m.start()] + new + doc[m.end():]
        sizes_txt = ", ".join(f"{p.name} ({w}x{h})" for p, w, h in files)
        credits += [f"{s['slot']}", f"  original: owner upload #{s['source'][1:3]}", f"  files: {sizes_txt}", f"  photographer: {s['photographer'] or 'NOT PROVIDED — confirm before launch'}",
                    f"  photo: {s['url'] or 'NOT PROVIDED — confirm before launch'}"] + ([f"  NOTE: {s['note']}"] if s.get("note") else []) + [""]
    for old, new in man.get("text", []):
        assert doc.count(old) == 1, old
        doc = doc.replace(old, new)
    (ROOT / "index.html").write_text(doc)
    (IMG / "CREDITS.txt").write_text("\n".join(credits))

    DIST.mkdir(exist_ok=True)
    with zipfile.ZipFile(DIST / "essences-of-jannah-site.zip", "w", zipfile.ZIP_DEFLATED) as z:
        z.write(ROOT / "index.html", "essences-of-jannah/index.html")
        for p in sorted(IMG.iterdir()):
            z.write(p, f"essences-of-jannah/images/{p.name}")

    # Standalone: inline only the 800px (or smallest) file of each image as data URIs.
    def repl_picture(m):
        block = m.group(0)
        names = re.findall(r'images/([\w.-]+\.webp) (\d+)w', block)
        small = min(names, key=lambda n: int(n[1]))[0]
        data = base64.b64encode((IMG / small).read_bytes()).decode()
        img = re.search(r'<img [^>]*>', block).group(0)
        img = re.sub(r' srcset="[^"]*"', "", img)
        img = re.sub(r' sizes="[^"]*"', "", img)
        img = re.sub(r'src="[^"]*"', f'src="data:image/webp;base64,{data}"', img)
        return img
    solo = re.sub(r'<picture>.*?</picture>', repl_picture, doc, flags=re.S)
    (DIST / "essences-of-jannah-standalone.html").write_text(solo)
    print("ok", filled, "images;", "standalone", round(len(solo) / 1e6, 2), "MB")


if __name__ == "__main__":
    main()
