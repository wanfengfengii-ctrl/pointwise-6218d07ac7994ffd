# 社区大字读物印房

阅读站用这套工作台制作大字读物的双色试印样。编排员登记正文和色版，校样员对照正文、墨色和空白批准所见。印房将实纸发给指定台。印台实压并出具首执，验收员点清两色后签样。带班人凭签样号查领冻结依据。

## 运行

需要 Python 3.11，使用标准库、SQLite 和服务端 HTML。

```sh
python3 -B check_project.py
python3 -B run_workday.py demo
python3 -B run_workday.py serve --state ./workday-data
```

物化工程的 `check_project.py` 发现并运行 `tests` 包内的全套 unittest。也可以用 `python3 -B -m unittest discover -s tests -t . -v`。演示以临时目录和三个本机 HTTP 入口实际完成试印。浏览器工作台默认在本机 8765 端口，甲、乙台在 8766、8767 端口。`--port` 可指定印房起始端口。`--state` 保存印房库和两份独立的台库。使用原目录重开会保留已登记的稿、领纸、实压、回件和签样。

## 一个工作日

1. 在印房打开「大字稿」。示例表单提供正文、两组有墨原格和对应底本。登记后记下稿号。
2. 到「校样」选双格试纸。左格只有靛色，右格先靛后赭。正文旁显示各纸格及其原版坐标。
3. 批准所见，取得批准号。另一窗口已改稿时，旧所见须重新查看。已批准件仍可按原号查。
4. 派单选择 P01 和甲台。出单页列出两笔整组原单及指定台的装载入口。
5. 在甲台装入 P01，按台上列表依次实压。页面显示每笔原首执 JSON，答复丢失时可按装载号和原单复领。
6. 将首执 JSON 粘贴到印房「验收」。首色入账后，验收显示赭版右格仍欠。真实回件可晚到，账上按台端实压序位呈现。
7. 收齐后点击签样，凭签样号查看冻结阅读稿、叠印校样、台号、原单和逐格实压出处。
8. 另一张 P02 可以凭同一批准号发给乙台并独立签样。当前稿随后可继续修订，已签样按原样查领。

## 纸格与原据

正文以一开始的 `line` 编号，每行有 `source_id` 和 `text`。色版按实际套色顺序提交两项，每项含 `plate_id`、`colour`、正整数 `width` 与 `height`、`dots`，可提供六位十六进制 `swatch`。墨点的 `original` 和 `target` 都是 `[行, 列]`，以零开始。登记时校验原格和正文映射，出样时按纸型校验目标格。合成包含空白格，格内按声明版序聚合原据。同版多个原点落同一纸格时保留全部稿源，该纸格作为一个色格发放。显式空版用 `dots: []`，在所见和签样中保留版位。非空版的原单按声明版序顺次编号，两版全空时不能领纸。

验收应收来自冻结原单，实收来自印房已核验入账的台端原首执。以 `(版号, 行, 列)` 对比两者，交叠格的两色各有一条台端实压出处。先收次色依然会显示首色欠项。签样固定当时的资料和实收原据。

## JSON 接口

POST 使用 `Content-Type: application/json`。GET 带 `Accept: application/json` 可读取 JSON，否则返回可浏览的 HTML。响应包含相应编号或 `error` 以及可定位的字段。表单请求上限为 1 MiB。

