---
name: short-term
description: 四源短线分析；②BruceGold 次日方向驱动宽基策略，展示大锅饭/多鱼本人及直播总结观点，剔除纯机构转述。
version: 5.9.1
allowed-tools: Read, Glob, Bash, Grep
argument-hint: "[YYYY-MM-DD|MMDD] [N|--window-days N] | index freeze | index review"
---

# 短线情绪逐源分析

默认输出①四源逐帖背景，②布鲁斯次日宽基方向、用户策略和大锅饭／多鱼观点对照。布鲁斯明确且条件满足的买入则策略买入；完整核读两个渠道后没有明确买入，按用户规则策略卖出／看空，标明「规则推导、非作者明确卖出」；缺源、关键 ASR 存疑或未核全不算卖出。②观点表**只剔除 `institution`**，显示 `author` 本人帖和 `quoted_other`（直播总结或转述）并标明归属；仅确认属博主本人的有方向原话计严格共振，不能仅凭直播总结、评分符号或外部转述断言其本人实时发表了同日观点。作者 0 分帖仍可显示但不计方向。同范围同目标日同号为支持、反号为反证；跨周期大盘或板块观点只作弱线索，不计严格共振或加仓依据。布鲁斯看多且有独立同口径支持、无严格反证时可考虑提高宽基多头敞口；看空共振只加强风险控制，不自动加多头仓位。严格取帖为北京时间 `P 09:30 < 发表时刻 < T 09:30` 且冻结前可得，边界、群聊无精确分钟及①历史滚动帖不流入②；视频与群聊是同一作者。旧档不可覆盖，目标开盘后不补冻，不触碰 `_prediction/`。

## 输入与预检

`/short-term [YYYY-MM-DD|MMDD] [N|--window-days N]`；N 为 1–5，默认 3。无日期用北京时间当天 MMDD，显式日期只选分析期次。

每次调用第一项操作在本 skill 目录执行：

```bash
cd /Users/melo/src-skills/src-zsxq/zsxq-quant/short-term
test -L short-term.html && test -d short-term.html || { echo '错误：short-term.html 输出软连接不存在或目标目录不可用' >&2; exit 1; }
```

断链时立即停止，不建替代目录。查找 `/Users/melo/doc-Dgf/duoyu/{MMDD}-多鱼朋友圈_2*.html` 和 `/Users/melo/doc-Dgf/zsxq_md/{MMDD}_大锅饭_2*.html`，要求同一期连续五个自然日的 final HTML；任一缺失就说明缺源，不用单源替代双源分析，也不启动抓取。布鲁斯字幕选不晚于双源期末日的最新 `*_BruceGold_字幕汇总.html`；布鲁斯群聊选不晚于该日的最新 `*_BruceGold_群聊.html`，且 `_tempfile/` 下同名原始 JSON、评分 JSON 均存在并通过解析校验。两者分别可选，缺失单独注明。报告注明源文件期次及实际生成时间；字幕是未经人工复核的 AI ASR，群聊为原文人工评分、图片未 OCR，不把二者算成不同作者。

## 逐源分析

从 `hold` 读取代码与 `#` 后的名称备注，忽略注释及空行；有持仓时运行 `.venv/bin/python code_info.py <code>...` 获取名称和最近三个**完整收盘**交易日价格。单股失败则注明不可用，不猜名称；北京时间 15:05 前不得把当日盘中价格写为收盘。持仓文件为空仍分析市场，注明持仓价格不可用。当前成交额只作上一完整交易日背景，不回填历史窗口。

```bash
.venv/bin/python rolling_forecast.py <duoyu-final.html> <dgf-final.html> \
  [--brucegold <字幕汇总.html>] [--brucechat <群聊.html>] \
  --codes <持仓代码...> --window-days <N>
.venv/bin/python extract_text.py <duoyu-final.html>
.venv/bin/python extract_text.py <dgf-final.html>
.venv/bin/python extract_text.py <字幕汇总.html> # 有字幕时
.venv/bin/python extract_text.py <群聊.html>     # 群聊三件工件齐全时
```

若无持仓代码，不运行要求 `--codes` 的滚动脚本，写明滚动统计不可用，继续逐源读帖。五日 D1–D5 生成 5-N+1 个 N 日窗口，目标日为窗口末日的下一个**自然日**，不顺延到交易日；只计窗口首日 00:00 至目标日 09:30 前的帖子。默认三日窗口按帖子自然日由近到远赋权 **1、0.8、0.6**；N=1–5 时依次延伸为 1、0.8、0.6、0.4、0.2，不因缺帖重排日期。目标日 09:30 前若有帖子沿用末日权重 1，不高于最新日。每源保留五档分布、总篇数与非零篇数；全帖及严格可比大盘的滚动均分均为 `Σ(非零帖分数×当日权重)/Σ(非零帖权重)`，0 分只计总篇数与分布、不入均分分母。严格可比大盘信号必须根据原文 `scope` 与 `timescale` 逐源判断，大盘整体且未来两个交易日才可比；日内、单日、特定板块或指数帖不得升级。**不合并来源，不生成跨源方向或评分**。群聊按消息块去重；样本很少、冲突或字幕/群聊同一作者须注明。final HTML 经事后分析，按帖时过滤不消除回看偏差；滚动表不是严格回测。

