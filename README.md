# 评价证据完整性审查

供独立的消费履约、评价调查及评分复核人员使用的本地工具。使用合成商家、消费者代号及文本。评分受履约凭据、按条裁决与申诉决定约束，相似文本和星级只是调查线索。系统没有线上平台接入、发帖或账号创建功能。

## 使用与验收

运行环境为 Python 3.11.2，使用标准库和 SQLite。

```sh
python3 -m reviewguard --help
python3 -B -m unittest discover -s tests -v
python3 -m compileall -q reviewguard
python3 -B -m reviewguard.demo
```

演练为三个已核验消费主体接收评价。相似度达到复核要求时评分保持原值，审查员依据单条独立核验排除一项。经独立申诉复核后恢复，并以历史游标核实先后发布的两种评分。

`python3 -B -c "from pathlib import Path; import tempfile; from reviewguard.demo import split_order_exercise; from reviewguard.contract import encode; d=tempfile.mkdtemp(); print(encode(split_order_exercise(Path(d)/'desk')))"` 演练一笔订单的两次独立履约。

## 一笔订单的分次履约

一笔消费凭据（订单）可以登记多个相互独立的服务分项，分项以 `id` 加 `service` 区分，同一凭据下各分项的商家与消费者必须一致。

- `register-delivery` 可对同一 `id` 重复登记不同 `service`；履约时刻允许是预约的未来时点，表示分项已登记但尚未完成。
- 评价按**订单分项**绑定，而不是按整张凭据。同一条已核贡献每个分项只计一次，防止同一分项反复计分；同一订单的不同分项可以各自受理一条已核评价。
- 对尚未完成的分项，消费者仍可发表**普通意见**：该意见与完成后的已核评价是两个独立通道，按未核口径计分且不进入异常复核。完成前的意见不会在履约补齐后凭空转为已核身份；履约实际完成（由独立经办经 `correct-delivery` 确认时刻）后提交的评价，才取得该分项唯一的已核资格。
- `correct-delivery` 现按分项（`delivery` 加 `service`）办理，并可携带实际履约时刻。更正只重核该分项自己的原依据和评分，订单内其他分项不受影响；被独立裁决排除的贡献仍不被事实更正撤销，须走申诉，且恢复时只采用当前可核验事实。
- `delivery-history` 对含多个分项的凭据需要指定 `service` 才能回查。
- 旧库（user_version=1，一凭据一评价）在首次打开时自动迁移到 user_version=2。迁移只做结构搬移，沿用原有凭据绑定，不新增评价、核验或计分事实，也不会凭空拆出新的已核资格；旧发布件仍按当时的事实与游标独立验真。

## 实际办理

`init` 创建新的私有工作目录和 SQLite 库。参数 `--input` 读取 UTF-8 JSON。除离线核验、初始化及来源密钥工具外，通过 `--actor` 指定经办。数据库目录仅交给受信本地运行者，角色和范围用作业务授权。只读命令可用 `--output` 写入尚不存在的文件。

- 管理员通过 `add-shop`、`add-member` 和 `install-policy` 登记商家、角色和实名组织关系。审查及评分口径保留版次。
- 独立经办使用 `register-delivery` 登记实际履约，`receive-review` 或 `receive-batch` 接收评价。评价可有独立消费凭据。同一凭据可含多个服务分项，评价按分项绑定；同一条已核贡献每个分项只能计一次，未完成分项可另留未核普通意见。
- 受控来源可通过 `make-source-key` 生成私有共享密钥，安全地复制到相应本地端，管理员凭承诺登记来源。来源使用 `seal-source` 计算 HMAC，接收人用 `receive-source` 校验凭据代、消息序号和归属。旧凭据保存在私有目录以核查历史。
- 调查人员通过 `review-queue` 和 `open-case` 办理线索并冻结当前依据。来源核实通过 `submit-evidence` 登记。裁决人用 `rule-case` 对每条决定，排除需要准确引用独立、有效的核验证据。相关证据变化后可用 `refresh-case` 更新。
- 消费事实更正用 `correct-delivery`，排除决定可走 `submit-appeal` 和 `decide-appeal`。事实更正没有撤销独立裁决的权限。申诉恢复采用当前可核验的消费事实。
- `score` 显示目前的实际贡献。审计员通过 `publish-score` 核对预期游标和前次摘要后出件。已发版本保留当时权重与范围，`verify-score` 需要从独立渠道取得的预期摘要。
- `shadow-policy` 查询候选规则对当前资料的影响，不入账。已安装的新规则要改变现有贡献时，先 `preview-reweight`，经调查人提出申请、审计员确认后方可落实。
- 用 `issue-notice` 形成对商家的评分变动解释，并用 `ack-notice` 确认实际收到。`case-packet`、`verify-source`、`inspect-evidence` 和 `verify-shop` 核查不同来源的实际证据。通知不包含评价或凭据正文。

审查台访问真实输入时需遵循使用方的权限与留存规则。对由独立经办提供的事实做真实性绑定和一致性核验，来件所述消费、来源判断和申诉理由须由该经办实际核实。
