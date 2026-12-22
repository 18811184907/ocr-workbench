"""契约修订 31：整页常规识别输出过长或循环时，在服务端按横向条带重识别并拼接。

做法参照主流文档解析服务“页内过长再切分”的思路，只依据通用信号，不针对某份材料：
- 切点：按每行墨迹量在等分目标 ±8% 页高内找离目标最近的空白带（墨迹不超过行宽 0.5%）；找不到空白时
  取墨迹最少的行，并让相邻条带上下各重叠 OVERLAP 页高。2026-12-17 实测（密集双栏资产负债表）：按浏览器
  “±15% 内最长空白带”规则会切到表格之外，中段条带占页高 60%，等于没切。
- 失败条带还包括“输出行数远少于墨迹估计的文字行数”（模型只读出印章等零星文字就停止）。
- 失败条带（撞长度上限、重复循环、连续空表格行循环、接近上限）对半再切，最多 depth 层，总调用数有上限。
- 拼接沿用 join_strips（同列数表格续接、重复表头去掉），再去掉切缝两侧完全相同的重叠行。
图像处理只经 pdf_render（唯一可导入 Pillow 的模块）完成。
"""
import copy
import math
import re
import time

from . import pdf_render
from .ocr_client import ServiceError
from .repeats import collapse_repeats
from .tidy import join_strips, tidy

TRIGGERS = ('length', 'length_repetition', 'repetition', 'near_limit')
MIN_SHARE = .2
WINDOW = .08
TEXT_INK = .03
TEXT_RUN = 5
SPARSE_RATIO = .25
SPARSE_MIN_LINES = 4
BLANK_RATIO = .005
OVERLAP = .015
BLANK_RUN = 8
MAX_CALLS = 8
SEAM_ROWS = 4
NEAR_LIMIT_RATIO = .85
SCALE = 1.5
WORD = re.compile(r'[0-9A-Za-z一-鿿]')
DIGIT = re.compile(r'\d')
SEPARATOR = re.compile(r'^\|?(\s*:?-{3,}:?\s*\|)+\s*:?-{3,}:?\s*\|?$|^\|?\s*:?-{3,}:?\s*\|?$')


# 条带从表格中间开始时没有表头，模型常把续表改写成普通文字行（2026-12-17 实测），拼接后难以对齐。
RULE = ('本图是整页的一个横向条带，可能从表格中间开始、没有表头，也可能在表格中间结束。'
        '属于表格的内容请继续用 Markdown 表格逐行输出，列数与原表一致，不要改写成普通文字；'
        '表格以外的标题、编制单位、日期、单位和注释照常输出。')


def band_config(config):
    """条带调用用的配置副本：提示词后追加 RULE。只认固定任务词（如“OCR:”）或无提示词的模型不追加。"""
    prompt = getattr(config, 'prompt', '') or ''
    model = (getattr(config, 'model', '') or '').lower()
    if not prompt.strip() or 'ocr' in model or re.fullmatch(r'\s*[\w -]+:\s*', prompt, re.ASCII | re.I):
        return config
    result = copy.copy(config)
    result.prompt = prompt + '\n' + RULE
    return result


def parts_for(finish):
    """接近上限说明只略超，切 2 段；撞上限或循环切 3 段。"""
    return 2 if finish == 'near_limit' else 3


def cut_points(rows, width, top, bottom, parts):
    """在 [top, bottom) 内选 parts-1 个切点，返回 [(y, 是否落在空白带)]；区域太小时返回 []。"""
    height = bottom - top
    minimum = int(math.ceil(height * MIN_SHARE))
    if parts < 2 or height <= 0 or minimum * parts > height:
        return []
    threshold = width * BLANK_RATIO
    points, previous = [], 0
    for part in range(1, parts):
        target = height * part / parts
        low = max(previous + minimum, int(math.ceil(target - height * WINDOW)))
        high = min(height - (parts - part) * minimum, int(math.floor(target + height * WINDOW)))
        best = least = low
        run, longest = -1, 0
        for y in range(low, high + 2):
            inside = y <= high
            if inside and rows[top + y] < rows[top + least]:
                least = y
            if inside and rows[top + y] <= threshold:
                if run < 0:
                    run = y
            elif run >= 0:
                length, middle = y - run, (run + y - 1) // 2
                distance = abs(middle - target)
                if length >= 2 and (not longest or distance < abs(best - target) or
                                    distance == abs(best - target) and length > longest):
                    longest, best = length, middle
                run = -1
        previous = best if longest else least
        points.append((top + previous, bool(longest)))
    return points


