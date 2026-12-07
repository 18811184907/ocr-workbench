"""九类材料的模型效果对比：生成虚构样本，按生产同一调用与整理流程识别，评分并给出每类最优模型。

用法（在仓库根目录）：
    python qa/models/compare.py --config <演示配置 config.json> [--models 0,1,2,3,4] [--concurrency 2]
    python qa/models/compare.py --only-samples          # 只生成样本

- 读取演示库的模型配置：先把 ocr.db 复制到临时目录再打开，不改动演示库。
- 输出在 qa/models/out/（不入库）：samples/ 样本与 truth.json，outputs/ 各模型原文，results.json，report.md。
- 评分：文字准确率 = 1 − 编辑距离 / 标准答案字数（去掉空白、表格与 Markdown 记号，全半角统一）；
  关键字段命中率 = 关键字段原样出现的比例；表格页另记是否输出了表格结构。
- 不保存、不打印密钥；模型调用失败按空文本评分并记错误码。
"""
from __future__ import annotations

import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile
import time
import unicodedata

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import samples  # noqa: E402

OUT = Path(__file__).resolve().parent / 'out'
MIME = {'.png': 'image/png', '.jpg': 'image/jpeg'}


def normalize(text: str) -> str:
    text = re.sub(r'<[^>]+>', ' ', text or '')
    text = unicodedata.normalize('NFKC', text)
    text = re.sub(r'(?m)^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$', '', text)
    text = re.sub(r'[|#*$`\\]', '', text)
    return re.sub(r'\s+', '', text)


def distance(a: str, b: str) -> int:
    if len(a) < len(b):
        a, b = b, a
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


def has_table(text: str) -> bool:
    return '<table' in text.lower() or bool(re.search(r'(?m)^\s*\|.*\|\s*$\n^\s*\|?\s*:?-{3,}', text))


def score(output: str, item: dict) -> dict:
    out, truth = normalize(output), normalize(item['truth'])
    for label in item.get('ignore', []):
        label = normalize(label)
        # 印章文字可能与落款相同：只去掉比标准答案多出的次数。
        out = out.replace(label, '', max(0, out.count(label) - truth.count(label)))
    accuracy = max(0.0, 1 - distance(out, truth) / max(1, len(truth)))
    hits = [normalize(k) in out for k in item['key']]
    return dict(accuracy=round(accuracy, 4), key_hit=round(sum(hits) / len(hits), 4),
                missed=[k for k, hit in zip(item['key'], hits) if not hit],
                table=has_table(output) if item['table'] else None)


def open_settings(config_path: Path):
    from server.config import load_config
    from server.db import Database
    from server.runtime_settings import RuntimeSettings
    config = load_config(str(config_path))
    temp = Path(tempfile.mkdtemp(prefix='ocr-compare-'))
    source = Path(config.data_dir)
    for suffix in ('', '-wal', '-shm'):
        if (source / ('ocr.db' + suffix)).exists():
            shutil.copy2(source / ('ocr.db' + suffix), temp / ('ocr.db' + suffix))
    db = Database(str(temp))
    return RuntimeSettings(db, config), temp


