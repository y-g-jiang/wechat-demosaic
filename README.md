# wechat-demosaic-net

原图在我的电脑上的6.3astra-pro和翔宇情的6.3astra-max上独立一句话跑通了。但是在我的6.3astra-极高中并没有成功。

为方便网友用6.3astra-极高复现，我设此skill。我让一个低思考强度、没看过前文的独立模型只靠 Skill 和原图作答。它选出的四条消息逐字一致，也指出了首句可能改变句意的歧义。另测的 5 张合成图用了 3 种字号都通过候选。

建议全流程png不压缩。

常用字库、完整字库、只看绿色通道和允许 1 级误差这四组结果都复现了。我还把第三条的“我”故意换成“他”，脚本准确指出了出错的行和字位，并找到了 6 个不匹配的色块。

<img width="1440" height="681" alt="image" src="https://github.com/user-attachments/assets/5b906e78-497f-483a-9ada-a6704fb7cdec" />

## 使用方法

下载并解压本仓库，保留 [`recover-mosaic-text`](skills/recover-mosaic-text/) 整个目录。用 Codex 打开仓库根目录，附上有权处理的原尺寸截图，发送这段话即可。

> 请按 `skills/recover-mosaic-text/SKILL.md` 处理这张截图。先列出仅凭像素能确定的字，再标出根据上下文选的字。最后用同一套参数逐格复验，保留仍有多种读法的位置。

默认针对 Windows 微信绿色气泡、微软雅黑 22 px 和规则方块马赛克。请尽量使用未经缩放、裁切或二次压缩的原图。完整匹配需要 Windows DirectWrite 和对应字体。

### 在 PowerShell 中复现

需要 Python 3.9 或更高版本和 Windows 的 `py` 启动器。在仓库根目录打开 PowerShell，把第一行换成你的图片路径。命令会创建独立的临时目录，用于安装依赖和保存结果。

```powershell
$I = 'D:\images\example.png'
$D = Join-Path $env:TEMP ("mosaic-" + [guid]::NewGuid().ToString('N'))
$run = '.\skills\recover-mosaic-text\scripts\recover.py'
py -3 -m venv "$D\venv"
$python = "$D\venv\Scripts\python.exe"
& $python -m pip install numpy Pillow "scipy>=1.9"
& $python -B $run $I -o $D
Get-Content "$D\mask.txt","$D\choices.txt" -Encoding UTF8
```

`mask.txt` 标出仍有歧义的位置，`choices.txt` 列出备选，完整集合在 `candidates.json`。`draft.txt` 只取每个位置的首选。复制一份，按截图里的换行逐行校对并保存为 UTF-8。

```powershell
Copy-Item "$D\draft.txt" "$D\chosen.txt"
notepad "$D\chosen.txt"
```

保存后再运行下面的命令。它会沿用第一次检测的排版和采样参数，把校对稿重新渲染，逐格比较 RGB 值。

```powershell
& $python -B $run $I -o $D --config "$D\layout.json" --verify "$D\chosen.txt" --audit "$D\candidates.json" --variants
Get-Content "$D\verification.json" -Raw -Encoding UTF8
```

检查 `audit.out_of_set` 是否为空、`exact` 是否等于 `cells`，再看 `substitutions` 中哪些单字或字母串替换也能通过。**即使每个色块都吻合，原文仍可能有多种读法。**

[Skill 完整说明](skills/recover-mosaic-text/SKILL.md) · [像素反推、消融实验与多解证明](skills/recover-mosaic-text/references/method.md) · [字号、网格和混排问题排查](skills/recover-mosaic-text/references/recovery.md)
