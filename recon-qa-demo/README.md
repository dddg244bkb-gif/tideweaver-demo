# Tideweaver Studio · 合成数据对账 QA 演示

一个离线、可复算的本地对账样张：核对 **订单明细 → 每笔 payout 净额 → 银行入账**。只读取本目录内的合成 CSV/JSON，输出可人工复核的摘要、逐笔匹配、组成明细和例外清单。

**最终实测结论**：`clean` 对照组 100% 核平（4/4 笔 payout 精确匹配、4/4 条银行入账匹配、0 例外）；`demo` 异常样例检出 9 条例外，不把不明差异、重复记录或缺失证据自动抹平。11 项自动化测试全部通过。

## 1. 用途与非用途

### 用来做什么

- 向记账或电商运营团队演示：如何把模糊的“账对不上”拆成可逐条定位、可复算的证据问题。
- 给定带字段说明的虚构财务数据，确定性计算每笔 payout 的订单净额，与 payout 记录和银行到账逐层比对。
- 把正常合并结算、手续费、退款、拒付、reserve 暂扣与释放、跨日到账，以及异常样例放在同一套透明规则下运行。
- 输出适合人复核的 CSV/JSON 和可选的 Excel 展示快照，并用测试和运行日志证明结果可重现。

### 不做什么 / 不声称什么

- **仅用于合成数据的 QA 演示，不构成会计、审计、税务、法律或投资意见。** 输出是规则驱动的核对线索，不是对真实账簿的鉴证结论。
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

- 实际验证环境：Windows，Python 3.13.14；金额与匹配引擎只用 Python 标准库；openpyxl 3.1.5 仅用于写可选的 xlsx。
- 若环境没有 openpyxl，或只需要 CSV/JSON，可加 `--no-xlsx`：

```text
python recon_qa.py sample_data/demo outputs/demo_csv_only --no-xlsx
```

- 容差来自每个场景的 `config.json`；临时覆盖可用 `--tolerance`（非负十进制字符串），例如 `python recon_qa.py sample_data/demo outputs/demo_tol --tolerance 0.005`。命令行值优先于场景配置。
- 换输出目录会把结果写到新目录；不要将输入和输出指向同一目录。每次运行会重建目标输出目录里的这组结果文件。
- 进程退出码：成功完成核对（即使有例外）为 `0`；输入不可用或运行错误为 `2`。**例外看摘要和清单，不靠退出码判断。**
- `python recon_qa.py --help` 可查看命令行参数。

## 3. 交付目录与文件

