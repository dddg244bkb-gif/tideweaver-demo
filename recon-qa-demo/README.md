# Tideweaver Studio · 合成数据对账 QA 演示

一个离线、可复算的本地对账样张：核对 **订单明细 → 每笔 payout 净额 → 银行入账**。只读取本目录内的合成 CSV/JSON，输出可人工复核的摘要、逐笔匹配、组成明细和例外清单。

**最终实测结论**：`clean` 对照组 100% 核平（4/4 笔 payout 精确匹配、4/4 条银行入账匹配、0 例外）；`demo` 异常样例检出 9 条例外，不把不明差异、重复记录或缺失证据自动抹平。修复后 **22 项自动化测试**全部通过（完整环境：22 通过；`python -B -S` 标准库环境：20 通过、2 项 workbook 测试自动跳过）。逐项修复证据见 [`REPAIR_LOG.md`](REPAIR_LOG.md)。

> **定位声明**：这是合成数据的确定性 QA 演示，不是生产会计系统，也不是会计鉴证或信息安全认证。未处理任何真实客户数据，未产生任何真实收入；无网络访问、无第三方集成、无外部发布。

## 1. 用途与非用途

### 用来做什么

- 向记账或电商运营团队演示：如何把模糊的“账对不上”拆成可逐条定位、可复算的证据问题。
- 给定带字段说明的虚构财务数据，确定性计算每笔 payout 的订单净额，与 payout 记录和银行到账逐层比对。
- 把正常合并结算、手续费、退款、拒付、reserve 暂扣与释放、跨日到账，以及异常样例放在同一套透明规则下运行。
- 输出适合人复核的 CSV/JSON 和可选的 Excel 展示快照，并用测试和运行日志证明结果可重现。

### 不做什么 / 不声称什么

- **仅用于合成数据的 QA 演示，不构成会计、审计、税务、法律或投资意见。** 输出是规则驱动的核对线索，不是对真实账簿的鉴证结论，也不代表达到生产级对账或生产级安全/合规标准。
- **没有任何第三方集成。** 不连接、不调用、不宣称接入或获得任何支付、电商、结算、银行或记账平台的授权、接口或背书；不处理这些平台的真实导出格式。
- 数据中所有订单、事件、payout、批次、银行流水和客户编号都是为本演示编造的占位符，不对应真实客户、真实个人或真实交易，不含第三方商标内容。
- 工具不访问网络，不发布到 GitHub，不发送邮件或消息，不写共享账本，运行时不修改输入文件，只写指定输出目录内的结果。
- 不自动调理账分录，不自动退款、付款、催收或生成对外沟通内容。

## 2. 环境与如何运行

在本目录 `D:\BOT\income\portfolio\recon_qa_demo` 下，用 Windows 的 CMD 或 PowerShell 执行：

```text
python recon_qa.py sample_data/clean outputs/clean
python recon_qa.py sample_data/demo outputs/demo
python -m unittest discover -s tests -v
```

- 实际验证环境：Windows，Python 3.13.14；金额与匹配引擎只用 Python 标准库；openpyxl 3.1.5 仅用于写可选 xlsx，也是完整测试套件中 workbook 相关测试的额外依赖。
- 没有 openpyxl，或只需要 CSV/JSON，可加 `--no-xlsx`（只依赖标准库；可用 `python -B -S recon_qa.py ... --no-xlsx` 验证）：

```text
python recon_qa.py sample_data/demo outputs/demo_csv_only --no-xlsx
```

- 测试依赖说明：`test_08`（xlsx 结构回读）与 `test_20`（xlsx 字面字符串/无公式 XML）需要 openpyxl；缺失时自动 skip，其余 20 项（含全部核心 CSV/JSON、CLI、严格解析、安全回归测试）仍通过。标准库环境复现：`python -B -S -m unittest discover -s tests -v`。
- 容差来自每个场景的 `config.json`；临时覆盖可用 `--tolerance`（非负固定十进制字符串，最多 15 位整数、4 位小数），例如 `python recon_qa.py sample_data/demo outputs/demo_tol --tolerance 0.005`。命令行值优先于场景配置。
- 换输出目录会把结果写到新目录；不要将输入和输出指向同一目录。每次运行只写出本次结果文件，并在 `outputs: ...` 行列出**本次实际生成**的文件：
  - 默认（带 xlsx）：6 个 CSV/JSON + `recon_qa_demo.xlsx`。
  - `--no-xlsx`：写 6 个 CSV/JSON，并**移除输出目录中本工具自有的旧 `recon_qa_demo.xlsx`**，避免新旧报表混用；不会删除或改动目录中其他用户文件。
  - 带 xlsx 运行时，先完成全部对账校验并预检 openpyxl，再创建/写入输出目录；若 openpyxl 缺失，退出码 2，且不会新建输出目录或留下“新 CSV + 旧 xlsx”的混合状态。工作簿先写临时文件再 `os.replace` 替换正式文件。注意：整个输出目录并非多文件事务；其他普通 I/O 失败仍可能留下部分已写文件，需按退出码与非零状态处理并重跑。
- 进程退出码：成功完成核对（即使有例外）为 `0`；输入不可用、格式/契约错误或运行/输出错误（含 openpyxl 缺失、输出路径不可用、权限等）为 `2`，stderr 仅输出简洁的 `ERROR: ...`，不打印 traceback。**例外看摘要和清单，不靠退出码判断。**
- `python recon_qa.py --help` 可查看命令行参数。

## 3. 交付目录与文件

