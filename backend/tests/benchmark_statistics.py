"""显式运行 pytest -s tests/benchmark_statistics.py，在同一隔离库比较两种快照模式。"""
from time import perf_counter

from benchmark_catalog import SIZE, seed
from test_statistics_cache import read, stats_cache


def test_statistics_latency(fresh_mysql, client, request):
    seed()
    reference = None
    for mode in ('默认', '启用版本校验'):
        if reference is not None:
            request.getfixturevalue('stats_cache')
        times = []
        for _ in range(21):
            start = perf_counter()
            result = read(client)
            times.append((perf_counter() - start) * 1000)
            result.pop('generated_at')
            assert result['total'] == SIZE
            if reference is None:
                reference = result
            assert result == reference
        print(f'{mode} {SIZE} 条，首次 {times[0]:.1f} ms，复用 20 次 P95 {sorted(times[1:])[18]:.1f} ms')
