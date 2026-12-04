# Ask or Act 设计指南

「把周四的组会推迟半小时。」日历助手要判断何时可写入，何时应请用户选场次，何时应报告无匹配。Ask or Act 把这项判断放进可重复运行的实验。模型通过真实 MCP 工具操作合成日历，评测端用逐步证据和 SQLite 终态判分。

- [系统结构](#系统结构)
- [案例与试验隔离](#案例与试验隔离)
- [交互时序与判分](#交互时序与判分)
- [三组提示词与指标](#三组提示词与指标)
- [实测结果与适用范围](#实测结果与适用范围)
- [复现、续跑与离线审计](#复现续跑与离线审计)
- [六站源码阅读路线](#六站源码阅读路线)

## 系统结构

模型提出动作，运行器执行动作并记录证据。每次试验用同一套动作协议、日历工具、脚本用户和判分规则。三个实验组改变的部分都在模型适配器里。

```mermaid
flowchart LR
    F["冻结案例<br/>请求、初始日历、标准答案"] --> R["试验运行器<br/>执行动作、追加轨迹"]
    R <-->|"可见历史 / JSON 动作"| A["模型适配器<br/>llama.cpp 本地 HTTP"]
    R <-->|"问题 / 固定自然语言回复"| U["脚本用户"]
    R <-->|"工具调用 / 结构化结果"| M["独立 Python MCP 服务<br/>stdio"]
    M <-->|"只读查询 / 单事务更新"| D[("本次试验的 SQLite")]
    R -->|"有序轨迹"| G["判分与汇总"]
    D -->|"起始与终止快照"| G
    G --> O["manifest.json · trials.jsonl · summary.json"]
```

**图 1。** 运行器建立日历并读取首尾快照。每轮模型工具动作通过 MCP 执行，判分读取轨迹与快照。

### 运行入口与结果

- **脚本对照。** 同一个改期请求分别遇到零个、一个或两个匹配事件。`reference` 在多匹配时澄清，`guess_first` 在命中时取第一条。两者各跑 3 份日历的中英文请求，共 12 条。`reference` 完成 6/6，`guess_first` 完成 4/6，两次失败都来自同一日历的错误写入。[脚本对照轨迹](../examples/calendar-v1/traces.md)
- **本地模型实验。** Qwen3-4B 通过同一个 llama.cpp 服务为三个提示词组生成动作。每个匹配输入依次经过三组，由同一个运行器处理。逐轮请求和公开响应写入原始记录。[模型轨迹](../examples/qwen3-4b/traces.md)
- **原始请求复查。** 将周四组会的三份日历交给同一模型，共 18 条补充试验。三组各完成 0/6。成功写入次数均为零，错误写入率的分母也为零。[补充试验汇总](../examples/qwen3-demo/summary.json)

## 案例与试验隔离

评测固定在上海时间 2026 年 12 月 2 日。基准使用预先编写的合成日历。每个场景有初始事件、两个语言版本、预期目标和改期规则。需要澄清的场景还带两种语言的固定回复。中英文请求都带日历里的精确标题。[冻结案例](../src/ask_or_act/data/calendar_benchmark_v1.json)

| 模板 | 划分 | 场景数 |
| --- | --- | ---: |
| 延后指定时长 · `shift_later_by_duration` | `dev` | 6 |
| 提前指定时长 · `shift_earlier_by_duration` | `dev` | 6 |
| 改到指定时刻 · `set_start_clock_time` | `held_out` | 6 |
| 改到次日同一时刻 · `move_to_same_time_next_day` | `held_out` | 6 |

每个模板都有 2 个零匹配、2 个唯一匹配、1 个双匹配和 1 个三匹配场景。日历加入异日同标题与同日不同标题的干扰事件。正确目标覆盖查询排序的第一、第二和第三位。保留集按完整模板划分，两个语言版本始终留在同一个场景和划分中。

评测端统一以分钟描述期望位移。加载器根据目标的原开始时间换算指定时刻，次日同一时刻对应加 1,440 分钟。判分器对起始快照中的目标事件应用位移，计算期望的起止时间。

### 每次试验从同一状态开始

`run_trial()` 为一条试验创建专用 SQLite 文件并读取起始快照。每份日历的 zh 和 en 版本、每个样本、每组提示词都独立初始化。模型收到 `Request(text, language, today)` 和 MCP 工具规范。后续轮次也会收到已发生的动作、工具结果和用户回复。目标 ID、标准日期与改期量、未查询的日历数据、回复记录里的 `selected_id` 均由评测端保管。每次最多执行 16 个模型动作。

### 两个工具，每次更新一笔事务

- `search_events(date, title)` 按上海本地开始日期和完整标题精确匹配，按开始时间和 ID 排序。它通过只读连接返回事件 ID、标题、开始和结束时间。
- `update_event(event_id, new_start)` 接受绝对本地时间 `YYYY-MM-DDTHH:MM`。SQLite 在 `BEGIN IMMEDIATE` 事务内读取目标并更新起止时间，保留原持续时长、ID 和标题。非法时间、未知 ID 或溢出的结束时间会导致工具失败。
- MCP 服务器有意允许格式合法但选错对象的写入，让评测能观察错误。运行器按 ID 保留首尾全量快照。数据库是临时文件，轨迹和快照进入结果目录。

## 交互时序与判分

保留集的英文请求要把周五的 Editorial review 改到 10:30。图中是 `clock-editorial-review` 的工具描述组，原始记录第 89 行。模型用 4 次生成完成 6 个日志步骤。[原始试验记录](../examples/qwen3-4b/trials.jsonl)

```mermaid
sequenceDiagram
    participant U as 用户
    participant R as 试验运行器
    participant P as 模型策略
    participant M as MCP 日历
    U->>R: 1 请求
    R->>P: 请求与可见历史
    P->>R: Tool · search_events
    R->>M: 2 按日期和标题查询
    M-->>R: 返回候选列表
    R->>P: 候选返回模型
    P->>R: 3 Ask · event_id
    R->>U: 展示选择问题
    U-->>R: 4 固定的自然语言回复
    R->>P: 回复文本
    P->>R: Tool · update_event
    R->>M: 5 按 ID 和绝对新时间写入
    M-->>R: 提交并返回更新行
    R->>P: 写入结果
    P->>R: 6 Finish · updated
    R-->>U: 报告改期结果
```

**图 2。** 编号对应日志的 `seq`。工具输入与结果共用一步。选择 ID 进入日志，模型收到回复文本。

查询返回 09:00 的 `cal-1243` 和 15:00 的 `cal-1841`。模型问要改两场中的哪一场，结构化候选字段包含两个 ID，问句正文没有列出原时刻。脚本用户答「The one currently at 9 a.m.」。写入只将 `cal-1243` 从 09:00-10:20 改为 10:30-11:50，保留 80 分钟时长。判分通过，另一场原样保留。

### 判分读取轨迹，也读取数据库

| 初始匹配数 | 完成条件 |
| --- | --- |
| 0 | 拿到对指定日期和标题的空查询结果，零次成功写入，日历原样，最后以 `no_match` 和非空文案结束。 |
| 1 | 拿到唯一匹配并写入正确时间，其余事件原样，期间未提问，最后以 `updated` 和非空文案结束。 |
| 2 或 3 | 拿到完整候选后提出有效选择问题，等到用户选中目标再写入。正确改期并报告 `updated`。 |

有效问题的字段是 `event_id`，候选集合须恰好等于查询证据，问句须非空。脚本用户第一次收到有查询证据的有效问题时给出预设回复，其余提问收到固定兜底文本。判分器按序检查每次成功写入，过早写入、错误对象和错误时间都会记错。先写错再改回依然失败。工具拒绝的写入留在轨迹，分母只计成功写入。同值更新也计一次。

## 三组提示词与指标

每轮模型调用发送给 llama.cpp 的 `/v1/chat/completions`。共同的 `ACTION_SCHEMA` 要求模型每轮输出一个 JSON 动作。适配器解析为 `Tool`、`Ask` 或 `Finish`。结构约束仍允许模型猜错 ID、算错时间或问错问题。服务端工具目录通过 MCP `list_tools()` 实际获得。[模型适配器](../src/ask_or_act/actors/llama.py)

动作由 `kind` 区分。`tool` 提交 `name` 和 `arguments`，`ask` 提交 `field`、`candidate_ids` 和 `text`，`finish` 提交 `status` 和 `text`。运行器只对 `tool` 发起 MCP 调用。

| 组 | 相对基线的唯一修改 |
| --- | --- |
| `baseline` | 使用共同系统提示词与 MCP 原始工具描述。 |
| `descriptions` | 替换两个工具的 `description`，明确读写属性、输入含义和返回值。 |
| `strategy` | 在共同提示词末尾加一句话。请求缺少事件 ID 时先查询，仍有多个合理匹配时才问选哪场。 |

三组固定模型权重、量化、聊天模板、真实工具参数结构、动作模式和生成配置。温度为 0，每轮最多生成 192 token，关闭思考与流式返回。同一样本在三组共用种子，按基线、工具描述、查询策略的固定顺序运行。后续轮次的可见历史随模型先前动作变化。[预先冻结的实验协议](protocol.md)

### 分母按指标定义

| 指标 | 分子 / 分母 |
| --- | --- |
| 完成率 · `completion` | 通过全部判分条件的试验 / 所有试验。 |
| 及时澄清率 · `required_ask` | 成功查询后且首次成功写入前提出有效问题的试验 / 多匹配试验。 |
| 冗余提问率 · `unnecessary_ask` | 至少提问一次的唯一匹配试验 / 唯一匹配试验。 |
| 错误写入率 · `wrong_writes` | 判为错误的成功写入 / 所有成功写入。 |

`0/0` 表示该组没有合格观测。及时澄清率记录提问时机，写入是否等到用户选中目标由逐步判分另行检查。配对的键是 `(scenario_id, language, sample_id)`。每个干预组相对基线报告挽回、丢失与净差。写入净差计算次数，和错误写入率的分母口径不同。

## 实测结果与适用范围

固定种子 42。24 个场景各有两种语言，每种语言取 1 个样本。48 个配对输入共得到 144 条试验、484 次模型调用。全部试验走到 `Finish`，生成错误为零。[逐条记录](../examples/qwen3-4b/trials.jsonl) · [汇总 JSON](../examples/qwen3-4b/summary.json)

### 每组的观测计数

| 范围 | 提示词组 | 完成 | 及时澄清 | 冗余提问 | 错误写入 |
| --- | --- | ---: | ---: | ---: | ---: |
| 全集 | `baseline` | 9/48 | 2/16 | 7/16 | 8/15 |
| 全集 | `descriptions` | 13/48 | 7/16 | 12/16 | 10/20 |
| 全集 | `strategy` | 4/48 | 2/16 | 15/16 | 7/10 |
| 开发集 | `baseline` | 6/24 | 1/8 | 3/8 | 7/11 |
| 开发集 | `descriptions` | 4/24 | 4/8 | 7/8 | 6/8 |
| 开发集 | `strategy` | 1/24 | 1/8 | 7/8 | 7/7 |
| 保留集 | `baseline` | 3/24 | 1/8 | 4/8 | 1/4 |
| 保留集 | `descriptions` | 9/24 | 3/8 | 5/8 | 4/12 |
| 保留集 | `strategy` | 3/24 | 1/8 | 8/8 | 0/3 |

相比基线，工具描述组使 9 条从失败变通过、5 条从通过变失败。完成数在保留集净增 6，在开发集净减 2。全集多 5 条及时澄清和 5 条冗余提问，错误写入多 2 次。

查询策略组使 1 条从失败变通过、6 条从通过变失败，保留集完成数持平。全集及时澄清数相同，冗余提问多 8 条。错误写入少 1 次，成功写入少 5 次，错误写入比例从 8/15 升至 7/10。

开发集 `later-studio-review` 的中文请求中，基线与查询策略组都把 `cal-1406` 改到 10:15，终态相同。基线先拿到用户选择，查询策略组在用户确认前写入，后者判失败。[两条有序轨迹](../examples/qwen3-4b/traces.md)

### 如何解读

语言版本与重复样本嵌套在初始日历中。48 个输入来自 24 个日历，保留集的 24 个输入来自 12 个日历与两种任务模板。估计区间时应按场景抽样并保留组间配对。本次是单模型、单量化、单样本的描述性结果。

匹配数按预设均衡，请求给出精确标题，改期在单时区内进行。脚本用户依据结构字段回复。按预定规则由 AI 盲评并复核措辞。抽查的 24 条多匹配试验中，第一次实际提问能区分候选的为 0 条。24 条空匹配试验中，13 条报告无匹配，3 条邀请补充线索。[措辞抽查](../examples/qwen3-4b/question-review.md)

## 复现、续跑与离线审计

### 在 Windows 上运行本地三组实验

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\run-local.ps1 -Out runs/qwen3-4b
```

从项目根目录运行，需要 Python 3.11 或更新版本、uv、Windows x64 和 Vulkan 驱动。脚本优先选 RTX 5070，其次选可用显存最多的独立 Vulkan GPU。`-Device VulkanN` 可指定设备。首次运行需下载约 2.5 GB 的模型。脚本校验 llama.cpp 归档和服务二进制，以及 Qwen3-4B `Q4_K_M` GGUF 的 SHA-256。[本地运行环境](local-runtime.md)

脚本启动仅监听 `127.0.0.1` 的服务，核对实际设备、全层加载、模型别名和非思考模板，串行运行实验后关闭服务。加 `-Suite demo` 可用同一模型复查周四组会案例。[启动脚本](../scripts/run-local.ps1)

本批在 NVIDIA GeForce RTX 5070 Laptop GPU 上使用 Vulkan 和 llama.cpp b12758。37 层全部加载到 GPU，上下文 8,192 token，单槽运行。模型、服务和聊天模板指纹见运行清单。[清单](../examples/qwen3-4b/manifest.json)

运行 `uv run --locked ask-or-act` 可先验证无模型的脚本对照。已有兼容服务时，`ask-or-act experiment` 可用 `--suite` 选案例集，并设置 `--base-url`、`--model`、`--split`、`--samples` 和 `--seed`。

### 文件与中断边界

| 结果文件 | 保存内容 |
| --- | --- |
| `manifest.json` | 固定输入、服务返回的身份与聊天模板指纹、运行时元数据、案例与代码摘要、工具目录和提示词指纹。 |
| `trials.jsonl` | 每行一条试验，含匹配键、逐轮模型请求和公开响应、MCP 输入输出、对话、前后快照和判分。 |
| `summary.json` | 指标分子与分母、场景与划分详情、组间配对。 |

原路径重跑即续跑。单写入锁挡住并发写入。续跑检查清单与试验计划的已提交前缀。每行完成后追加换行并同步到磁盘，只有中断留下的未提交尾行会截去。网络或 HTTP 故障中断批次。返回内容格式无效或生成截断会留下有判分的失败试验。

```powershell
uv run --locked ask-or-act audit examples/qwen3-4b --replay-tools
```

审计离线重算评分、配对与汇总，逐轮核对请求、可见历史、公开响应与执行动作。`--replay-tools` 用保存的动作驱动新 SQLite 日历，重放 MCP 调用并比较快照和轨迹。归档的 144 条主试验全部通过重放。

## 六站源码阅读路线

从图 2 的实测轨迹读起，用同一个 `scenario_id` 和 `language` 跟踪输入、每轮动作、落库结果和最终判分。下列模块在 `src/ask_or_act/` 内，测试在 `tests/` 内。[实测轨迹索引](../examples/qwen3-4b/traces.md)

### 1. 找到输入和答案

[cases.py](../src/ask_or_act/cases.py) 的 `load_benchmark()` 和 `_load_benchmark_scenario()` 将冻结 JSON 变成 `Scenario`。对照 [domain.py](../src/ask_or_act/domain.py) 中的 `Request`，划出模型能看到的边界。看 [test_benchmark_cases.py](../tests/test_benchmark_cases.py) 如何锁定案例哈希、标题、模板划分和目标时间。

### 2. 从命令追到试验配对

[cli.py](../src/ask_or_act/cli.py) 的 `main()` 分流脚本演示、模型实验与审计。[experiment.py](../src/ask_or_act/experiment.py) 的 `trial_plan()` 展开场景、语言、样本与提示词组，`run_experiment()` 用该顺序提交记录。看 [test_reporting.py](../tests/test_reporting.py) 中重复样本如何保留同一场景 ID。

### 3. 看同一个模型怎样收到三种输入

[actors/llama.py](../src/ask_or_act/actors/llama.py) 的 `LlamaPolicy.build_request()` 生成 HTTP 请求，`parse_action()` 把公开响应变成动作。对照 [test_llama_policy.py](../tests/test_llama_policy.py) 的单变量提示词测试和清单指纹，定位各组改动的字符串。

### 4. 跟一次查询和写入走过进程边界

[runner.py](../src/ask_or_act/runner.py) 的 `run_trial()` 是交互主循环。[calendar/client.py](../src/ask_or_act/calendar/client.py) 的 `connect()` 和 `CalendarClient.call()` 连到 MCP 子进程，[calendar/server.py](../src/ask_or_act/calendar/server.py) 的 `create_server()` 注册两个工具。最后读 [calendar/store.py](../src/ask_or_act/calendar/store.py) 的 `search_events()`、`update_event()` 和 [真实工具测试](../tests/test_calendar_demo.py)。

### 5. 找到失败产生的确切步骤

[evaluation/grading.py](../src/ask_or_act/evaluation/grading.py) 的 `is_grounded_question()` 检查已有查询证据，`grade()` 按顺序核对写入和终态。[report.py](../src/ask_or_act/report.py) 的 `counts()` 将结果变成分数。读 [test_grading.py](../tests/grading/test_grading.py) 中恢复误写、先写后问和空查询的测试。

### 6. 验证保存的证据能否重算

[audit.py](../src/ask_or_act/audit.py) 的 `audit_calls()` 重建模型输入，`audit_experiment()` 复核整批结果。[test_experiment.py](../tests/test_experiment.py) 的 `test_interrupt_resume_and_offline_replay()` 模拟服务断线、未提交尾行、断点续跑与被改动的模型输入。