```text
recon_qa_demo/
├── README.md                         本说明（用途、字段、规则、契约、样例、安全边界、局限）
├── REPAIR_LOG.md                     红队缺陷 H-01～L-04 的根因修复/测试映射与实测记录
├── recon_qa.py                       对账引擎与 CLI，单文件；标准库 + 可选 openpyxl
├── tests/
│   └── test_recon.py                 22 项 unittest：样例、边界、安全回归、CLI、输出复现
├── sample_data/
│   ├── data_dictionary.json          合成输入字段说明与机器可读契约（中英文）
│   ├── clean/                        干净对照场景，全部核平
│   │   ├── orders.csv
│   │   ├── order_events.csv
│   │   ├── payouts.csv
│   │   ├── bank_deposits.csv
│   │   └── config.json
│   └── demo/                         异常演示场景，含 clean 的 4 笔及新增异常
│       ├── orders.csv
│       ├── order_events.csv
│       ├── payouts.csv
│       ├── bank_deposits.csv
│       └── config.json
└── outputs/
    ├── sample_run.txt                两个场景真实 CLI 命令、退出码与输出（最终版引擎）
    ├── test_run.txt                  真实测试命令、退出码、通过/跳过数
    ├── clean/                        7 个生成物：6 个 CSV/JSON + xlsx（--no-xlsx 时仅 6 个 CSV/JSON）
    │   ├── summary.json
    │   ├── summary.csv
    │   ├── payout_reconciliation.csv
    │   ├── bank_matches.csv
    │   ├── order_components.csv
    │   ├── exceptions.csv
    │   └── recon_qa_demo.xlsx
    └── demo/                         同 7 个生成物，对应异常场景
        └── ...
```

生成的 `__pycache__` 是解释器缓存，不属于交付物。

## 4. 输入字段与数据契约

详见 [`sample_data/data_dictionary.json`](sample_data/data_dictionary.json)。四个输入 CSV 均为 UTF-8（可带 BOM），首行表头，日期 `YYYY-MM-DD`；金额为固定十进制字符串，不使用千分位或浮点。每个场景必须有四张表，`config.json` 可省略。所有标识和摘要均为虚构。

### 4.1 CSV 结构：严格解析，结构损坏整单拒绝

- 使用 Python `csv.reader(..., strict=True)` 严格解析。首个非空记录为表头（样张中表头在第 1 行）；表头去首尾空白后不得有空列名或重复列名；必须包含全部必需列。
- 每条非空记录的列数必须与表头完全一致；空物理行跳过，不产生数据行。
- 引号字段内允许真实换行（multiline quoted field）；字段外的多余字符、未闭合引号、损坏引用等 `csv.Error`，以及列数不匹配，均抛 `InputError`：CLI 打印 `ERROR: ...` 并以退出码 `2` 结束，**不写出任何核对结果，不会出现“吞掉后续行后仍 fully_reconciled=true”**。错误消息包含文件名与物理行上下文。
- 读取失败（文件缺失、非 UTF-8、OSError 等）同样作为输入错误退出 2。

`row_refs` 契约：**1-based 物理 CSV 记录起始行号**（表头为首个非空记录，通常为第 1 行；首条数据第 2 行）。它是记录**起始行**而非结束行/区间；若某条记录的 quoted 字段跨多个物理行，下一条记录的起始行号会包含此前所有物理换行。同一异常涉及多条记录（如重复 ID）时 `row_refs` 为逗号分隔的多个起始行号（如 `2,4`）。该口径在 `exceptions.csv`、`summary.json` 规则说明与 xlsx 的 Exceptions 表中一致。

### 4.2 金额、日期与标识契约

| 项 | 精确契约 |
|---|---|
| 日期 | 先匹配正则 `^[0-9]{4}-[0-9]{2}-[0-9]{2}$`，再按日历校验有效性。拒绝 `20260101` 这类纯数字日期、ISO 周日期及不存在的日期。 |
| 金额词法 | 去首尾空白后必须完全匹配 `^-?[0-9]+(?:\.[0-9]+)?$`：可选负号 `-`、ASCII 数字、可选小数点和至少一位小数。**不接受** `+` 前缀、科学计数法（`1e2`/`1E+2`）、下划线、千分位。 |
| 金额位数上限 | 整数部分最多 **15 位**（含前导零）；小数位上限按字段：payout `amount` 与银行 `amount` 最多 **2 位**；事件 `amount`、`rounding_adjustment`、`rounding_tolerance` 最多 **4 位**。超限、空金额、非法词法均按 `InputError` 拒绝（CLI 退出 2）；这是有界契约，不在对账阶段静默截断或舍入。 |
| 字段正负 | payout 与银行到账 `amount` 必须 > 0；事件按类型带符号且非零（见下表）；`rounding_adjustment` 可空（按 0）；`rounding_tolerance` 非负。 |
| `payout_id` | 区分大小写的 ASCII 单一 token，必须完全匹配正则 `^[A-Z][A-Z0-9]{0,11}[-_](?=[A-Z0-9]*[0-9])[A-Z0-9]{3,24}$`：一个 `-` 或 `_` 分隔；前缀 1–12 位且首字符为大写字母；后缀 3–24 位且至少含一位数字；总长 5–37。仅允许大写字母、数字与该分隔符。`P-2001`、`PAYOUT_2026` 合规；`P.1`、`1031`、`P-1`、`Counter-1`、`PAY-01`（后缀不足 3 位/无足够结构）、带斜杠/冒号/井号/空格/非 ASCII 或纯数字/无数字后缀/过短通用词一律拒绝。 |

`payout_id` 校验发生在对账前：`payouts.csv` 的非空 `payout_id` 或 `order_events.csv` 的非空 `payout_id` 只要不合契约，整份输入立即 `InputError` 退出 2（例如 `P.1` 不再“合法但永远匹配不到”，`1031` 不再能撞上普通银行摘要数字）。空 `payout_id` 仍走逐行隔离/例外逻辑，不会绕过校验进入自动匹配。

**银行引用提取**：对 `bank_reference` 用 `[A-Za-z0-9_-]+` 提取独立 token，再与“有效、非重复的 payout 主档 ID”做区分大小写、完整相等匹配。不做子串、模糊、日期或金额猜测；因此普通摘要里的 `1031` 不会命中任何 payout（合规 payout_id 不可能是纯数字），只作无引用处理。**契约取舍**：真实系统中含点号/斜杠/小写/纯数字/短编号的结算单号会被本演示拒绝或无法被识别，这是有意的 fail-closed 词法边界，不是通用支付 ID 解析器；接入真实格式需另写显式、透明的适配/映射层，不在本演示范围内。

### 4.3 字段说明

