---
title: Billing Credit Domain Terminology
status: accepted
owner_surface: backend
last_reviewed: 2026-12-15
canonical: true
---

# Billing Credit Domain Terminology

## 目的

本文定义 AI-Shifu 积分与计费体系的产品术语、代码映射和 Billing-R
重构边界。本文已固化当前确认的产品规则，不依赖仓库外本地资料作为
review 前置条件。

本文优先表达产品目标和标准术语，再单独说明当前实现、已知差距和未来方案。
后续代码重构不得把当前实现细节反向解释成产品规则。

## 产品术语

| 产品术语 | 英文术语 | 产品定义 | 当前代码映射 |
| --- | --- | --- | --- |
| 积分 | Credits | 平台虚拟货币。老师购买、获得并消耗积分。 | `CreditLedgerEntry.amount`、bucket 积分字段、wallet 快照字段 |
| 账户 | Account | 存放老师所有积分的账户。 | `CreditWallet`。内部 `Wallet` 命名、API 字段和数据库标识暂保留，不做大规模重命名。 |
| 余额 | Balance | 老师当前可消耗的积分总数，包含有效期内可独立使用的积分，排除冻结和已预留的积分。 | `CreditWallet.available_credits` 是快照，使用前按积分桶重新判断资格。 |
| 积分桶 | Credit Bucket | 当前实现中承载一批积分来源、余额、可用窗口和消费优先级的技术投影。 | `CreditWalletBucket` |
| 账本 | Ledger | 积分变动审计记录。 | `CreditLedgerEntry`。长期方向是 append-only ledger，加显式 grant/allocation 状态。 |
| 积分套餐 | Plan | 面向老师的周期性订阅商品。每个周期提供套餐积分。 | `BillingProduct.product_type` 为 `BILLING_PRODUCT_TYPE_PLAN`，标签为 `plan`。 |
| 积分包 | Credit Pack | 一次性购买的积分商品。积分包积分不因订阅失效或套餐周期结束而过期。 | `BillingProduct.product_type` 为 `BILLING_PRODUCT_TYPE_TOPUP`，标签为 `topup`。 |
| 老师 | Teacher | 建课、付费和管理课程的人。 | 通常对应 `creator_bid` 或课程负责人归属。 |
| 学员 | Learner | 学习课程的人。 | learning usage 的触发用户。 |
| 使用场景 | Usage Scene | 记录调用用途，与是否计费、付款人及费率分开。 | `usage_scene`，学习、预览、调试、试用、发布、画像、网关、系统。 |
| 订阅 | Subscription | 老师与积分套餐之间的合同关系。 | `BillingSubscription` |
| 续订 | Renew | 购买同档下一周期。 | renewal order、renewal event |
| 升级 | Upgrade | 切换到高档套餐。立即升级时旧套餐剩余积分合并到新套餐周期，按全价支付，已排队的套餐顺延。 | `subscription_upgrade` order |
| 降级 | Downgrade | 预购低档套餐，到已有套餐全部结束后生效。 | preorder metadata、downgrade effective renewal event |
| 预购 | Preorder | 提前购买之后生效的套餐。任何档位都可以预购，可同时有多笔等待生效。 | paid order with preorder metadata |
| 堆叠 | Stack | 新套餐排在已有套餐（含已排队套餐）之后生效，生效前积分保持冻结，各套餐按自己的有效期扣减。自购、运营发放、邀请奖励规则相同。 | `plan_queue.py`、reserved grant ledger entry |
| 重叠 | Overlap | 新套餐立即生效。原套餐剩余积分的有效期顺延到新周期结束，到期日取两者中较晚的一个，已排队的套餐整体顺延。自购时只用于升级：更高档，且周期不早于当前周期结束。 | `subscription_upgrade` / `subscription_start` order、`credit_grant_windows.py` |
| 套餐队列 | Plan Queue | 一个自管订阅下已支付、尚未生效的套餐，从当前周期结束时间起首尾相接。`next_product_bid` 指向队首。 | `plan_queue.py` |
| 自动续订 | Auto-renew | 系统自动续订。 | renewal task / provider renewal settings |

中文产品文档和用户文案中不应把“老师”泛称为“创作者”，不应把“积分包”称为
“充值包”，不应把“续订”称为“续费/续购”。

## 积分类型

| 积分类型 | 产品规则 | 当前代码映射 |
| --- | --- | --- |
| 套餐积分 / Plan Credits | 与当前套餐周期绑定。周期结束未用完的套餐积分过期，不累计到下个周期。立即升级时，旧套餐剩余积分合并到新套餐周期。 | `CREDIT_BUCKET_CATEGORY_SUBSCRIPTION` |
| 积分包积分 / Pack Credits | 一次性购买后进入账户。积分包积分本身不过期；没有有效积分套餐时冻结/不可消耗；恢复有效积分套餐后解冻/恢复可消耗。 | `CREDIT_BUCKET_CATEGORY_TOPUP` |

