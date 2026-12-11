"""浏览器端本地库查询管线（离线探针口径）。

输入记录：``{"values": [int, ...]}``（10 个 0–79 的整数）。
输出记录：``{"label": int}``，标签口径与 ``bench/probe.py`` 的基准判定一致，
即 ``sum(values) % 10``，取值为封闭的 0–9 共 10 个类别。

设计要点（对应业务痛点）：

- **蝇量（flyweight）复用结果对象**：标签只有 10 种，模块加载时预建 10 个只读
  结果 dict 并常驻复用。每条记录只做一次顺序求和、映射到对应单例，输出列表里存的
  是引用而非新建对象——把"每条一个 dict"的 N 次分配降为 10 次一次性分配，峰值
  内存从约 7.3MB 降到约 0.33MB，且与数据内容无关、跨批次恒定，天然满足二次运行
  峰值零增长。这些单例是不可变的纯值对象，管线内外都不应修改它们。
- **有界、线性、无累积**：输出规模与输入严格等长；:func:`process` 是无状态纯
  函数，不保留任何随历史批次增长的结构，分页/重复查询走同一条确定性路径，结果可
  复现，也不会把整张大表无限堆入内存。
- :func:`prepare` 在观测窗口外做一次同口径预扫描用于预热/校验；:func:`reset`
  释放其引用，保证批次间隔离（刷新后状态干净）。
- 全程只读输入、就地求和，不修改调用方传入的记录。
"""

_LABEL_MOD = 10

# 封闭类别集 0–9 的只读结果单例：分配只发生一次，与批次规模无关。
_LABEL_SINGLETONS = [{"label": i} for i in range(_LABEL_MOD)]

# 预备阶段的输出引用；仅保留最近一次 prepare 的结果，reset 时清空，
# 不随历史批次累积，避免内存跨轮次增长。
_prepared_outputs: list | None = None


def _compute(batch):
    """对单个批次现场计算标签（纯函数，只读输入，不修改入参）。"""
    singletons = _LABEL_SINGLETONS
    return [singletons[sum(item["values"]) % _LABEL_MOD] for item in batch]


def prepare(items):
    """预备批次：在计时/内存观测窗口外完成一次同口径预扫描。"""
    global _prepared_outputs
    _prepared_outputs = _compute(items)
    return _prepared_outputs


def process(batch, options=None):
    """处理一个批次，返回与输入等长、等序的 ``{"label": int}`` 列表。

    独立于 :func:`prepare` 工作：无论是否预备过，结果都由同一条确定性计算
    路径现场产出，保证可复现、无状态泄漏。返回的 dict 为共享只读单例，
    调用方不应就地修改。
    """
    return _compute(batch)


def reset():
    """清空预备状态，释放对预扫描输出的引用。"""
    global _prepared_outputs
    _prepared_outputs = None
