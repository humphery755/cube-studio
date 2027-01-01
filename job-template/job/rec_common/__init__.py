"""推荐模型算子公共运行时（集成 torch-rechub，MIT）。

仅作为 9 个推荐算子目录的共享实现被引用：
- args_utils: 纯标准库参数解析工具（单测友好）
- tabular: 表格特征预处理（CTR/多任务）
- ctr: 排序/多任务训练、评估、预测
- matching: 召回/双塔训练、评估、预测
- runner: 统一入口与错误处理

重型依赖（torch / torch-rechub / pandas / sklearn）在具体执行函数内延迟导入，
保证规格与参数构造逻辑可在不安装 torch 的环境下被测试。
"""