正常付费用户的消耗顺序是：

```text
套餐积分 -> 积分包积分
```

试用、赠送和人工发放描述积分来源。新老师试用通过 0 元套餐订单发放套餐积分。
活动奖励（`campaign_bonus`）也要按实际业务归属划分为套餐积分或积分包积分。
审计历史数据时要保留原始桶类别和来源，尤其是历史 `free` 桶。

[扣减规则](../../src/api/flaskr/service/billing/bucket_categories.py)先通过
`wallet_bucket_requires_active_subscription` 判断哪些桶需要有效套餐，再按运行时类别
对符合条件的桶排序。
归入积分包的桶都需要有效套餐。其余桶中，人工发放（`manual`）、赠送（`gift`）
和历史 `free` 桶可在自身有效期内独立使用，即使扣减顺序与套餐积分相同。
老师的积分明细将这些可独立使用的余额单列为「赠送积分」。该展示分类沿用现有资产归属、扣减顺序和流水来源。

## 积分生命周期与审计动词

| 生命周期动词 | 英文术语 | 产品含义 | 审计展示方向 | 当前实现落点 |
| --- | --- | --- | --- | --- |
| 购买 | Purchase | 用户购买积分套餐或积分包。购买是原因，不是积分入账结果。 | 订单和支付记录。 | order / checkout / provider state |
| 充值 | Top-up | 购买完成后，积分进入老师账户的结果。 | 正向入账变动，如购买积分套餐后套餐积分入账、购买积分包后积分包积分入账。 | grant ledger、bucket available/reserved 增加、wallet snapshot 刷新 |
| 消耗 | Usage | 使用积分完成学习、预览、调试或试用等任务。 | 负向变动，关联操作人和具体操作。 | usage settlement、consume ledger、bucket consumed 增加 |
| 过期 | Expired | 套餐周期结束后，未用完的套餐积分过期。 | 负向系统变动，操作名称可为“套餐到期清零”。 | expire ledger、subscription bucket available 减少、expired 增加 |
| 冻结 | Frozen | 没有有效积分套餐时，积分包积分不可用。冻结不是扣除，积分包余额仍归老师所有。 | 可展示为不可用/冻结状态，不应减少拥有的积分包余额。 | 当前主要由 eligibility/admission 投影表达，尚无独立 frozen mutation。 |
| 解冻 | Unfrozen | 恢复有效积分套餐后，积分包积分恢复可用。 | 可展示为恢复可用状态，不应重复充值。 | 当前主要由 eligibility/admission 投影表达，尚无独立 unfrozen mutation。 |
| 退还 | Refund | 任务失败或纠正时返还积分。 | 正向变动，尽量关联原消耗记录。 | refund ledger、bucket/wallet adjustment path |
| 合并 | Merge | 立即升级时，旧套餐剩余积分并入新套餐周期。 | 正向或 realignment 事件，体现升级透明度。 | upgrade transition、bucket realignment、grant/expire handling |

用户购买入口不使用 top-up / recharge 语义；但“充值”可以用于生命周期和审计语境，
表示购买完成后的积分入账结果。

部分计费操作会先预留积分（`hold`），再确认消耗（`consume`）或释放预留（`release`）。
释放预留只撤销本次占用。它与订阅恢复时解冻积分包、消耗后退还积分含义不同。

## 套餐订购与预购积分规则

- 新购积分套餐：支付成功后立即开始新订阅周期，并使该周期套餐积分入账。
- 续订预购：当前周期不变；到期切换时旧周期套餐积分过期，新周期套餐积分入账。
- 降级预购：当前周期不变；到期切换时旧周期套餐积分过期，新套餐周期开始。
- 立即升级：新套餐立即生效，旧套餐剩余积分合并到新套餐周期。
- 积分包：一次性购买，不创建新订阅。老师自助下单和消耗积分包积分时都需要有效套餐。

## 当前实现映射与重构注意事项

当前系统会用多张表共同表达一份积分事实：

| 实体 | 当前职责 | 重构注意事项 |
| --- | --- | --- |
| `BillingOrder` | 支付和购买事实，包括预购 metadata。 | 继续作为 paid evidence 和订单快照来源。 |
| `BillingSubscription` | 当前套餐合同和周期窗口。 | 周期推进应逐步收口到统一 transition service。 |
| `BillingRenewalEvent` | 周期边界任务、续订、重试和补偿事件。 | 终态事件不得被普通 lifecycle sync 覆盖。 |
| `CreditWallet` | 账户的 available/reserved 快照。 | 这是投影，必须能由 bucket/allocation 重新计算。 |
| `CreditWalletBucket` | 当前实现的余额、来源、有效窗口和优先级投影。 | 长期方向是 allocation/cycle 更清晰，避免跨订单/跨周期复用。 |
| `CreditLedgerEntry` | 审计流水，同时临时承载部分 grant 当前状态。 | 长期方向是 ledger append-only，当前状态迁出到显式模型。 |