| 文件 | 字段 | 含义与约束 |
|---|---|---|
| `orders.csv` | `order_id`, `order_date`, `currency`, `customer_ref` | 合成订单主档。`order_id` 唯一且非空；用于确认事件指向的订单存在、订单与事件币种一致。`customer_ref` 使用 `SYN-CUST-...` 虚构编号。主档本身不等于已收款，本工具不对订单级收款完整性另做核对。`order_date` 严格 `YYYY-MM-DD`。 |
| `order_events.csv` | `event_id`, `order_id`, `event_date`, `event_type`, `amount`, `currency`, `payout_id`, `memo` | 订单层带符号财务事件及其“被哪笔 payout 纳入结算”的声明。`event_id` 重复时隔离全部副本。`order_id`、`payout_id` 必须指向有效主档且 `payout_id` 先通过词法契约；币种须与订单和 payout 一致。`memo` 可空，不参与金额。`event_date` 严格 `YYYY-MM-DD`；`amount` 固定十进制、最多 15 位整数/4 位小数、非零且符号见下表。 |
| `payouts.csv` | `payout_id`, `payout_date`, `batch_id`, `amount`, `currency`, `rounding_adjustment` | 平台结算单主档，每笔 payout 一行。`payout_id` 唯一且符合 4.2 契约；`amount` 为正数、最多 15 位整数/2 位小数；`rounding_adjustment` 最多 15 位整数/4 位小数、可空（空按 0），是平台声明的舍入调整。`payout_date` 严格 `YYYY-MM-DD`。`batch_id` 仅描述标签，未做批次汇总核对。 |
| `bank_deposits.csv` | `bank_txn_id`, `value_date`, `amount`, `currency`, `bank_reference` | 银行到账流水。`bank_txn_id` 唯一；到账金额为正数、最多 15 位整数/2 位小数；`value_date` 严格 `YYYY-MM-DD`；`bank_reference` 是摘要文本，只有其中与某个有效 `payout_id` 完整、区分大小写相等的独立 token 才算引用证据。币种须为 3 位大写字母。 |
| `config.json` | `rounding_tolerance` | 可选场景参数，默认 `"0.01"`，固定十进制非负、最多 15 位整数/4 位小数。只在订单净额与 payout 的差额有**匹配的显式舍入声明**时生效。`note` 等说明字段不参与计算。 |

事件类型与符号必须一致，`amount` 最多 4 位小数，零值无效：

| `event_type` | 对订单净额的贡献 |
|---|---|
| `sale` | 正数，加项 |
| `reserve_release` | 正数，reserve 释放转回，加项 |
| `fee` | 负数，费用，减项 |
| `refund` | 负数，退款，减项 |
| `chargeback` | 负数，拒付，减项 |
| `reserve_hold` | 负数，reserve 暂扣，减项 |

格式/标识/符号等不合规的行或全部重复副本不会被悄悄修正或并入净额；其异常写入 `exceptions.csv`，受影响层转人工复核。具体异常码随清单给出。

## 5. 对账规则（透明、可复算）

### 5.1 Decimal 精确性：显式高精度 + 有界金额输入

所有金额解析、求和、差额、绝对值和容差比较都在 `decimal.localcontext()` 显式精度 **200 位**下用 `decimal.Decimal` 计算，输出十进制文本不轻浮点二进制运算。证明边界：

- 单个合法金额最多 15 位整数 + 4 位小数 = **19 位有效数字**；对其做十进制解析、比较、单值差额均远低于 200 位精度。
- 对 N 个值做精确求和/求差最多需要约 `19 + ceil(log10(N))` 位有效数字；200 位精度对 **N < 10^180 条记录**仍不产生任何舍入（远超任何可装入内存的数据集），因此合法契约内的合计、差额与比较都是精确的，不存在静默 Decimal 舍入。
- 超出金额契约的输入在解析阶段就被明确拒绝，而不是截断后进入对账。例如红队反例 `10000000000000000000000000000.0001`（10^28+0.0001，整数部分 29 位）会被 `parse_decimal_value` 以整数位超限抛 `InputError`，CLI 退出 2、不产生核对结果；不会出现“被舍入为 0.00 后假 MATCHED_EXACT / 假 fully_reconciled”。
- 金额词法先于 Decimal 解析，拒绝指数记法、`+` 前缀及其他非固定十进制形式，避免无界指数/巨量字符展开。
- **xlsx 的数值单元格是显示快照**（由十进制文本转浮点用于阅读与格式化），不是精确口径；精确计算与复算以 CSV/JSON 十进制文本为准，不应以 xlsx 浮点显示值反推尾差。

### 5.2 重复、未知与缺失证据：不猜

- **重复标识**：同一 `event_id`、`bank_txn_id`、`payout_id` 等出现多行时，全部副本隔离，不做“保留第一行”或去重后照算。
- **重复事件证据的实际影响**：例如 `EV-3701` 两行均剔除，相关 payout 的订单层净额和差额留空、转人工复核；该 payout 其他有效事件可在组成表中标明为被排除的部分证据，但不会用剩余事件凑出一个“净额”。
- **事件指向未知 payout**：事件本身不并入任何 payout 或汇总，并留下例外。若与重复/无效的 payout 主档有关，相关证据在对应层转人工复核。
- **没有订单事件**：payout 不按净额 0 处理，报告 `PAYOUT_MISSING_ORDER_EVIDENCE`，净额留空；即使银行层能对上 payout 金额，订单层仍为人工复核。
- **没有银行入账 / 摘要没有有效引用**：仅列为未匹配，不按金额接近、同日、唯一可能对象等推断归属。
- **Order_Components 范围**：`order_components.csv` / xlsx `Order_Components` 表**只汇总通过校验、未被隔离且归属于有效 payout 的订单事件**，按 `payout_id, order_id, event_type, amount` 聚合为 `event_count` 与 `component_status`：`used_in_order_reconciliation` 表示已用于最终净额；`partial_excluded_from_match` 表示该事件本身有效，但所属 payout 的订单层因其他重复/无效证据被阻断，仅作部分证据展示。被隔离/拒绝的事件（重复 `event_id`、非法金额/符号/日期、未知 payout/order、币种不符等）**不会**成为组成表行，只在 `exceptions.csv` 与 xlsx `Exceptions` 表按 `record_id`/`row_refs` 追踪。

### 5.3 舍入容差：仅限订单层显式声明的舍入

设 `diff = payout.amount - order_net`，`adj = rounding_adjustment`（空为 0），`tol = rounding_tolerance`。只有在订单证据完整有效时：

