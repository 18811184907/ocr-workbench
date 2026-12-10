"""OCR parameter benchmark; dry-run never loads profiles or calls a transport."""
from __future__ import annotations

import argparse
import base64
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
import difflib
import importlib
import io
import itertools
import json
import math
from pathlib import Path
import re
import sqlite3
import statistics
import sys
import threading
import time
from types import SimpleNamespace
from typing import Callable
import uuid

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_INPUT = Path('e:/大模型/OCR/测试文件')
EXTENSIONS = {'.png', '.jpg', '.jpeg', '.pdf'}


def parse_reference(text: str) -> dict[str, list[str]]:
    """Resolve aliases and ordered per-page references; reject ambiguity and cycles."""
    sections = re.split(r'^##\s+(.+?)\s*$', text, flags=re.MULTILINE)
    raw = {}
    for name, body in zip(sections[1::2], sections[2::2]):
        blocks = re.findall(r'^```text[^\S\n]*\n(.*?)^```\s*$', body,
                            flags=re.MULTILINE | re.DOTALL)
        if not blocks or name in raw:
            raise ValueError('原文分节缺少 text 代码块或名称重复')
        raw[name] = '\n'.join(blocks).strip()
    if not raw:
        raise ValueError('原文对照没有有效分节')
    resolved = {}

    def lookup(token: str, visiting: set[str]) -> list[str]:
        matches = [name for name in raw if name == token or name.startswith(token + '-')
                   or Path(name).stem == token]
        if len(matches) != 1:
            raise ValueError('原文引用不存在或不唯一')
        return resolve(matches[0], visiting)

    def resolve(name: str, visiting: set[str]) -> list[str]:
        if name in visiting:
            raise ValueError('原文引用存在循环')
        if name in resolved:
            return resolved[name]
        body = raw[name]
        visiting = visiting | {name}
        alias = re.fullmatch(r'同\s+(\S+)', body)
        pattern = r'第\s*(\d+)\s*页同\s*([^\s，,；;。]+)'
        if alias:
            pages = lookup(alias[1], visiting).copy()
        elif re.match(r'第\s*\d+\s*页同', body):
            entries = re.findall(pattern, body)
            remainder = re.sub(pattern, '', body)
            if re.sub(r'[\s，,；;。]', '', remainder):
                raise ValueError('逐页原文引用格式无效')
            pages = []
            for number, target in entries:
                source = lookup(target, visiting)
                if int(number) != len(pages) + 1 or len(source) != 1:
                    raise ValueError('逐页引用须连续且指向单页原文')
                pages.append(source[0])
        else:
            pages = [body]
        resolved[name] = pages
        return pages

    for name in raw:
        resolve(name, set())
    return resolved


def normalize(text: str) -> str:
    lines = [line for line in text.splitlines()
             if not re.fullmatch(r'[\s|:\-]+', line) or '-' not in line]
    return re.sub(r'\s+', '', '\n'.join(lines).replace('|', ''))


def accuracy(reference: str, recognized: str) -> dict:
    expected, actual = normalize(reference), normalize(recognized)
    matcher = difflib.SequenceMatcher(None, expected, actual, autojunk=False)
    matched = sum(block.size for block in matcher.get_matching_blocks())
    return dict(ratio=matcher.ratio(), omission_rate=(len(expected) - matched) / len(expected)
                if expected else 0.0, reference_chars=len(expected), matched_chars=matched)


@dataclass(frozen=True)
class Page:
    filename: str
    page: int
    pages: int
    width: int
    height: int
    mime: str
    data: bytes


def encode_image(image: Image.Image, png: bool) -> tuple[bytes, str]:
    output = io.BytesIO()
    image.save(output, format='PNG' if png else 'JPEG', quality=92)
    return output.getvalue(), 'image/png' if png else 'image/jpeg'