积分包桶的 `effective_to` 表示可消费窗口的结束时间。窗口结束时，
[过期扫描](../../src/api/flaskr/service/billing/wallets.py)保留积分包桶内的余额。
若老师在扫描截止时仍有有效套餐，系统跳过该积分包触发的快照刷新。
若没有有效套餐，系统会重新计算账户快照，仅在可用或预留积分发生变化时写回。
[付费套餐周期生效](../../src/api/flaskr/service/billing/cycle_state_transitions.py)时，
系统将符合条件的积分包桶的可消费窗口重新对齐到新周期。

启用计费后，[使用前检查](../../src/api/flaskr/service/billing/admission.py)先筛选
未删除、状态为 `active`、可用余额大于零且当前处于有效窗口内的桶。只要有一个桶
满足订阅条件或可独立使用，检查就通过。否则按以下规则返回错误。

- `server.billing.creditInsufficient`：没有桶通过初筛。例如，唯一的积分包桶已过使用窗口，桶内仍有余额。
- `server.billing.subscriptionInactive`：通过初筛的桶都依赖订阅，老师当前没有有效套餐。
  例如，积分包仍在使用窗口内，但订阅已失效。

没有有效订阅时，若仍有通过初筛且依赖订阅的套餐桶，应排查异常或历史兼容数据。
独立有效的人工发放积分不属于这种异常。

## Billing-R 重构边界

Billing-R 系列必须按可独立合入的小 PR 推进。每个 PR 合入后都必须保持系统安全，
不能留下“必须等下一个 PR 才正确”的中间状态。

以下各阶段描述重构目标。现有实现中，`credit_mutations.py` 已支持将预留的续订积分转为可用积分，
`credit_audit.py` 提供只读诊断，`cycle_state_transitions.py` 负责付费周期状态更新。
`credit_grant_allocation_views.py` 仅从现有数据构建只读视图。发放状态仍保存在账本
元数据中，R5 的独立持久化模型和只追加账本尚未落地。

### R0：术语与领域边界

- 定义产品术语和当前代码映射。
- 明确哪些代码命名暂不重命名。
- 明确审计和后续 allocation/ledger 方向。
- 不改变 runtime 行为。

### R1：Credit Mutation / Grant Transition

- 引入低层积分状态转换 helper。
- 返回结构化结果，包括 expected amount、moved amount、completed、failure reason。
- 先迁移 reserved grant activation 等小路径，再逐步覆盖 reserve、void、absorb、expire、refund、consume。
- 除非单独说明，不改变事务归属和业务行为。

### R2：不变量审计与诊断

- 先建立只读诊断模型，不继续扩散事故专用 repair。
- 覆盖 wallet/bucket 汇总不一致、bucket 金额不守恒、overdue reserved grant、expire projection drift、subscription-cycle/bucket-window mismatch。
- 证据不足的异常进入 manual review，不自动修复。

### R3：Cycle Transition

- 统一 subscription 周期推进、due reserved grants 激活、旧周期套餐积分过期、积分包冻结/解冻资格、renewal event 终态。
- 按调用入口逐步迁移，避免 renewal 和 repair 走出不同语义。

### R4：事务与并发协议

- 明确事务归属、锁顺序、可重试冲突和 fail-closed 场景。
- MySQL 双会话并发测试、deadlock retry、wallet CAS retry、settlement lock 行为统一归入这里。

### R5：Allocation Model And Append-Only Ledger

- 引入显式 `CreditGrant` 或 `CreditAllocation` 状态。
- 把 grant 当前状态从 ledger metadata 中迁出。
- 新 allocation 不再依赖 subscription-aligned `effective_to` 表达积分包所有权过期。
- 停止新数据跨订单、跨周期复用 pooled bucket。
- 历史 pooled bucket 保持兼容读取，不一次性迁移全部历史。

## 测试要求

| 变更类型 | 验证要求 |
| --- | --- |
| R0 docs-only | `python scripts/check_repo_harness.py` 和文档 review。 |
| 行为不变 helper 抽取 | targeted billing tests + full `tests/service/billing/`。 |
| 真实写路径迁移 | 对应业务回归、full billing tests；如影响 repair 候选，再跑 dry-run。 |
| 周期转换变更 | 续订、预购、升级、过期、campaign bonus、referral renewal、repair dry-run/apply 回归。 |
| 数据模型变更 | migration review、兼容读、dual-write/backfill 计划、合入后 dry-run/audit。 |

## 非目标

- 不一次性重写 billing。
- 不立即把所有 `Wallet` 符号重命名为 `Account`。
- 不把 Event Sourcing 作为第一步。
- 不一次性迁移全部历史 ledger 和 bucket。
- 不把 Redis 锁作为最终正确性保障。
- 不对证据不足的数据做自动修复；必须进入 manual review。
