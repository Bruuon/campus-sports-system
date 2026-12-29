# 校园体育赛事管理系统：系统设计与建模说明

本文档记录「校园体育赛事管理系统（羽毛球首期版本）」的核心需求、架构分层、关键假设、权限与业务规则，以及对应的统一建模语言（UML）模型，可直接用于课程设计报告与团队评审。

---

## 一、系统分层与可维护性设计

系统按边界、控制、领域和持久化四层组织代码。

1. **边界层（Boundary）**：`backend/main.py` 中的 REST 接口与 `frontend/` 交互页面，负责接收请求、参数校验、身份鉴权与视图呈现。
2. **控制层（Control / Services）**：`backend/services/` 中的六个应用服务，分别协调认证、赛事与抽签、报名与组队、排班与冲突检查、比赛计分与裁决、申诉复核，并负责事务提交与审计留痕。
3. **领域与策略层（Domain）**：`backend/domain/` 中的纯业务规则，不依赖 HTTP 或数据库框架：
   - **报名规则策略（`EntryRuleStrategy`）**：单打（`SinglesEntryRule`）与双打（`DoublesEntryRule`）各自封装人数、自配检查、学院与性别校验。
   - **赛制策略（`TournamentFormatStrategy`）**：单败淘汰策略生成对阵树，赛事服务处理首轮轮空与晋级。单循环积分赛与双败淘汰赛预留了策略接口。
   - **比赛状态机（`MatchStateMachine`）**：定义比赛常规状态转移。组织者改判引起的重赛由申诉服务处理。
   - **冲突检测器（`ConflictDetector`）**：检查晋级路线上的场次顺序，按 `[开赛时间, 开赛时间 + 时长)` 检测场地、裁判、选手的时间重叠。
4. **持久化层（Persistence）**：`backend/database.py` 使用 SQLite（开启外键约束 `PRAGMA foreign_keys = ON`），读操作使用一致快照。写操作使用 `BEGIN IMMEDIATE`，在同一个事务中读取业务状态、校验规则、更新记录和写入审计日志。部分唯一索引限制每场每方最多一条有效提报、每场最多一条待处理申诉。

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
| 宣布比赛开赛（待开始 → 进行中） | 禁止 | 禁止 | 允许（按指派规则） | 允许 |
| 提交/确认本场比赛比分 | 禁止 | 允许（限本场选手） | 禁止 | 禁止 |
| 裁决「争议中」场次 | 禁止 | 禁止 | 允许（按指派规则） | 允许 |
| 登记弃权 | 禁止 | 允许（仅限己方） | 允许（按指派规则） | 允许 |
| 发起赛后申诉 | 禁止 | 允许（双方参赛且已结束） | 禁止 | 禁止 |
| 复核申诉（下一轮尚未开赛） | 禁止 | 禁止 | 允许 | 允许 |
| 复核申诉（下一轮已经开赛） | 禁止 | 禁止 | **禁止（自动升级）** | 允许 |

组织者可直接宣布开赛、裁决争议和登记弃权。已指派裁判时，这三项裁判操作由当值裁判执行。未指派时，裁判可现场接手。申诉复核权限取决于下一轮当前进度。

### 3. 报名与抽签

- 赛事按北京时间记录报名截止时间，精确到分钟。创建赛事时截止时间须晚于当前时间，默认值为 7 天后。系统在单打报名、双打建队和接受邀请时校验时间、报名阶段和剩余名额。到达截止时间时，页面显示「待抽签」。
- 每名选手在同一赛事中只能属于一支已确认或待搭档确认的队伍。已确认队伍占用签位。抽签前允许撤回报名或拒绝邀请，报名期内可使用原名重新报名。重用队名时，系统给已撤回的队伍追加撤回标识与编号，保留成员和操作记录。
- 至少有两支已确认队伍时，组织者可执行抽签。系统按已确认名单生成对阵，关闭未确认邀请并记录数量。抽签成功后赛事进入「进行中」。

### 4. 排班与开赛

- 同一晋级路线上的后续场次最早可在前序场次预计结束时开始。中间轮次时间待定时，已排期场次仍须符合晋级顺序。不同晋级路线可同时比赛。
- 预检、排班保存和排班看板检查前后轮次顺序及全库的场地、裁判、选手时间冲突。保存时在写事务内重新核验。
- 双方确定后，裁判或组织者可宣布开赛。已排期场次开赛时按实际晋级名单复查冲突。若晋级或改判产生新的时间冲突，赛果及晋级资格保留，组织者调整排班后再开赛。

