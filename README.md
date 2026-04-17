# 招商易舆情采集项目（Phase-1）

## 当前范围
- 无代理池
- 低频 + 限速
- MySQL + Redis
- 暂不做情感分析
- 覆盖三处室新闻咨询与企业舆情（近一周）

## 快速开始
1. 创建虚拟环境并安装依赖
   - `python -m venv .venv`
   - `.venv/Scripts/activate`
   - `pip install -e .`

2. 准备 MySQL / Redis
   - 创建数据库：`zsy_monitor`
   - 更新 `.env`（可从 `.env.example` 复制）

3. 从 Excel 生成配置
   - `python scripts/import_excel_scheme.py --excel "d:/work/20260415 招商易舆情分析报告/各处室整合版_3个处.xlsx"`

4. 试运行
   - `python -m app.main run-weekly --dry-run`

5. 指定时间窗口运行
   - `python -m app.main run-weekly --window-start 2026-04-06 --window-end 2026-04-12`

## 目录说明
- `configs/`: 来源站点与企业观察名单
- `scripts/`: Excel 导入和初始化脚本
- `src/app/`: 主程序
- `tests/`: 最小单元测试
