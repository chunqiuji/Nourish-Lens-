# Nourish Lens · 食光营养

**从一张食物照片开始，了解饮食结构，逐步形成可持续的饮食习惯。**

Version 0.7.2. An open-source, Chinese/English AI skill with saved questionnaires, live second-precision local-clock reads, meal classification, conventional estimates for recognizable foods, selective zero accounting, sourced nutrient references and daily visual progress. MIT licensed. Recognition runs in the host AI; calculations and state run locally.

## 中文说明

### 适合什么场景

- 上传一餐的照片，识别可能的食材、做法和实际食用份量，说明油、酱汁、生熟重量等估算假设。
- 查看能量、蛋白质、碳水、脂肪和膳食纤维区间；有可靠成分数据时展示钙、铁、锌、钾、钠和部分维生素。
- 首次使用补问年龄、身高、体重并保存；之后读取已有资料，不重复问卷。已在对话中给过的答案直接复用。
- 默认自动保存每次食物摄入，按用户当地日期累加；新的一天另算，历史记录保留。明确要求“仅预览”时不保存。
- 用户没说餐次时，根据当地时间推测早、午、晚餐；不能确定时询问。少量食物先确认正餐或加餐，加餐计入营养但不占正餐餐次。
- 用 ⚡能量、💪蛋白质、🌾碳水、🥑脂肪、🥬膳食纤维的统一图标列表与进度条展示，不用营养素表格。自动生成离线彩色 HTML 日报和文字版。
- 进度展示仅保留上述五项和 🍊维生素 C，共六项。其他营养数据仍可用于单独查询；正常食物信息不足时按常规份量和匹配成分估算；酱料、无法识别和少量可忽略的配料按 0 记账；可展开查看 0 填充明细。
- 每次新照片实时读时钟到秒，按当前 IANA 时区及夏令时规则换算，不复用旧消息时间。旧记录只知道餐次时，显示餐次即可，不编造具体时刻。
- 不明食物先询问；仍不明确就单独列为“未计入”，继续计算确认过的食物。跳过物品保留原始状态，营养记账贡献按 0 填充。
- 正常食物未知精确重量、品种或部分成分时，使用常规份量和相近做法的数据库数据，注明估算依据；例如一颗猕猴桃按标准一颗的可食份量估算。不能仅因缺少称重而归零。
- 主动根据用户选择地区查询权威每日参考量；已内置经过核对的美加 14–18 岁参考量计算器，其他人群由宿主查询适用来源，不套用错误年龄组。
- 根据食材、设备、时间、预算、饮食限制和口味，提供一项可执行的烹饪调整。
- 中文、英文都可使用；默认跟随用户语言，明确要求时提供双语。

照片不能直接测出营养素含量。AI 先识别食物并估量份量，再匹配成分数据；每日所需量另结合个人情况与当地官方膳食参考。正常食物采用常规估算，0 记账仅用于酱料等调味类（不含油）、询问后仍不能识别的食物及少量可忽略的配料，且保留原因。日报默认标记为“今日已记录”，不假设用户已经记录所有食物。

### 如何使用

在支持本地 skills 和图片输入的 AI 助手中，将整个 `nourish-lens` 文件夹放入该助手的技能目录，并按宿主说明加载。入口是 [SKILL.md](SKILL.md)，Codex 界面元数据在 `agents/openai.yaml`。不同宿主的安装和重载方式不同；本项目不承诺一个通用安装命令。无需先配置 USDA API 就可以使用宿主可访问的官方数据或用户提供的食品标签。

示例请求：

> 使用 $nourish-lens 分析这张午餐照片。米饭和菜都是熟的，我吃了大约四分之三。请先给估算区间，并告诉我哪些信息不确定。

> 把这餐记入我今天的饮食记录，和早餐合并，展示蛋白质与膳食纤维进度。每日参考沿用我已经提供的计划。

> 我只有平底锅和 15 分钟，不吃乳制品。请根据这餐建议一个下次容易做到的调整，不需要复杂菜谱。

Python 3.10+ 可运行确定性辅助脚本，不需要第三方 Python 库。以下命令在项目目录执行：

```bash
python scripts/daily.py status
python scripts/daily.py profile --age 18 --height 180 --weight 75
python scripts/nutrition.py analyze examples/meal.demo.json --lang zh
python -m unittest discover -s tests -v
```