| 条件 | 订单层状态 | 处理 |
|---|---|---|
| `diff == 0` 且 `adj == 0` | `MATCHED_EXACT` | 精确核平。 |
| `adj != 0` 且 `diff == adj` 且 `abs(adj) <= tol` | `MATCHED_WITH_ROUNDING` | 显式声明舍入与差额吻合且不超容差；保留原始 `order_net`、`order_difference`、声明值供复核，不修改源金额。 |
| `adj != 0` 但 `diff == 0`，或声明值与实际差额不吻合 | `MANUAL_REVIEW` | 声明不一致，转人工；不会因为差额为零或很小而放行。 |
| `adj == 0` 且 `0 < abs(diff) <= tol` | `MANUAL_REVIEW` | `UNEXPLAINED_SMALL_DIFFERENCE`：没有显式舍入证据，哪怕只差 0.01 也不自动吸收。 |
| `adj != 0` 且 `diff == adj` 但 `abs(adj) > tol` | `MANUAL_REVIEW` | `ROUNDING_EXCEEDS_TOLERANCE`：超过声明容差。 |
| 其他非零差额 | `MANUAL_REVIEW` | `AMOUNT_MISMATCH`（或在适用时归入显式舍入不一致/超容差），逐笔列示。 |

容差只用于上表有匹配声明的订单层舍入，不用于银行到账金额，不用于无声明的小额差异，不用于币种差异，也不用于把缺失金额补成某个值。`--tolerance` 覆盖配置后仍受同一规则与金额契约约束。

### 5.4 payout ↔ 银行：只看摘要里的有效引用 token

1. 对 `bank_reference` 提取 ASCII token：`[A-Za-z0-9_-]+`。token 与有效、非重复的 `payout_id` **区分大小写、完整相等**才算引用。例如 `PAYOUT:P-2001` 含有效引用 `P-2001`；`COUNTER CREDIT 1031` 没有有效引用（且 `1031` 这类纯数字 ID 在输入阶段即被拒绝）。
2. 无任何有效引用 → `BANK_MISSING_REFERENCE`，银行行 `UNMATCHED`，payout 不凭空绑定。引用多个不同的有效 payout → `BANK_AMBIGUOUS_REFERENCE`，相关层转人工，不靠金额选一个。引用到无效或重复的 payout 主档 → `BANK_PAYOUT_EVIDENCE_INVALID`。
3. 多条不同银行流水都唯一引用同一 payout → `BANK_MULTIPLE_REFERENCES`；重复的银行流水标识 → `DUPLICATE_BANK_TXN_ID`；`bank_txn_id` 为空 → `INVALID_BANK_ROW` 且不能自动匹配。重复/多引用/空编号均阻断相关 payout，不挑选“合适的一条”；其他因此无法确认归属的有效行标 `BANK_PAYOUT_EVIDENCE_BLOCKED`（`MANUAL_REVIEW`）。
4. **无效银行行阻断其引用的有效 payout**：任何非空银行行若字段校验失败（日期非法、金额非正/格式或小数位非法、币种非法等），且其摘要中存在指向**有效主档 payout** 的合规 token，则记 `INVALID_BANK_ROW` 例外，同时把该 payout 的银行证据标为被阻断（`INVALID_BANK_ROW`）：
   - 若同一 payout 另有一条字段有效且引用正确的银行行，该有效行不自动匹配，记 `BANK_PAYOUT_EVIDENCE_BLOCKED`、状态 `MANUAL_REVIEW`；payout 的 `bank_status=MANUAL_REVIEW`（不是 `MATCHED`）。
   - 若该 payout 只有无效引用行，payout 的 `bank_status=MANUAL_REVIEW`（不是 `UNMATCHED`），且不会仅以 `PAYOUT_BANK_UNMATCHED` 掩盖损坏的引用证据；无效行本身仍留在例外中，补齐/修正后重跑。
   - 摘要无合规引用、只引用未知 ID 或无法解析出合规 token 的无效行只记自身 `INVALID_BANK_ROW`，**不阻断无关 payout**。
   - 相关状态与计数（`payouts_bank_matched`、`payouts_bank_unmatched`、`payouts_bank_manual_review`、`bank_matched` 等）由同一状态机产出，`fully_reconciled` 因存在例外且银行层人工复核而为 `false`。
5. 唯一有效引用落地且未被阻断后：币种不一致 → 人工复核，不跨币种直接比较；币种一致但金额不等 → `BANK_AMOUNT_MISMATCH`（银行层人工复核，差额 `bank - payout`，不对银行到账使用舍入容差）；到账早于 `payout_date` → `BANK_PREDATES_PAYOUT`，人工复核。
6. 到账日期不早于 payout 日期且币种金额都一致 → `MATCHED`，`lag_days = value_date - payout_date`，允许同日或跨任意多日到账，日期差只展示，不设到账时限、不据此判定真实所有权或推定未到账原因。
7. 没有任何唯一有效银行入账、且银行证据未被阻断的 payout，在银行层另列 `PAYOUT_BANK_UNMATCHED`（`layer=bank`），`bank_status=UNMATCHED`。

### 5.5 两层独立与“完全核平”口径

`payout_reconciliation.csv` 中每笔 payout 同时带订单层与银行层状态。**银行 `MATCHED` 只表示银行到账与这张 payout 结算单的声明一致，不表示订单层也已核平。** 同理，订单层精确也不代表银行到账无误。两层各报各的例外，必须同时通过才算该笔整体核平。

- `order_status`：`MATCHED_EXACT` / `MATCHED_WITH_ROUNDING` / `MANUAL_REVIEW`。
- `bank_status`：`MATCHED` / `UNMATCHED` / `MANUAL_REVIEW`。
- `summary.json.fully_reconciled == true` 的严格门槛：至少有一笔 payout；例外总数为 0；每笔 payout 的 `order_status == MATCHED_EXACT` 且 `bank_status == MATCHED`。因此任何格式/引用/银行无效证据例外、任何 `MATCHED_WITH_ROUNDING`、任何人工复核或未匹配都会使其为 `false`。
- 币种分别汇总，不折汇、不跨国净额互抵。

## 6. 干净对照场景 `sample_data/clean`