def preprocess(path: Path, long_edge: int, pdf_long_edge: int | None = None) -> list[Page]:
    """Mirror dimensions, EXIF orientation, white canvas and initial 0.92 encoding."""
    if long_edge <= 0 or (pdf_long_edge is not None and pdf_long_edge <= 0):
        raise ValueError('长边必须大于零')
    path = Path(path)
    pages = []
    if path.suffix.lower() == '.pdf':
        import fitz
        with fitz.open(path) as document:
            if document.needs_pass:
                raise ValueError('PDF 已加密')
            for index, source in enumerate(document):
                scale = (pdf_long_edge or long_edge) / max(source.rect.width, source.rect.height)
                pix = source.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False,
                                        colorspace=fitz.csRGB)
                with Image.frombytes('RGB', (pix.width, pix.height), pix.samples) as image:
                    data, mime = encode_image(image, False)
                    pages.append(Page(path.name, index + 1, len(document), image.width,
                                      image.height, mime, data))
    else:
        with Image.open(path) as source:
            png = source.format == 'PNG'
            oriented = ImageOps.exif_transpose(source)
            ratio = min(1.0, long_edge / max(oriented.size))
            size = tuple(max(1, math.floor(value * ratio + .5)) for value in oriented.size)
            with oriented.convert('RGBA') as rgba, Image.new('RGB', size, 'white') as canvas:
                with rgba.resize(size, Image.Resampling.LANCZOS) as resized:
                    canvas.paste(resized, mask=resized.getchannel('A'))
                data, mime = encode_image(canvas, png and ratio == 1.0)
                pages.append(Page(path.name, 1, 1, *size, mime, data))
            oriented.close()
    return pages


def load_profile(path: Path, profile_id: int) -> SimpleNamespace:
    # Do not import the application DB layer or open the demo DB for writing.
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute('SELECT * FROM model_profiles WHERE id = ?', (profile_id,)).fetchone()
    if row is None:
        raise ValueError('模型配置不存在')
    profile = dict(row)
    sys.path.insert(0, str(ROOT / 'server'))
    from model_profiles import endpoint
    protocol = profile.get('protocol', 'openai')
    headers = json.loads(profile['extra_headers_json'])
    body = json.loads(profile['extra_body_json'])
    if not isinstance(headers, dict) or not isinstance(body, dict):
        raise ValueError('模型扩展配置须为 JSON 对象')
    return SimpleNamespace(api_url=endpoint(protocol, profile['base_url']), protocol=protocol,
                           model=profile['model'], api_key=profile['api_key'],
                           prompt=profile['prompt'], max_tokens=profile['max_tokens'],
                           temperature=profile['temperature'], extra_headers=headers,
                           extra_body=body, upstream_retries=0, timeout_seconds=120)


def load_tidy() -> tuple[Callable, bool]:
    sys.path.insert(0, str(ROOT / 'server'))
    if not (ROOT / 'server' / 'tidy.py').exists():
        return lambda text: text, False
    return importlib.import_module('tidy').tidy, True


class CallBudget:
    def __init__(self, limit: int):
        self.limit = limit
        self.used = 0
        self.reached = False
        self.lock = threading.Lock()

    def take(self) -> bool:
        with self.lock:
            if self.used >= self.limit:
                self.reached = True
                return False
            self.used += 1
            return True


def run_page(page: Page, reference: str, config: SimpleNamespace, recognize_fn: Callable,
             tidy_fn: Callable, budget: CallBudget, sleep_fn: Callable) -> dict:
    result = dict(filename=page.filename, page=page.page, pages=page.pages,
                  width=page.width, height=page.height, image_bytes=len(page.data), mime=page.mime,
                  status='failed', attempts=0, retries=0, http_429=0, completion_tokens=None,
                  finish_reason=None, error=None)
    started = time.perf_counter()
    recognized = ''
    for attempt in range(4):  # First attempt plus at most three 429 retries.
        if not budget.take():
            result['status'] = 'failed' if result['attempts'] else 'limit_skipped'
            result['error'] = 'CALL_LIMIT'
            break
        if attempt:
            sleep_fn(2 ** (attempt - 1))
        result['attempts'] += 1
        result['retries'] = max(0, result['attempts'] - 1)
        data = dict(filename=page.filename, page=page.page, pages=page.pages,
                    request_id=uuid.uuid4().hex,
                    image='data:' + page.mime + ';base64,' + base64.b64encode(page.data).decode('ascii'))
        try:
            text, finish, usage = recognize_fn(data, len(page.data), config)
            recognized = tidy_fn(text)
            result.update(status='ok', finish_reason=finish,
                          completion_tokens=usage.get('completion_tokens') if isinstance(usage, dict) else None)
            break
        except Exception as exc:
            # External transport boundary: never serialize exceptions, URLs, headers or bodies.
            status = getattr(exc, 'http_status', None)
            if status is None:
                status = getattr(exc, 'code', None)
            if status == 429:
                result['http_429'] += 1
                result['error'] = 'HTTP_429'
                if attempt < 3:
                    continue
            else:
                result['error'] = 'RECOGNIZE_FAILED'
            break
    if result['status'] == 'ok':
        result['error'] = None
    result['elapsed_seconds'] = time.perf_counter() - started
    result.update(accuracy(reference, recognized))
    return result


