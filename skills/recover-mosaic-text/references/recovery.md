# 运行失败时的检查顺序

## 文件与环境

- 在 PowerShell 中用 `Test-Path -LiteralPath $I -PathType Leaf` 确认原文件可读。对话里能看到图像不表示已有本地字节。优先用用户指定路径，其次用原附件。记录实际格式、宽高、哈希及是否有过转码。WebP 可无损也可有损。不要从预览重新截屏。
- Windows 上优先使用 `scripts/run.ps1`。若脚本执行受限，用 `Get-Command python.exe -ErrorAction SilentlyContinue` 和 `Get-ChildItem "$HOME\AppData\Local\Programs\Python\Python*\python.exe"` 寻找解释器。逐个执行 `& $python -B -c 'import numpy,PIL; from scipy.optimize import milp'`。有现成解释器直接使用。在缺包、允许安装且网络可用时，在工作目录建立独立虚拟环境并安装 `numpy Pillow "scipy>=1.9"`。不替换系统字体或修改全局执行策略。
- 非 Windows 可用 Python + NumPy + Pillow + SciPy 跑 `recover.py IMAGE -o DIR --inspect` 确认网格，准确字模需要 Windows DirectWrite 和相同字体。FreeType、Canvas 或 OCR 的近似结果不能宣称等价。
- 使用新的空目录保存每轮结果。有效复验要同时满足进程退出码、图片哈希和本次生成的报告，避免重用旧文件。

## 先救几何，再调整字色

1. `& "$S\scripts\run.ps1" $I -o "$D-inspect" --inspect` 输出 `layout.json`。比较绿色气泡轮廓和屏幕行数。轴投票来自块边界，别把 2 倍谐波误当真网格。用 `--grid NX NY` 指定的是整张图片横纵方向的块数。小气泡无法独立定格时同图共用一个网格。若网格只覆盖选区，先取得该选区的原尺寸和起点，以它为完整坐标系。若网格生成后又裁切，需还原相位或换原图。
2. 字号明显不对时用 `& "$S\scripts\run.ps1" $I -o "$D-size" --scan-sizes 16 18 20 21 22 23 24 26 28`，按非空位置的匹配数比较。检查 `sizes.json` 前两名，增加邻近整数。也可单独试 `--size 24 --align 6`。字体可用 `--font msyh.ttc --face 0 --mode 5`。换字体要重新检验全角步长及字形相位。若模式 5 不匹配，可分别试 4、3 或更换字体索引。不要对不同渲染器通用一个精度结论。
3. 所有行都错，优先检查全局网格、整图缩放、字体、背景和基线。某气泡整片错，先检查它的 `x,base`。前几行对、越往下越错，检查 `pitch`。同一行直到某点都对，之后错位，检查混排、半角标点或空格。只在边缘错，检查字形叠加、框是否越过气泡或覆盖头像。
4. 默认启动时在低匹配气泡周围搜索 ±4 px，用多行非空字位评分。给定 `--config` 则冻结几何，可显式传 `--align 6` 恢复对齐搜索。整张图变化很小时，用 `--tolerance 1` 看候选是否恢复。该值只放宽搜索，最终验证仍逐通道精确。出现大面积无解时不要反复提高容差。

## 手工布局与混排

自动布局失败时，编辑复制出的 JSON。保留同图哈希。以下仅示意字段，按实际图片改数值。

```json
{
  "grid": [48,29],
  "size": 22,
  "font": "msyh.ttc",
  "index": 0,
  "mode": 5,
  "grid_fit": 0,
  "background": [157,242,159],
  "radius": 1,
  "bubbles": [
    {"x":113,"base":82,"pitch":30,"lengths":[10,10,9],"box":[13,8,38,18]}
  ]
}
```

- `x` 是第一字左侧起笔坐标，`base` 是首行整数基线，`pitch` 是行间基线差，均为原图像素。所有行共享 x。特殊缩进或行距不齐时拆成单行框。每行一个长度估计，混排长度先按全角折算。`box` 为马赛克列行序号 [左,上,右,下]，从 0 开始，右下不含。确保包围全部正文和可用空白区，别通过删除误差格来改善分数。
- `& "$S\scripts\run.ps1" $I -o "$D-edit" --config "$D\edit.json"`。换图重新检测，确需在同模板换图才加 `--transfer`。仅迁移排版与参数，清理不适用的 mixed 和 calibration。
- 每行默认自动处理一段被全角字包围的英文，依赖后方至少两个可识别的全角字。若未识别、出现在行尾、只有数字或只错一个位置，指定该气泡的 `"mixed":{"2":{"before":3,"end":240.25,"after":4}}`。键是从 1 起的行号。before/after 为两侧全角字数，end 是紧接英文后的下一字绝对 x（1/4 px）；从英文开始位置加候选串真实 advance 或从右端中文对齐推算。行末可指定 after 为 0。若 end 不明，试间隔 0.25 的相邻位置。多段混排可人工分段试解，再用同一完整行验证。
- 用 `--alphabet alnum` 试字母和数字，`--alphabet ascii` 试全部 95 个可打印 ASCII，或传有限自定义字符集。默认仅大小写字母。看到 truncated 可将 `--limit 30000` 适度提高或缩小字符集并明确限制。不同英文候选占据的宽度可能略有差异，均需整行复验。

## 重估亮度响应

背景应取空白块的主要 RGB。默认 17 级 LUT 见 `scripts/model.py`。若不同，先设置 `background`，再按新背景到字色的差设置 17×3 单调暗度表 `lut`，第 0 行全零。可按每个通道的最大暗度乘 k/16 初始化。预期同一种字体与渲染模式覆盖所有锚点。

从少量高匹配词段开始，可比较领域词表的最小残差。选择跨行、笔画密度不同、边界清楚的短语。将它们的实际位置和内容写成 UTF-8 数组，例如 `[{"x":113,"base":82,"text":"今天"},{"x":113,"base":112,"text":"下午","holdout":true}]`。实际训练需更多字符。不要把预期答案作为模板再声称是独立识别。

```powershell
& "$S\scripts\run.ps1" $I -o "$D-fit" --config "$D\edit.json" --anchors "$D\anchors.json"
Get-Content "$D-fit\fit.json" -Raw -Encoding UTF8
```

- 至少 48 个有墨迹的训练采样格且设计矩阵秩为 16。检查 train 和 holdout 的样本数、before/after 和误差。只用训练集拟合，留出整行或整气泡复核。没有留出数据就明确写同图拟合。
- 样本不足时补充稀缺灰度区间。若拟合矛盾、留出变坏或只能解释少量样本，回退上一版参数，重新检查坐标和锚点。不要用被调参的同一批字宣称盲测通过。
- 均值池化、局部不规则马赛克、二次缩放、强 JPEG 压缩、纯色遮挡均可能超出本求解器。只给已验证部分和必要的未决条件。