def run_one(config, item: dict, folder: Path) -> dict:
    from server.grounding import render
    from server.ocr_client import ServiceError, recognize
    from server.tidy import tidy
    raw = (folder / item['file']).read_bytes()
    data = dict(image='data:{};base64,{}'.format(MIME[Path(item['file']).suffix], base64.b64encode(raw).decode()),
                filename=item['file'], page=1, pages=1, request_id='compare-' + item['file'])
    started = time.monotonic()
    try:
        text, finish, _ = recognize(data, len(raw), config, False)
        text, regions = render(text)
        if regions is None:
            text = tidy(text)
        error = None
    except ServiceError as exc:
        text, finish, regions, error = '', None, None, exc.code
    return dict(text=text, finish=finish, error=error, regions=len(regions or []),
                seconds=round(time.monotonic() - started, 2))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', type=Path)
    parser.add_argument('--models', default='0,1,2,3,4')
    parser.add_argument('--concurrency', type=int, default=2)
    parser.add_argument('--only-samples', action='store_true')
    parser.add_argument('--pause', type=float, default=0, help='同一模型两次调用之间的间隔秒数（限流模型用）')
    parser.add_argument('--rescore', action='store_true', help='不调用模型，按已保存的输出重新评分')
    args = parser.parse_args()
    folder = OUT / 'samples'
    items = samples.generate(folder)
    (folder / 'truth.json').write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding='utf-8')
    print('样本 {} 张：{}'.format(len(items), folder))
    if args.only_samples:
        return
    if args.rescore:
        results = json.loads((OUT / 'results.json').read_text(encoding='utf-8'))
        by_file = {i['file']: i for i in items}
        for row in results:
            text = (OUT / 'outputs' / str(row['model_id']) / (row['file'] + '.txt')).read_text(encoding='utf-8')
            row.update(score(text, by_file[row['file']]))
        save(results, items, sorted(set((r['model_id'], r['model'], None) for r in results)))
        return
    from server.model_profiles import ModelProfiles
    settings, temp = open_settings(args.config)
    try:
        models = []
        for model_id in [int(x) for x in args.models.split(',')]:
            profile = ModelProfiles(settings).get(model_id)
            config = settings.snapshot(profile)
            config.mock = False
            name = profile['name'] + ('' if model_id else ' · ' + str(config.model))
            models.append((model_id, name, config))
        results = []

        def task(model, item):
            model_id, name, config = model
            if args.pause:
                time.sleep(args.pause)
            result = run_one(config, item, folder)
            target = OUT / 'outputs' / str(model_id)
            target.mkdir(parents=True, exist_ok=True)
            (target / (item['file'] + '.txt')).write_text(result['text'], encoding='utf-8')
            row = dict(model_id=model_id, model=name, file=item['file'], code=item['code'],
                       category=item['category'], variant=item['variant'], seconds=result['seconds'],
                       finish=result['finish'], error=result['error'], regions=result['regions'],
                       **score(result['text'], item))
            print('{:<28} {:<34} 准确率 {:6.1%} 关键 {:4.0%} {:5.1f}s {}'.format(
                name[:28], item['file'], row['accuracy'], row['key_hit'], row['seconds'], row['error'] or ''))
            return row

        def per_model(model):
            with ThreadPoolExecutor(args.concurrency) as pool:
                return list(pool.map(lambda item: task(model, item), items))

        with ThreadPoolExecutor(len(models)) as pool:
            for rows in pool.map(per_model, models):
                results.extend(rows)
    finally:
        settings.db.close()
        shutil.rmtree(temp, ignore_errors=True)
    # 只重跑部分模型时，保留其余模型的旧结果。
    previous = OUT / 'results.json'
    if previous.exists():
        ran = {m[0] for m in models}
        old = [r for r in json.loads(previous.read_text(encoding='utf-8')) if r['model_id'] not in ran]
        results = sorted(old + results, key=lambda r: (r['model_id'], r['file']))
    save(results, items, sorted(set((r['model_id'], r['model'], None) for r in results)))


def save(results, items, models) -> None:
    (OUT / 'results.json').write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding='utf-8')
    (OUT / 'report.md').write_text(report(results, items, models), encoding='utf-8')
    print('报告：', OUT / 'report.md')


def mean(values):
    values = list(values)
    return sum(values) / len(values) if values else 0.0


def report(results: list[dict], items: list[dict], models) -> str:
    codes = list(dict.fromkeys(i['code'] for i in items))
    names = {i['code']: i['category'] for i in items}
    lines = ['# 九类材料模型效果对比', '',
             '样本为脚本生成的虚构材料，每类清晰版与模拟扫描版各一张。准确率按编辑距离计，'
             '关键字段为金额、编号、日期、名称等必须正确的内容。', '',
             '## 总体', '', '| 模型 | 平均准确率 | 清晰版 | 扫描版 | 关键字段命中 | 表格结构 | 平均耗时 | 失败 |',
             '| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |']
    for model_id, name, _ in models:
        rows = [r for r in results if r['model_id'] == model_id]
        tables = [r['table'] for r in rows if r['table'] is not None]
        lines.append('| {} | {:.1%} | {:.1%} | {:.1%} | {:.1%} | {}/{} | {:.1f}s | {} |'.format(
            name, mean(r['accuracy'] for r in rows), mean(r['accuracy'] for r in rows if r['variant'] == 'clean'),
            mean(r['accuracy'] for r in rows if r['variant'] == 'scan'), mean(r['key_hit'] for r in rows),
            sum(tables), len(tables), mean(r['seconds'] for r in rows), sum(1 for r in rows if r['error'])))
    lines += ['', '## 分类别', '', '| 类别 | ' + ' | '.join(n for _, n, _ in models) + ' | 最优 |',
              '| --- | ' + ' | '.join('---:' for _ in models) + ' | --- |']
    best = {}
    for code in codes:
        cells, ranking = [], []
        for model_id, name, _ in models:
            rows = [r for r in results if r['model_id'] == model_id and r['code'] == code]
            acc, key, sec = mean(r['accuracy'] for r in rows), mean(r['key_hit'] for r in rows), mean(r['seconds'] for r in rows)
            cells.append('{:.1%} / {:.0%}'.format(acc, key))
            ranking.append((round(key * 0.5 + acc * 0.5, 4), -sec, name))
        ranking.sort(reverse=True)
        best[code] = ranking[0][2]
        lines.append('| {} | {} | {} |'.format(names[code], ' | '.join(cells), best[code]))
    lines += ['', '单元格为「准确率 / 关键字段命中率」。最优按两者各占一半的综合分排序，相同时取耗时短者。', '',
              '## 未命中的关键字段', '']
    for r in results:
        if r['missed'] or r['error']:
            lines.append('- {} · {}：{}{}'.format(r['model'], r['file'], '、'.join(r['missed']),
                                                 '（错误 {}）'.format(r['error']) if r['error'] else ''))
    return '\n'.join(lines) + '\n'


if __name__ == '__main__':
    main()