def plan(rows, width, top, bottom, parts, page_height):
    """返回条带 [(上, 下)]：空白处切的不重叠，否则上下各扩 OVERLAP 页高（不超出所在区域）。"""
    cuts = cut_points(rows, width, top, bottom, parts)
    if not cuts:
        return [(top, bottom)]
    pad = int(page_height * OVERLAP)
    edges = [(top, True)] + cuts + [(bottom, True)]
    return [(start if clean_start else max(top, start - pad), end if clean_end else min(bottom, end + pad))
            for (start, clean_start), (end, clean_end) in zip(edges, edges[1:])]


def _blank_row(line):
    stripped = line.strip()
    return stripped.startswith('|') and len(stripped) > 1 and not stripped.strip('| \t')


def blank_loop(text):
    """模型在空表格行上循环时 collapse_repeats 认不出（行里没有文字）。连续 BLANK_RUN 行以上的空行段删掉并报告。"""
    lines = (text or '').split('\n')
    keep, run, looped = [], [], False
    for line in lines + ['']:
        if _blank_row(line):
            run.append(line)
            continue
        if len(run) >= BLANK_RUN:
            looped = True
        else:
            keep.extend(run)
        run = []
        keep.append(line)
    return '\n'.join(keep[:-1]).strip('\n'), looped


def text_lines(rows, width, top, bottom):
    """按墨迹估计 [top, bottom) 内的文字行数：墨迹超过行宽 3% 且连续至少 TEXT_RUN 像素的段
    （表格竖线只占百分之一二，横线只有一两像素，都不计入）。"""
    count = run = 0
    for y in range(top, bottom + 1):
        if y < bottom and rows[y] > width * TEXT_INK:
            run += 1
            continue
        count += run >= TEXT_RUN
        run = 0
    return count


def assess(text, finish, usage, max_tokens, expected=0):
    """返回 (处理后文本, 是否成功, 原因)。expected 为墨迹估计的文字行数。"""
    text, looped = blank_loop(text)
    text, repeated = collapse_repeats(text)
    tokens = usage.get('completion_tokens') if isinstance(usage, dict) else None
    near = type(tokens) in (int, float) and max_tokens and tokens >= NEAR_LIMIT_RATIO * max_tokens
    if finish == 'length':
        reason = 'length'
    elif looped:
        reason = 'blank_loop'
    elif repeated:
        reason = 'repetition'
    elif near:
        reason = 'near_limit'
    elif expected >= SPARSE_MIN_LINES and content_lines(text) < expected * SPARSE_RATIO:
        reason = 'sparse'
    else:
        reason = 'ok'
    return text, reason == 'ok', reason


def _dedupe_seam(lines, seam):
    """去掉切缝后紧接着重复出现的 1–SEAM_ROWS 行（重叠区被两条带各识别一次）。"""
    after = seam
    while after < len(lines) and not lines[after].strip():
        after += 1
    for size in range(SEAM_ROWS, 0, -1):
        before, following = lines[seam - size:seam], lines[after:after + size]
        if (seam - size < 0 or before != following or not all(WORD.search(line) for line in before) or
                size == 1 and not DIGIT.search(before[0])):
            continue
        rest = lines[after + size:after + size + 1]
        if rest and SEPARATOR.match(rest[0].strip()):
            continue  # 重复的是新表的表头，删掉会破坏表格结构
        return lines[:after] + lines[after + size:]
    return lines


def _cells(line):
    return [cell.strip() for cell in line.strip().strip('|').split('|')]