逐帖列时间、ID、态度、范围和相反证据，引用含糊 OCR 不臆造。大锅饭关键帖仅排除纯机构研报转述且锅师无独立判断或操作建议的帖子，其余包括 0 分帖全部列出；展示口径不同于滚动统计原始全部帖子。不得把板块判断称为个股直接指令。

阶段计时：对 `code_info.py`、`rolling_forecast.py`、逐源 `extract_text.py` 和 `render_report.py` 原命令加 `/usr/bin/time -p`，记录 `real` 秒；滚动脚本 stderr 另有各源解析、成交额及窗口计算耗时。人工分析记录起止时刻；未运行写“未运行”。执行日志记录计时，勿重复运行只为测时。

## 固定输出：① 多鱼/大锅饭/布鲁斯字幕/布鲁斯群聊分析

**源文件**：`{MMDD}` 期（`{start}` → `{end}`）
- 多鱼 `{duoyu_filename}`（`{duoyu_mtime}` 生成）
- 大锅饭 `{dgf_filename}`（`{dgf_mtime}` 生成）
- 布鲁斯字幕 `{brucegold_filename}`（期次 `{bruce_issue}`，`{brucegold_mtime}` 生成；缺失写“布鲁斯字幕缺源”）
- 布鲁斯群聊 `{brucechat_filename}`（三日范围 `{chat_start} → {chat_end}`，原始 JSON/人工评分 JSON 均核验；缺失写“布鲁斯群聊缺源”）

**沪深 A 股成交额**（`{prev_trade_date}` 完整收盘）：`{volume}` 亿元；不可用如实标注。

**滚动 `{N}` 日窗口**（非零帖按自然日加权；默认末日→最远日 1／0.8／0.6，N=1–5 依次延伸至 0.2；目标日盘前帖按末日权重 1）

| 窗口 | 多鱼加权均分 | 大锅饭加权均分 | 布鲁斯字幕加权均分 | 布鲁斯群聊加权均分 |
|---|---|---|---|---|
| `{w}` | `{duoyu_avg}`（非零 `{n}`/总 `{m}` 篇） | `{dgf_avg}`（非零 `{n}`/总 `{m}` 篇） | `{brucegold_avg}`（非零 `{n}`/总 `{m}` 篇） | `{brucechat_avg}`（非零 `{n}`/总 `{m}` 块） |

均分栏均填加权非零均分，样本数与五档分布不加权；无方向帖写「无方向信号（非零 0/总 M 篇）」；缺源写“—”。窗口结束后的次日 09:30 仅是原脚本的帖时截止条件，不再作为预测目标列展示；截止日超出源 HTML 范围时仍须注明盘前帖子不可见。没有合格输入就写明原因。
①正文只保留解读表格必需的极短说明：五档顺序、可见数据截止时刻和未覆盖的盘前时段。源文件生成时间已在文件清单，统计已在表格、归属限制已在逐帖范围中时，不要复述成大段方法说明或逐源总结；旧档冻结方法和来源时间以②为准，不在①重复。分析计时保留在执行记录和终端报告，不写进日报正文。

**大锅饭关键帖（剔除纯机构研报转述）**
原文 HTML：`{dgf_html_path}`

| 时间 | 标题 | 分数 | 范围 | ID |
|---|---|---|---|---|

**多鱼关键帖（全部）**
原文 HTML：`{duoyu_html_path}`

| 时间 | 标题 | 分数 | 范围 | ID |
|---|---|---|---|---|

**布鲁斯字幕关键帖（全部）**
原文 HTML：`{brucegold_html_path}`（缺源写“布鲁斯字幕缺源”）

| 时间 | 标题 | 分数 | 范围 | ID |
|---|---|---|---|---|

**布鲁斯群聊关键块（全部）**
原文 HTML：`{brucechat_html_path}`（缺源写“布鲁斯群聊缺源”）

| 时间（未标时不推断） | 内容摘要 | 分数 | 范围/期限 | 块 ID |
|---|---|---|---|---|


**冲突/反向**：`{conflicts}`（具体时间与 ID；无冲突写“无”）。

**持仓近期价格**（已完成交易日，获取失败时注明）

| 代码 | 名称 | `{d1}` 收 | `{d2}` 收 | `{d3}` 收 | 三日累计 |
|---|---|---|---|---|---|