| 工作台 | 方法及路径 | 请求字段与结果 |
| --- | --- | --- |
| 印房 | `POST /draft` | `lines`, `plates`，返回新 `revision_id`、正文和色版 |
| 印房 | `GET /draft` | 可选 `revision_id`，返回 `revision` |
| 印房 | `POST /preview` | `revision_id`, `paper_id`，返回 `preview_id`、版序、逐格色层和稿源 |
| 印房 | `GET /preview` | 带 `preview_id` 读取所见 |
| 印房 | `POST /approve` | `preview_id`，返回 `approval_id` 和固定所见 |
| 印房 | `GET /approval` | `approval_id`，返回原批准件 |
| 印房 | `POST /issue` | `approval_id`, `sheet_id`, `desk`，返回 `issue` 与 `orders` |
| 印房 | `GET /issue` | `issue_id`，返回原领纸及原单 |
| 印台 | `POST /load` | `desk`, `issue_id`, `sheet_id`，可选 `mode`（`whole` 或 `resume`），返回 `load`、原单及实压；续印试点另附 `progress` |
| 印台 | `GET /load` | `load_id`，查装载、原单及已实压 |
| 印台 | `POST /press` | `load_id`, `order_id`，首办或复领原实压首执；续印试点返回该单进度 |
| 印台 | `GET /receipt` | `receipt_id` 或 `load_id` 加 `order_id`，查原首执；试点逐格原据 `kind` 为 `dot` |
| 印房 | `POST /intake` | `receipt` 为台端首执对象（整版首执或逐格 `dot` 原据），返回 `record` 与 `status` |
| 印房 | `GET /status` | `issue_id`，返回实收、欠格及逐格原据 |
| 印房 | `POST /seal` | `issue_id`，返回固定签样与 `seal_id` |
| 印房 | `GET /lookup` | `seal_id`，返回原固定签样 |

台号为 `north` 和 `south`。装载时台端读原派单，随后按本机原单副本实压。回件入账向原台核对已提交的首执。相同回件可重投，格组以集合核对并按行列规范化。同号异文不会覆盖已入账回件。查无记录返回 404，输入稿面不合法或纸外投影返回 422。旧稿批准、实纸重复发放、错台错纸、错装载错序、回件冲突及欠项签样返回 409。新回件的原台暂时无法联络时返回 503，可以用同一原首执重交。

## 断压续印试点

`POST /load` 带 `mode=resume` 选择续印试点，网页装载表单提供该选项；首次装载省略该字段时仍按普通整版办理。模式随首次装载固定：重投未指定模式时复领原装载，显式要求变更模式返回 409。

- 试点的 `POST /load` 与 `GET /load?load_id=…` 在原装载响应中附 `progress`，按冻结原单顺序列出每色的 `order_id`、`pressed`、`missing`、`receipt_ids`。
- `POST /press` 仍提交 `load_id` 和 `order_id`，首压与续办同入口。设备失答只实压部分格时也返回 200 和已核实进度；对已完成单再办只显示现有结果；前色欠格时返回 409 且不推动压头。`GET /load`、`GET /receipt` 等查询均不推进或唤醒压头。
- 每个实际版格有一张固定原据：`kind` 为 `dot`，`cells` 恰含实际落墨的一格，`actual_sequence` 取压头脉冲号 `pulse_id`，`command` 是实际产生该脉冲的指令标识（原令与补令不同）。复领及服务重开后同一实压沿用原脉冲号和内容。
- 每个应压版格只可实际落墨一次：迟到旧令在续写前到达则余部归原令、续办不重压；旧令暂扣到后续色版实压之后才释放时，过期窗口不落墨，已落脉冲保留。
- 验收可乱序交逐格原据，重复交回只算一次；错纸、错单、错格、错源、同号异文或同一版格另记实压返回 409，拒收不改账。按实际落墨顺序核对色版先后，欠格拒签。
- 签样 `coverage.provenance` 逐格保留首执号、原单、装载、台号、实压序及 `command`，冻结校样保留该格原稿出处；服务重开后可凭 `seal_id` 原样查回。普通整版办理、旧签样与原回归的 JSON 和网页办理保持原约定。
- 每台压头使用独立 SQLite 文件 `<desk>-head.sqlite3`（与台库同目录），只记录原始坐标、窗口和脉冲，演练控制（`arm_cut`、`release` 等）见 `INTERRUPTED-PRESS.md`，无网页入口。

