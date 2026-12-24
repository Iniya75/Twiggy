"""Compose restaurant covers and city banners from the official dataset.

Each cover uses dish photos that are really on that restaurant's menu.
Run from the project root:  python scripts/build_city_images.py  (needs Pillow)
"""
import json, random, re
from collections import defaultdict
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

ROOT = Path(__file__).resolve().parent.parent
FOODS = ROOT / "public/images/foods"
restaurants = json.loads((ROOT / "backend/data/restaurants.json").read_text(encoding="utf-8"))
dishes = json.loads((ROOT / "backend/data/dishes.json").read_text(encoding="utf-8"))

CITY = {  # background, accent
    "Bengaluru": ((226, 240, 222), (64, 126, 78)),
    "Mumbai": ((220, 234, 244), (48, 104, 152)),
    "Delhi": ((247, 228, 216), (168, 82, 52)),
    "Hyderabad": ((236, 228, 244), (112, 78, 150)),
    "Chennai": ((250, 238, 204), (170, 112, 24)),
    "Pune": ((247, 224, 230), (158, 62, 90)),
}

def key(name):
    name = re.sub(r"\s*\(.*?\)", "", name).lower()
    return re.sub(r"[^a-z]+", " ", name).strip()

photos = {key(p.stem.split("_", 1)[1].replace("_", " ")): p for p in FOODS.glob("*.jpg")}

def font(size):
    for name in ("DejaVuSans-Bold.ttf", "arialbd.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            pass
    return ImageFont.load_default(size)

def landmark(city, colour):
    """Simple skyline silhouette on a 400x220 transparent layer."""
    im = Image.new("RGBA", (400, 220))
    d = ImageDraw.Draw(im)
    c, clear = colour + (255,), (0, 0, 0, 0)
    box = lambda x0, y0, x1, y1: d.rectangle((x0, y0, x1, y1), fill=c)
    dome = lambda x, y, r: d.pieslice((x - r, y - r, x + r, y + r), 180, 360, fill=c)
    arch = lambda x, y, w, h: (d.rectangle((x - w, y, x + w, y + h), fill=clear),
                              d.pieslice((x - w, y - w, x + w, y + w), 180, 360, fill=clear))
    box(10, 208, 390, 218)
    if city == "Delhi":  # India Gate
        box(125, 60, 275, 208); box(115, 46, 285, 62); box(145, 28, 255, 46); dome(200, 28, 30)
        arch(200, 130, 36, 78)
    elif city == "Mumbai":  # Gateway of India
        box(80, 90, 320, 208); box(140, 66, 260, 90); dome(200, 66, 38)
        for x in (90, 150, 250, 310):
            box(x - 10, 62, x + 10, 90); dome(x, 62, 14)
        arch(200, 135, 34, 73); arch(115, 160, 17, 48); arch(285, 160, 17, 48)
    elif city == "Hyderabad":  # Charminar
        box(110, 92, 290, 208); box(105, 84, 295, 94)
        for x in (105, 160, 240, 295):
            box(x - 8, 30, x + 8, 208); dome(x, 30, 15); box(x - 14, 60, x + 14, 66)
        arch(200, 148, 36, 60)
    elif city == "Chennai":  # temple gopuram
        for i in range(7):
            w, y = 110 - i * 12, 182 - i * 24
            box(200 - w, y, 200 + w, y + 24); box(200 - w - 6, y, 200 + w + 6, y + 5)
        box(160, 16, 240, 38)
        for x in (168, 184, 200, 216, 232):
            dome(x, 16, 7)
        arch(200, 186, 18, 22)
    elif city == "Pune":  # Shaniwar Wada gate
        box(70, 100, 330, 208)
        for x in (90, 310):
            d.rounded_rectangle((x - 40, 78, x + 40, 208), 20, fill=c)
        for x in range(72, 330, 22):
            box(x, 68 if 55 < x < 140 or 260 < x < 340 else 88, x + 13, 102)
        arch(200, 145, 34, 63)
    else:  # Bengaluru: Vidhana Soudha
        box(40, 120, 360, 208); box(150, 88, 250, 120); box(166, 70, 234, 88); dome(200, 70, 34)
        box(197, 20, 203, 40)
        for x in (60, 120, 280, 340):
            box(x - 14, 102, x + 14, 120); dome(x, 102, 16)
        for x in range(56, 350, 26):
            arch(x, 150, 7, 46)
    return im

def plate(canvas, path, centre, size):
    x, y = centre[0] - size // 2, centre[1] - size // 2
    shadow = Image.new("RGBA", canvas.size)
    ImageDraw.Draw(shadow).ellipse((x + 6, y + 14, x + size + 6, y + size + 14), fill=(40, 30, 20, 85))
    canvas.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(14)))
    big = size * 3  # supersample for a smooth rim
    disc = Image.new("RGBA", (big, big))
    d = ImageDraw.Draw(disc)
    d.ellipse((0, 0, big - 1, big - 1), fill=(255, 255, 255, 255))
    rim = big // 22
    inner = big - 2 * rim
    food = ImageOps.fit(Image.open(path).convert("RGB"), (inner, inner), Image.LANCZOS)
    mask = Image.new("L", (inner, inner))
    ImageDraw.Draw(mask).ellipse((0, 0, inner - 1, inner - 1), fill=255)
    disc.paste(food, (rim, rim), mask)
    canvas.alpha_composite(disc.resize((size, size), Image.LANCZOS), (x, y))