①仅逐源分析；②是独立冻结的 BruceGold 买卖判断与跨源共振，不再显示逐源沪深300收盘方向表。绝对源 HTML 路径用反引号保留，供网页留档生成可点击链接。

## 每日 HTML 留档

将与终端一致的① Markdown 写入临时文件，执行 `.venv/bin/python render_report.py <临时报告.md> short-term.html/{MMDD}_short-term.html`。渲染器原子替换同日页面；仅成功后清理同日旧版带 HHMM 的 HTML，失败保留旧页并报告错误。只清理本次临时 Markdown，**不触碰其他日期、`_prediction/` 或反馈档案**。

对于今天的正常调用，在①生成后且输出前，根据 `trade_cal` 确认前一完整交易日 P 与目标交易日 T。目标日 09:30 前可首次冻结；过早冻结不可更新，须注明之后至开盘未见的新帖。②只取 `P 09:30 < 发表时刻 < T 09:30` 且冻结时源 HTML、群聊 JSON 与评分侧车均已保存的材料。新的无买入策略使用**独立、不可覆盖**的 `short-term.html/_trade_action_policy/T/close_signal.json` 作为点时证据快照：`close_signal.py freeze T --archive short-term.html/_trade_action_policy --duoyu ... --dgf ... --brucegold ... --brucechat ...`；再以同根目录 `trade_action.py freeze T --archive short-term.html/_trade_action_policy --close-signal short-term.html/_trade_action_policy/T/close_signal.json --reviewed <人工核对JSON>` 冻结策略。该目标已有策略档案时只读，不重冻；旧 `_index_trend/T` 和旧 `_trade_action/T` 均不得覆盖。09:30 后不能补冻，交易日 09:30–15:05 不以未收盘行情冻结下一日。显式历史期次不补冻；①与②的源文件版本和时刻分别注明。

②展示目标日、严格窗口及实际冻结时刻、布鲁斯方向原话与策略买入／卖出／资料不足、两源逐帖方向证据、同向／反向及范围期限不足的分层结论。`trade_action.json` 保留买卖原话级判断；另冻 `stance_resonance.json` 承载作者看多看空观点级核读和逐源量化，**不回写行动档案**。两种口径并列：观点同号可验证方向，即使对照帖没有明确交易指令；跨周期与板块线索单列且不升级为次日宽基共振。未冻结的材料不得以①当下分析填充②；字幕时间必须保留时区和秒，群聊无精确分钟排除；不展示旧沪深300收盘方向表。
② HTML 不重复输出目标日期、开区间定义、逐源保存时间或评分方法长段：目标日期放标题一次，正文仅保留实际行动冻结时刻与后续盘前未纳入提示；完整买卖判定理由以可展开的「判断依据」保留，原话及其发布时间在证据行。立场层只保留独立审阅冻结时间、逐源同口径统计和逐帖表；已在①源文件清单列过的保存时间不要重复。精确窗口与工件哈希仍保存在不可变 JSON，不因简化页面删除。生成 HTML 不附与后续②更新不同步的初版渲染时间页脚。

### BruceGold 主判断与跨源时间共振（②中独立展示）

**先判资格、再给策略行动**：核读字幕原文及时间码、群聊逐块原文与评分侧车，确认作者本人是否针对 T 的 A 股宽基敞口明确要求买入／加仓，条件是否满足。所有可评分、时间可证的布鲁斯帖均纳入「有无买入触发」审阅，不以分数代替原话；明确买入成立时策略买入，否则在双源材料齐全、无关键 ASR 歧义且全量核读后按用户规则策略卖出。策略卖出**不等于**作者本人明确卖出，必须标清推导依据及全量审阅 ID；只有作者明确偏空的同范围同期限原话，才能进一步与其他来源的卖出观点核验共振。条件未满足、历史复盘、纯板块机会、来源缺失或同作者未澄清冲突时不得伪造买入与独立支持。

**观点共振与交易指令分层**：先确认布鲁斯本人同目标日宽基看多／看空原话，再人工审阅窗口内大锅饭和多鱼全部候选 ID（含 0 分、机构及直播总结），在不可变 JSON 留下发言归属、评分、引文与排除原因。**②观点表展示 `author` 与 `quoted_other`，只剔除 `institution`**；保留发言归属列，将直播总结/转述与本人原帖区分。逐源标出展示数/总审阅数及本人原帖数；仅可明确归属本人且同范围同目标日的非零观点计严格同向／反向及等权均分。春节前修复相对次日看空属跨周期弱反向，科创偏多属板块弱反向，均不能冒充次日宽基反证。本人 0 分及转述内容可见但不能自动升级成交易指令。共振可见时刻取原话发表与文件保存最大值，不能回填到发布时间。

②以行动与共振表作为唯一预测区，每源一行，该行列出每条原话的发表时刻及 ID：

