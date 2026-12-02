#!/usr/bin/env python3
"""Import a chapter ZIP/timeline and optionally compile Woody speaking motion."""
import argparse
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from studio.audiobook_performance import import_package

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('package', help='章节包 ZIP 或已解压的 performance.json')
    parser.add_argument('--output', type=Path, default=ROOT / '.runtime/audiobooks')
    parser.add_argument('--build-actions', action='store_true', help='复用胡迪原生说话动作，不发布设备')
    parser.add_argument('--action-library', type=Path, default=ROOT.parent / 'aliyun_realtime_mock/assets/action-library')
    args = parser.parse_args()
    try:
        result = import_package(args.package, args.output, args.action_library if args.build_actions else None)
    except (ValueError, KeyError, OSError) as error:
        parser.exit(1, f'导入失败：{error}\n')
    print(result)
    print('浏览器打开 ' + str(result / 'index.html'))
