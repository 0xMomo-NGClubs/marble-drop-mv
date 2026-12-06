# 小球坠落视频 · 通用版（marble-drop-mv）

把一首现成的歌（mp3 / wav / m4a）做成「小球沿着墙一路弹跳下落」的卡点 MV，**一条命令出成片**。

一颗玻璃弹珠在墙上的 3D 小道具之间一路弹跳下落，镜头跟着往下走：

- **有人声的地方每个字碰一次，没人声的地方踩拍点**
- 真实歌词一句一句写在墙上（自动从酷狗、网易云、lrclib 搜）
- 道具、墙色、氛围（雨、风、雪、花瓣、落叶……）和墙上的贴纸**按歌词关键词自动搭配**
- 没人声的间隔里墙上写「记得点赞」「记得关注」
- 最后一帧和第一帧一模一样，**整支视频可以无缝循环**
- 1080×1920 竖屏 60fps，自动配上原曲，封面就是成片第一帧

**不需要语音识别模型，也不需要图片生成模型。** 只要 Python、ffmpeg、Node 和一个 Chrome / Edge 浏览器，macOS / Windows / Linux 都能跑。

## 用 Agent 一句话安装和使用

Claude Code、Codex、Cursor、Devin 这类 AI Agent 都可以帮你装好。把下面这段话原样发给你的 Agent：

```text
请把 https://github.com/GordenSun/marble-drop-mv 安装成你的技能（Skill）：克隆到你的技能目录，命名为「小球坠落通用版」，在 scripts/ 里跑 npm install，再跑 python3 scripts/doctor.py，把缺的依赖装好。以后我发歌给你，就按仓库里 SKILL.md 的步骤做成小球坠落视频。
```

装好以后，在 Agent 里发一个音频文件（mp3 / wav / m4a），再加一句「把这首歌做成小球坠落视频，歌名 XXX，歌手 XXX」，它就会做成小球坠落视频，把成片和封面发给你。

## 演示

周杰伦《爱在西元前》，默认参数一条命令做出来的（没装人声分离模型，M3 Max 上全程 136 秒）：

<p align="center">
  <a href="docs/demo.mp4"><img src="docs/demo.gif" width="320" alt="演示：爱在西元前"></a>
</p>