| 来源 | 目标交易日 | 结论 | 原话／发布时间与范围期限条件 | 该源与 BruceGold 共振可见时刻 |
|---|---|---|---|---|

大锅饭和多鱼的②对照表保留本人原帖及标注归属的直播总结／转述；只剔除机构研报帖。全量候选（包括被剔除机构）仍在 `stance_resonance.json` 审阅留档，绑定来源及行动快照哈希。缺本人同口径方向时显示「无严格共振」，不能把直播总结的转述时间或两源都没买入当作本人同向证明。

新版无买入策略的临时人工评审 JSON 包含 `target`、`policy:"no_explicit_buy_is_sell_v1"`、`reviewed_bruce`（逐项 `source`、`id`、`reviewed:true`、`view:"buy"|"bearish"|"neutral"`，覆盖快照中两渠道**全部**有精确时间的合格 ID）、`primary:{"action":"sell","reason":"明确标记规则推导，非作者卖出指令","evidence":[]}` 与 `comparisons:{"dgf":{"stance":"not_comparable","evidence":[]},"duoyu":{"stance":"not_comparable","evidence":[]}}`。只要任何已核读项有明确买入，不得走无买入策略卖出；缺一渠道或未核全也不得冻结。若要声称卖出共振，`primary.evidence` 必须引用窗口内已评为 `bearish` 的布鲁斯本人同目标日大盘原话，其他源必须有独立同范围、同期限、同条件且 `quote_verified`、`speaker_owned` 均为 true 的卖出原话；仅无买入或中性沉默不产生共振。已有明确买入时按原显式行动评审格式冻结买入；不存在合格证据时不能将资料缺口写成看空。程序验证冻结 ID、交易日历、来源时刻、工件哈希及可得性，人工核读语义仍是必要步骤。实际调用：

```bash
.venv/bin/python trade_action.py freeze YYYY-MM-DD \
  --archive short-term.html/_trade_action_policy \
  --close-signal short-term.html/_trade_action_policy/YYYY-MM-DD/close_signal.json \
  --reviewed <本次人工核对的临时JSON>

```
行动档冻结后，另准备一次性人工审阅 JSON：`bruce_anchor` 指向已冻结布鲁斯本人下一交易日宽基多空原话（`source`、`id`、`direction`、`quote` 与行动档原话一致）；`sources.dgf`、`sources.duoyu` 各覆盖证据快照 `reviewable_posts` **所有 ID**。每条填精确 `published_at`、原始 `score`/`source_scope`/`source_timescale`、`speaker`（author/quoted_other/institution）、原帖 `quote`、审阅期限 `horizon`（target_session/longer_term/unclear）、`relation`（same_scope_support/same_scope_oppose/cross_horizon_opposite/sector_opposite/context）、不空的 `reason`。严禁把纯机构、0 分、板块或跨周期观点写成同口径支持/反证。然后运行 `.venv/bin/python stance_resonance.py freeze T --close-signal short-term.html/_trade_action_policy/T/close_signal.json --trade-action short-term.html/_trade_action_policy/T/trade_action.json --reviewed <本次立场审阅JSON> --archive short-term.html/_trade_action_policy`；该文件只能首次写入，失败时保留已冻结行动档，不伪造观点层结果。

已有旧式 `close_signal.json` 或旧 `_trade_action/T` 不等于新版无买入策略；目标尚未开盘且 `_trade_action_policy/T` 尚不存在时，才可按新的实际时刻另冻**一次**策略档案，不得冒充旧档当时已预测。买卖行动没有已验证成交价或收益，不称为交易命中率。

① HTML 写入成功后，优先选择 `short-term.html/_trade_action_policy/T/close_signal.json`，其次 `_trade_action/T` 和 `_index_trend/T`（均只读），执行 `.venv/bin/python index_report.py attach short-term.html/{MMDD}_short-term.html <所选快照>`；三处均无档案用 `index_report.py status` 写明原因。同目录有已冻结 `stance_resonance.json` 时，②在动作后展示逐源观点量化及候选帖排除原因；缺失时标「观点层未建立」，不能假称没有分歧。终端列出布鲁斯方向、策略动作、大锅饭/多鱼严格同向反向和弱线索；不输出旧沪深300逐源方向。渲染失败保留之前有效页面。

## 行动证据快照与历史档案

`_trade_action_policy/T/close_signal.json` 是来源 ID、时间和文件哈希的点时快照，`trade_action.json` 是动作档，`stance_resonance.json` 是**另一个时间点**完成的观点层量化；三者分别保留实际冻结时刻，晚于动作档审阅的观点不得声称当时已形成共振。旧命名的逐源情绪字段不进入②交易判断。历史 `_index_trend/T`、`_trade_action/T` 只读，结算仍按原方法且不得冒充买卖收益；不运行 `index_trend.py`，不修改 `_prediction/`。
