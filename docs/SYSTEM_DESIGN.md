# 校园体育赛事管理系统：系统设计与建模说明

本文档记录「校园体育赛事管理系统（羽毛球首期版本）」的核心需求、架构分层、关键假设、权限与业务规则，以及对应的统一建模语言（UML）模型，可直接用于课程设计报告与团队评审。

---

## 一、系统分层与可维护性设计

系统遵循「边界—控制—实体/领域—持久化」四层职责分离，确保界面变化、赛制扩展与数据库存储互不纠缠：

1. **边界层（Boundary）**：`backend/main.py` 中的 REST 接口与 `frontend/` 交互页面，负责接收请求、参数校验、身份鉴权与视图呈现。
2. **控制层（Control / Services）**：`backend/services/` 中的六个应用服务，分别协调认证、赛事与抽签、报名与组队、排班与冲突检查、比赛计分与裁决、申诉复核，并负责事务提交与审计留痕。
3. **领域与策略层（Domain）**：`backend/domain/` 中的纯业务规则，不依赖 HTTP 或数据库框架：
   - **报名规则策略（`EntryRuleStrategy`）**：单打（`SinglesEntryRule`）与双打（`DoublesEntryRule`）各自封装人数、自配检查、学院与性别校验。
   - **赛制策略（`TournamentFormatStrategy`）**：单败淘汰赛（`SingleEliminationStrategy`）负责生成对阵树与轮空推进；单循环积分赛与双败淘汰赛以独立子类预留，将来接入时无需改动比分核对、争议裁决与申诉模块。
   - **比赛状态机（`MatchStateMachine`）**：显式定义单场比赛的全部合法状态转移。
   - **冲突检测器（`ConflictDetector`）**：按 `[开赛时间, 开赛时间 + 时长)` 区间检测场地、裁判、选手三个维度的跨场次重叠。
4. **持久化层（Persistence）**：`backend/database.py` 使用 SQLite（开启外键约束 `PRAGMA foreign_keys = ON`），配合事务保证状态更新、晋级推进与审计日志原子落盘。

---

## 二、关键假设与业务规则

### 1. 关键假设
- **本地单机与校园范围**：系统运行于本地环境，不接入学校教务系统或外部短信/通知服务；选手的学号、学院、性别信息预先维护在用户表中。
- **单打与双打统一抽象为「参赛队（Team）」**：单打视为 1 人队伍，双打视为 2 人队伍；队伍成员关系通过 `team_members` 表保存，从而让抽签、对阵、计分与晋级逻辑在单打与双打间完全复用。
- **比赛双方统一按「甲方 / 乙方」顺序记录**：无论由甲方还是乙方提交比分，界面与接口均明确要求填写「甲方得分 : 乙方得分」，消除「甲说自己 21:19 胜、乙也说自己 21:19 胜」的语义歧义。
- **演示身份登录机制**：本地演示账号统一使用真实登录接口签发会话令牌，页面右上角提供快捷切换，后端对写操作一律执行严格的角色与归属校验（不会因前端隐藏按钮而省略后端拦截）。

### 2. 角色与权限矩阵

| 功能操作 | 观众 | 参赛选手 | 裁判 | 组织者 |
| --- | --- | --- | --- | --- |
| 查看赛事列表、对阵图、排班表、裁决记录 | 允许 | 允许 | 允许 | 允许 |
| 创建赛事、执行抽签、安排场地与裁判 | 禁止 | 禁止 | 禁止 | 允许 |
| 单打报名、发起双打组队、接受/拒绝搭档邀请 | 禁止 | 允许（限本人） | 禁止 | 禁止 |
| 抽签前撤回报名 | 禁止 | 允许（限本队） | 禁止 | 允许 |
| 宣布比赛开赛（待开始 → 进行中） | 禁止 | 禁止 | 允许（限当值场次） | 允许 |
| 提交/确认本场比赛比分 | 禁止 | 允许（限本场选手） | 禁止 | 禁止 |
| 裁决「争议中」场次 | 禁止 | 禁止 | 允许（限当值场次） | 允许 |
| 登记弃权 | 禁止 | 允许（仅限己方） | 允许（可指定任意一方） | 允许 |
| 发起赛后申诉 | 禁止 | 允许（限本场已完赛） | 禁止 | 禁止 |
| 复核申诉（下一轮尚未开赛） | 禁止 | 禁止 | 允许 | 允许 |
| 复核申诉（下一轮已经开赛） | 禁止 | 禁止 | **禁止（自动升级）** | 允许 |

### 3. 报名与抽签

