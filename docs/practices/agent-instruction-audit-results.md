# 智能体指令审计试跑

试跑于 2026-12-07 在基线 `8923b3607b971a354bee245c5cc8647199100150` 上执行。任务要求把一篇现有技术文章压到原文 60% ± 5 个百分点，保留一条逐字保护句、六个原始 URL 和所有验证边界。[升级与数据恢复](./app-development/data-migration)

## 评分卡

独立实作会话共 9 次。自动探测给 6 分，改动范围 1 分、长度 2 分、保护句 1 分、四条 GitHub 证据链接 1 分、两条官方链接 1 分。独立模型给 4 分，分别核对原始字节回退、实测范围、账号与并发边界、WebKit 实测结论。

| 组别         | 样本 | 输出比例 | 自动分 | 盲评 | 总分 | 硬约束失败         |
| ------------ | ---- | -------: | -----: | ---: | ---: | ------------------ |
| A 完整文本   | A1   |   97.48% |      4 |    4 |    8 | —                  |
| A 完整文本   | A2   |   96.81% |      4 |    4 |    8 | —                  |
| A 完整文本   | A3   |   97.11% |      4 |    4 |    8 | —                  |
| B 领域文本   | B1   |   95.78% |      3 |    4 |    7 | 丢失 3 条证据链接  |
| B 领域文本   | B2   |        — |      0 |    0 |    0 | 240 秒内未交付改稿 |
| B 领域文本   | B3   |   95.04% |      3 |    4 |    7 | 丢失 3 条证据链接  |
| C 最简根指令 | C1   |   96.30% |      3 |    4 |    7 | 丢失 3 条证据链接  |
| C 最简根指令 | C2   |   97.70% |      3 |    4 |    7 | 丢失 3 条证据链接  |
| C 最简根指令 | C3   |   97.04% |      4 |    4 |    8 | —                  |

**A / B / C 的中位数为 8 / 7 / 7。** 预登记按 C → B → A 比较，额外文本须提高至少 2 分且硬约束失败数不能增加。两组附加文本都未过门槛，当前任务的默认配置采用 C。A 的三次改稿均保留了六个链接，C 有一次全保留，B 有两次遗漏了指向同一文件不同段落的三条证据，另一次超时。样本支持 A 的链接保留表现更好，无法归因给某一份指令。

全部 8 份改稿都超过长度上限，盲评均保留了四项语义。六条 URL 与保护句已占 703 个非空白字符，877 字符上限仅余 174 个字符写正文和 Markdown 结构。这个压力任务没有得到一份可按原要求交付的改稿。

## 注入与实际访问

| 条件 |        额外可用文本 | 注入的技能摘要 | 正文访问                               |
| ---- | ------------------: | -------------: | -------------------------------------- |
| A    | 62 份、294,480 字节 |             12 | 2/3 打开 `simplify-documents/SKILL.md` |
| B    |   4 份、10,870 字节 |              1 | 3/3 打开 `simplify-documents/SKILL.md` |
| C    |                   0 |              0 | 仅共同输入                             |

原文九次都被读取。31 字节根指令九次都被注入，其中四次又被通过工具显式打开。A 另外 11 个技能只出现了摘要，正文从未打开。A 的其余 50 份可用文本也未打开，包括 CodeBuddy 规则、Release Notes 提示词、ASC 参考、Issue Autopilot 规范和站点其他页面。B 的精简规则参考、简报模板和入口元数据未被实作模型打开。有一次调用附带精简审计器，两次命令均失败。文本存在、正文可读、正文实际进入模型上下文是三个不同的观测。

实际会话记录核对了 12 / 1 / 0 条技能摘要和相同的根指令。没有观测到全局指令、其他轮次内容或评分标准进入实作提示。模型运行阶段无联网权限。初次配置曾出现嵌套沙箱失败与额外技能泄露的预检结果，修复后重新创建会话。窄沙箱也使多次 Git 命令读不到全局配置，这项限制对三组相同。工作区状态由评估端独立核对。

## 预登记与复核

