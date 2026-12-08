# 轮胎硫化台 · cc-tirecure-lab

其他垂类 · 轮胎硫化台（从零新建，禁同皮换骨）。

- 端口：**14400**
- 栈：quart
- 导航壳：top / 主题 vulcan
- 主链：生胎入模 → 硫化批 → 温压曲线 → 硫变仪读点 → 出模冷却 → 均匀性测 → 动平衡复检 → 出厂硫化签
- 登录：`dispatcher` / `tirecure`；`observer` / `tirecure`
- 禁同骨：F0累计/装罐/铅封/窑火硬度/试块破型/游丝等时/层压抽真空/鞣制灰碱
- 15 切口：`题库/tirecure_15切口规划_20261206.md`

```powershell
cd claude-workspace/scripts
python _smoke_lab_access.py --dir ..\cc-tirecure-lab --keep-up
```

## TC04 门闩：未闭曲线不得落硫变读点

四条钉死：

1. **读点正式不涨** —— 未闭曲线直写 Tc90，同事务拒主行与曲线挂靠边。
2. **未闭原因写在曲线详情** —— `curve_detail` 记「未闭拒写」（含当前态）。
3. **未闭态未断** —— 拒写不改 `press_curve` 状态。
4. **同曲线两侧抢记只一路** —— `tc90_claim` 唯一键 + `IMMEDIATE` 事务。

两路架构：

- **甲侧** `POST /api/tc04/direct`：同事务写 `rheometer_point` + `rheometer_edge`，未闭整体拒写（HTTP 409 `unclosed_curve`）。主链写口 `/api/rheos` 亦经此门闩。
- **乙侧** `POST /api/tc04/shadow`：意图先入旁路账册 `tc90_claim`（shadow/legacy 双轨），正式读点零改；
  `POST /api/tc04/promote` 升正后才落主行+边。未闭意图经 `GET /api/tc04/archive` 沉只读归档。
- **下游读集**：`rheos_svc.formal_set` 只认挂靠边；`cools_svc.coolable_set` 只读已闭曲线集合
  （`curve_closure` + 曲线态=已完成），未闭与未挂齐套读点一律不入集。禁止未闭/已闭两套读引用并写。

三面对账 `GET /api/tc04/audit?ref=<批号>`：曲线占用区、硫变排队栏、出模进度卡同缺。
半修只滤硫变列表时，出模进度卡仍红；三红须分服务救绿（`services_red`）。带 ref 时只对本单曲线对账。

### 校验

```bash
PYTHONPATH=backend:tests python3 -m pytest tests/test_tc04_jia.py tests/test_tc04_yi.py tests/test_tc04_race.py -q
D=$(mktemp -d); TIRECURE_DATA=$D PYTHONPATH=backend python3 scripts/race_tc04_unclosed_rheo.py
```

- 甲 `/tests/test_tc04_jia.py`：未闭拒写、已闭原子落主行+边、坏态（主行已有/边绑开档键）对账点名。
- 乙 `/tests/test_tc04_yi.py`：影子零改正式、升正才落库、禁双读；三面假绿同红、半修仍红、分服务。
- 争用 `/tests/test_tc04_race.py`：同曲线双记 Tc90 只一路。
- 页面路线：温压曲线 → 硫变仪读点 → 出模冷却 → 均匀性测 → 出厂硫化签，五页均有「对账」卡。
- 耗时自检 `/tests/test_tc04_timing.py`：通过。

