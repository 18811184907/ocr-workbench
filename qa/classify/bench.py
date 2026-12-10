"""智能分类评测：用本地标注样本测每类准确率、混淆、耗时和 80% 阈值是否可靠。

用法（在 ocr-app 目录）：
    python qa/classify/bench.py --samples qa/classify/samples [--config config.json] [--threshold 80] [--out 报告.md]

样本目录：每个子目录名是一个类别名（须与「材料类别」中启用的名称一致），里面放该类材料的首页图片
（png、jpg、webp）。样本含真实材料时只留本地，qa/classify/samples/ 与 qa/classify/out/ 已在 .gitignore。

只读取数据库中的类别、模型配置和运行参数，不写数据库、不建材料；调用的是管理员配置的分类模型。
"""
import argparse
import base64
import math
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from server.classify import QUESTION, RETRY, mock_reply, parse, prompt  # noqa: E402
from server.config import load_config  # noqa: E402
from server.db import Database  # noqa: E402
from server.model_profiles import ModelProfiles  # noqa: E402
from server.ocr_client import ServiceError, recognize  # noqa: E402
from server.runtime_settings import RuntimeSettings  # noqa: E402

MIME = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.webp': 'image/webp'}


def load_samples(folder):
    samples = []
    for sub in sorted(p for p in Path(folder).iterdir() if p.is_dir()):
        for file in sorted(sub.iterdir()):
            if file.suffix.lower() in MIME:
                samples.append((sub.name, file))
    return samples


def classify_one(cfg, categories, file, threshold):
    """返回 (candidates, error)；与线上一致：非法回复带错误说明重试一次。"""
    names = [c['name'] for c in categories]
    raw = file.read_bytes()
    data = dict(image='data:{};base64,{}'.format(MIME[file.suffix.lower()], base64.b64encode(raw).decode('ascii')),
                filename=file.name, page=1, pages=1)
    if cfg.mock:
        data['classify_mock'] = mock_reply(file.name, names)
    cfg.prompt = prompt(categories, file.name, '', None, threshold)
    for attempt in range(2):
        try:
            text, _, _ = recognize(data, len(raw), cfg, cfg.mock)
            items, _ = parse(text, names)
            return items, None
        except ValueError as exc:
            if attempt:
                return [], str(exc)
            cfg.prompt += RETRY.format(exc)
        except ServiceError as exc:
            return [], exc.code
    return [], QUESTION


def summarize(results, threshold):
    """results: [{truth, candidates, ms, error}] → 指标字典（纯函数，便于单测）。"""
    limit = threshold / 100
    total = len(results)
    per = {}
    confusion = {}
    correct_p, wrong_p = [], []
    auto = auto_ok = asked = failed = 0
    for item in results:
        truth, cands = item['truth'], item['candidates']
        top = cands[0] if cands else None
        guess = top['category'] if top else '（失败）'
        ok = guess == truth
        stat = per.setdefault(truth, [0, 0])
        stat[0] += 1
        stat[1] += ok
        confusion[(truth, guess)] = confusion.get((truth, guess), 0) + 1
        if not top:
            failed += 1
            asked += 1
            continue
        (correct_p if ok else wrong_p).append(top['p'])
        if top['p'] >= limit:
            auto += 1
            auto_ok += ok
        else:
            asked += 1
    hits = sum(s[1] for s in per.values())
    times = [r['ms'] for r in results]
    mean = (lambda xs: math.fsum(xs) / len(xs) if xs else None)
    return dict(
        total=total, accuracy=hits / total if total else None,
        per_class={k: dict(n=v[0], correct=v[1], accuracy=v[1] / v[0]) for k, v in sorted(per.items())},
        confusion=confusion, auto=auto, auto_accuracy=auto_ok / auto if auto else None,
        ask_rate=asked / total if total else None, failed=failed,
        separation=(mean(correct_p) - mean(wrong_p)) if correct_p and wrong_p else None,
        mean_p_correct=mean(correct_p), mean_p_wrong=mean(wrong_p),
        mean_ms=mean(times), threshold=threshold)


