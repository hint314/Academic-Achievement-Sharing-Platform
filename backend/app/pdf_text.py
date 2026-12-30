"""在限时子进程内提取 PDF 文字，不执行文档中的动作。"""
import io
import json
import sys


def extract(data):
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted or not 1 <= len(reader.pages) <= 80:
        raise ValueError()
    pages = []
    size = 0
    for page in reader.pages:
        text = page.extract_text() or ''
        size += len(text)
        if size > 600000:
            raise ValueError()
        pages.append(text)
    return pages


if __name__ == '__main__':
    if sys.platform.startswith('linux'):
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (512 * 1024**2,) * 2)
        resource.setrlimit(resource.RLIMIT_CPU, (12, 12))
    sys.stdout.buffer.write(json.dumps(extract(sys.stdin.buffer.read())).encode())