8 个虚构订单、20 条有效事件、4 笔 payout、4 条银行入账，币种 USD。只包含正常合并、费用、退款/拒付、reserve 与跨日到账，无错误输入；所有银行摘要均显式含有效 payout_id。

| payout | 订单层组成（USD，带符号） | 订单净额 | payout 金额 | payout 日期 → 到账日期 | 到账 lag | 状态 |
|---|---|---:|---:|---|---:|---|
| P-2001 | sale +245.00；fee -8.01 | 236.99 | 236.99 | 2026-01-06 → 2026-01-06 | 0 天 | 订单 EXACT；银行 MATCHED |
| P-2002 | sale +240.00；fee -7.44；refund -25.00；chargeback -150.00 | 57.56 | 57.56 | 2026-01-07 → 2026-01-08 | 1 天 | 订单 EXACT；银行 MATCHED |
| P-2003 | sale +320.00；fee -9.86；reserve_hold -40.00 | 270.14 | 270.14 | 2026-01-08 → 2026-01-09 | 1 天 | 订单 EXACT；银行 MATCHED |
| P-2004 | sale +75.00；fee -2.48；reserve_release +40.00 | 112.52 | 112.52 | 2026-01-12 → 2026-01-15 | 3 天 | 订单 EXACT；银行 MATCHED |

实际运行结果（见 [`outputs/clean/summary.json`](outputs/clean/summary.json)）：

- `fully_reconciled=true`；`exceptions_total=0`；payout 4 笔全部 `MATCHED_EXACT`；订单人工复核 0；银行 4/4 `MATCHED`，人工复核 0，未匹配 0。
- USD：有效事件净额合计 `677.21` = payout 合计 `677.21` = 银行到账合计 `677.21`。原始输入行与有效计数一致：订单 8/8，事件 20/20，payout 4/4，银行 4/4。
- reserve 只按事件对净额加减：P-2003 暂扣 40.00 后到账 270.14，P-2004 释放 40.00 后到账 112.52。未对 reserve 余额或账龄另做核对。
- P-2002 的退款和拒付均已减少订单净额，没有因为毛销售或银行金额看似异常而误判。

## 7. 异常演示场景 `sample_data/demo`

`demo` 在 `clean` 的 4 笔正常 payout/到账之上，增加可解释的虚构异常：15 个订单、34 条事件原始行（31 条有效）、11 笔 payout、12 条银行入账。没有修改 clean 的值来制造“干净”，也没有用容差硬凑核平。修复后的引擎未改变这些核心样例数字。

实际运行摘要（[`outputs/demo/summary.json`](outputs/demo/summary.json)）：`fully_reconciled=false`；payout 共 11 = 精确 6 + 声明舍入匹配 1 + 订单层人工复核 4；payout 的银行状态为匹配 9 + 未匹配 1 + 人工 1；银行原始 12 行/12 个 ID，匹配 9 行、未匹配 2 行、人工复核 1 行；`exceptions_total=9`。USD 汇总：有效事件净额 `957.395`，payout 合计 `986.41`，银行到账合计 `1051.72`。异常场景的三项控制总额不相等是待查事实，不是目标恒等式。

### 7.1 已正确自动匹配、但并非“全部核平”的情形

- **P-3001 声明舍入匹配**：有效事件 net = sale 33.335 - fee 0.50 = `32.835`；payout = `32.84`；声明 `rounding_adjustment=0.005`；差额 `+0.005` 与声明吻合且 `|0.005| <= 0.01`，订单层 `MATCHED_WITH_ROUNDING`。银行 TXN-D001 到账 32.84，显式引用 P-3001，银行层 `MATCHED`。不生成例外，但保留原始差额；该笔计入 `rounding_applied_count=1`，不计入 `payouts_exact`。
- 其余 6 笔订单层精确的 payout 是 clean 的 P-2001～P-2004，以及 P-3004（96.90）、P-3005（50.30）。

### 7.2 九条例外（逐条对应 `outputs/demo/exceptions.csv`）

| 例外 ID | 层 / 异常码 | 记录 | 观察到的证据与影响 |
|---|---|---|---|
| EX-0001 | orders / `DUPLICATE_EVENT_ID` | EV-3701，行 32、33；关联 P-3007 | `EV-3701`（sale 21.00）两行重复，两副本均隔离，不取一条照算。P-3007 订单净额与差额为空，`order_status=MANUAL_REVIEW`；另一有效费用 EV-3702 -0.65 仅作为被排除的部分证据展示（见 `order_components.csv` 的 `partial_excluded_from_match`），不产生猜测净额，且 `order_components.csv` 不含被隔离的 EV-3701 行。银行 TXN-D006 到账 20.35 显式引用 P-3007，银行层可 `MATCHED`，订单层仍人工。 |
| EX-0002 | orders / `EVENT_UNKNOWN_PAYOUT` | EV-3901，行 35；O-3007 / P-9999 | 事件声明 sale 25.00 属于不存在的 P-9999；不并入任何 payout，不进入有效事件净额，也不出现在 `order_components.csv`（只在例外追踪）。 |
| EX-0003 | payout / `UNEXPLAINED_SMALL_DIFFERENCE` | P-3002，关联银行 TXN-D002 | 有效事件 sale 40.00 - fee 1.20 = net 38.80；payout 38.81；差 +0.01，虽在数值容差 0.01 内，但 `rounding_adjustment=0`，无显式舍入证据，`order_status=MANUAL_REVIEW`，不自动抹平。银行到账 38.81 明确引用 P-3002，银行层与 payout 一致为 `MATCHED`。 |
| EX-0004 | payout / `AMOUNT_MISMATCH` | P-3003，关联 TXN-D003 | sale 64.00 - fee 2.00 = net 62.00；payout 60.00；差 -2.00，超出容差，订单层 `MANUAL_REVIEW`。银行 60.00 显式引用 P-3003，仅说明到账与 payout 声明一致，整体未核平。 |
| EX-0005 | payout / `PAYOUT_MISSING_ORDER_EVIDENCE` | P-3006，关联 TXN-D005 | payout 10.00 无任何订单/费用等组成事件；不把缺失证据当净额 0，净额和差额留空，订单层 `MANUAL_REVIEW`。银行到账 10.00 显式引用 P-3006，银行层 `MATCHED`。 |
| EX-0006 | bank / `PAYOUT_BANK_UNMATCHED` | P-3005 | 订单层 net 50.30 = payout 50.30，`MATCHED_EXACT`；但没有任何有效银行流水显式引用 P-3005，银行层 `UNMATCHED`，仅列为待查未匹配，不在其他到账中猜一笔。 |
| EX-0007 | bank / `BANK_AMOUNT_MISMATCH` | TXN-D004，关联 P-3004，行 9 | P-3004 订单层 net 96.90 = payout 96.90，`MATCHED_EXACT`；银行 TXN-D004 显式引用 P-3004 但仅到账 96.00，差 `96.00 - 96.90 = -0.90`，银行层 `MANUAL_REVIEW`，容差不用于银行金额。 |
| EX-0008 | bank / `BANK_MISSING_REFERENCE` | TXN-D007，行 12 | 摘要 `COUNTER CREDIT 1031`，无任何有效 payout_id token；到账 38.81 即使与 P-3002 的 payout/TXN-D002 同额同币种，也不按金额或日期归属，`UNMATCHED`。 |
| EX-0009 | bank / `BANK_MISSING_REFERENCE` | TXN-D008，行 13 | 摘要 `PAYOUT P-8888`，`P-8888` 不是有效 payout_id（有效主档中不存在），无有效引用，到账 77.70 列 `UNMATCHED`，不猜测对应哪笔结算。 |