def verdict(m):
    """按方案第六节的门槛给结论。"""
    notes = []
    small = [k for k, v in m['per_class'].items() if v['n'] < 10]
    if small:
        notes.append('样本不足 10 份的类别：' + '、'.join(small) + '，结论仅供参考')
    if m['auto_accuracy'] is not None and m['auto_accuracy'] < 0.95:
        notes.append('概率达到阈值的材料准确率 {:.0%}，低于 95%：模型分数偏高，应调高阈值或换更强的分类模型'
                     .format(m['auto_accuracy']))
    if m['ask_rate'] is not None and m['ask_rate'] > 0.3:
        notes.append('需要向经办人提问的占 {:.0%}，超过三成：先改写类别说明'.format(m['ask_rate']))
    if m['separation'] is not None and m['separation'] < 0.15:
        notes.append('答对与答错的平均概率只差 {:.2f}，分数区分度不足'.format(m['separation']))
    return notes or ['各项达到方案门槛，可按当前阈值自动路由']


def pct(x):
    return '—' if x is None else '{:.1%}'.format(x)


def report(m, model_label):
    lines = ['# 智能分类评测报告', '',
             '分类模型：{}；阈值：{}%；样本 {} 份；平均耗时 {} 毫秒'.format(
                 model_label, m['threshold'], m['total'], '—' if m['mean_ms'] is None else round(m['mean_ms'])), '',
             '## 结论', ''] + ['- ' + n for n in verdict(m)] + [
             '', '## 总体', '', '| 指标 | 数值 |', '|---|---|',
             '| 总准确率（第一名即正确） | {} |'.format(pct(m['accuracy'])),
             '| 自动路由份数（概率达到阈值） | {} |'.format(m['auto']),
             '| 自动路由的准确率 | {} |'.format(pct(m['auto_accuracy'])),
             '| 需要提问的比例 | {} |'.format(pct(m['ask_rate'])),
             '| 分类失败份数 | {} |'.format(m['failed']),
             '| 答对时平均概率 | {} |'.format(pct(m['mean_p_correct'])),
             '| 答错时平均概率 | {} |'.format(pct(m['mean_p_wrong'])),
             '| 区分度（二者之差） | {} |'.format('—' if m['separation'] is None else '{:.2f}'.format(m['separation'])),
             '', '## 每类准确率', '', '| 类别 | 样本 | 正确 | 准确率 |', '|---|---|---|---|']
    lines += ['| {} | {} | {} | {} |'.format(k, v['n'], v['correct'], pct(v['accuracy'])) for k, v in m['per_class'].items()]
    lines += ['', '## 混淆（真实 → 判断）', '', '| 真实类别 | 判断为 | 份数 |', '|---|---|---|']
    lines += ['| {} | {} | {} |'.format(t, g, n) for (t, g), n in sorted(m['confusion'].items()) if t != g] or ['| — | — | 0 |']
    return '\n'.join(lines) + '\n'


def main(argv=None):
    parser = argparse.ArgumentParser(description='智能分类评测')
    parser.add_argument('--samples', required=True)
    parser.add_argument('--config')
    parser.add_argument('--threshold', type=int)
    parser.add_argument('--out')
    args = parser.parse_args(argv)
    base = load_config(args.config)
    db = Database.from_config(base)
    try:
        settings = RuntimeSettings(db, base)
        categories = db.query('SELECT name,description FROM categories WHERE enabled=1 ORDER BY sort,id')
        if not categories:
            raise SystemExit('没有启用的类别，请先在「设置 → 材料类别」中添加')
        cfg = settings.snapshot()
        if cfg.classify_model_id != -1:
            cfg = settings.snapshot(profile=ModelProfiles(settings).get(cfg.classify_model_id))
        threshold = args.threshold or cfg.classify_threshold
        cfg.temperature, cfg.max_tokens, cfg.timeout_seconds, cfg.upstream_retries = 0, 1024, cfg.classify_timeout, 0
        names = {c['name'] for c in categories}
        samples = load_samples(args.samples)
        unknown = sorted({truth for truth, _ in samples} - names)
        if unknown:
            raise SystemExit('样本目录名不在启用类别中：' + '、'.join(unknown))
        results = []
        for index, (truth, file) in enumerate(samples, 1):
            started = time.monotonic()
            candidates, error = classify_one(cfg, categories, file, threshold)
            results.append(dict(truth=truth, candidates=candidates, error=error,
                                ms=(time.monotonic() - started) * 1000))
            top = candidates[0]['category'] if candidates else '失败'
            print('[{}/{}] {} → {}'.format(index, len(samples), file.name, top), flush=True)
        text = report(summarize(results, threshold), cfg.model_label)
        if args.out:
            Path(args.out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.out).write_text(text, encoding='utf-8')
        sys.stdout.write(text)
    finally:
        db.close()
    return 0


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