```text
recon_qa_demo/
├── README.md                         本说明（用途、字段、规则、样例、局限）
├── recon_qa.py                       对账引擎与 CLI，单文件；Decimal + 可选 xlsx
├── tests/
│   └── test_recon.py                 11 项 unittest：样例、边界、CLI、输出复现
├── sample_data/
│   ├── data_dictionary.json          合成输入字段说明（机器可读，中英文字段）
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
    ├── sample_run.txt                两个场景真实命令输出（最终版引擎）
    ├── test_run.txt                  真实测试命令、退出码、通过数
    ├── clean/                        7 个生成物：6 个 CSV/JSON + xlsx（或 --no-xlsx 时仅 6 个 CSV/JSON）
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

## 4. 输入字段与数据约束

详见 [`sample_data/data_dictionary.json`](sample_data/data_dictionary.json)。四个 CSV 均 UTF-8（可带 BOM），首行表头，日期 `YYYY-MM-DD`；金额为十进制字符串，不使用千分位或浮点；币种为三位大写代码。每个场景必须有四张表，`config.json` 可省略。所有标识和摘要均为虚构。

| 文件 | 字段 | 含义与约束 |
|---|---|---|
| `orders.csv` | `order_id`, `order_date`, `currency`, `customer_ref` | 合成订单主档。`order_id` 唯一且非空；用于确认事件指向的订单存在、订单与事件币种一致。`customer_ref` 使用 `SYN-CUST-...` 虚构编号。主档本身不等于已收款，本工具不对订单级收款完整性另做核对。 |
| `order_events.csv` | `event_id`, `order_id`, `event_date`, `event_type`, `amount`, `currency`, `payout_id`, `memo` | 订单层带符号财务事件及其“被哪笔 payout 纳入结算”的声明。`event_id` 重复时隔离全部副本。`order_id`、`payout_id` 必须指向有效主档；币种须与订单和 payout 一致。`memo` 可空，不参与金额。 |
| `payouts.csv` | `payout_id`, `payout_date`, `batch_id`, `amount`, `currency`, `rounding_adjustment` | 平台结算单主档，每笔 payout 一行。`payout_id` 唯一；`amount` 为正数、最多 2 位小数；`rounding_adjustment` 最多 4 位小数、可空（空按 0），是平台声明的舍入调整。`batch_id` 仅描述标签，未做批次汇总核对。 |
| `bank_deposits.csv` | `bank_txn_id`, `value_date`, `amount`, `currency`, `bank_reference` | 银行到账流水。`bank_txn_id` 唯一；到账金额为正数、最多 2 位小数；`bank_reference` 是摘要文本，只有其中与某个有效 `payout_id` 完整、区分大小写相等的 token 才算引用证据。 |
| `config.json` | `rounding_tolerance` | 可选场景参数，默认 `"0.01"`，非负、最多 4 位小数。只在订单净额与 payout 的差额有**匹配的显式舍入声明**时生效。`note` 等说明字段不参与计算。 |

事件类型与符号必须一致，`amount` 最多 4 位小数，零值无效：

| `event_type` | 对订单净额的贡献 |
|---|---|
| `sale` | 正数，加项 |
| `reserve_release` | 正数，reserve 释放转回，加项 |
| `fee` | 负数，费用，减项 |
| `refund` | 负数，退款，减项 |
| `chargeback` | 负数，拒付，减项 |
| `reserve_hold` | 负数，reserve 暂扣，减项 |

`row_refs` 中的行号是包含表头在内的物理 CSV 行号（表头第 1 行，首条数据第 2 行）。格式/标识/符号等不合规的行或全部重复副本不会被悄悄修正或并入净额；其异常写入 `exceptions.csv`，受影响层转人工复核。具体异常码随清单给出。

## 5. 对账规则（透明、可复算）

### 5.1 Decimal 与三层关系

所有金额解析、求和、差额和容差比较都用 `decimal.Decimal`，输出金额字符串保留必要精度而不经浮点二进制运算。xlsx 中的数值单元格只是显示快照，不是精确口径。

1. **订单层 → payout**：对每笔有效 payout，汇总 `order_events.csv` 中 `payout_id` 指向它、且本身有效的带符号事件，得到 `order_net`；与 `payout.amount` 比较。
2. **payout → 银行**：每条有效银行入账只凭摘要中唯一有效 `payout_id` 找对应 payout，再核对币种、金额、日期。
3. **汇总与例外**：按币种汇总有效事件净额、payout 合计、银行到账合计，并列出所有异常。汇总不是强行配平。

两个差额口径固定：`order_difference = payout_amount - order_net`；`bank_difference = bank_amount - payout_amount`。缺证据导致无法计算时留空，空白不代表 0。

### 5.2 重复、未知与缺失证据：不猜

- **重复标识**：同一 `event_id`、`bank_txn_id`、`payout_id` 等出现多行时，全部副本隔离，不做“保留第一行”或去重后照算。
- **重复事件证据的实际影响**：例如 `EV-3701` 两行均剔除，相关 payout 的订单层净额和差额留空、转人工复核；该 payout 其他有效事件可在组成表中标明为被排除的部分证据，但不会用剩余事件凑出一个“净额”。
- **事件指向未知 payout**：事件本身不并入任何 payout 或汇总，并留下例外。若与重复/无效的 payout 主档有关，相关证据在对应层转人工复核。
- **没有订单事件**：payout 不按净额 0 处理，报告 `PAYOUT_MISSING_ORDER_EVIDENCE`，净额留空；即使银行层能对上 payout 金额，订单层仍为人工复核。
- **没有银行入账 / 摘要没有有效引用**：仅列为未匹配，不按金额接近、同日、唯一可能对象等推断归属。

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

容差只用于上表有匹配声明的订单层舍入，不用于银行到账金额，不用于无声明的小额差异，不用于币种差异，也不用于把缺失金额补成某个值。`--tolerance` 覆盖配置后仍受同一规则约束。

### 5.4 payout ↔ 银行：只看摘要里的有效引用 token

1. 对 `bank_reference` 提取 ASCII token：`[A-Za-z0-9_-]+`。token 与有效、非重复的 `payout_id` **区分大小写、完整相等**才算引用。例如 `PAYOUT:P-2001` 含有效引用 `P-2001`；`COUNTER CREDIT 1031` 没有有效引用。
2. 无任何有效引用 → `BANK_MISSING_REFERENCE`，银行行 `UNMATCHED`，payout 不凭空绑定。引用多个不同的有效 payout → `BANK_AMBIGUOUS_REFERENCE`，相关层转人工，不靠金额选一个。引用到无效或重复的 payout 主档 → `BANK_PAYOUT_EVIDENCE_INVALID`。
3. 多条不同银行流水都唯一引用同一 payout → `BANK_MULTIPLE_REFERENCES`；重复的银行流水标识 → `DUPLICATE_BANK_TXN_ID`。重复/多引用均转人工，不挑选“合适的一条”；其他因此无法确认归属的有效行也可标 `BANK_PAYOUT_EVIDENCE_BLOCKED`。
4. 唯一有效引用落地后：币种不一致 → 人工复核，不跨币种直接比较；币种一致但金额不等 → `BANK_AMOUNT_MISMATCH`（银行层人工复核，差额 `bank - payout`，不对银行到账使用舍入容差）；到账早于 `payout_date` → `BANK_PREDATES_PAYOUT`，人工复核。
5. 到账日期不早于 payout 日期且币种金额都一致 → `MATCHED`，`lag_days = value_date - payout_date`，允许同日或跨任意多日到账，日期差只展示，不设到账时限、不据此判定真实所有权或推定未到账原因。
6. 没有任何唯一有效银行入账的 payout，在银行层另列 `PAYOUT_BANK_UNMATCHED`（`layer=bank`），`bank_status=UNMATCHED`。

### 5.5 两层独立与“完全核平”口径

`payout_reconciliation.csv` 中每笔 payout 同时带订单层与银行层状态。**银行 `MATCHED` 只表示银行到账与这张 payout 结算单的声明一致，不表示订单层也已核平。** 同理，订单层精确也不代表银行到账无误。两层各报各的例外，必须同时通过才算该笔整体核平。

- `order_status`：`MATCHED_EXACT` / `MATCHED_WITH_ROUNDING` / `MANUAL_REVIEW`。
- `bank_status`：`MATCHED` / `UNMATCHED` / `MANUAL_REVIEW`。
- `summary.json.fully_reconciled == true` 的严格门槛：至少有一笔 payout；例外总数为 0；每笔 payout 的 `order_status == MATCHED_EXACT` 且 `bank_status == MATCHED`。因此带任何 `MATCHED_WITH_ROUNDING` 的样例即使没有例外，也不会被标为完全核平；人工复核的舍入证据通过其他视图展示。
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

`demo` 在 `clean` 的 4 笔正常 payout/到账之上，增加可解释的虚构异常：15 个订单、34 条事件原始行（31 条有效）、11 笔 payout、12 条银行入账。没有修改 clean 的值来制造“干净”，也没有用容差硬凑核平。

实际运行摘要（[`outputs/demo/summary.json`](outputs/demo/summary.json)）：`fully_reconciled=false`；payout 共 11 = 精确 6 + 声明舍入匹配 1 + 订单层人工复核 4；payout 的银行状态为匹配 9 + 未匹配 1 + 人工 1；银行原始 12 行/12 个 ID，匹配 9 行、未匹配 2 行、人工复核 1 行；`exceptions_total=9`。USD 汇总：有效事件净额 `957.395`，payout 合计 `986.41`，银行到账合计 `1051.72`。异常场景的三项控制总额不相等是待查事实，不是目标恒等式。

### 7.1 已正确自动匹配、但并非“全部核平”的情形

- **P-3001 声明舍入匹配**：有效事件 net = sale 33.335 - fee 0.50 = `32.835`；payout = `32.84`；声明 `rounding_adjustment=0.005`；差额 `+0.005` 与声明吻合且 `|0.005| <= 0.01`，订单层 `MATCHED_WITH_ROUNDING`。银行 TXN-D001 到账 32.84，显式引用 P-3001，银行层 `MATCHED`。不生成例外，但保留原始差额；该笔计入 `rounding_applied_count=1`，不计入 `payouts_exact`。
- 其余 6 笔订单层精确的 payout 是 clean 的 P-2001～P-2004，以及 P-3004（96.90）、P-3005（50.30）。

### 7.2 九条例外（逐条对应 `outputs/demo/exceptions.csv`）

| 例外 ID | 层 / 异常码 | 记录 | 观察到的证据与影响 |
|---|---|---|---|
| EX-0001 | orders / `DUPLICATE_EVENT_ID` | EV-3701，行 32、33；关联 P-3007 | `EV-3701`（sale 21.00）两行重复，两副本均隔离，不取一条照算。P-3007 订单净额与差额为空，`order_status=MANUAL_REVIEW`；另一有效费用 EV-3702 -0.65 仅作为被排除的部分证据展示，不产生猜测净额。银行 TXN-D006 到账 20.35 显式引用 P-3007，银行层可 `MATCHED`，订单层仍人工。 |
| EX-0002 | orders / `EVENT_UNKNOWN_PAYOUT` | EV-3901，行 35；O-3007 / P-9999 | 事件声明 sale 25.00 属于不存在的 P-9999；不并入任何 payout，不进入有效事件净额。 |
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
| `summary.json` | 机器可读总览：`schema_version`、`data_origin`（合成演示标记）、`fully_reconciled`、`rules`（本次容差等规则）、`counts`、`amounts_by_currency`、`input_sha256`（输入文件指纹，方便审计复算用的是哪份数据）。 |
| `summary.csv` | 同摘要的 `section,metric,value,note` 长表，便于筛选和展示，不替代精确 CSV/JSON。 |
| `payout_reconciliation.csv` | 每个出现过的 payout_id 一行，包括主档重复/无效而被阻断的记录（这类记录转人工复核）；含 `payout_amount`、`order_net`、`order_rounding_adjustment`、`order_difference`、`order_status`，以及唯一银行匹配/摘要证据 `bank_txn_id`、`bank_value_date`、`bank_amount`、`bank_difference`、`bank_lag_days`、`bank_status`、`event_ids`、中文 `detail`。空白表示缺证据、无关或无法计算，不等同于零。 |
| `bank_matches.csv` | 每条有效银行入账一行；含原始摘要、命中的 `referenced_payout_id`、payout 日期/金额、差额、`lag_days`、状态及说明。无有效引用或无法匹配时对应 payout 字段为空。 |
| `order_components.csv` | 订单层组成明细，按 payout、订单、事件类型与金额聚合计数；包含有效组成和被隔离/排除证据的标记，便于从净额追到原始事件。 |
| `exceptions.csv` | 人工复核/例外队列：`exception_id`、`layer`、`code`、`severity`、`record_id`、`related_id`、`row_refs`、`currency`、`expected_amount`、`actual_amount`、`difference`、`description`、`review_action`。缺失证据时金额可空，说明和下一步动作逐条给出。 |
| `recon_qa_demo.xlsx` | 可选的展示快照；有 `Summary`、`Payout_Recon`、`Bank_Matches`、`Exceptions`、`Order_Components` 五个工作表，无公式/宏，便于人阅读和筛选。 |

`summary.json` 中用于验收的关键计数包括 `orders_valid_unique`、`order_events_valid`、`payouts_exact`、`payouts_with_declared_rounding`、`rounding_applied_count`、`payouts_order_manual_review`、`bank_matches` 等，完整键以生成文件为准。精确口径以 CSV/JSON 的十进制文本为准；xlsx 数值单元格是格式化后的展示快照。

## 9. 测试、真实运行日志与可复现性

执行命令：

```text
python -m unittest discover -s tests -v
```

真实结果：退出码 `0`，**Ran 11 tests in 2.436s，OK**（11 通过，0 失败，0 错误）。原始记录见 [`outputs/test_run.txt`](outputs/test_run.txt)。覆盖范围：

1. 干净对照组完全核平、带符号组成事件与净额。
2. 异常演示场景的 9 条例外及不按金额猜银行归属。
3. 舍入：有匹配声明、无声明的小额差异、覆盖容差、声明与实际差额不一致/超容差。
4. 银行引用：空/自由文本缺失引用、多有效引用歧义、大小写区分。
5. 多银行流水引用同一 payout、重复银行流水标识、阻断性例外。
6. 重复 payout 主档、无效带符号事件导致人工复核且不污染汇总。
7. 银行早于 payout、币种不一致、金额差异的独立处理；多币种分开汇总。
8. xlsx 快照可读、五个工作表与行数符合预期、无公式、例外码和关键金额/状态与预期一致。
9. 同一环境重跑，7 个输出文件（含 xlsx）字节级一致。
10. CLI 退出码、`--no-xlsx` 以及非法输入失败处理。
11. `Decimal` 金额序列化不含浮点尾差。

最终引擎的真实样例运行日志见 [`outputs/sample_run.txt`](outputs/sample_run.txt)。关键输出：

```text
# clean
fully_reconciled=true payouts=4 exact=4 rounding=0 order_manual=0 bank_matched=4 bank_unmatched=0 bank_manual=0 bank_rows_matched=4 bank_rows_manual=0 exceptions=0
USD: valid_events_net=677.21 payouts_total=677.21 bank_deposits_total=677.21