正常工作流先读 [持久化与餐次说明](references/state-and-meals.md)，数据结构见 [计算格式](references/data-contract.md)。默认资料位置为 Windows 的 `%LOCALAPPDATA%/NourishLens`，其他系统使用用户数据目录；可通过 `NOURISH_LENS_HOME`、`--data-dir` 或本地 `settings.local.json` 指定。问卷、日志和个人报告保存在该私有目录，不随开源包分发。同一文件系统和数据目录可跨聊天复用；不承诺跨设备同步。不要把示例数据导入真实日志。

每次普通记录运行 `daily.py log` 后，`reports/YYYY-MM-DD.html` 与 `.md` 会刷新，已打开的页面需要重载才能看到最新文件。不依赖后台服务。当前时区优先取宿主用户上下文，不能从中文或操作系统时区猜测。默认正餐时间窗为 05:00–10:29、10:30–14:59、17:00–21:59；用户的明确说明优先。小份量提示阈值只是分类问询规则，不是进餐量标准。

可选 USDA FoodData Central 接入：通过宿主环境变量/密钥设置提供 `FDC_API_KEY`，然后使用 `scripts/fdc.py search` 与 `food`。辅助程序只发送食物名称或条目 ID，不上传照片和健康资料。图片仍由 AI 宿主处理，其隐私取决于宿主设置。API 密钥获取方式与数据许可见 [USDA 官方 API 文档](https://fdc.nal.usda.gov/api-guide/)。其他国家食物数据库可按相同数据结构接入；目前没有内置各国数据库自动适配器或完整全球推荐量表。

### 文件与实现边界

| 文件 | 用途 |
| --- | --- |
| `SKILL.md` | AI 的触发范围、识别流程、估量、日报和回复规则 |
| `scripts/nutrition.py` | 区间计算、数据覆盖、去重、更正、本地日志、中英日报 |
| `scripts/daily.py` | 首次问卷、资料复用、当地时间餐次判断、加餐区分、每日自动累加 |
| `scripts/time_context.py` | 实时时钟、IANA 时区与夏令时换算，精确记录到秒 |
| `scripts/reference_intakes.py` | 经核对的美加 14–18 岁 DRI/EER 参考量计算 |
| `scripts/presentation.py` / `assets/dashboard.html` | 图标列表、区间进度条、响应式离线 HTML |
| `scripts/fdc.py` | 可选 USDA 搜索、详情查询与单位标准化 |
| `references/data-sources.md` | 食物成分来源、各地区参考量入口与计算约定 |
| `references/data-contract.md` | JSON 结构、来源追踪和命令行接口 |
| `references/vision-guide.md` | 识图四步 SOP、尺度与可食份量锚点、关键问询及图文证据优先级 |
| `references/state-and-meals.md` | 私有数据位置、问卷状态、餐次与自动记录流程 |
| `references/us-ca-references.md` | 美加参考量来源、适用范围与所需输入 |
| `references/coaching.md` | 进度解释、支持性反馈和可行烹饪建议 |
| `examples/meal.demo.json` | 明确标注为虚构的演示输入 |
| `examples/references.demo.json` | 明确标注的合成展示目标与 WHO 参考量，非个人处方 |
| `examples/dashboard.zh.html` / `dashboard.en.html` | 中英彩色可视化演示 |
| `examples/report.zh.md` / `report.en.md` | 中英图标进度条文字演示 |
| `tests/test_nutrition.py` | 数值、缺失数据、日期、重复记录与数据适配测试 |

已经实现的是 skill 指令和可运行的计算/记录工具。照片识别与对话建议由宿主 AI 执行；没有捆绑视觉模型、账号后台、手机界面、自动提醒或云同步。日志是单用户本地 JSON，更新保留当前版本，不提供不可变审计历史。无需这些设施即可先体验核心流程。

每日目标不硬编码成通用减脂配方；健康参考量不等于个人处方。未成年人、孕哺期及有特定疾病/饮食障碍风险的用户，不自动进入热量缺口指导。进度条用于了解记录，不奖励少吃或要求每天每项精确达标。

### 验证与贡献

126 项自动测试通过，覆盖个人标签库闭环与优先匹配、聚餐和单菜混合分摊、用油保护与非法输入，以及剩余缺口、复用修正、滚动统计、CSV、问卷、时钟、区间计算、显示与 FDC 换算。涉及持久化的测试使用临时目录，视觉演示使用合成数据。

FDC 自动测试使用合成响应。2026-11-27 另外使用 USDA 的公开 DEMO_KEY 完成真实食物搜索与 [172421 熟扁豆条目](https://fdc.nal.usda.gov/food-details/172421/nutrients) 详情标准化查询；这只验证当时的连接和字段匹配，不保证以后网络、配额或其他条目。当前没有用真实食物照片测量识别或份量估计准确率。

欢迎贡献有许可的地区数据适配器、食品标签归一化、不同菜系案例和多语言表达。请随更改附带可复现的来源与有意义的测试，使用合成或明确授权且去标识化的数据。真实食物记录、用户照片、健康资料及密钥不应进入公开提交。代码与指令采用 [MIT](LICENSE)，外部数据库遵循各自许可；USDA 数据按其 CC0 说明使用。

## English guide

### What it does

Nourish Lens helps a multimodal AI assistant identify foods, estimate consumed portions and explain uncertainty. On first use, it saves age, height and weight, asking only for missing answers. Subsequent invocations reuse the questionnaire. Ordinary daily tracking automatically saves intake and regenerates cumulative icon-led Markdown and offline HTML progress reports.

Explicit meal labels/times take precedence. Otherwise, current user-local time routes breakfast, lunch or dinner; ambiguous times prompt a question. Small portions prompt “main meal or snack?” before occupying a main-meal slot. Snacks and pending entries still add to daily nutrients. A snack never advances a breakfast/lunch/dinner counter. Resolving a pending label updates the same record without duplicating intake.

A photo estimates intake; it does not determine a person's daily requirements. The skill separates intake estimates, population reference values and an individual plan. Raw missing values remain traceable; the selected accounting view fills their contributions with 0 and labels the fills. Sodium is displayed as a limit, while complete nutrient data for logged foods never imply that all meals were logged. No generic calorie deficit, weight-loss promise or overall health score is built in.

### Use it

Copy the entire folder to the skill location supported by your AI host and load it using that host's instructions. The host needs image understanding for photo input. For deterministic helpers, use Python 3.10+; no third-party Python dependencies are required.

> Use $nourish-lens to estimate this meal from the photo. These are cooked portions and I ate about three quarters. Show a plausible range and the main unknowns first.

> Log this meal and combine it with my breakfast. Compare today's recorded intake with the reference plan I already provided.

> I have a skillet, 15 minutes, and avoid dairy. Suggest one practical cooking adjustment for next time.

```bash
python scripts/nutrition.py analyze examples/meal.demo.json --lang en
python -m unittest discover -s tests -v
```

Read [persistent state and meal routing](references/state-and-meals.md) and the [data contract](references/data-contract.md). `daily.py status` reads saved onboarding state; `profile` merges answers; `log` saves an event and updates that day's visual reports; `classify` resolves a pending meal; `report` rebuilds the selected day. Explicit preview-only requests use `nutrition.py analyze` without logging. Private files stay outside the release and persist only on the same filesystem/data directory; they are not encrypted or synchronized. An optional `FDC_API_KEY` enables USDA lookup. Food searches send terms/IDs, not photos or profiles; image privacy follows the host.

### Status and contributions

This package includes persistent onboarding, time-based meal routing, automatic local logging, corrections, evidence-ID deduplication and Chinese/English icon-led HTML/Markdown reports. Recognition and coaching remain host-AI behaviors. It has no bundled vision model, account system or cloud service. HTML is a responsive snapshot, not a live multiuser app.

All 126 automated tests passed, covering personal label cache management/priority, shared dishes and item overrides, oil protection and invalid inputs, plus gaps, reuse/corrections, trends, CSV, onboarding, clock and arithmetic/UI/FDC checks. Persistence tests use temporary data directories. A live USDA DEMO_KEY lookup for [cooked lentils, FDC 172421](https://fdc.nal.usda.gov/food-details/172421/nutrients) succeeded on 2026-11-27; real-photo accuracy has not been measured. Code/instructions: [MIT](LICENSE); external data retain their own terms.


### 用油与食物贡献 / Oil and food contributions

可见用油的整餐按15g计入一次；看不出用油则不添加，保留食物本身脂肪；酱料仍以0记账。六项营养下方分别显示各食物的贡献量，同日重复食物合并。See [data contract](references/data-contract.md) for the explicit oil-observation flag and grouping fields.


### 高频餐食复用与修正

支持 `repeat --from <meal_id|last>`、私有 `preset save/list/log`、整餐 `scale <meal_id|last> --ratio 0.5` 和 `delete <meal_id|last>`。复用新建餐次、缩放保留原餐次；模板保存在私有目录，整餐缩放同步调整用油。完整命令与单品剩余处理见 [state-and-meals.md](references/state-and-meals.md)。


### 滚动趋势与导出

`weekly --days 7` 统计有记录日期的六项营养日均、区间极值和带数据质量说明的连续观察，输出私有HTML/Markdown周报；`export --format csv --days 30` 导出带UTF-8 BOM的逐餐/每日CSV。空白日不按0处理，原始缺失与0填充分别保留。完整日期窗口与CSV行类型说明见 [state-and-meals.md](references/state-and-meals.md)。

### 下一餐搭配 / Next-meal choices

`daily.py status` 和 `log` 输出六项营养的 `remaining_gaps`：保留摄入区间，分别计算到参考下限、上限的非负差距，参考值未设置时返回 `null`。询问“晚饭吃什么”时，宿主先读取当天缺口，再结合偏好和禁忌提供 2–3 个便利店、外卖或家常搭配；不要求凑满 100%，钠只作为上限提示。字段说明见 [data-contract.md](references/data-contract.md)，建议规则见 [coaching.md](references/coaching.md)。

`remaining_gaps` compares recorded intake with saved reference endpoints, preserving uncertainty and returning `null` for unset references. The host uses a fresh daily status to suggest 2–3 accessible meals adapted to known preferences and restrictions. These are flexible choices, not a quota or deficiency diagnosis; sodium remains limit-only.

### 个人本地食物库 / Personal label cache

包装标签完成一次估算后，保存到私有目录的 `custom_foods.json`。下次提到相同品牌食品，先检索再复用；支持中英文别名、原始每100g/每份标签、已知每份克重、来源和记录日期。缺失标签字段保留未知，不当作印刷的零。新记录优先使用已确认匹配的个人标签数据；名称歧义要求指定品牌或ID，历史餐次及模板保持原数据快照。该文件不得进入开源技能目录。

```bash
python scripts/daily.py food save /private/label.json
python scripts/daily.py food save --json /private/label.json --replace
python scripts/daily.py food search "燕麦奶"
python scripts/daily.py food search "oat milk"
python scripts/daily.py food list
python scripts/daily.py food delete FOOD_ID
# Alternative: actual label values through flags (numbers here are synthetic).
python scripts/daily.py food save --name "Demo drink" --brand "Demo" --alias "示例饮品" --per-serving-g 250 --energy-kcal 150 --protein-g 5 --carbs-total-g 20 --fat-g 5 --fiber-g 2 --vitamin-c-mg 0 --source user_label --recorded-date 2026-12-02
```

Use `--per-100g` for per-100g values (default) or `--per-serving-g MASS` for per-serving values. Optional `--serving-g MASS` preserves a pack mass on a per-100g label. When a date is omitted, provide current user-local time/zone. JSON intervals/nulls and lookup/serving-count input forms are documented in [data-contract.md](references/data-contract.md); privacy, matching and command details are in [state-and-meals.md](references/state-and-meals.md). The cache is local only; it does not add cloud lookup or label OCR.

### 聚餐分摊 / Shared dishes

将整道菜的可食重量交给脚本，按人数或个人比例折算。宿主可以根据照片或常规份量估算整道菜，无需用户逐道称重。单品 `share_ratio` 覆盖餐次比例，例如4人聚餐但某道菜吃一半。输出保留原始整道菜份量、比例和个人份量；保存、更正或复用不会再次分摊。

```bash
python scripts/daily.py log /private/shared-meal.json --servings 4
python scripts/daily.py log /private/shared-meal.json --my-share 0.25
python scripts/nutrition.py analyze /private/shared-meal.json --servings 4 --format json
```

The two flags are mutually exclusive. `servings` must be a positive integer; `my_share` and item `share_ratio` must satisfy `0 < share <= 1`. Do not pre-divide weights before using them. Shared oily dishes still add **one personal 15g oil proxy per event**, never one per dish or another division by people. Later whole-meal leftover `scale` still scales that recorded personal oil. Sauce-zero accounting, natural food fat, private storage, stable IDs and local-time reporting retain their existing rules. See [data-contract.md](references/data-contract.md) for mixed-share JSON and provenance.