def summarize(rows: list[dict], wall: float, expected_pages: int) -> dict:
    attempted = [row for row in rows if row['attempts']]
    durations = sorted(row['elapsed_seconds'] for row in attempted)
    chars = sum(row['reference_chars'] for row in rows)
    matched = sum(row['matched_chars'] for row in rows)
    return dict(wall_seconds=wall, mean_seconds=statistics.mean(durations) if durations else None,
                p90_seconds=durations[math.ceil(.9 * len(durations)) - 1] if durations else None,
                http_429=sum(row['http_429'] for row in rows),
                failures=sum(row['status'] == 'failed' for row in rows),
                skipped=sum(row['status'] == 'limit_skipped' for row in rows),
                retries=sum(row['retries'] for row in rows),
                completion_tokens=sum(row['completion_tokens'] or 0 for row in rows),
                token_usage_missing=sum(row['status'] == 'ok' and row['completion_tokens'] is None for row in rows),
                finish_reasons=dict(Counter(row['finish_reason'] for row in rows if row['status'] == 'ok')),
                ratio=statistics.mean(row['ratio'] for row in rows) if rows else None,
                omission_rate=(chars - matched) / chars if chars else 0.0,
                complete=len(attempted) == expected_pages and all(row['status'] == 'ok' for row in rows))


def redact(value, secrets: list[str]):
    if isinstance(value, str):
        for secret in secrets:
            if secret:
                value = value.replace(secret, '[REDACTED]')
        return value
    if isinstance(value, dict):
        return {redact(key, secrets): redact(item, secrets) for key, item in value.items()}
    if isinstance(value, list):
        return [redact(item, secrets) for item in value]
    return value


def write_report(report: dict, output: Path, secrets: list[str]) -> None:
    report = redact(report, secrets)
    output.mkdir(parents=True, exist_ok=True)
    stem = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    (output / (stem + '.json')).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    eligible = [combo['summary']['ratio'] for combo in report['combinations'] if combo['summary']['complete']]
    best = max(eligible) if eligible else None
    lines = ['# 识别速度与准确率实测', '',
             f"调用 {report['calls_used']}/{report['limit_calls']}；因调用上限停止：{report['limit_reached']}。",
             f"后处理：{'已应用 tidy' if report['tidy_applied'] else 'tidy 模块不存在，已跳过'}。", '',
             '墙钟时间从提交预处理后的页面到全部任务结束，包含线程排队、429 退避；不含预处理和组合间暂停。',
             '单页时间从线程开始处理到结束，包含重试；P90 使用最近秩。准确率为各页相似度平均值，失败与跳过按空文本评分；漏字率按原文字符数加权。',
             '最佳准确率仅比较全部页面成功的组合；不完整组合须重跑。Pillow/PyMuPDF 与浏览器的插值、字体及 JPEG 编码可能有差异；固定质量 0.92，不模拟字节超限后的二次压缩。', '',
             '| 并发 | 图片长边 | PDF长边 | 总秒数 | 平均秒数 | P90秒数 | 429 | 重试 | 失败 | 跳过 | 输出token | 结束原因 | 准确率 | 漏字率 | 标记 |',
             '|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|']
    for combo in sorted(report['combinations'], key=lambda c: c['summary']['wall_seconds']):
        summary = combo['summary']
        mark = '不完整' if not summary['complete'] else ''
        if best is not None and best - summary['ratio'] >= .02 - 1e-12:
            mark += ' 准确率低于最佳至少2个百分点'
        values = [combo['concurrency'], combo['long_edge'], combo['pdf_long_edge'],
                  summary['wall_seconds'], summary['mean_seconds'], summary['p90_seconds'],
                  summary['http_429'], summary['retries'], summary['failures'], summary['skipped'],
                  summary['completion_tokens'], json.dumps(summary['finish_reasons'], ensure_ascii=False),
                  f"{summary['ratio']:.2%}", f"{summary['omission_rate']:.2%}", mark]
        lines.append('| ' + ' | '.join(f'{v:.3f}' if isinstance(v, float) else str(v).replace('|', '\\|').replace('\n', ' ') for v in values) + ' |')
    (output / (stem + '.md')).write_text('\n'.join(lines) + '\n', encoding='utf-8')