# demo
fully_reconciled=false payouts=11 exact=6 rounding=1 order_manual=4 bank_matched=9 bank_unmatched=1 bank_manual=1 bank_rows_matched=9 bank_rows_manual=1 exceptions=9
USD: valid_events_net=957.395 payouts_total=986.41 bank_deposits_total=1051.72
```

两次真实 CLI 运行退出码均为 `0`。已重新打开最终输出核验：`outputs/clean/summary.json` 的 `fully_reconciled=true`、`exceptions_total=0`；`outputs/demo/exceptions.csv` 为上述 9 行；两份 `recon_qa_demo.xlsx` 均由最终引擎生成。源输入、最终生成物、测试与实际日志均在本目录，无远端步骤。

## 10. 局限与未验证事项

这是可审计的最小 MVP，不是生产对账系统。边界如下：

- **仅合成数据验证**：自动化测试与手工样例都只使用本地虚构数据；未在真实支付、电商、银行或记账导出文件上验证。真实数据通常需要格式映射、脱敏、权限与异常治理，本样张不包含。
- **三层范围有简化**：只核对 payout 对其订单事件的声明净额、以及 payout 对银行显式引用入账。`batch_id` 仅标签，没有单独核对平台批次汇总总额；没有独立手续费率、费用合同、reserve 账龄或期末 reserve 余额核对。
- **币种与方向**：无汇率折算、无跨币种净额互抵；币种不符转人工。payout 与银行到账必须为正数，未支持负数/净退款 payout、拆笔到账、一次银行到账结算多笔 payout、合并摘要中同时引用多笔 payout 的自动分摊、银行手续费单列等；这些情况在数据约束或例外中体现，不自动处理。
- **日期仅作证据校验**：不按 `order_date`、`event_date` 做会计期间截止；跨日到账只记录 lag，不限制最长天数、不推定延迟原因。到账早于 payout 会人工复核。
- **重复检测仅限标识重复及引用冲突**：同一经济事件被以不同 event_id 录入两次（内容重复但 ID 不同）不会被该规则自动识别；仍需人工抽样/上游控制。系统仅隔离同一 ID 的重复副本。
- **摘要解析是保守的简单 token 规则**：必须 ASCII `[A-Za-z0-9_-]+` 且区分大小写，与有效 payout_id 完整相等。摘要若只含未知引用（如 P-8888）或空值，列未匹配；若同一摘要已明确引用唯一有效 payout，其他不能识别为有效 payout 的普通文字或未知 token 会被忽略，不会被自动判为歧义。若真实回单格式使用其他字符、大小写变体、拆行、截断或需模糊匹配，本 MVP 不识别，应人工复核或另写透明的预处理适配层。
- **匹配是机械证据关联，不是所有权鉴证**：金额、币种、日期和引用吻合只说明本地记录一致；不验证真实世界银行流水、平台结算单、订单或客户身份的真伪，不证明款款已最终不可撤销，也不替代函证、银行对账单核对或专业判断。
- **订单层与银行层刻意独立**：银行层 `MATCHED` 不等于整体核平；`fully_reconciled` 采用严格零例外、全部精确口径。若业务接受已声明舍入，需要人复核该匹配，不能把严格布尔值当作唯一业务结论。
- **xlsx 是展示层**：数值单元格是为了阅读而由精确结果生成的显示数值快照，未嵌公式以保证快照稳定；完整精度以 CSV/JSON 十进制文本为准，不应以 xlsx 浮点显示值反推精确尾差。已用 openpyxl 回读验证内容与结构，但未在 Microsoft Excel、LibreOffice 或 WPS 中逐一点击做视觉/兼容性验收；亦无 PDF、图表或美化报表。
- **确定性边界**：CSV/JSON 不含运行时间等随机内容；xlsx 固定了文档时间元数据并在本机 Python 3.13.14 + openpyxl 3.1.5 实测字节级复现。跨操作系统/Python/openpyxl 版本未验证字节一致，也未测大型数据量、性能、并发写入；这是小规模审计样张。
- **不提供会计意见**：规则阈值（默认容差 0.01、事件符号约定等）是演示参数，不是对任何实际业务应采用的会计政策或重要性水平作出建议。

本目录以外的项目、共享账本、外部平台均未修改；没有联网发布、对外发送或创建提交/邮件。
