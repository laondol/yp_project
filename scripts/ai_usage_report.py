"""AI 사용량/비용 리포트 (logs/ai_usage.log 기반).

실행:
  docker exec -i -w /yp_project yp_flask python scripts/ai_usage_report.py
  docker exec -i -w /yp_project yp_flask python scripts/ai_usage_report.py --days 30

로그 형식:
  timestamp  feature  model  prompt_tokens  completion_tokens  total_tokens
"""
import argparse
import os
import sys
from collections import defaultdict
from datetime import datetime, timedelta

# 2026-12 Groq 공식 단가 (USD / 1M tokens)
PRICES = {
    'openai/gpt-oss-120b': (0.33, 0.71),
    'openai/gpt-oss-20b': (0.17, 0.36),
    'qwen/qwen3.8-27b': (0.80, 4.00),
}

LOG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'logs', 'ai_usage.log')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--days', type=int, default=0, help='최근 N일만 집계 (0=전체)')
    args = ap.parse_args()

    if not os.path.exists(LOG):
        print('사용 로그가 없습니다:', LOG)
        return

    since = datetime.now() - timedelta(days=args.days) if args.days else None
    agg = defaultdict(lambda: {'calls': 0, 'in': 0, 'out': 0})
    total_cost = 0.0

    with open(LOG, encoding='utf-8') as f:
        for line in f:
            parts = line.rstrip('\n').split('\t')
            if len(parts) < 6:
                continue
            ts, feature, model = parts[0], parts[1], parts[2]
            try:
                p, c = int(parts[3]), int(parts[4])
            except ValueError:
                continue
            if since:
                try:
                    if datetime.fromisoformat(ts) < since:
                        continue
                except ValueError:
                    pass
            a = agg[(feature, model)]
            a['calls'] += 1
            a['in'] += p
            a['out'] += c
            pin, pout = PRICES.get(model, (0.0, 0.0))
            total_cost += p / 1_000_000 * pin + c / 1_000_000 * pout

    if not agg:
        print('집계할 데이터가 없습니다.')
        return

    print(f"{'feature':20s} {'model':24s} {'calls':>7s} {'in':>10s} {'out':>10s} {'USD':>9s}")
    print('-' * 86)
    for (feature, model), a in sorted(agg.items(), key=lambda x: -x[1]['calls']):
        pin, pout = PRICES.get(model, (0.0, 0.0))
        cost = a['in'] / 1_000_000 * pin + a['out'] / 1_000_000 * pout
        print(f"{feature:20s} {model:24s} {a['calls']:7d} {a['in']:10d} {a['out']:10d} {cost:9.4f}")
    print('-' * 86)
    print(f"합계 추정 비용: ${total_cost:.4f}")
    print('※ 단가는 2026-12 Groq 공식 기준이며 변경될 수 있습니다.')


if __name__ == '__main__':
    main()
