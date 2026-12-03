"""用标准库提交单页图片、等待识别结束并打印任务结果。"""
import argparse
import json
from pathlib import Path
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        # 接口直接返回 JSON。禁止携带密钥跟随跳转。
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', required=True)
    parser.add_argument('--key', required=True)
    parser.add_argument('--image', required=True, type=Path)
    parser.add_argument('--category')
    parser.add_argument('--external-id', help='重试提交时使用相同的业务流水号')
    parser.add_argument('--wait', type=int, choices=range(31), default=30, metavar='0..30')
    args = parser.parse_args()
    types = {'.jpeg': 'image/jpeg', '.jpg': 'image/jpeg', '.webp': 'image/webp', '.png': 'image/png',
             '.pdf': 'application/pdf'}
    mime = types.get(args.image.suffix.lower())
    if not mime:
        parser.error('文件扩展名须为 jpg、jpeg、png、webp 或 pdf')
    base = args.base.rstrip('/') + '/api/v1/jobs'
    opener = build_opener(NoRedirect())

    def call(url, data=None):
        headers = {'Authorization': 'Bearer ' + args.key}
        if data is not None:
            headers['Content-Type'] = mime
        with opener.open(Request(url, data=data, headers=headers), timeout=args.wait + 30) as response:
            return json.load(response)['job']

    query = {'name': args.image.name}
    if args.category:
        query['category'] = args.category
    if args.external_id:
        query['external_id'] = args.external_id
    try:
        job = call(base + '?' + urlencode(query), args.image.read_bytes())
        print('任务号 {}'.format(job['id']), file=sys.stderr)
        while job['status'] in ('splitting', 'queued', 'classifying', 'running'):
            if args.wait == 0:
                time.sleep(1)
            job = call('{}/{}?wait={}'.format(base, job['id'], args.wait))
        print(json.dumps(job, ensure_ascii=False, indent=2))
        return 0 if job['status'] == 'done' else 1
    except HTTPError as exc:
        print('HTTP {} {}'.format(exc.code, exc.read().decode('utf-8', 'replace')), file=sys.stderr)
        if exc.headers.get('Retry-After'):
            print('可在 {} 秒后重试'.format(exc.headers['Retry-After']), file=sys.stderr)
    except (URLError, OSError, ValueError, KeyError) as exc:
        print('调用失败 {}'.format(exc), file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
