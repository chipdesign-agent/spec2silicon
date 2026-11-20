"""E1 明细模块。

* ``datasets`` —— 四套数据集（existing / mutants / mutants_private / cirfix）统一装载；
* ``runner``   —— 逐样本跑真实工作流，落 ``out/BENCH_<dataset>_<model>.json``；
* ``metrics``  —— pass@1/pass@k、Wilson 区间、拒单/格式错误、定位命中、过拟合等指标；
* ``compare``  —— 把多份结果拼成 Markdown 对照表（脚本入口见 ``scripts/compare_models.py``）。
"""