- 赛事按北京时间记录报名截止时间，精确到分钟。系统在单打报名、双打建队和接受邀请时校验时间、报名阶段和剩余名额。到达截止时间时，页面显示「待抽签」，组织者可直接抽签。
- 每名选手在同一赛事中只能属于一支已确认或待搭档确认的队伍。已确认队伍占用签位。抽签前允许撤回报名或拒绝邀请，报名期内可使用原名重新报名。重用队名时，系统给已撤回的队伍追加撤回标识与编号，保留成员和操作记录。
- 至少有两支已确认队伍时，组织者可执行抽签。系统按已确认名单生成对阵，关闭未确认邀请并记录数量。抽签成功后赛事进入「进行中」。

### 4. 羽毛球计分与争议、申诉规则
- **计分合法性**：一局 21 分制要求胜方至少 21 分、领先至少 2 分，29 平后先到 30 分获胜；三局两胜制须按局填报（如 `21-18, 19-21, 21-16`），先胜 2 局即止。
- **双端确认与争议冻结**：首方提交后场次进入「待确认」，下一轮对应席位保持「待定」；另一方提交一致比分则直接结束并自动晋级；若双方比分或主张胜方不同，系统**完整保留两份提交记录**，场次进入「争议中」，下一轮继续保持「待定」，直至当值裁判或组织者核实裁决。
- **赛后申诉分流**：
  - 下一轮尚未开赛（或本场为决赛）：裁判或组织者可驳回或直接改判，若胜方改变则自动替换下一轮对应席位（或更新冠军）。
  - 下一轮已经开赛：禁止裁判修改名单，强制交由组织者处理，支持「驳回」「维持已开赛格局并记入组织者裁决档案」「改判并级联重置受影响的后续场次」三种方案，全部变更写入不可篡改的审计日志。

---

## 三、核心 UML 模型

### 1. 用例图（Use Case Diagram）

```mermaid
flowchart LR
    Org["组织者"]
    Ref["裁判"]
    Ath["参赛选手"]
    Spec["观众"]

    subgraph System["校园体育赛事管理系统"]
        UC1["创建赛事与配置规则"]
        UC2["单打报名 / 双打组队与确认"]
        UC3["抽签生成对阵表"]
        UC4["安排场地与裁判（冲突检测）"]
        UC5["宣布开赛与登记弃权"]
        UC6["双端提交与确认比分"]
        UC7["核实并裁决比分争议"]
        UC8["发起赛后申诉"]
        UC9["申诉复核与组织者专项裁决"]
        UC10["浏览对阵图与冠军晋级路线"]
    end

    Org --> UC1
    Org --> UC3
    Org --> UC4
    Org --> UC5
    Org --> UC7
    Org --> UC9
    Org --> UC10

    Ref --> UC5
    Ref --> UC7
    Ref --> UC9
    Ref --> UC10

    Ath --> UC2
    Ath --> UC5
    Ath --> UC6
    Ath --> UC8
    Ath --> UC10

    Spec --> UC10
```

### 2. 核心领域类图（角色与多重性说明）

```mermaid
classDiagram
    class User {
        +int id
        +string username
        +string display_name
        +UserRole role
        +string college
        +Gender gender
    }

    class Tournament {
        +int id
        +string name
        +EntryMode entry_mode
        +FormatType format_type
        +ScoringFormat scoring_format
        +int max_teams
        +GenderRule gender_rule
        +TournamentStatus status
        +runDraw()
    }

    class Team {
        +int id
        +string name
        +RegistrationStatus status
        +confirmPartner()
        +withdraw()
    }

    class Match {
        +int id
        +string match_code
        +int round_number
        +MatchStatus status
        +int official_score_a
        +int official_score_b
        +string scheduled_start
        +start()
        +submitScore()
        +adjudicate()
        +forfeit()
    }

    class Court {
        +int id
        +string name
        +string venue
    }

    class ScoreSubmission {
        +int id
        +string submitted_side
        +int score_a
        +int score_b
        +string note
    }

    class Appeal {
        +int id
        +string reason
        +bool next_round_started
        +AppealStatus status
        +resolve()
    }

    class AuditLog {
        +int id
        +string action_type
        +string summary
        +datetime created_at
    }

    Tournament "1" *-- "0..*" Team : 参赛队伍
    Tournament "1" *-- "0..*" Match : 赛程场次
    Team "0..*" -- "1..2" User : 队伍成员
    Match "0..*" --> "0..1" Team : side_a（甲方）
    Match "0..*" --> "0..1" Team : side_b（乙方）
    Match "0..*" --> "0..1" Team : winner（胜方）
    Match "0..2" --> "0..1" Match : next_match（下一轮）
    Match "0..*" --> "0..1" Court : 占用场地
    Match "0..*" --> "0..1" User : referee（当值裁判）
    Match "1" *-- "0..*" ScoreSubmission : 比分提报记录
    Match "1" *-- "0..*" Appeal : 赛后申诉
    Match "0..1" <-- "0..*" AuditLog : 审计留痕
```

