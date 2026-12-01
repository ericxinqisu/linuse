"""OCR helpers: tesseract words grouped into lines, so multi-word phrases can be found and clicked."""
import re


def _box(words):
    x1 = min(w["x"] for w in words)
    y1 = min(w["y"] for w in words)
    x2 = max(w["x"] + w["w"] for w in words)
    y2 = max(w["y"] + w["h"] for w in words)
    return {"x": (x1 + x2) // 2, "y": (y1 + y2) // 2, "box": [x1, y1, x2 - x1, y2 - y1]}


def group_lines(d, factor=1, min_conf=30):
    """tesseract image_to_data dict -> [{text, x, y, box, words}] in screen coordinates."""
    lines = {}
    for i, t in enumerate(d["text"]):
        t = (t or "").strip()
        try:
            conf = float(d["conf"][i])
        except (TypeError, ValueError):
            conf = -1
        if not t or conf < min_conf:
            continue
        k = (d.get("page_num", [1] * len(d["text"]))[i], d["block_num"][i], d["par_num"][i],
             d["line_num"][i])
        lines.setdefault(k, []).append({
            "text": t, "x": d["left"][i] // factor, "y": d["top"][i] // factor,
            "w": d["width"][i] // factor, "h": d["height"][i] // factor})
    out = []
    for words in lines.values():
        words.sort(key=lambda w: w["x"])
        out.append({"text": " ".join(w["text"] for w in words), **_box(words), "words": words})
    out.sort(key=lambda l: (l["box"][1], l["box"][0]))
    return out


def norm(s):
    return re.sub(r"\s+", " ", s.strip().lower())


def find_phrase(lines, query):
    """All places a phrase appears (case-insensitive, may span several words of one line).
    Exact whole-word matches come first."""
    q = norm(query)
    if not q:
        return []
    hits = []
    for ln in lines:
        words = ln["words"]
        starts, pos = [], 0
        for w in words:
            starts.append(pos)
            pos += len(w["text"]) + 1
        s = norm(" ".join(w["text"] for w in words))
        i = s.find(q)
        while i != -1:
            j = i + len(q)
            span = [w for w, st in zip(words, starts) if st < j and st + len(w["text"]) > i]
            if span:
                txt = " ".join(w["text"] for w in span)
                hits.append({"text": txt, "line": ln["text"], **_box(span),
                             "exact": norm(txt).strip(".,:;!?()[]") == q})
            i = s.find(q, i + 1)
    hits.sort(key=lambda h: not h["exact"])
    return hits


def read_screen(img):
    """PIL image -> lines. Small UI text is upscaled 2x first, which helps tesseract a lot."""
    try:
        import pytesseract
    except ImportError:
        raise SystemExit("cu: OCR needs pytesseract (pip) and tesseract (sudo apt install "
                         "tesseract-ocr). Run ./install.sh")
    factor = 2 if img.width <= 2000 else 1
    g = img.convert("L")
    if factor > 1:
        g = g.resize((img.width * factor, img.height * factor))
    try:
        d = pytesseract.image_to_data(g, output_type=pytesseract.Output.DICT)
    except pytesseract.TesseractNotFoundError:
        raise SystemExit("cu: tesseract is not installed: sudo apt install tesseract-ocr")
    return group_lines(d, factor)
