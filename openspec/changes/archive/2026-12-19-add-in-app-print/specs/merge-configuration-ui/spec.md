# Spec Delta

## MODIFIED Requirements

### Requirement: 输出提交条完整保留输出行为

系统 SHALL 在底部输出提交条保留保存路径输入框、浏览按钮（自动补全 `.pdf` 后缀）、「一式两份」「合并后打开」「合并后打印」选项，以及可见的「打开文件」「打印」入口与「合并 PDF」主按钮；合并 SHALL 在后台线程执行并显示进度。点击「打印」SHALL NOT 要求已填写输出路径或输出文件已存在；「合并后打印」SHALL 在合并成功后用刚生成的输出文件走同一套应用内打印流程；「合并后打开」SHALL 只打开合并输出文件；两者可同时勾选且互不替代。

#### Scenario: 浏览补全后缀
- **WHEN** 用户通过「浏览」选择保存位置并输入不带扩展名的文件名
- **THEN** 输出路径自动补全 `.pdf`，合并成功生成该文件

#### Scenario: 一式两份与打印
- **WHEN** 用户勾选「一式两份」与「合并后打印」并执行合并
- **THEN** 输出 PDF 按现有逻辑生成两份内容，合并成功后以该输出文件为内容弹出应用内打印对话框

#### Scenario: 合并后打开只打开文件
- **WHEN** 用户只勾选「合并后打开」并完成合并
- **THEN** 系统用默认程序打开合并输出文件，不弹出打印对话框也不发送打印任务

#### Scenario: 直接打印无需输出路径
- **WHEN** 台账有文件、输出路径为空，用户点击可见的「打印」按钮
- **THEN** 系统按当前排版准备打印内容并弹出应用内打印对话框，不提示「请选择输出路径」，也不写出合并输出文件

#### Scenario: 合并进度与结果
- **WHEN** 合并任务在后台执行
- **THEN** 输出提交条显示进度，完成后显示成功回执；失败时显示可理解的错误原因且不生成半成品文件，失败时不触发打印或打开

### Requirement: 配置持久化键名不变

系统 SHALL 继续读写 `config.json` 中现有的 `layout`、`layout_config`、`mode`、`sort_by`、`print_checkbox`、`duplicate_copy`、`output_path`、`preview_enabled`、`rename_rule`、`rename_rules`、`ignored_version`、`save_path` 键，UI 改造 SHALL NOT 新增、重命名或删除配置字段。打印偏好（上次打印机、份数、双面、颜色）SHALL NOT 写入 `config.json`，而 SHALL 保存在应用偏好存储中。

#### Scenario: 升级前后配置互通
- **WHEN** 用户使用改造前保存的 `config.json` 启动新版
- **THEN** 所有布局、模式、顺序、路径与重命名规则按原值回填到新控件，无需重新配置

#### Scenario: 旧规则迁移不受影响
- **WHEN** 配置只有旧版单一 `rename_rule` 而无 `rename_rules`
- **THEN** 仍按 `per-type-rename-rules` 规范迁移到 7 类票种，行为与改造前一致

#### Scenario: 打印偏好不污染配置
- **WHEN** 用户修改打印偏好并成功打印后重新读取 `config.json`
- **THEN** `config.json` 的键集合与打印前完全一致，不出现打印机、份数、双面或颜色相关键