对照可见：订单层问题和银行层问题会被分别揭露；不存在“银行金额对得上就自动忽略订单异常”或“订单完美就自动认定银行已到账”的逻辑。P-3002、P-3003、P-3004、P-3005、P-3006、P-3007 都是演示场景中故意保留的异常/边界样例，不是演示失败。

## 8. 输出文件怎么读

每次运行默认在指定输出目录生成：

| 文件 | 内容 |
|---|---|
| `summary.json` | 机器可读总览：`schema_version`、`data_origin`（合成演示标记）、`fully_reconciled`、`rules`（容差、金额/日期/payout_id 契约、银行规则、无效银行行阻断规则、CSV 安全与 row_refs 口径等）、`counts`、`amounts_by_currency`、`input_sha256`（输入文件指纹）。**JSON 保留原始值与精确十进制字符串，不做 CSV 的撇号前缀改写。** |
| `summary.csv` | 同摘要的 `section,metric,value,note` 长表，便于筛选和展示，不替代精确 JSON/CSV；`value` 为生成的计数/金额/规则值列，不承载外部自由文本。 |
| `payout_reconciliation.csv` | 每个出现过的 payout_id 一行，包括主档重复/无效而被阻断的记录（这类记录转人工复核）；含 `payout_amount`、`order_net`、`order_rounding_adjustment`、`order_difference`、`order_status`，以及唯一银行匹配/摘要证据 `bank_txn_id`、`bank_value_date`、`bank_amount`、`bank_difference`、`bank_lag_days`、`bank_status`、`event_ids`、中文 `detail`。空白表示缺证据、无关或无法计算，不等同于零。 |
| `bank_matches.csv` | 每条有效银行入账一行；含原始摘要、命中的 `referenced_payout_id`、payout 日期/金额、差额、`lag_days`、状态及说明。无有效引用或无法匹配时对应 payout 字段为空。无效银行行不进入本表（在 exceptions 中）。 |
| `order_components.csv` | 订单层组成明细，**仅含通过校验且未被隔离、归属于有效 payout 的订单事件**，按 payout、订单、事件类型与金额聚合计数；`component_status` 为 `used_in_order_reconciliation` 或 `partial_excluded_from_match`（后者仅表示所属 payout 订单层被其他证据阻断，该事件作为部分证据展示）。被隔离/拒绝事件（重复 ID、非法字段、未知归属等）不在本表，只在 `exceptions.csv`/`Exceptions` 工作表追踪。 |
| `exceptions.csv` | 人工复核/例外队列：`exception_id`、`layer`、`code`、`severity`、`record_id`、`related_id`、`row_refs`、`currency`、`expected_amount`、`actual_amount`、`difference`、`description`、`review_action`。`row_refs` 为物理起始行号；缺失证据时金额可空，说明和下一步动作逐条给出。 |
| `recon_qa_demo.xlsx` | 可选的展示快照；有 `Summary`、`Payout_Recon`、`Bank_Matches`、`Exceptions`、`Order_Components` 五个工作表。**所有来自外部/自由文本的文本单元格强制为字面字符串**（`data_type='s'`，保留原文，不加撇号、绝不写成公式），工作表 XML 不含由这些值产生的 `<f>`；无数值公式、无宏。数值单元格是显示快照。Summary 工作表附 7 条审阅注意。 |

`summary.json` 中用于验收的关键计数包括 `orders_valid_unique`、`order_events_valid`、`payouts_exact`、`payouts_with_declared_rounding`、`rounding_applied_count`、`payouts_order_manual_review`、`payouts_bank_matched`、`payouts_bank_unmatched`、`payouts_bank_manual_review`、`bank_matched`、`bank_manual_review` 等，完整键以生成文件为准。精确口径以 CSV/JSON 的十进制文本为准；xlsx 数值单元格是格式化后的展示快照。

### 8.1 CSV 公式注入防护（仅人类复核输出）

- **CSV 是人类复核文件**：导出时对所有非数值列的外部/自由文本做 OWASP 风格的撇号前缀中和——若字符串首字符是 `=`、`+`、`-`、`@`、制表符、CR、LF，或去除前导空格/制表/CR/LF 后首个字符是这些触发字符，则在值的开头加一个英文单引号 `'`，随后再按标准 CSV 引号规则转义。覆盖 `payout_reconciliation.csv`、`bank_matches.csv`、`exceptions.csv`（含 `record_id`/`related_id` 等原始值相关列）、`order_components.csv` 的自由文本列以及 `summary.csv` 的非数值列。`=1+1`、`+1`、`-1`、`@SUM`、前导 tab/CR/空格+触发符等会显示为带前导 `'` 的文本，表格软件通常将其视作纯文本。
- **数值列保持原样**：生成的金额、计数、lag 等数值列（如 `amount`、`order_difference`、`bank_difference`、`difference`、`value`）不加撇号，合法负金额（如 demo 的 `-3.78`、`-2.00`、`-0.90`）保持标准负数字符串，便于计算与复核。
- **JSON 保留原值**：`summary.json` 不做撇号改写。规则/计数/金额列由引擎生成，不接收外部自由文本。
- **xlsx 保留原文**：所有字符串单元格显式设为字面字符串类型（`data_type='s'`），不使用撇号前缀；openpyxl 不会再把它识别为公式。测试覆盖 payout 的 `batch_id`、银行的 `bank_reference`／`bank_txn_id`、例外 `related_id` 等位置，回读文本与原文完全一致，并检查工作表 XML 无 `<f>`/`<f `/`<f/>`。
- 这是演示级输出卫生措施，不是对所有表格软件/所有 CSV 导入变体的安全认证；见第 10 节。