def positive_list(value: str) -> list[int]:
    try:
        values = [int(part.strip()) for part in value.split(',')]
        if not values or any(item <= 0 for item in values):
            raise ValueError
        return list(dict.fromkeys(values))
    except ValueError as exc:
        raise argparse.ArgumentTypeError('请输入以逗号分隔的正整数') from exc


def main(argv: list[str] | None = None, recognize_fn: Callable | None = None,
         sleep_fn: Callable | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input-dir', type=Path, default=DEFAULT_INPUT)
    parser.add_argument('--reference', type=Path)
    parser.add_argument('--profile-db', type=Path)
    parser.add_argument('--profile-id', type=int)
    parser.add_argument('--concurrency', type=positive_list, default=positive_list('2,4,6'))
    parser.add_argument('--long-edge', type=positive_list, default=positive_list('2560,2000,1600'))
    parser.add_argument('--pdf-long-edge', type=int)
    parser.add_argument('--pause', type=float, default=20)
    parser.add_argument('--files', nargs='+', help='完整文件名，可用空格或逗号分隔')
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--limit-calls', type=int, default=120)
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'qa' / 'bench' / 'results')
    args = parser.parse_args(argv)
    if (not math.isfinite(args.pause) or args.pause < 0 or args.limit_calls < 0
            or (args.pdf_long_edge is not None and args.pdf_long_edge <= 0)):
        parser.error('暂停须为非负数，调用上限须为非负整数，PDF 长边须为正整数')
    sleep_fn = sleep_fn or time.sleep
    files = sorted(path for path in args.input_dir.iterdir() if path.suffix.lower() in EXTENSIONS and path.is_file())
    if args.files:
        selected = {name for part in args.files for name in part.split(',')}
        if selected - {path.name for path in files}:
            raise ValueError('指定文件不存在或格式不支持')
        files = [path for path in files if path.name in selected]
    if not files:
        raise ValueError('没有测试文件')
    if args.dry_run:
        for edge in args.long_edge:
            for path in files:
                for page in preprocess(path, edge, args.pdf_long_edge):
                    print(f'{path.name} page={page.page}/{page.pages} long_edge={edge} '
                          f'{page.width}x{page.height} {page.mime} bytes={len(page.data)}')
        return 0
    if args.profile_db is None or args.profile_id is None:
        parser.error('实测须同时提供 --profile-db 与 --profile-id')
    references = parse_reference((args.reference or args.input_dir / '00-原文对照.md').read_text(encoding='utf-8-sig'))
    config = load_profile(args.profile_db, args.profile_id)
    tidy_fn, tidy_applied = load_tidy()
    if recognize_fn is None:
        from ocr_client import recognize
        recognize_fn = recognize
    # Validate every page before the first upstream call.
    prepared = {}
    for edge in args.long_edge:
        pages = [page for path in files for page in preprocess(path, edge, args.pdf_long_edge)]
        for page in pages:
            if page.filename not in references or len(references[page.filename]) != page.pages:
                raise ValueError('原文对照未提供或页数不一致')
        prepared[edge] = pages
    budget = CallBudget(args.limit_calls)
    report = dict(tidy_applied=tidy_applied, limit_calls=args.limit_calls, calls_used=0,
                  profile_id=args.profile_id, created_at=datetime.now().astimezone().isoformat(),
                  limit_reached=False, combinations=[])
    for index, (concurrency, edge) in enumerate(itertools.product(args.concurrency, args.long_edge)):
        if index and budget.used >= budget.limit:
            budget.reached = True
            break
        if index:
            sleep_fn(args.pause)
        pages = prepared[edge]
        started = time.perf_counter()
        with ThreadPoolExecutor(max_workers=concurrency) as executor:
            rows = list(executor.map(lambda page: run_page(page, references[page.filename][page.page - 1],
                        config, recognize_fn, tidy_fn, budget, sleep_fn), pages))
        wall = time.perf_counter() - started
        report['combinations'].append(dict(concurrency=concurrency, long_edge=edge,
                                           pdf_long_edge=args.pdf_long_edge or edge, pages=rows,
                                           summary=summarize(rows, wall, len(pages))))
    report.update(calls_used=budget.used, limit_reached=budget.reached)
    write_report(report, args.output_dir, [config.api_key])
    print(f"已生成报告：组合数={len(report['combinations'])}，调用数={budget.used}，达到调用上限={budget.reached}")
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception:
        # Never expose credentials from malformed profiles or model output in tracebacks.
        print('实测未完成：请检查输入、原文对照、依赖及模型配置。错误详情已抑制以保护凭据。', file=sys.stderr)
        raise SystemExit(1)
