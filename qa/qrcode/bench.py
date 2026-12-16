"""QA only. Read source pages in place, write results below out/."""
import argparse
import json
import math
import os
import random
import statistics
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = HERE / "out"
DEMO = Path(os.environ.get("QR_DEMO_IMAGES", HERE / "samples/demo"))
REAL = HERE / "samples/real"
BUNDLE = ROOT / "dist/OCR-Workbench"
FONT = "C:/Windows/Fonts/simsun.ttc"


def pages(folder):
    files = sorted(p for p in folder.rglob("*") if p.suffix.lower() in (".jpg", ".jpeg", ".png"))
    if not files:
        raise FileNotFoundError(folder)
    return files


def measure(path):
    from server import qr_detect
    image = qr_detect.pdf_render.image_module()
    with image.open(path) as im:
        im.load()
        start = time.perf_counter()
        boxes = qr_detect.detect(im)
        elapsed = (time.perf_counter()-start)*1000
        w, h = im.size
        return [w, h], elapsed, [[x*w, y*h, r*w, b*h] for x, y, r, b in
                                 (item["box"] for item in boxes)]


def worker():
    sys.path[:0] = [str(ROOT), str(BUNDLE / "lib")]
    from server import pdf_render
    if not pdf_render.available():
        raise RuntimeError("PDF adapter unavailable")
    for line in sys.stdin.buffer:
        print(json.dumps(measure(json.loads(line))), flush=True)


if __name__ == "__main__" and "--worker" in sys.argv:
    worker()
    sys.exit()


from PIL import Image, ImageDraw, ImageFilter, ImageFont
import io

SCENES = ["清晰", "轻度模糊", "中度模糊", "重度模糊", "旋转", "小尺寸",
          "多码", "JPEG", "紧邻正文", "表格内", "是非框", "勾选阵列", "编号格",
          "红章", "密集表格", "条形码"]


def matrices(fallback):
    payloads = ["QA-%03d-" % i + "aB93"*(i % 14) for i in range(90)]
    if fallback:
        # Explicit diagnostic mode for a host without the OpenCV bindings.
        js = """
        const Q=require(process.argv[1]);
        for(const text of JSON.parse(process.argv[2])) {
          let q=new Q(-1,1); q.addData(text); q.make();
          console.log(JSON.stringify(q.modules));
        }"""
        result = subprocess.check_output(["node", "-e", js, fallback, json.dumps(payloads)])
        for line in result.splitlines():
            mat = json.loads(line)
            n = len(mat)
            yield Image.frombytes("L", (n, n), bytes(0 if b else 255 for row in mat for b in row))
    else:
        import cv2
        encoder = cv2.QRCodeEncoder_create()
        for payload in payloads:
            im = Image.fromarray(encoder.encode(payload))
            yield im.crop(im.point(lambda v: 255-v).getbbox())