- 完整演示视频（540p，带原曲）：[docs/demo.mp4](docs/demo.mp4)
- 原画质 1080p 60fps：见 [Releases](https://github.com/GordenSun/marble-drop-mv/releases/tag/v1.0.0)

全片 24 张抽帧：

![全片抽帧](docs/shots.jpg)

## 安装

### 1. 装依赖

| 依赖 | 要求 | macOS | Windows | Linux |
|---|---|---|---|---|
| Python | 3.9+，带 numpy、Pillow | 自带或 `brew install python` | [python.org](https://www.python.org/) | `sudo apt install python3 python3-pip` |
| ffmpeg | 带 libx264 | `brew install ffmpeg` | `winget install Gyan.FFmpeg` | `sudo apt install ffmpeg` |
| Node.js | 18+ | `brew install node` | `winget install OpenJS.NodeJS.LTS` | `sudo apt install nodejs npm` |
| 浏览器 | Chrome 或 Edge（能开 WebGL2） | 装 Google Chrome | 自带 Edge | 装 Google Chrome |

### 2. 下载本项目并安装

```bash
git clone https://github.com/GordenSun/marble-drop-mv.git
cd marble-drop-mv
python3 -m pip install numpy Pillow
cd scripts && npm install && cd ..
```

### 3. 体检

```bash
python3 scripts/doctor.py
```

全是 ✓ 就可以开工；有 ✗ 的照它打印的安装命令装好。

> Windows 上把命令里的 `python3` 换成 `python`。

## 使用

### 做一支视频

```bash
python3 scripts/make.py 爱在西元前.mp3 --title 爱在西元前 --artist 周杰伦
```

- 在**当前文件夹**里建 `小球坠落_<歌名>/`，里面有成片 `<歌名>_小球坠落.mp4`、`封面.png`、`制作报告.md`。
- 4 分钟的歌在 M3 Max 上约 2–3 分钟，普通电脑 5–8 分钟，大部分时间在渲染。
- 中途失败，照它打印的提示处理后**重跑同一条命令**，做过的步骤会接着用。
- 做完看一下 `制作报告.md`，带 ⚠ 的条目要留意（比如歌词和音频不是同一个版本、人声卡点可能不准）。

### 常用参数

| 参数 | 作用 |
|---|---|
| `--title 歌名 --artist 歌手` | 搜歌词和片头都靠这两样，尽量给 |
| `--dir 目录` | 工程放到指定目录 |
| `--no-lyrics` | 纯音乐 / 不要歌词：全部踩拍点 |
| `--lrc 歌词.lrc` | 用自己的歌词（必须带时间轴，形如 `[01:23.45]歌词`） |
| `--separate` | 装并使用人声分离模型，人声卡点更准（见下方「可选升级」） |
| `--align ctc` | 开源 `torchaudio MMS_FA` CTC 强制逐字对齐（复用 `--separate` 环境，无逐字歌词也能 ±10ms 精准对齐） |
| `--click` | 合成多音色听觉验拍音频 `work/click_check.wav`，渲染前听耳朵就能核对卡点 |
| `--cover 封面.jpg` | 从专辑封面提取 OKLCH 护眼安全配色（纯 numpy+Pillow，零新增依赖） |
| `--mode dark` | 丝绒暗黑夜色模式（自适应浅色描边歌词与点光源光照），默认 `pastel` 浅色纸墙 |
| `--hit-style awaken` | 道具受击**永久觉醒状态**（云变暖黄、花绽放、常亮微光）+ `--hit-light` 动态彩色 3D 点光源照墙 |
| `--director` | 自动生成歌词意象诗意特效 `work/director.json`（飞鸟/玫瑰/钢琴波浪/月光/黑胶/烛火 + 逐字爆发），支持 `<工程目录>/custom_fx.js` 插件 |
| `--seed 2` | 换一套道具轮换和另一面墙 |
| `--themes love,night` | 只在这几个主题里配道具和贴纸 |
| `--stop shots` | 只出 24 张抽帧图 `work/shots/sheet.jpg`，先看效果再渲染 |
| `--stop plan` | 只出分段方案 `plan.json`，想手改时用 |
| `--jobs 4` `--fps 60` `--w 1080 --h 1920` | 渲染并发数、帧率、分辨率 |

### 手改某一段

1. 打开工程目录的 `plan.json`，找到 `sections` 里那一段（`name` 里有这一段的歌词）。
2. 改 `prop`（道具）、`wall`（墙色）、`light`（光线）、`fx`（氛围）、`fxAmt`（氛围浓度）、`stickers`（贴纸组）、`rail`（加一段轨道）、`palette`（道具颜色）。
3. 把文件开头附近的 `"auto": true` 改成 `"auto": false`。
4. 重跑同一条 `make.py` 命令。名字写错时会报错并列出最像的几个。

字段说明和所有可用名字见 [SKILL.md](SKILL.md)。

### 浏览器里预览与交互式卡点校准

```bash
node scripts/render.mjs serve 小球坠落_爱在西元前    # 打开 http://127.0.0.1:8765/
```

内置 **交互式波形与单字卡点校准工作台**：支持 `0.5x / 0.75x / 1.0x` 变速播放、一键切换多音色 Click 验拍音轨、全局相位偏移滑条、在音频波形上直接左右拖拽单字/拍点竖线，点「保存微调并重建关卡」即刻生效。

## 素材库

**3D 道具 36 种**（木琴键、小鼓、钢琴键、雨伞、云、爱心、猫猫头、灯笼、土星……）：

![3D 道具一览](assets/道具一览.jpg)

**图片立牌 64 个**、**氛围 11 种**（雨、暴风雨、风、雪、花瓣、落叶、音符、小爱心、闪光、星星、泡泡）、**贴纸 20 个主题 × 16 个图标**：

![贴纸一览](assets/icons/_一览.jpg)

## 可选升级

三项都不是必须的，不装也能出片。

### ① 人声分离模型（Demucs，约 500 MB）：人声卡点更准

默认不装模型，从整首歌里粗提人声来找每个字的起音。装上人声分离模型后，用分离出来的干净人声，球碰的位置更贴着唱出每个字的那一刻：

| | 默认（不装模型） | `--separate` |
|---|---|---|
| 人声信号 | 从整首歌里粗提（中置声 + 去掉按小节重复的伴奏） | Demucs 分离出的干净人声 |
| 和精准流程相差 60 ms 以内的字 | 70–82% | 87–94% |
| 前面多 / 少一截的版本 | 不一定认得出 | 认得出 |
| 变速版（比如 1.08 倍速） | 认得出 | 认得出 |

安装：不用手动装，**同一条命令加 `--separate` 就行**：

```bash
python3 scripts/make.py 爱在西元前.mp3 --title 爱在西元前 --artist 周杰伦 --separate
```

- 第一次运行会在 `~/.local/share/ball-drop-video/venv` 建一个单独的 Python 环境，装 `torch 2.6.0 + demucs 4.0.1`（约 500 MB），再下载 htdemucs 模型（约 80 MB），不会动你系统里的 Python 包。想换位置：设环境变量 `BALL_VENV=<目录>`。
- 需要 **Python 3.10–3.12**（torch 的要求）。N 卡用 CUDA，苹果芯片用 MPS，其他用 CPU（一首歌一两分钟到几分钟）。Windows / Linux 没有 N 卡时会自动装纯 CPU 版 torch。
- 装失败多半是网络或 Python 版本问题；去掉 `--separate` 照样能做。
- **进阶：开源 CTC 强制逐字对齐（`--align ctc`）**：复用同一个 `BALL_VENV` 里的 `torchaudio`（仅额外安装纯 Python 的 `pypinyin`），基于 `torchaudio.pipelines.MMS_FA` + 元音起音吸附实现 ±10 ms 级强制逐字对齐。即使网上没有逐字歌词（只有逐行 LRC），也能免费获得精准人声卡点；搭配 `--click` 生成 `work/click_check.wav` 即可听觉验收。

### ② EdgeSpeak 语音识别：搜不到歌词时自己做一份

[EdgeSpeak](https://edgespeak.com/) 是一个完全在本机运行的语音识别工具（音频不上传）。**通用版本身不调用 EdgeSpeak**，卡点全靠网上的逐字歌词 + 音频算法；EdgeSpeak 能帮上忙的地方：

- **网上搜不到歌词的歌**（冷门歌、自己写的歌、翻唱）：用 EdgeSpeak 把歌识别成带时间轴的字幕，转成 `.lrc`，再用 `--lrc` 喂给通用版，就不用当纯音乐做了。
- **精准版流程**：作者自用的完整版「小球坠落视频」用 EdgeSpeak 在分离出的人声上做整首识别（认出剪辑版、现场版这种“中间少一段 / 多唱一遍”的版本）和逐句强制对齐，卡点比通用版更准。上表里的「精准流程」就是指它。技能里没有带这部分是因为EdgeSpeak收费且需要下载比较大的模型。

安装：

```bash
# macOS（Apple Silicon）/ Linux x86_64
curl -fsSL https://edgespeak.com/install.sh | sh
# Windows x64：安装 EdgeSpeak 桌面版，自带 edgespeak-cli

edgespeak-cli login      # 浏览器登录激活（新账号有 7 天试用）；没有账号可以 edgespeak-cli trial
edgespeak-cli status     # 检查是否可用
```

搜不到歌词时的做法：

```bash
# 1. 识别成带时间轴的字幕（先用 --separate 跑过一次的话，用工程里的 work/vocals.wav 识别更准）
edgespeak-cli transcribe 我的歌.mp3 --language zh -o 我的歌.srt

# 2. SRT 转成 LRC
python3 -c "import re,sys;print('\n'.join('[%02d:%05.2f]%s'%(int(h)*60+int(m),int(s)+int(ms)/1000,t.strip()) for h,m,s,ms,t in re.findall(r'(\d+):(\d+):(\d+)[,.](\d+) --> .*\n([^\n]+)',open(sys.argv[1],encoding='utf-8').read())))" 我的歌.srt > 我的歌.lrc

# 3. 打开 我的歌.lrc 把识别错的字改掉，然后
python3 scripts/make.py 我的歌.mp3 --title 我的歌 --artist 我 --lrc 我的歌.lrc
```

### ③ 图片生成模型：让墙上的贴纸更贴这首歌

自带的 320 个贴纸图标、64 个图片立牌已经覆盖了常见题材（恋爱、失恋、雨天、晴天、夜晚、海边、校园、故乡、古风……）。如果你能用图片生成模型（GPT Image、Nano Banana、Midjourney、即梦、Stable Diffusion 等都行），可以按歌词生成一组新图标加进图库，以后每首歌都能用。

**1. 打印提示词**，交给图片模型出一张 4×4 的贴纸拼图，存成 PNG（透明背景最好，纯绿幕或纯白底也行）：

```bash
python3 scripts/add_icons.py --prompt 4 "小笼包、生煎、豆浆、油条、……（一共 16 个，按从左到右、从上到下的顺序）"
```

**2. 切图并登记进图库**：

```bash
python3 scripts/add_icons.py 拼图.png --theme breakfast --zh 早餐 \
  --names xiaolongbao,shengjian,doujiang,youtiao,...（16 个英文小写名，顺序同上） \
  --keywords 早餐,早上,包子,豆浆
```

- `--keywords`：歌词里出现这些词时自动选这一组。之后 `plan.json` 里写 `"stickers": ["breakfast"]` 也能手动指定。
- 加 `--prop` 登记成图片立牌（被球砸的道具），用法 `"prop": "pic:breakfast"`。立牌要选轮廓接近圆形的东西。
- 报「切出的数量不对」：拼图里有贴纸粘在一起了，让图片模型重出一张。
- 只想给某一支视频用：把透明 PNG 放到 `<工程目录>/stickers/<组名>/`，`plan.json` 里直接写这个组名。

**整套重新生成图库**（给想换画风的人）：准备一个出图脚本，支持 `--prompt <提示词> --ratio <比例> --out <输出路径> --transparent` 这几个参数，然后：

```bash
GEN_IMAGE=/path/to/your_gen_image.py python3 tools/build_library.py
```

清单在 `tools/library_spec.json`。

## 作为 AI Agent 技能使用

仓库根目录的 [SKILL.md](SKILL.md) 是写给 AI Agent 的说明书（Claude Code、Codex、Devin、Cursor 等支持 Skills 的工具都能用）。把仓库克隆到对应的技能目录，然后直接对 Agent 说「把这首歌做成小球坠落视频」就行：

```bash
git clone https://github.com/GordenSun/marble-drop-mv.git ~/.claude/skills/小球坠落通用版   # Claude Code
git clone https://github.com/GordenSun/marble-drop-mv.git ~/.codex/skills/小球坠落通用版    # Codex
git clone https://github.com/GordenSun/marble-drop-mv.git ~/.config/devin/skills/小球坠落通用版  # Devin
cd <上面的目录>/scripts && npm install
```

## 常见问题

| 现象 | 处理 |
|---|---|
| 找不到浏览器 | 装 Google Chrome 或 Edge；或设环境变量 `BALL_BROWSER=<浏览器程序的路径>`；或在 `scripts/` 里跑 `npx playwright-core install chromium` |
| 没有显卡的机器画面起不来 | 设环境变量 `BALL_GL=swiftshader`（用 CPU 画，很慢） |
| 搜不到歌词 / 没网 | 自动当纯音乐做；或用 `--lrc` 给带时间轴的歌词（见上面 EdgeSpeak 一节） |
| 报告里「道具挤在一起」 | 加 `--seed 2`（或 3、4……）重跑 |
| 节拍明显快一倍 / 慢一半 | `python3 scripts/analyze.py <工程目录>/<音乐文件> -o <工程目录>/work/beats.json --bpm <正确的速度>`，再重跑 make.py |
| 人声卡点自检低于 75% | 加 `--separate` 重跑 |

更多细节（分步命令、plan.json 全部字段、维护引擎）见 [SKILL.md](SKILL.md)。

## 交流群

扫码进微信群「解压视频技能」，交流做法、反馈问题、看大家做的视频：

<p align="center">
  <img src="docs/wechat-group.png" width="300" alt="微信群二维码">
</p>

> 二维码 7 天有效，过期了请提 Issue，我会更新。

## 说明

- 成片里带原曲和完整歌词，**公开发布前请确认音乐版权**。演示视频仅用于展示效果。
- 歌词来自酷狗、网易云、lrclib 的公开接口，仅供个人学习使用。

## 开源协议

[MIT](LICENSE)

第三方：[three.js](https://threejs.org/)（MIT，`engine/vendor/THREE-LICENSE`）、[站酷快乐体](https://fonts.google.com/specimen/ZCOOL+KuaiLe)（SIL OFL 1.1，`assets/fonts/OFL.txt`）、[playwright-core](https://github.com/microsoft/playwright)（Apache-2.0，npm 安装）、[Demucs](https://github.com/facebookresearch/demucs)（MIT，可选安装）。
- 感谢 [LinuxDO](https://linux.do) 社区的支持