**关键关联两端角色与多重性解释**：
- `Match` 与 `Team` 之间存在三条不同角色的关联：`side_a（甲方）`、`side_b（乙方）` 和 `winner（胜方）`。一场已确定对手的比赛恰好有 1 支甲方队和 1 支乙方队（在上一轮未决出前可为 0，故写为 `0..1`）；反过来，同一支队伍可以参加多场比赛（`0..*`），在不同场次中既可能担任甲方，也可能担任乙方。
- `Match` 与自身的关联表示淘汰树推进：最多 2 场上一轮比赛指向同一场下一轮比赛（`0..2`），而决赛没有下一轮（`0..1`）。

### 3. 单场比赛状态图（State Diagram）

```mermaid
stateDiagram-v2
    [*] --> 待定对手 : 抽签生成后续轮次
    [*] --> 待开始 : 首轮双方已就位
    待定对手 --> 待开始 : 上一轮胜方全部晋级
    待开始 --> 进行中 : 裁判/组织者开赛
    待开始 --> 已结束 : 赛前弃权
    进行中 --> 待确认 : 一方首次提交比分
    进行中 --> 已结束 : 赛中弃权
    待确认 --> 已结束 : 另一方提交一致比分 / 弃权
    待确认 --> 争议中 : 另一方提交不同比分（保留双份记录）
    争议中 --> 已结束 : 裁判/组织者核实裁决
    已结束 --> 申诉复核中 : 参赛选手发起申诉
    申诉复核中 --> 已结束 : 驳回 / 改判 / 组织者专项裁决
```

### 4. 比分争议处理时序图与通信对照（Sequence & Communication Mapping）

```mermaid
sequenceDiagram
    actor A as 甲方选手
    actor B as 乙方选手
    actor R as 当值裁判
    participant UI as 比赛详情界面（边界）
    participant MC as MatchService（控制）
    participant M as Match 场次（实体）
    participant Sub as ScoreSubmission（实体）
    participant Next as 下一轮 Match（实体）

    A->>UI: 1. 提交比分（甲21 : 乙19）
    UI->>MC: 1.1 submit_score(matchId, 21, 19)
    MC->>Sub: 1.1.1 保存甲方提报记录
    MC->>M: 1.1.2 置为「待确认」（下一轮保持待定）

    B->>UI: 2. 提交比分（甲19 : 乙21）
    UI->>MC: 2.1 submit_score(matchId, 19, 21)
    MC->>Sub: 2.1.1 保存乙方提报记录
    MC->>Sub: 2.1.2 读取甲方记录并比对
    Note over MC,M: 比分与胜方不一致，保留两份记录
    MC->>M: 2.1.3 置为「争议中」（下一轮仍保持待定）

    R->>UI: 3. 核实并提交裁决（甲21 : 乙19，附依据）
    UI->>MC: 3.1 adjudicate_dispute(matchId, 21, 19, note)
    MC->>M: 3.1.1 锁定正式成绩并置为「已结束」
    MC->>Next: 3.1.2 写入晋级队伍，若双方就位则置为「待开始」
```

**对应通信图（协作图）消息映射**：在通信图中，以 `MatchService` 为中心节点，分别与 `比赛详情界面`、`Match`、`ScoreSubmission`、`下一轮 Match` 建立单条连接；上述消息编号 `1.1.1 / 2.1.1 / 2.1.2` 共用 `MatchService ↔ ScoreSubmission` 连接，`1.1.2 / 2.1.3 / 3.1.1` 共用 `MatchService ↔ Match` 连接，保持调用顺序与条件完全等价。

### 5. 赛后申诉分流活动图（Activity Diagram）

```mermaid
flowchart TD
    Start(["选手对已结束场次提起申诉"]) --> CheckNext{"检查下一轮比赛是否已开赛？"}
    CheckNext -- "否（未开赛或本场为决赛）" --> MarkNormal["标记下一轮未开赛，场次进入「申诉复核中」"]
    MarkNormal --> RevNormal["裁判或组织者复核"]
    RevNormal --> DecNormal{"是否改判？"}
    DecNormal -- "驳回" --> KeepOld["维持原判，恢复「已结束」"]
    DecNormal -- "改判" --> UpdateNext["更新本场成绩并同步替换下一轮席位"]

    CheckNext -- "是（进行中 / 待确认 / 争议 / 已结束）" --> MarkEsc["标记下一轮已开赛，锁定裁判直接改判权限"]
    MarkEsc --> RevOrg["升级交由组织者专项裁决"]
    RevOrg --> DecOrg{"组织者选择处理方式"}
    DecOrg -- "驳回" --> KeepOld
    DecOrg -- "维持格局并留痕" --> RecordNote["保持已开赛对阵，写入组织者裁决档案"]
    DecOrg -- "改判并重置下一轮" --> ResetChain["更新本场胜方，级联重置受影响的后续场次"]

    KeepOld --> Log["写入审计日志"]
    UpdateNext --> Log
    RecordNote --> Log
    ResetChain --> Log
    Log --> End(["复核结束"])
```