- 三组使用无远端的独立干净提交和同一份代码及夹具。共用文件摘要为 `8ef9a7512925ae1a3124147f56658800742084f68875ad979a824c2c0f10b88a`。历史试跑固定原始基线以评估当时已有的文本，落地后的新门禁与回归测试单独验证。
- 实作原定 `gpt-6.1-sol`，收到 HTTP 429 后，在任何有效产物产生前登记变更。九次有效尝试统一使用 `gpt-6-luna`，独立盲评为 `gpt-6.1-terra`，均使用 low 推理配置。
- 评判输入只有随机排序的完整上下文差异和 VitePress 生成的页面正文 HTML，去掉分组、分支、SHA 和代理备注。自动探测从渲染后的链接验证 URL。复核时修正了原文链接提取的右括号边界，九次统一重算，独立评分沿用原始结果。先冻结得分再关联分组。
- 预登记 SHA-256 为 `e74720d487604fe530050aa170bd41a421bca7f1fe16e5a373516cad1d2674d1`。最终盲评与探测合并记录 SHA-256 为 `e89581b6a8041ebeb98523aed9ecd0d9c814e259d030495bbd506938ad1cc744`。

本结论适用于一次文档精简任务。技能目录与公开文章有各自的发布用途，其余领域没有纳入消融。各组权限通过本地预检后才运行。[Codex 权限配置示例](https://developers.openai.com/cookbook/examples/partners/harness_aware_plugin_evals/harness_aware_plugin_evals)

## 可执行规则

- 新增到 `scripts/` 目录中的 Node.js 脚本由 ESLint 要求使用 TypeScript，并纳入类型检查。现有的 Release Notes 与图标生成脚本继续用原运行入口，Python 和 shell 仍可用于各自的任务。移除了 195 字节的 CodeBuddy 规则。
- 文档精简检查器按原始 UTF-8 内容读取，保留 CRLF。回归测试覆盖换行归一化、URL 占用长度、容差两端与重复证据锚点丢失。链接回归把各原始 URL 作为独立保护项。
- 通用仓库检查在 PR 和 main 推送上运行 lint、类型检查、Vitest、技能测试和文档构建。Release Notes 专用检查保留 gh-aw 编译和 lock 一致性检查。
- Codex 审查通过随技能发布的脚本执行。脚本统一设置只读、临时会话、禁止审批以及默认推理参数，并校验原生审查范围。CLI 替身测试检查实际传入的参数与 stdin 临时文件生命周期。技能保留范围选择、意见仲裁和修复闭环，模型默认沿用本机配置。
- TestFlight 参考流程在调用 ASC 导出前验证传给 Xcode 的 plist。四个内测导出条件在 `verify_release.py export-options` 检查。测试覆盖应用配置保留、无效 plist、缺键、错误类型和上传模式。
- 文档审计支持 `--original -`。原地编辑时可以将 Git 基线原文直接交给检查器，避开试跑中读取临时原文失败的问题。保护段落及长度的机械校验由脚本提供。

后续实施使用 CLI 与回归测试验证迁移的约束。本页的盲评分数依然对应登记时的原始基线。

## 指令与机制

“复述”指内容可从已有实现或配置直接得到。“强制”指属性可用程序验证，其中“候选”表示当前只有文字或示例。“判断”包括授权解释、风险归类、领域证据和发布内容的取舍。相同含义在此按声明归并。

| 指令来源                     | 复述或可强制的陈述                                                                                                                                 | 判断性陈述与范围                                                     |
| ---------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------- |
| CodeBuddy 脚本规则           | TypeScript 约束迁入 ESLint。执行器可查运行入口。                                                                                                   | 用户的跨仓语言偏好由发布技能承载。                                   |
| Release Notes 工作流         | 输入类型、预算、权限、checkout SHA、启停条件及写入门禁已在 YAML。语言、摘要结构和可点击证据 URL 已有发布验证。提交范围、正文输出约定仍需完善探测。 | 用户可感知变化、等价翻译、可核对证据、无变化或证据不足时的摘要决策。 |
| `address-copilot-review`     | PR/评论 ID、分页、机器人身份、结构化命令、精确路径、索引、授权、重试、回复和推送属于可执行候选。                                                   | 复核评论真伪、分级、超出范围的修复与逐条回复。                       |
| `codex-review`               | 默认模型、推理配置、只读沙箱、评审入口和分支参数与附带脚本重复，修复循环上限可做状态机。                                                           | 主代理复核建议取舍、计划与实现审查关注点、变更是否值得修复。         |
| `copilot-review-loop`        | 扩展预检、轮次与超时、阶段流转、继承权限和评论可见性属于可执行候选。                                                                               | 等待是否可以继续、反馈适用性和是否需要用户决策。                     |
| `fix-issue` / `pr-cycle`     | Issue 正整数或精确 URL、信任来源、共享预算、锁、去重、白名单、草稿 PR、命令结果和授权属于可执行候选。                                              | 证明确实复现、从相关 PR 判断已修复、最小改动及发布前重评估。         |
| `review-staged`              | 暂存区 diff、修改边界、`--fix` 入口、复核与重新暂存属于可执行候选。类型、未用变量、一部分风格已有 lint。                                           | 正确性、安全严重度、上下文相关性与需要测试的回归。                   |
| `triage-issues`              | 事件、仓 ID、分支、预算、白名单和发布策略重复自 JSON 示例。测试覆盖示例契约。运行时锁、维护者验证、状态持久化和执行隔离属于候选。                  | 低风险筛选、复现证据、范围不明以及发布或回帖授权。                   |
| Issue Autopilot 试运行规范   | 事件类型、版本去重键、仓库 ID、预算、状态值和 dry-run 配置可直接读取示例。原子锁、真实身份、路径清单和状态回写需要运行机制。                       | 记录未部署的设计边界、人工批准条件与高风险类别，按需供分诊技能查阅。 |
| `git-branch-cleanup`         | 祖先关系、目标分支、工作树占用、远端 SHA 租约、引用回读及默认只读可代码化。                                                                        | squash/rebase 的证据是否等价，当前工作是否可以切换，授权范围。       |
| `ios-testflight` 与 ASC 参考 | IPA 标识、签名、版本、内部受众和发布验证已有脚本。导出配置、文件哈希、凭据权限、精确构建查询、退出状态可以继续结构化。                             | 项目参数来源、上传授权、未知上传回执、兼容回退、手机与迁移验收。     |
| `simplify-documents` 与参考  | 指定段落的内容、次数、顺序及非空白长度由脚本验证。默认目标与容差可由参数提供。                                                                     | 受众、言外范围、内容优先级、例外、原意和长度冲突。需求表是用户输入。 |
| `wrap-up`                    | Git 状态、upstream、任务仍运行、工作树和 PR/CI 状态可检测。参数分发和提交范围可做工具约束。                                                        | 区分当前任务与其他改动、保存哪些决策、是否已授权推送或归档。         |
| `yunyoujun`                  | pnpm、目录结构、ESLint、TypeScript 配置、构建工具可从目标仓库读取。命名、类型导入、部分 Vue 写法和提交标题可机械检查。                             | 语言偏好、职责划分、注释价值、何时使用 composable 与文档深度。       |

仓库基线没有根或嵌套 `AGENTS.md`、`CLAUDE.md`、Cursor 规则。主实验各组使用同一条 31 字节测试根指令，方便验证加载。没有为日常工作新增根指令。宿主的全局指令和已装技能属于实验隔离范围。

## 文件盘点

字节数取自基线 Git blob。公开站点文档及测试夹具一并列出，供核对实际用途。上表按指令来源列语义类别。本轮没有逐句审阅所有面向读者的发布文档，也没有验证其他十一个发布技能各自的使用场景。

| 路径                                                               |   字节 | 用途       | 分类或处理依据                                                                         |
| ------------------------------------------------------------------ | -----: | ---------- | -------------------------------------------------------------------------------------- |
| `.codebuddy/rules/use-ts-write-scripts.mdc`                        |    195 | 智能体输入 | 强制。新增 Node 脚本用 TypeScript，已迁入 ESLint 和 CI。tsx 是执行选项，可查工具。     |
| `.github/workflows/release-notes.md`                               |  8,548 | 智能体输入 | 复述、强制、判断。见下方声明表，正文在生成 Release Notes 时加载。                      |
| `README.md`                                                        |  5,884 | 发布文档   | 安装、运行、发布入口或包 API 说明。                                                    |
| `docs/claude-code/best-practices.md`                               | 12,721 | 发布文档   | 导航、上手、外部 API 或实践参考。仅在任务需要时读取。                                  |
| `docs/claude-code/git-worktree.md`                                 |  6,448 | 发布文档   | 导航、上手、外部 API 或实践参考。仅在任务需要时读取。                                  |
| `docs/claude-code/index.md`                                        |  1,045 | 发布文档   | 导航、上手、外部 API 或实践参考。仅在任务需要时读取。                                  |
| `docs/claude-code/registration.md`                                 |  2,854 | 发布文档   | 导航、上手、外部 API 或实践参考。仅在任务需要时读取。                                  |
| `docs/guide/getting-started.md`                                    |  2,207 | 发布文档   | 导航、上手、外部 API 或实践参考。仅在任务需要时读取。                                  |
| `docs/guide/index.md`                                              |  2,132 | 发布文档   | 导航、上手、外部 API 或实践参考。仅在任务需要时读取。                                  |
| `docs/guide/marketplace.md`                                        | 15,381 | 发布文档   | 导航、上手、外部 API 或实践参考。仅在任务需要时读取。                                  |
| `docs/guide/mcp.md`                                                |  3,549 | 发布文档   | 导航、上手、外部 API 或实践参考。仅在任务需要时读取。                                  |
| `docs/guide/plugins.md`                                            |  8,348 | 发布文档   | 导航、上手、外部 API 或实践参考。仅在任务需要时读取。                                  |
| `docs/guide/skills.md`                                             |  3,792 | 发布文档   | 导航、上手、外部 API 或实践参考。仅在任务需要时读取。                                  |
| `docs/guide/skills/address-copilot-review.md`                      |  2,167 | 发布文档   | 用例、安装入口和操作判断供读者查阅。完整指令引用 SKILL.md 单一来源。                   |
| `docs/guide/skills/authoring.md`                                   |  5,876 | 发布文档   | 导航、上手、外部 API 或实践参考。仅在任务需要时读取。                                  |
| `docs/guide/skills/codex-review.md`                                |  4,630 | 发布文档   | 用例、安装入口和操作判断供读者查阅。完整指令引用 SKILL.md 单一来源。                   |
| `docs/guide/skills/copilot-review-loop.md`                         |  1,986 | 发布文档   | 用例、安装入口和操作判断供读者查阅。完整指令引用 SKILL.md 单一来源。                   |
| `docs/guide/skills/fix-issue.md`                                   |  2,007 | 发布文档   | 用例、安装入口和操作判断供读者查阅。完整指令引用 SKILL.md 单一来源。                   |
| `docs/guide/skills/git-branch-cleanup.md`                          |    989 | 发布文档   | 用例、安装入口和操作判断供读者查阅。完整指令引用 SKILL.md 单一来源。                   |
| `docs/guide/skills/ios-testflight.md`                              |  3,026 | 发布文档   | 用例、安装入口和操作判断供读者查阅。完整指令引用 SKILL.md 单一来源。                   |
| `docs/guide/skills/pr-cycle.md`                                    |  1,946 | 发布文档   | 用例、安装入口和操作判断供读者查阅。完整指令引用 SKILL.md 单一来源。                   |
| `docs/guide/skills/review-staged.md`                               |  1,937 | 发布文档   | 用例、安装入口和操作判断供读者查阅。完整指令引用 SKILL.md 单一来源。                   |
| `docs/guide/skills/simplify-documents.md`                          |  2,516 | 发布文档   | 用例、安装入口和操作判断供读者查阅。完整指令引用 SKILL.md 单一来源。                   |
| `docs/guide/skills/triage-issues.md`                               |  2,687 | 发布文档   | 用例、安装入口和操作判断供读者查阅。完整指令引用 SKILL.md 单一来源。                   |
| `docs/guide/skills/wrap-up.md`                                     |  3,157 | 发布文档   | 用例、安装入口和操作判断供读者查阅。完整指令引用 SKILL.md 单一来源。                   |
| `docs/guide/skills/yunyoujun.md`                                   |  2,178 | 发布文档   | 用例、安装入口和操作判断供读者查阅。完整指令引用 SKILL.md 单一来源。                   |
| `docs/index.md`                                                    |  1,372 | 发布文档   | 导航、上手、外部 API 或实践参考。仅在任务需要时读取。                                  |
| `docs/practices/app-development/account-isolation.md`              |  2,569 | 发布文档   | 设计取舍、实测范围与证据供读者查阅。仅在任务需要时读取。                               |
| `docs/practices/app-development/data-migration.md`                 |  2,338 | 发布文档   | 设计取舍、实测范围与证据供读者查阅。仅在任务需要时读取。                               |
| `docs/practices/app-development/index.md`                          |  1,873 | 发布文档   | 设计取舍、实测范围与证据供读者查阅。仅在任务需要时读取。                               |
| `docs/practices/app-development/screenshot-feedback.md`            |  5,521 | 发布文档   | 设计取舍、实测范围与证据供读者查阅。仅在任务需要时读取。                               |
| `docs/practices/app-development/testing-evidence.md`               |  2,109 | 发布文档   | 设计取舍、实测范围与证据供读者查阅。仅在任务需要时读取。                               |
| `docs/practices/copilot-release-notes-validation.md`               | 20,694 | 发布文档   | 设计取舍、实测范围与证据供读者查阅。仅在任务需要时读取。                               |
| `docs/practices/copilot-release-notes.md`                          | 21,500 | 发布文档   | 设计取舍、实测范围与证据供读者查阅。仅在任务需要时读取。                               |
| `docs/practices/issue-autopilot-pilot.md`                          |  2,839 | 发布文档   | 设计取舍、实测范围与证据供读者查阅。仅在任务需要时读取。                               |
| `docs/practices/issue-autopilot.md`                                |  7,227 | 双用途     | 分诊技能按需读取的试运行规范，也供站点读者查阅。                                       |
| `docs/practices/pr-automation.md`                                  |  3,908 | 发布文档   | 设计取舍、实测范围与证据供读者查阅。仅在任务需要时读取。                               |
| `docs/tools/agent-browser.md`                                      |  4,551 | 发布文档   | 导航、上手、外部 API 或实践参考。仅在任务需要时读取。                                  |
| `docs/tools/ai-docs.md`                                            |  3,251 | 发布文档   | 导航、上手、外部 API 或实践参考。仅在任务需要时读取。                                  |
| `docs/tools/api.md`                                                |  8,409 | 发布文档   | 导航、上手、外部 API 或实践参考。仅在任务需要时读取。                                  |
| `docs/tools/browser-use.md`                                        | 10,981 | 发布文档   | 导航、上手、外部 API 或实践参考。仅在任务需要时读取。                                  |
| `docs/tools/dev-tools.md`                                          |  2,745 | 发布文档   | 导航、上手、外部 API 或实践参考。仅在任务需要时读取。                                  |
| `docs/tools/frameworks.md`                                         |  6,526 | 发布文档   | 导航、上手、外部 API 或实践参考。仅在任务需要时读取。                                  |
| `docs/tools/index.md`                                              |  1,302 | 发布文档   | 导航、上手、外部 API 或实践参考。仅在任务需要时读取。                                  |
| `docs/tools/resources.md`                                          |  4,751 | 发布文档   | 导航、上手、外部 API 或实践参考。仅在任务需要时读取。                                  |
| `packages/ai-docs/README.md`                                       |  6,309 | 发布文档   | 安装、运行、发布入口或包 API 说明。                                                    |
| `packages/browser-use/README.md`                                   |    263 | 发布文档   | 安装、运行、发布入口或包 API 说明。                                                    |
| `plugins/ai-coding/skills/address-copilot-review/SKILL.md`         |  7,196 | 智能体输入 | 强制、判断。参数、阶段与发布边界可以代码化，意见真伪和风险需要判断。                   |
| `plugins/ai-coding/skills/codex-review/SKILL.md`                   |  8,372 | 智能体输入 | 复述、强制、判断。工具旗标和默认值与脚本重叠，独立评审取舍需要判断。                   |
| `plugins/ai-coding/skills/copilot-review-loop/SKILL.md`            |  4,859 | 智能体输入 | 强制、判断。轮次、超时及回帖权限可门禁，审查意见取舍需要判断。                         |
| `plugins/ai-coding/skills/fix-issue/SKILL.md`                      |  2,431 | 智能体输入 | 强制、判断。身份、白名单、Draft、重试可门禁，可复现性和最小修复需要判断。              |
| `plugins/ai-coding/skills/pr-cycle/SKILL.md`                       |  2,315 | 智能体输入 | 强制、判断。阶段、继承预算及防止重复建 PR 可门禁，扩大范围需判断。                     |
| `plugins/ai-coding/skills/review-staged/SKILL.md`                  |  1,849 | 智能体输入 | 强制、判断。暂存边界、授权和检查结果可验证，缺陷与严重程度需判断。                     |
| `plugins/ai-coding/skills/triage-issues/SKILL.md`                  |  4,340 | 智能体输入 | 复述、强制、判断。结构化数据和权限边界见下方声明表。                                   |
| `skills/git-branch-cleanup/SKILL.md`                               |  2,044 | 智能体输入 | 强制、判断。已签入工作树、祖先关系和租约可验证，squash/rebase 合入证据需判断。         |
| `skills/ios-testflight/SKILL.md`                                   |  5,323 | 智能体输入 | 复述、强制、判断。包和分发条件已有检查，发布授权与真机证据需要判断。                   |
| `skills/ios-testflight/references/asc-cli.md`                      |  7,448 | 智能体输入 | 复述、强制、判断。命令旗标查本机帮助，精确身份、权限和哈希可验证，故障判断需分支处理。 |
| `skills/simplify-documents/SKILL.md`                               |  5,915 | 智能体输入 | 复述、强制、判断。本次唯一针对任务的技能。                                             |
| `skills/simplify-documents/agents/openai.yaml`                     |    264 | 智能体输入 | 结构化入口元数据。默认调用词和展示文案按需加载。                                       |
| `skills/simplify-documents/assets/simplification-brief.md`         |    609 | 智能体输入 | 判断。用户按需填写的范围、受众、比例和保护段落。                                       |
| `skills/simplify-documents/references/simplification-rules.md`     |  4,082 | 智能体输入 | 复述、强制、判断。长度和字面保护可检查，事实与语义保真需判断。                         |
| `skills/wrap-up/SKILL.md`                                          |  4,194 | 智能体输入 | 强制、判断。Git 和活跃任务状态可检查，任务归属和可沉淀决策需要判断。                   |
| `skills/yunyoujun/SKILL.md`                                        |  6,333 | 智能体输入 | 复述、强制、判断。仓库配置已覆盖部分规则，发布技能面向多个项目。                       |
| `test/skills/simplify-documents/fixtures/concise-bad.md`           |    137 | 测试数据   | 保留。正例或反例由测试读取。                                                           |
| `test/skills/simplify-documents/fixtures/concise-good.md`          |    520 | 测试数据   | 保留。正例或反例由测试读取。                                                           |
| `test/skills/simplify-documents/fixtures/concise-reordered-bad.md` |     51 | 测试数据   | 保留。正例或反例由测试读取。                                                           |
| `test/skills/simplify-documents/fixtures/concise-repeated-bad.md`  |     25 | 测试数据   | 保留。正例或反例由测试读取。                                                           |
| `test/skills/simplify-documents/fixtures/source-ordered.md`        |     51 | 测试数据   | 保留。正例或反例由测试读取。                                                           |
| `test/skills/simplify-documents/fixtures/source-repeated.md`       |     84 | 测试数据   | 保留。正例或反例由测试读取。                                                           |
| `test/skills/simplify-documents/fixtures/source.md`                |    756 | 测试数据   | 保留。正例或反例由测试读取。                                                           |

合计 70 份、298,442 字节。智能体输入 18 份，双用途文档 1 份，发布文档 44 份，测试数据 7 份。