def drop_empty_columns(text):
    """删去在整张表（含表头）每一行都为空的列：各条带对同一张表偶尔多出一列空列，列数不同就无法续接。"""
    lines, out, index = (text or '').split('\n'), [], 0
    while index < len(lines):
        if not lines[index].strip().startswith('|'):
            out.append(lines[index])
            index += 1
            continue
        end = index
        while end < len(lines) and lines[end].strip().startswith('|'):
            end += 1
        block = [_cells(line) for line in lines[index:end]]
        width = len(block[0])
        if width > 1 and all(len(row) == width for row in block):
            keep = [c for c in range(width) if any(row[c] and not SEPARATOR.match(row[c]) for row in block)]
            if keep and len(keep) < width:
                out.extend('| ' + ' | '.join(row[c] for c in keep) + ' |' for row in block)
                index = end
                continue
        out.extend(lines[index:end])
        index = end
    return '\n'.join(out)


def join(texts):
    joined = ''
    texts = [drop_empty_columns(text) for text in texts]
    for text in texts:
        if not (text or '').strip():
            continue
        if not joined:
            joined = join_strips([text])
            continue
        head = tidy(joined).splitlines()
        lines = join_strips([joined, text]).splitlines()
        if lines[:len(head)] == head:
            lines = _dedupe_seam(lines, len(head))
        joined = '\n'.join(lines)
    return joined


def run(raw, ink, finish, depth, call, mapper, max_tokens, max_calls=MAX_CALLS):
    """按条带识别整页。call(jpeg) -> (文本, 结束原因, 用量)；mapper(fn, items) 依次或并行执行。
    返回 dict(text, complete, calls, segments, attempts)。"""
    width, height, rows = ink
    segments = [dict(top=top, bottom=bottom, depth=0)
                for top, bottom in plan(rows, width, 0, height, parts_for(finish), height)]
    attempts, calls = [], 0

    def execute(segment):
        started = time.monotonic()
        entry = dict(top=segment['top'], bottom=segment['bottom'], depth=segment['depth'])
        image = pdf_render.strip_jpeg(raw, segment['top'], segment['bottom'], SCALE)
        if image is None:
            segment.update(text='', ok=False, reason='image')
        else:
            try:
                text, model_finish, usage = call(image)
                expected = text_lines(rows, width, segment['top'], segment['bottom'])
                text, ok, reason = assess(text, model_finish, usage, max_tokens, expected)
                entry['lines'] = [content_lines(text), expected]
                segment.update(text=text, ok=ok, reason=reason)
                tokens = usage.get('completion_tokens') if isinstance(usage, dict) else None
                if type(tokens) in (int, float):
                    entry['tokens'] = tokens
            except ServiceError as exc:
                segment.update(text='', ok=False, reason='error', code=exc.code)
        entry.update(reason=segment['reason'], ms=int((time.monotonic() - started) * 1000))
        if 'code' in segment:
            entry['code'] = segment['code']
        return entry

    while True:
        todo = [segment for segment in segments if 'ok' not in segment]
        if not todo:
            break
        todo = todo[:max(0, max_calls - calls)]
        if not todo:
            for segment in segments:
                if 'ok' not in segment:
                    segment.update(text='', ok=False, reason='skipped')
            break
        calls += len(todo)
        attempts.extend(mapper(execute, todo))
        regrouped = []
        for segment in segments:
            if ('ok' in segment and not segment['ok'] and segment['depth'] < depth and segment['reason'] not in ('error', 'image')):
                halves = plan(rows, width, segment['top'], segment['bottom'], 2, height)
                if len(halves) == 2:
                    regrouped.extend(dict(top=top, bottom=bottom, depth=segment['depth'] + 1)
                                     for top, bottom in halves)
                    continue
            regrouped.append(segment)
        segments = regrouped
    return dict(text=join([segment['text'] for segment in segments]),
                complete=all(segment['ok'] for segment in segments), calls=calls,
                segments=[dict(top=s['top'], bottom=s['bottom'], depth=s['depth'], reason=s['reason'])
                          for s in segments], attempts=attempts)


def content_lines(text):
    """有文字或数字的行数，用于比较条带结果与原结果谁更完整。"""
    return sum(1 for line in (text or '').splitlines() if WORD.search(line) and not _blank_row(line))