## 9. 测试、真实运行日志与可复现性

执行命令：

```text
python -m unittest discover -s tests -v
python -B -S -m unittest discover -s tests -v
```

真实结果（记录于 [`outputs/test_run.txt`](outputs/test_run.txt)）：完整环境退出码 `0`，**Ran 22 tests ... OK**（22 通过，0 失败，0 错误）；`python -B -S` 标准库环境退出码 `0`，**Ran 22 tests ... OK (skipped=2)**（20 通过，2 项需 openpyxl 的 workbook 测试 skip，0 失败）。覆盖范围：

1. 干净对照组完全核平、带符号组成事件与净额。
2. 异常演示场景的 9 条例外及不按金额猜银行归属。
3. 舍入：有匹配声明、无声明的小额差异、覆盖容差、声明与实际差额不一致/超容差。
4. 银行引用：空/自由文本缺失引用、多有效引用歧义、大小写区分。
5. 多银行流水引用同一 payout、重复银行流水标识、阻断性例外。
6. 重复 payout 主档、无效带符号事件导致人工复核且不污染汇总。
7. 银行早于 payout、币种不一致、金额差异的独立处理；多币种分开汇总。
8. xlsx 快照可读、五个工作表与行数符合预期、字面字符串、无公式 XML、例外码和关键金额/状态与预期一致（openpyxl 缺失时 skip）。
9. 同一环境重跑输出字节级一致（含 xlsx）；`--no-xlsx` 与标准库环境确定性也验证。
10. CLI 退出码、`--no-xlsx` 以及非法输入失败处理。
11. `Decimal` 金额序列化不含浮点尾差。
12. **H-02 / L-01 严格 CSV 与格式**：未闭合引号/损坏引号、列数与表头不一致在多个输入文件上以 `InputError` 拒绝（CLI 退出 2、无绿色结果、无输出残留）；日期只接受 `YYYY-MM-DD`；科学计数法、纯数字日期、指数、超界金额、超界小数位被拒绝。
13. **H-03 无效银行行阻断**：有效匹配行 + 同 payout 无效行 → payout `MANUAL_REVIEW`、有效行 `BANK_PAYOUT_EVIDENCE_BLOCKED`/`MANUAL_REVIEW`；仅无效引用行 → payout `MANUAL_REVIEW` 而非 `UNMATCHED`；无关 payout 不被阻断；计数/状态/退出摘要一致。
14. **M-01 大额精度反例**：红队样例 `10^28+0.0001` 被明确 `InputError` 拒绝（退出 2、无输出）；合法上界（15 位整数 + 4 位小数）下大额/多笔求和、差额仍精确，无静默舍入。
15. **M-02 payout_id 契约**：`P.1` 搭配 `PAYOUT P.1`、纯数字 `1031` 搭配 `COUNTER CREDIT 1031` 在输入阶段被拒绝为无效 ID；`P-1` 等短/弱结构拒绝；合规 `P-2001` 风格保留，银行层仍要求独立完整 token（子串/无分隔/大小写不匹配均不猜）。
16. **M-03 陈旧工作簿**：同目录先带 xlsx 后 `--no-xlsx` 时旧 `recon_qa_demo.xlsx` 被移除，目录只剩 6 个 CSV/JSON，输出只列本次文件；用户自有文件保留且不列入产物；`python -B -S` 下 `--no-xlsx` 可运行；请求 xlsx 但缺 openpyxl 时预检失败退出 2、不新建/不污染已有目录。
17. **M-04 物理行号**：memo 含真实换行的多行 quoted 记录后，下一异常行 `row_refs` 指向原始物理起始行；重复 ID 给多个起始行；修改后的 `exceptions.csv` 与 xlsx Exceptions 表行号一致并可回查原文件。
18. **H-01 输出注入**：payout/bank/exceptions 的危险前缀值在 CSV 中加撇号中和、数值负号保留；xlsx 字面字符串 round-trip 一致且 XML 无公式标签。
19. **L-02 CLI 输出错误**：输出目录路径为已存在普通文件或其子路径时退出 2、stderr 简洁 `ERROR:`、无 traceback、用户文件不变；输入错误契约保持。
20. **L-04 组成表范围**：`order_components.csv` 不含被隔离/未知归属事件，只含未隔离有效事件并保留 `partial_excluded_from_match` 语义，隔离事件在 exceptions 可查。

最终引擎的真实样例运行日志见 [`outputs/sample_run.txt`](outputs/sample_run.txt)。关键输出：

```text
# clean
fully_reconciled=true payouts=4 exact=4 rounding=0 order_manual=0 bank_matched=4 bank_unmatched=0 bank_manual=0 bank_rows_matched=4 bank_rows_manual=0 exceptions=0
USD: valid_events_net=677.21 payouts_total=677.21 bank_deposits_total=677.21

# demo
fully_reconciled=false payouts=11 exact=6 rounding=1 order_manual=4 bank_matched=9 bank_unmatched=1 bank_manual=1 bank_rows_matched=9 bank_rows_manual=1 exceptions=9
USD: valid_events_net=957.395 payouts_total=986.41 bank_deposits_total=1051.72
```

两次真实 CLI 运行退出码均为 `0`。最终输出由修复后的引擎在本地重新生成：`outputs/clean/summary.json` 的 `fully_reconciled=true`、`exceptions_total=0`；`outputs/demo/exceptions.csv` 为上述 9 行；两份 `recon_qa_demo.xlsx` 均为最终引擎生成。源输入、最终生成物、测试与实际日志均在本目录，无远端步骤。

