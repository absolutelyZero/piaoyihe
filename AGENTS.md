# AGENTS.md · 票易合仓库协作契约

本文件是本仓库的**全局契约**，对所有人（含 AI 编码代理）生效。OpenSpec 的
`openspec/config.yaml` 中 `context` 与 `rules` 是同一份契约的机器可读版本，二者必须同步修改。

## 1. 界面原型必须与规范同步（硬性）

- 唯一全局原型：`req/全局界面原型.html`（单文件、离线可开、支持浅色 / 深色切换）。
- **每次新增或修改 OpenSpec 能力**（`openspec/specs/<capability>/spec.md` 或其 delta），
  必须同步更新该原型：
  1. 在原型中新增或修改对应界面区块；
  2. 在原型「规范矩阵」表登记：能力名、条目数、界面落点、状态（已实现 / 待实施）；
  3. 区块中的色值、字号、圆角、间距必须取自 `code/ui/tokens.py`，不得自造第二套令牌。
- 规范条目若在原型中找不到界面落点，视为该变更**未完成**，不得归档。
- 原型只表达界面与可观察行为；算法、数据结构、性能细节以 `openspec/specs/` 为准。

## 2. 既有硬约束（来自已归档规范，改动需先改规范）

- 票据台账固定九列：预览图标 / 发票号码 / 文件名 / 金额 / 税额 / 开票日期 / 路径 / 修改日期 / 大小。
  旋转角标、重复标记只能落在既有列内，不得新增第十列。
- 「合并 PDF」是全窗口唯一主按钮；全局状态与入口（就绪、配置保存、赞赏作者、使用帮助、版本号）
  只出现在底部状态栏。
- `config.json` 既有键名不得改名或删除：`layout`、`layout_config`、`mode`、`sort_by`、
  `print_checkbox`、`duplicate_copy`、`output_path`、`preview_enabled`、`rename_rule`、
  `rename_rules`、`ignored_version`、`save_path`。
- MCP 的 9 个 Tool 名称、参数与返回结构保持兼容；纯路径调用的合并结果不得回退。
- 7 类票种各自一条重命名规则与独立字段集，字段定义以 `code/core/invoice_field_registry.py` 为准。
- 设计令牌唯一来源 `code/ui/tokens.py`；字体随程序打包，不联网加载。

## 3. 工作流

- 规划：`openspec/changes/<name>/` 下产出 proposal / specs / design / tasks，规划阶段不改业务代码。
- 实施：按 tasks 执行，测试与文档随各任务组落地，不集中到最后。
- 归档：`openspec archive <name>` 前确认原型矩阵已更新、既有回归测试通过。

## 4. 验证命令

```bash
openspec validate <change> --strict     # 规范自检
openspec instructions tasks --change <name> --json   # 查看注入的 context / rules
python3 -m pytest tests/ -q             # 回归测试
```

> 原型为纯静态文件，可直接用浏览器打开；也可用
> `Edge --headless=new --no-sandbox --screenshot=out.png --window-size=1460,1200 "file://.../req/全局界面原型.html"`
> 生成评审截图（深色：追加 `?theme=dark`）。