### 5. 羽毛球计分与晋级

- 选手在宣布开赛后按甲方、乙方的固定顺序提交比分。每方任一队员可代表本方提交，每方最多一份有效记录。首方提报后场次进入「待确认」。
- 一局 21 分制下，先到 21 分且领先至少 2 分的一方获胜。20 平后领先 2 分即胜，29 平后先到 30 分的一方获胜。三局两胜制在提报、确认、争议裁决和申诉改分时使用逐局比分，如 `21-18, 19-21, 21-16`。系统逐局校验并计算总局分，先胜两局即结束。
- 双方比分及逐局记录一致时，系统确认胜方并更新下一轮席位或决赛冠军。比分有分歧时，系统保留两份记录，场次进入「争议中」，下一轮对应席位待定，由裁判或组织者核实裁决。
- 首轮轮空时，实际参赛队直接晋级。待开始、进行中或待确认的场次可登记弃权。系统记录弃权方、原因、胜方及 `W/O`，正式数字比分留空。

### 6. 赛后申诉与重赛

双方参赛且已结束的场次可由本场选手发起申诉。轮空场次只记录自动晋级。申诉期间，后续场次可按排班继续进行。系统在受理、显示待审记录及提交裁决时检查下一轮状态。下一轮进入进行中、待确认、争议中、已结束或申诉复核中时，由组织者专项处理。

| 场景 | 复核人 | 申诉成立时的处理 |
| --- | --- | --- |
| 下一轮尚未开赛 | 裁判或组织者 | 更正比分，胜方改变时同步替换晋级席位 |
| 下一轮已开赛，胜方保持不变 | 组织者 | 更正本场比分，保留后续赛程与结果 |
| 下一轮已开赛，胜方改变 | 组织者 | 改判并沿晋级路线重置受影响的后续场次 |
| 决赛 | 裁判或组织者 | 更正成绩并同步冠军归属 |

复核人可驳回申诉。下一轮已开赛时，组织者也可维持原赛果并记录专项复核意见。重置后续场次时，系统保留另一条晋级路线的席位，清空受影响场次的正式赛果和赛事冠军，停用相关比分提报，以组织者裁决关闭原有待审申诉并记录原因。双方已确定的场次回到「待开始」，其余场次等待晋级名单。赛事恢复为「进行中」。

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
        +string official_game_scores
        +string result_type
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
        +string game_scores
        +bool is_active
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
    [*] --> 已结束 : 首轮轮空自动晋级
    待定对手 --> 待开始 : 上一轮胜方全部晋级
    待开始 --> 进行中 : 裁判/组织者开赛
    待开始 --> 已结束 : 赛前弃权
    进行中 --> 待确认 : 一方首次提交比分
    进行中 --> 已结束 : 赛中弃权
    待确认 --> 已结束 : 另一方提交一致比分 / 弃权
    待确认 --> 争议中 : 另一方提交不同比分（保留双份记录）
    争议中 --> 已结束 : 裁判/组织者核实裁决
    已结束 --> 申诉复核中 : 双方参赛且本场选手申诉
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

    Note over UI,M: 比赛已由裁判或组织者宣布开赛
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
    Start(["本场选手发起申诉"]) --> File{"双方席位、正式结果、申请人及待审记录符合条件？"}
    File -- "否" --> Reject["提示申请人核对申诉条件"]
    File -- "是" --> Review["受理申诉，显示当前复核权限"]
    Review --> Check{"提交裁决时，下一轮是否已开赛？"}
    Check -- "否，含决赛" --> Normal["裁判或组织者复核"]
    Check -- "是" --> Org["组织者专项复核"]
    Normal -- "驳回" --> Keep["维持原判"]
    Org -- "驳回或记录专项意见" --> Keep
    Normal -- "更正成绩" --> Update["更新比分，按胜方同步晋级席位或冠军"]
    Org -- "更正成绩" --> Winner{"胜方是否改变？"}
    Winner -- "否" --> Correct["更正本场比分，保留后续赛程"]
    Winner -- "是" --> Reset["改判并重置受影响场次，停用原比分并关闭相关待审申诉"]
    Keep --> Log["记录裁决及审计日志"]
    Update --> Log
    Correct --> Log
    Reset --> Log
    Log --> End(["复核结束"])
```