## 10. 安全与对抗性边界

- **不是安全认证或生产防护**：以下措施针对红队已确认的合成反例（公式注入、结构损坏 CSV、无效银行证据、精度边界、ID 碰撞、陈旧产物、行号偏移、错误退出码），不构成对任意恶意输入、资源耗尽、供应链或真实银行/支付环境的全面安全保证。
- **CSV/XLSX 公式风险**：CSV 撇号中和覆盖前导 `= + - @`、tab/CR/LF 及其前有空格/制表等空白的情形，但那只是人类复核输出的视觉防护；不同表格软件对前导单引号/空白/其他分隔符的解析可能有差异，也未在 Microsoft Excel、WPS、LibreOffice 中实际点击验证。不要把 CSV 当作可信计算输入自动导入/执行；JSON 保持原始值，消费方需自行按不可信数据处理。XLSX 通过 openpyxl 写入并强制文本字面字符串，测试验证回读与工作表 XML 无公式标签，但未在真实表格软件做宏/外链/兼容性渗透测试。本工具不生成宏、不创建工作簿公式。
- **CSV 结构**：严格模式拒绝未闭合引号、闭合引号后的杂字符、列数不匹配；但不会验证业务语义真伪（伪造但格式合法的凭证仍可产生“核平”的本地一致结论），也不防大文件/深层嵌套/超长字段造成的资源消耗或并发写同一输出目录。
- **金额与 ID 契约取舍**：金额限 15 位整数、至多 4 位小数，payout_id 限严格大写 token；超出契约的真实世界数据会被拒绝或无法引用（尤其点号/斜杠/小写/纯数字/短 ID 或超大额），这是有意 fail-closed，不声称兼容所有真实平台导出格式。不满足契约的输入必须由上游修正或另写明确、可审计的适配层，而不是放宽校验或模糊匹配。
- **输出目录状态**：`--no-xlsx` 只删除本工具自有的 `recon_qa_demo.xlsx`，不清理其他用户文件；普通 I/O 失败（磁盘满/占用/权限变化）非多文件事务，仍可能留下部分本次输出，应以退出码与 `outputs:` 清单复核并重跑。只对 xlsx 做固定时间戳规范化以实现本机字节级复现；跨 Python/openpyxl 版本的 ZIP/XML 字节差异未保证。
- **无网络/无集成/无真实数据**：代码只用本地文件系统与标准库/可选 openpyxl，不导入或调用网络库，也不写本目录以外的位置（由调用者传入的输出目录除外）。不处理任何真实客户、银行或平台数据。

## 11. 其他局限与未验证事项

这是可审计的最小 MVP，不是生产对账系统。边界如下：

- **仅合成数据验证**：自动化测试与手工样例都只使用本地虚构数据；未在真实支付、电商、银行或记账导出文件上验证。真实数据通常需要格式映射、脱敏、权限与异常治理，本样张不包含。
- **三层范围有简化**：只核对 payout 对其订单事件的声明净额、以及 payout 对银行显式引用入账。`batch_id` 仅标签，没有单独核对平台批次汇总总额；没有独立手续费率、费用合同、reserve 账龄或期末 reserve 余额核对。
- **币种与方向**：无汇率折算、无跨币种净额互抵；币种不符转人工。payout 与银行到账必须为正数，未支持负数/净退款 payout、拆笔到账、一次银行到账结算多笔 payout、合并摘要中同时引用多笔 payout 的自动分摊、银行手续费单列等；这些情况在数据约束或例外中体现，不自动处理。
- **日期仅作证据校验**：不按 `order_date`、`event_date` 做会计期间截止；跨日到账只记录 lag，不限制最长天数、不推定延迟原因。到账早于 payout 会人工复核。
- **重复检测仅限标识重复及引用冲突**：同一经济事件被以不同 event_id 录入两次（内容重复但 ID 不同）不会被该规则自动识别；仍需人工抽样/上游控制。系统仅隔离同一 ID 的重复副本。
- **摘要解析是保守的简单 token 规则**：必须 ASCII `[A-Za-z0-9_-]+` 且区分大小写，与有效 payout_id 完整相等。摘要若只含未知引用（如 P-8888）或空值，列未匹配；若同一摘要已明确引用唯一有效 payout，其他不能识别为有效 payout 的普通文字或未知 token 会被忽略，不会被自动判为歧义。若真实回单格式使用其他字符、大小写变体、拆行、截断或需模糊匹配，本 MVP 不识别，应人工复核或另写透明的预处理适配层。
- **匹配是机械证据关联，不是所有权鉴证**：金额、币种、日期和引用吻合只说明本地记录一致；不验证真实世界银行流水、平台结算单、订单或客户身份的真伪，不证明款项已最终不可撤销，也不替代函证、银行对账单核对或专业判断。
- **订单层与银行层刻意独立**：银行层 `MATCHED` 不等于整体核平；`fully_reconciled` 采用严格零例外、全部精确口径。若业务接受已声明舍入，需要人复核该匹配，不能把严格布尔值当作唯一业务结论。
- **xlsx 是展示层**：数值单元格是为了阅读而由精确结果生成的浮点显示数值快照（最多 15 位整数的金额在浮点显示层可能丢失尾数精度），未嵌公式以保证快照稳定；完整精度以 CSV/JSON 十进制文本为准，不应以 xlsx 数值反推精确尾差。已用 openpyxl 回读验证内容、结构与 XML，但未在 Microsoft Excel、LibreOffice 或 WPS 中逐一点击做视觉/兼容性验收；亦无 PDF、图表或美化报表。
- **确定性边界**：CSV/JSON 不含运行时间等随机内容；xlsx 固定了文档时间与 ZIP 条目元数据并在本机 Python 3.13.14 + openpyxl 3.1.5 实测字节级复现。跨操作系统/Python/openpyxl 版本未验证字节一致，也未测大型数据量、性能、并发写入或故障注入；这是小规模审计样张。
- **不提供会计意见**：规则阈值（默认容差 0.01、事件符号约定等）是演示参数，不是对任何实际业务应采用的会计政策或重要性水平作出建议。

本目录以外的项目、共享账本、外部平台均未修改；没有联网发布、对外发送、创建提交/邮件，也没有发布/推送代码或接触真实客户数据。