def background(size):
    im = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(im)
    font = ImageFont.truetype(FONT, max(18, size[0]//52))
    line = "请核对申请日期和项目名称，填写相关信息后交经办人员复核。"
    for y in range(30, size[1]-30, font.size*2):
        draw.text((22, y), line*3, font=font, fill="#353535")
    return im


def negative(im, scene, i, rng):
    d = ImageDraw.Draw(im)
    w, h = im.size
    m = 16+i%14
    font = ImageFont.truetype(FONT, m)
    if scene == "红章":
        x, y = rng.randrange(50, w-350), rng.randrange(50, h-350)
        for r in [0, 12]:
            d.ellipse((x+r, y+r, x+270-r, y+270-r), outline="red", width=4)
        d.text((x+55, y+110), "★测试专用章", font=font, fill="red")
    elif scene == "条形码":
        x, y = 60+i*3, 75+i*7
        d.rectangle((x-10, y-10, x+510, y+145), fill="white")
        for _ in range(65):
            width = rng.randint(1, 6)
            d.rectangle((x, y, x+width, y+130), fill="black")
            x += width+rng.randint(2, 6)
    elif scene == "密集表格":
        for x in range(10, w, 3*m):
            d.line((x, 0, x, h), fill="black", width=1+i%3)
        for y in range(10, h, m+6):
            d.line((0, y, w, y), fill="black", width=1+i%3)
    else:
        d.rectangle((10, 60, w-10, h-60), fill="white")
        for y in range(80, h-100, 2*m):
            for x in range(30, w-150, 6*m if scene == "是非框" else 2*m):
                d.rectangle((x, y, x+m, y+m), outline="black", width=2)
                if scene == "是非框":
                    d.text((x+m+3, y), "是", font=font, fill="black")
                    d.rectangle((x+3*m, y, x+4*m, y+m), outline="black", width=2)
                    d.text((x+4*m+3, y), "否", font=font, fill="black")
                elif scene == "编号格":
                    d.text((x+3, y), str(rng.randrange(10)), font=font, fill="black")
                elif rng.random() < .6:
                    d.line((x, y+m//2, x+m//3, y+m, x+m, y), fill="black", width=3)


def synthetic(codes):
    rng = random.Random(20261214)
    backgrounds = [background(size) for size in [(900, 1100), (1400, 1800), (2560, 2560)]]
    for k, scene in enumerate(SCENES):
        for i in range(30):
            im = backgrounds[i % 3].copy()
            w, h = im.size
            truth = []
            if k >= 10:
                negative(im, scene, i, rng)
            else:
                count = 2+i%3 if scene == "多码" else 1
                for j in range(count):
                    code = codes[(i*7+j*13+k)%len(codes)]
                    m = 2+i%2 if scene == "小尺寸" else 4+(i+j)%5
                    n = code.width*m
                    tile = code.resize((n, n), Image.Resampling.NEAREST)
                    if scene == "旋转":
                        angle = 12*i+rng.uniform(0, 12)
                        tile = tile.rotate(angle, Image.Resampling.BICUBIC,
                                           expand=True, fillcolor=255)
                    a = tile.width
                    if count > 1:
                        x = j%2*(w//2)+rng.randint(35, w//2-a-35)
                        y = j//2*(h//2)+rng.randint(35, h//2-a-35)
                    else:
                        x, y = rng.randint(45, w-a-190), rng.randint(45, h-a-45)
                    im.paste("white", (x-4*m, y-4*m, x+a+4*m, y+a+4*m))
                    im.paste(tile, (x, y))
                    truth.append([x, y, x+a, y+a])
                    draw = ImageDraw.Draw(im)
                    if scene == "紧邻正文":
                        font = ImageFont.truetype(FONT, 21)
                        for t in range(0, a-21, 26):
                            draw.text((x+a+m*(1+i%2), y+t), "核对申请信息",
                                      font=font, fill="black")
                    if scene == "表格内":
                        for t in [x-3*m, x+a+3*m]:
                            draw.line((t, 0, t, h), fill="black", width=2)
                        for t in [y-3*m, y+a+3*m]:
                            draw.line((0, t, w, t), fill="black", width=2)
                if "模糊" in scene:
                    im = im.filter(ImageFilter.GaussianBlur([0, .8, 1.6, 2.6][k]))
                if scene == "JPEG":
                    buf = io.BytesIO()
                    im.save(buf, "JPEG", quality=8+i%13)
                    im = Image.open(buf).convert("RGB")
            yield scene, i, im, truth


def iou(a, b):
    overlap = math.prod(max(0, min(a[i+2], b[i+2])-max(a[i], b[i])) for i in (0, 1))
    return overlap/(sum((p[2]-p[0])*(p[3]-p[1]) for p in (a, b))-overlap)


def match(truth, found):
    candidates = sorted(((iou(a, b), i, j) for i, a in enumerate(truth)
                         for j, b in enumerate(found)), reverse=True)
    missed, extra = set(range(len(truth))), set(range(len(found)))
    for value, i, j in candidates:
        if value >= .5 and i in missed and j in extra:
            missed.remove(i)
            extra.remove(j)
    return missed, extra


def reference(im, detector):
    import numpy as np
    ok, points = detector.detectMulti(np.asarray(im.convert("L")))
    if not ok:
        return []
    return [[*p.min(axis=0).tolist(), *p.max(axis=0).tolist()] for p in points]


def annotate(im, name, truth, boxes):
    preview = im.convert("RGB")
    preview.thumbnail((960, 960))
    d = ImageDraw.Draw(preview)
    for group, color in ((truth, "#00ae55"), (boxes, "#ff2020")):
        for box in group:
            rect = [v*preview.size[i%2]/im.size[i%2] for i, v in enumerate(box)]
            d.rectangle(rect, outline=color, width=2 if group is boxes else 5)
    preview.save(OUT/name, quality=88)


def size_label(size):
    if tuple(size) == (2560, 2560):
        return "2560×2560"
    return "长边≤1200" if max(size) <= 1200 else (
        "长边1201–2048" if max(size) <= 2048 else "其他长边>2048")


class Report:
    def __init__(self, detector):
        self.detector = detector
        self.rows = defaultdict(lambda: [0]*9)
        self.times = defaultdict(list)
        self.links = []
        self.records = []

    def add(self, scene, index, im, truth, result, source):
        size, ms, found = result
        assert tuple(size) == im.size
        row = self.rows[scene]
        row[0] += 1
        row[1] += len(truth)
        self.times[size_label(size)].append(ms)
        self.records.append(dict(scene=scene, index=index, source=source, size=size,
                                 ms=ms, truth=truth, boxes=found))
        systems = [("Pillow", found)]
        if self.detector is not None:
            other = reference(im, self.detector)
            systems.append(("OpenCV", other))
            self.records[-1]["reference"] = other
        for j, (system, boxes) in enumerate(systems):
            missing, extra = match(truth, boxes)
            col = 2+3*j
            row[col] += len(truth)-len(missing)
            row[col+1] += len(missing)
            row[col+2] += len(extra)
            prefix = "%02d-%04d-%s" % (len(self.rows), index, system)
            events = [("漏检", n) for n in sorted(missing)]
            events += [("待判" if scene == "demo" else "误检", n) for n in sorted(extra)]
            if scene == "营业执照" and not events:
                events = [("命中", 0)]
            for kind, n in events:
                name = "%s-%s-%d.jpg" % (prefix, kind, n)
                annotate(im, name, truth, boxes)
                self.links.append(f"- {scene} {index} {system} {kind} [{name}]({name})")

    def save(self):
        def rate(v, total):
            return f"{100*v/total:.2f}%" if total else "—"

        lines = ["# 二维码定位验证", "",
                 "使用项目便携 Python 3.8 和 Pillow 10.4 测量 detect。耗时不含读图、合成、标注和对照。",
                 "合成样本每类 30 页。按码一对一匹配，IoU ≥ 0.5 计命中。营业执照框由原图人工量取。",
                 "demo 未逐页标注，末列候选数单列待判，不计入已确认误检。", ""]
        if self.detector is None:
            lines += ["本次环境无法导入 cv2。使用本机 npm 随附的 qrcode-terminal 生成真码，"
                      "未执行 OpenCV 对照，不能据此认定指定验证全部通过。", ""]
        else:
            import cv2
            lines += [f"OpenCV {cv2.__version__} 生成真码，detectMulti 仅作对照。", ""]
        lines += ["|场景|页|真码|命中|检出率|漏检|误检或待判|对照命中|对照检出率|对照漏检|对照误检或待判|",
                  "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
        for scene, row in self.rows.items():
            pages_n, total, tp, fn, fp, ref, miss, extra, _ = row
            values = [scene, pages_n, total, tp, rate(tp, total), fn, fp,
                      ref, rate(ref, total), miss, extra]
            if scene == "demo":
                for i in (2, 3, 5, 7, 9):
                    values[i] = "—"
            if self.detector is None:
                values[7:] = ["—"]*4
            lines.append("|"+"|".join(map(str, values))+"|")
        lines += ["", "## 单页耗时", "", "|尺寸（像素）|页数|中位数（ms）|p95（ms）|",
                  "|---|---:|---:|---:|"]
        for size, times in self.times.items():
            p95 = sorted(times)[math.ceil(.95*len(times))-1]
            lines.append(f"|{size}|{len(times)}|{statistics.median(times):.2f}|{p95:.2f}|")
        lines += ["", "## 门槛核对", ""]
        for name, goal in [("清晰", 98), ("旋转", 98), ("多码", 98), ("紧邻正文", 98),
                           ("中度模糊", 90), ("小尺寸", 90)]:
            _, total, tp, *_ = self.rows[name]
            status = "达到" if 100*tp >= total*goal else "未达到"
            lines.append(f"- {name}检出率 {rate(tp,total)}，{status} {goal}% 要求。")
        median = statistics.median(self.times["2560×2560"])
        lines += [f"- 2560×2560 中位数 {median:.2f} ms，要求不超过 300 ms。",
                  "- 已标注无码页误检 %d 个。demo 候选 %d 个，须逐图判断。" %
                  (sum(row[4] for k, row in self.rows.items() if not row[1] and k != "demo"),
                   self.rows["demo"][4]),
                  "- 重度模糊可能使黑白游程合并。定位依赖三个完整定位图形，未验证遮挡和强透视。",
                  "", "## 逐项标注", "", "绿框为真值，红框为检出。编号从 0 开始，图源和坐标见 [明细](records.json)。",
                  "", *self.links]
        (OUT/"records.json").write_text(json.dumps(self.records, ensure_ascii=False, indent=2),
                                         encoding="utf-8")
        (OUT/"report.md").write_text("\n".join(lines)+"\n", encoding="utf-8")


def run(fallback):
    import tempfile
    OUT.mkdir(exist_ok=True)
    if fallback:
        detector = None
    else:
        import cv2
        cv2.setNumThreads(1)
        detector = cv2.QRCodeDetector()
    report = Report(detector)
    codes = list(matrices(fallback))
    cmd = [str(BUNDLE/"runtime/python.exe"), "-B", str(Path(__file__).resolve()), "--worker"]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
        def timed(path):
            child.stdin.write((json.dumps(str(path))+"\n").encode("ascii"))
            child.stdin.flush()
            return json.loads(child.stdout.readline())

        with tempfile.TemporaryDirectory(dir=OUT) as tmp:
            path = Path(tmp)/"page.bmp"
            for scene, i, im, truth in synthetic(codes):
                im.save(path)
                report.add(scene, i, im, truth, timed(path), "synthetic")
        for folder in (REAL, DEMO):
            for i, path in enumerate(pages(folder)):
                scene = "demo" if folder == DEMO else (
                    "营业执照" if path.name == "license-qr.jpg" else "真实无码")
                truth = [[1070, 1544, 1160, 1634]] if scene == "营业执照" else []
                with Image.open(path) as im:
                    report.add(scene, i, im, truth, timed(path), str(path.relative_to(folder)))
                if i % 100 == 0:
                    print(scene, i, flush=True)
        child.stdin.close()
        if child.wait():
            raise RuntimeError("Detection worker failed")
    report.save()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--fallback", metavar="NODE_QR_MODULE",
                        help="Explicit diagnostic run without OpenCV")
    run(parser.parse_args().fallback)
