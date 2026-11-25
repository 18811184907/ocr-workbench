"""原件定位验收：用真实识别结果与人工标注框评估 web/core.js 的定位算法。

用法：python qa/locate/check.py [--fn locateLayout|locateBlocks] [--draw]
- 墨迹掩码按 web/media.js 的 rowInk 同一规则计算（灰度、背景取中位亮度、比背景暗 60 以上算墨迹），
  图先缩到宽不超过 1000 像素。
- 命中：预测框与标注框（四周各放宽 0.01）的 IoU ≥ 0.4。
- fixtures 含使用者的真实材料，只留本地（已 gitignore）。
"""
import argparse, glob, json, os, subprocess, sys
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(os.path.dirname(HERE))


def mask_of(path):
    im = Image.open(path).convert('RGB')
    scale = min(1, 1000 / im.width)
    small = im.resize((max(1, round(im.width * scale)), max(1, round(im.height * scale))), Image.BILINEAR)
    r, g, b = small.split()
    gray = [round(x * .299 + y * .587 + z * .114) for x, y, z in zip(r.getdata(), g.getdata(), b.getdata())]
    w, h = small.size
    hist = [0] * 256
    for v in gray:
        hist[v] += 1
    acc, bg, middle = 0, 0, -(-(w * h) // 2)
    for bg in range(256):
        acc += hist[bg]
        if acc >= middle:
            break
    return im, w, h, ''.join('1' if v <= bg - 60 else '0' for v in gray)


def iou(a, b):
    b = [b[0] - .01, b[1] - .01, b[2] + .01, b[3] + .01]
    x0, y0, x1, y1 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    inter = max(0, x1 - x0) * max(0, y1 - y0)
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--fn', default='locateLayout')
    ap.add_argument('--draw', action='store_true')
    ap.add_argument('--benchmark', action='store_true', help='只运行不含真实材料的 1000×1415 性能测试')
    ap.add_argument('--timing', action='store_true', help='另报每页算法调用耗时，不计图片解码和进程启动')
    args = ap.parse_args()
    if args.benchmark:
        script = """
const core = require('./web/core.js');
const width=1000, height=1415, mask=new Uint8Array(width*height);
for(let y=40;y<1370;y+=32) for(let x=60;x<930;x+=18)
  for(let row=0;row<14;row++) mask.fill(1,(y+row)*width+x,(y+row)*width+x+11);
const blocks=Array.from({length:20},()=>({text:'x'.repeat(90)}));
const times=[];
for(let i=0;i<6;i++) {
  const start=performance.now();
  const regions=core.locateLayout(blocks,{mask,width,height});
  times.push(Number((performance.now()-start).toFixed(2)));
  if(!regions || regions.length!==blocks.length) throw new Error('invalid benchmark result');
}
console.log(JSON.stringify({width,height,blocks:blocks.length,coldMs:times[0],timesMs:times,maxMs:Math.max(...times)}));
"""
        out = subprocess.run(['node', '-e', script], capture_output=True, cwd=APP)
        print(out.stdout.decode('utf-8').strip())
        if out.returncode:
            print(out.stderr.decode('utf-8', 'replace'))
        return out.returncode
    total = hits = 0
    required_miss = []
    for fx in sorted(glob.glob(os.path.join(HERE, 'fixtures', '*.json'))):
        spec = json.load(open(fx, encoding='utf-8'))
        im, w, h, mask = mask_of(os.path.join(HERE, 'fixtures', spec['image']))
        payload = json.dumps({'fn': args.fn, 'text': spec['text'], 'width': w, 'height': h, 'mask': mask})
        command = ['node', os.path.join(HERE, 'run.cjs')]
        if args.timing:
            script = """
const core=require('./web/core.js'), fn=core[%s];
core[%s]=function(...args) {
  const start=performance.now(), result=fn(...args);
  console.error((performance.now()-start).toFixed(2));
  return result;
};
require('./qa/locate/run.cjs');
""" % (json.dumps(args.fn), json.dumps(args.fn))
            command = ['node', '-e', script]
        out = subprocess.run(command, input=payload.encode('utf-8'),
                             capture_output=True, cwd=APP)
        if out.returncode:
            print(fx, out.stderr.decode('utf-8', 'replace'))
            sys.exit(1)
        res = json.loads(out.stdout.decode('utf-8'))
        name = os.path.basename(fx)[:-5]
        line = []
        draw = ImageDraw.Draw(im) if args.draw else None
        for i, exp in enumerate(spec['expected']):
            reg = res['regions'][i] if i < len(res['regions']) else None
            box = [reg.get('left', 0), reg['top'], reg.get('right', 1), reg['bottom']] if reg else [0, 0, 0, 0]
            score = iou(box, exp)
            ok = score >= .4
            total += 1
            hits += ok
            if not ok and i not in spec.get('optional', []):
                required_miss.append('%s#%d' % (name, i))
            line.append('%d:%s%.2f' % (i, 'Y' if ok else 'n', score))
            if draw:
                W, H = im.size
                draw.rectangle([exp[0] * W, exp[1] * H, exp[2] * W, exp[3] * H], outline='green', width=3)
                if reg:
                    draw.rectangle([box[0] * W, box[1] * H, box[2] * W, box[3] * H],
                                   outline='blue' if ok else 'red', width=3)
                    draw.text((box[0] * W + 4, box[1] * H + 2), str(i), fill='blue' if ok else 'red')
        print(name, ' '.join(line))
        if args.timing:
            print('%s %d×%d algorithm_ms=%s' % (name, w, h, out.stderr.decode('utf-8').strip()))
        if draw:
            os.makedirs(os.path.join(HERE, 'out'), exist_ok=True)
            im.save(os.path.join(HERE, 'out', '%s-%s.png' % (name, args.fn)))
    print('命中 %d/%d = %.0f%%；必须命中但未命中：%s' % (hits, total, hits * 100 / total,
                                                ', '.join(required_miss) or '无'))


if __name__ == '__main__':
    sys.exit(main())