def background(w, h, city):
    bg, accent = CITY[city]
    canvas = Image.new("RGBA", (w, h), bg + (255,))
    mark = landmark(city, accent)
    mark.putalpha(mark.getchannel("A").point(lambda a: a * 55 // 255))
    return canvas, mark, accent

menus = defaultdict(dict)
for dish in dishes:
    k = key(dish["name"])
    menus[dish["restaurant_id"]][k] = max(dish["rating"], menus[dish["restaurant_id"]].get(k, 0))

out = ROOT / "public/images/restaurants"
seen, turn = set(), defaultdict(int)
for r in restaurants:
    menu = [k for k, _ in sorted(menus[r["id"]].items(), key=lambda kv: (-kv[1], kv[0])) if k in photos]
    group = (r["city"], r["cuisine"])
    n = turn[group]; turn[group] += 1
    rng = random.Random(r["id"])
    # neighbours in one city and cuisine lead with different dishes
    main = menu[(n + list(CITY).index(r["city"])) % len(menu)]
    others = [k for k in menu if k != main]
    for _ in range(50):
        sides = rng.sample(others, min(2, len(others)))
        flip = rng.random() < 0.5
        combo = (r["city"], main, tuple(sides), flip)
        if combo not in seen:
            break
    seen.add(combo)
    canvas, mark, _ = background(720, 480, r["city"])
    canvas.alpha_composite(mark.resize((300, 165)), (400 if flip else 20, 4))
    X = (lambda x: 720 - x) if flip else (lambda x: x)
    for k, pos, size in zip(sides, ((575, 150), (560, 345)), (200, 170)):
        plate(canvas, photos[k], (X(pos[0]), pos[1]), size)
    plate(canvas, photos[main], (X(275), 240), 360)
    canvas.convert("RGB").save(out / f"{r['id']}.jpg", quality=86, optimize=True)

banners = ROOT / "public/images/cities"
banners.mkdir(exist_ok=True)
for city in CITY:
    local = [r for r in restaurants if r["city"] == city]
    ids = {r["id"] for r in local}
    score = defaultdict(list)
    for dish in dishes:
        if dish["restaurant_id"] in ids and key(dish["name"]) in photos:
            score[key(dish["name"])].append(dish["rating"])
    top = sorted(score, key=lambda k: (-sum(score[k]) / len(score[k]), k))[:3]
    canvas, mark, accent = background(1600, 400, city)
    canvas.alpha_composite(mark.resize((640, 352)), (420, 48))
    d = ImageDraw.Draw(canvas)
    d.text((64, 120), city, font=font(92), fill=accent)
    d.text((68, 248), f"{len(local)} restaurants · {sum(x['restaurant_id'] in ids for x in dishes)} dishes",
           font=font(30), fill=(60, 60, 60))
    for k, pos, size in zip(top, ((1060, 220), (1270, 180), (1470, 230)), (260, 310, 250)):
        plate(canvas, photos[k], pos, size)
    canvas.convert("RGB").save(banners / f"{city.lower()}.jpg", quality=88, optimize=True)

print(f"{len(restaurants)} covers, {len(CITY)} city banners")
