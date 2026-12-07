---
name: 小球坠落通用版
description: 把一首现成的歌（mp3 / wav / m4a）做成“小球沿着墙一路弹跳下落”的卡点 MV，不需要语音识别模型，也不需要图片生成模型：一条命令做完。一颗玻璃弹珠在墙上的 3D 小道具（36 种）和图片立牌（64 个）之间弹跳，有人声的地方每个字碰一次，没人声的地方踩拍点；真实歌词一句一句写在墙上；道具、墙色、氛围（雨、风、雪、花瓣……）和墙上的贴纸（自带 320 个图标、20 个主题）按歌词关键词自动搭配；成片首尾相接可以无限循环；封面是成片第一帧。流程：问歌名和歌手 → make.py（搜歌词 → 纯算法定人声卡点 → 自动分段配道具 → three.js 逐帧渲染 1080×1920 60fps → 配上原曲）→ 把制作报告里带 ⚠ 的几条告诉用户。可选升级：装人声分离模型（约 500 MB）让卡点更准；有图片模型时往图库里加图标。Use when the user asks for a 小球坠落 / 小球下落 / 弹珠 / 音乐小球 / 卡点小球 video or a marble-drop music visualizer; works without any speech-recognition or image-generation model. 只依赖 Python、ffmpeg、Node 和一个 Chrome / Edge 浏览器，mac / Windows / Linux 都能跑。
---

# 小球坠落通用版

`$S` = 本文件所在目录下的 `scripts/`。下面的命令里把 `$S` 换成它的绝对路径。Windows 上 `python3` 写成 `python`。

成品：片头墙上写着歌名和歌手，一颗弹珠从轨道上滚下来，在墙上的小道具之间一路弹跳下落，镜头跟着往下走。有人声时每个字碰一次，没人声时踩拍点。真实歌词一句一句写在墙上，没人声的间隔里写“记得点赞”“记得关注”。最后球落回开头的轨道口，最后一帧和第一帧一样，可以无限循环。

## 照着做（一共三步）

### 第 1 步：问清歌名和歌手

用户没说就先问（文件名里看得出来就不用问）。纯音乐不用歌手。

### 第 2 步：跑一条命令

```bash
python3 $S/make.py <音乐文件> --title <歌名> --artist <歌手>
```

- 在**当前文件夹**里建 `小球坠落_<歌名>/`，成片、封面、报告都在里面。想放别处加 `--dir <目录>`。
- 4 分半的歌总共约 5–8 分钟（渲染占大头）。命令的超时时间给 20 分钟，或放后台跑。
- 纯音乐 / 不要歌词：加 `--no-lyrics`。自己有带时间轴的歌词：加 `--lrc 歌词.lrc`。
- 中途失败，照它打印的提示处理后**重跑同一条命令**，做过的步骤会接着用。

### 第 3 步：读最后的「制作报告」，转告用户

报告也存在工程目录的 `制作报告.md`。

1. 告诉用户成片和封面的路径。
2. 报告里「要告诉用户的」下面每一条 ⚠，**原样告诉用户**，不要省。
3. 报告里「可以告诉用户的升级」也转告，由用户决定要不要做：
   - **人声卡点想更准**：装人声分离模型，要下载约 500 MB。用户同意后，同一条命令加 `--separate` 重跑。
   - **贴纸想更贴这首歌**：用户有图片生成模型的话，可以生成新图标加进图库，见下面“往图库里加图标”。
4. 打开 `work/shots/sheet.jpg`（全片 24 张抽帧）看一眼，按“交付前检查”过一遍。

## 交付前检查

- [ ] 报告里有「首尾帧一致，可以无缝循环」。
- [ ] 抽帧图里：墙上的歌词是这首歌的词、没有乱码；道具和贴纸看得清；球在画面里。
- [ ] 报告里的版本对齐是「同一个版本」。不是的话（整体偏移、几倍速、带 ⚠），把结论告诉用户。
- [ ] 成片和封面两个文件都在。

## 用户想改的时候

### 换一种搭配（最简单）

```bash
python3 $S/make.py <同样的参数> --seed 2                 # 换一套道具轮换和另一面墙
python3 $S/make.py <同样的参数> --themes love,night      # 只用这几个主题
```

### 改某一段

1. 打开工程目录的 `plan.json`，找到 `sections` 里那一段（`name` 里有这一段的歌词）。
2. 只改下表里的字段，名字必须从本文的清单里抄，不要自己造。
3. 把文件开头附近的 `"auto": true` 改成 `"auto": false`。
4. 重跑同一条 `make.py` 命令。名字写错时它会报错并列出最像的几个。

| 字段 | 意思 | 例子 |
|---|---|---|
| `prop` | 这一段的道具。写一个，或写数组轮着用 | `"umbrella"`、`["cat", "bear"]`、`"pic:pets"` |
| `wall` | 墙色，要浅色 | `"#cfd6de"` |
| `light` | 光线：阴雨 0.85，平常 1.0，晴天 1.08 | `0.85` |
| `fx` | 氛围，可以叠加 | `"rain"`、`"rain+wind"`、`["leaf", "wind"]` |
| `fxAmt` | 氛围浓度，0.3–1.5 | `1.0` |
| `stickers` | 墙上贴哪几组贴纸 | `["rain", "love"]` |
| `rail` | 这一段前面加一条轨道（球滚 4 拍） | `true` |
| `palette` | 道具颜色（不写用默认色） | `["#ff6b6b", "#ffd43b"]` |

不要改 `t`（段落起点）；不要加别的字段。整首的球色在 `"ball": { "color": "#2f7df6" }`，和道具撞色时换一个。

### 可用的名字

**3D 道具 36 个**（图：`assets/道具一览.jpg`）

- 板类（球落在板面上）：`bar` 木琴键 · `tile` 发光玻璃砖 · `book` 书 · `drum` 小鼓 · `piano` 钢琴键 · `cassette` 磁带 · `cymbal` 镲片 · `donut` 甜甜圈 · `macaron` 马卡龙 · `lotus` 荷叶 · `keycap` 键帽 · `tamb` 铃鼓
- 圆类（球碰在圆周上）：`flower` 花 · `cloud` 云 · `umbrella` 雨伞 · `sun` 笑脸太阳 · `heart` 爱心 · `star` 星星 · `bell` 铃碗 · `mushroom` 蘑菇 · `note` 音符 · `vinyl` 黑胶唱片 · `moon` 月牙 · `cat` 猫猫头 · `bear` 小熊头 · `bunny` 兔兔头 · `duck` 小黄鸭 · `balloon` 气球 · `lollipop` 棒棒糖 · `strawberry` 草莓 · `lantern` 灯笼 · `planet` 土星 · `snowflake` 雪花 · `leaf` 叶子 · `fish` 小鱼 · `mic` 麦克风

**图片立牌 4 组 64 个**（图：`assets/立牌一览.jpg`）：`pic:pets` 团子动物 · `pic:beats` 音乐圆物 · `pic:sweets` 甜点水果 · `pic:sky` 天空奇趣。整组 16 个轮着用写 `"pic:pets"`，只用一个写 `"pic:pets/cat"`。

**氛围 11 种**：`rain` 雨 · `storm` 暴风雨（带闪电）· `wind` 刮风 · `snow` 雪 · `petal` 花瓣 · `leaf` 落叶 · `note` 音符 · `heart` 小爱心 · `spark` 闪光 · `star` 星星 · `bubble` 泡泡

**贴纸主题 20 个，每个 16 个图标**（图：`assets/icons/_一览.jpg`，清单：`assets/icons/index.json`）

`music` 音符乐器 · `stage` 乐队舞台 · `love` 恋爱甜蜜 · `heartbreak` 失恋伤感 · `rain` 雨天 · `sunny` 晴天 · `night` 夜晚星月 · `sea` 海边夏天 · `winter` 雪与冬天 · `autumn` 秋天 · `spring` 春天花开 · `campus` 校园青春 · `city` 城市生活 · `travel` 旅行远方 · `home` 故乡亲情 · `guofeng` 古风国风 · `dream` 太空梦想 · `animals` 小动物 · `toys` 童年玩具 · `food` 美食日常

想从不同主题里各挑几个拼成一组，在 `plan.json` 里写：

```json
"stickerSets": { "mine": ["rain/umbrella", "love/heart", "music/guitar"] },
```

然后那一段写 `"stickers": ["mine"]`。

## 往图库里加图标（用户有图片生成模型时）

1. 打印提示词，交给图片模型出一张 4×4 的贴纸拼图，存成 PNG（透明背景最好，纯绿幕或纯白底也行）：

```bash
python3 $S/add_icons.py --prompt 4 "小笼包、生煎、豆浆、油条、……（一共 16 个，按从左到右、从上到下的顺序）"
```

2. 切图并登记进图库：

```bash
python3 $S/add_icons.py 拼图.png --theme breakfast --zh 早餐 \
  --names xiaolongbao,shengjian,doujiang,youtiao,…（16 个英文小写名，顺序同上） \
  --keywords 早餐,早上,包子,豆浆
```

- `--keywords` 是歌词里出现哪些词时自动选这一组。
- 之后 `plan.json` 里写 `"stickers": ["breakfast"]` 就能用，以后每首歌都能用。
- 加 `--prop` 是登记成图片立牌，用法 `"prop": "pic:breakfast"`。立牌要选轮廓接近圆形的东西。
- 报“切出的数量不对”：拼图里有贴纸粘在一起了，让图片模型重出一张。
- 只想这一支视频用：把透明 PNG 放到 `<工程目录>/stickers/<组名>/`，`plan.json` 里直接写这个组名。

## 人声卡点是怎么来的，准到什么程度

不用语音识别。靠三样东西：网上的逐字歌词（酷狗、网易云）给出每个字的节奏；从音频里找人声起音，把每个字吸附上去；同一句歌词唱了几遍的互相校对。

| | 默认（不装模型） | 加 `--separate`（人声分离，约 500 MB） |
|---|---|---|
| 人声信号 | 从整首歌里粗提（中置声 + 减掉按小节重复的伴奏） | Demucs 分离出的干净人声 |
| 同一版本的歌，和原版流程差不到 60 ms 的字 | 70–82% | 87–94% |
| 前面多 / 少一截 | 实测认出 1 例 | 认得出 |
| 变速版（比如 1.08 倍速） | 认得出 | 认得出 |
| 剪辑版（中间少一段）、现场版（多唱一遍） | 认不出，报告里会有 ⚠ | 认不出，报告里会有 ⚠ |

以上是拿《晴天》《湘女多情》《爱在西元前》《后会友期》4 首歌和原版（EdgeSpeak）流程的结果对比量出来的。

- 报告里“人声卡点自检”低于 75%：告诉用户卡点可能不准，建议 `--separate`。
- 只搜到逐行歌词（报告里“逐字歌词：没有”）：每个字的位置是按起音估的，准头差一截，要告诉用户。
- 搜不到歌词或网络不通：自动当纯音乐做，报告里有 ⚠。可以让用户给一份 `.lrc`（形如 `[01:23.45]歌词`）再用 `--lrc` 重跑。没有时间轴的纯文本歌词用不了。

## 出错了怎么办

| 现象 | 处理 |
|---|---|
| 第 1/6 步报“要先解决” | 照它列的安装命令装好，再重跑。单独体检：`python3 $S/doctor.py` |
| 找不到浏览器 | 装 Google Chrome 或 Edge；或设环境变量 `BALL_BROWSER=<浏览器程序的路径>` |
| 没有显卡的机器画面起不来 | 设环境变量 `BALL_GL=swiftshader`（用 CPU 画，很慢） |
| “prop「xxx」不存在” / “贴纸组「xxx」不存在” | 名字写错了，从上面的清单里抄 |
| 报告里“道具挤在一起” | 重跑时加 `--seed 2`（或 3、4……） |
| 节拍明显快一倍 / 慢一半 | `python3 $S/analyze.py <工程目录>/<音乐文件> -o <工程目录>/work/beats.json --bpm <正确的速度>`，再重跑 make.py |
| `--separate` 安装失败 | 多半是网络或 Python 版本（要 3.10–3.12）；不装也能做，去掉 `--separate` 重跑 |
| 想先看效果再渲染 | 加 `--stop shots`，只出抽帧图；满意后去掉再跑 |

## 分步命令（一般用不上）

`make.py` 做的就是下面这几步，需要单独重做某一步时用：

```bash
python3 $S/new_project.py <音乐> --title <歌名> --artist <歌手> --dir <工程目录>   # 建工程 + 分析节拍
python3 $S/lyrics.py <工程目录> [--separate] [--align onset|ctc] [--lrc 文件] [--refetch]  # 歌词 + 人声卡点 → work/lyrics.json
python3 $S/auto_plan.py <工程目录> [--themes …] [--seed N] [--cover 封面] [--mode pastel|dark] [--hit-style flash|awaken] [--hit-light]
python3 $S/direct_scenes.py <工程目录>              # 可选：按歌词自动生成导演诗意特效 → work/director.json
python3 $S/click_track.py <工程目录>                # 可选：多音色听觉验拍音频 → work/click_check.wav
node $S/render.mjs shots <工程目录>                 # 抽 24 帧 → work/shots/sheet.jpg；指定时刻：shots <工程目录> 30.5,88
node $S/render.mjs loop <工程目录>                  # 循环自检
node $S/render.mjs video <工程目录> --jobs 4        # 成片；试渲一小段：--from 84 --to 92 --out work/test.mp4
node $S/render.mjs cover <工程目录>                 # 封面 = 第一帧 → 封面.png
node $S/render.mjs serve <工程目录>                 # 浏览器里跟着音乐预览 http://127.0.0.1:8765/
```

`plan.json` 还认这些整首歌的设置（都可以不写）：`"lead": 2.2` 音乐响起前的导入秒数；`"vocal": false` 不跟人声、全部踩拍点；`"lyricMode": "none"` 不显示歌词；`"cta": false` 不写点赞关注；`"offset": 0.02` 球整体晚一点碰；`"camera": { "lazy": 2.0 }` 球贴边时调小；`"themeMode": "dark"` 丝绒暗黑夜色模式；`"hitStyle": "awaken"` 道具撞后永久觉醒点亮；`"hitLight": true` 开启碰撞动态彩色 3D `PointLight` 照墙。工程目录下放入 `work/director.json`（内置 `flock_flyby` / `rose_bloom_scatter` / `piano_wave` / `moonlight_spotlight` / `vinyl_crackle` / `candle_flicker` / `lightning_flash` 与 `lyric_bursts`）或导出 `renderCustomFX` 的 `custom_fx.js` 可叠加单曲专属导演特效。

## 维护图库和引擎（给会写代码的人）

- 重新生成整套预制图库：`tools/library_spec.json` 是清单，`GEN_IMAGE=<出图脚本> python3 tools/build_library.py`。
- 道具一览图：`node $S/render.mjs gallery`。
- 新写 3D 道具：`engine/js/props.js` 照现有的写一个函数（建模 + `update(age, t)`），登记到 `BUILD` / `DEFAULT_PALETTE`，再在 `engine/js/level.js` 的 `PROPS`、`STYLES` 各加一行，`assets/props3d.json` 加中文名。
- 渲染是多页并行、任意跳帧的：画面必须是时间的纯函数，新动画只能依赖 `t` 和 `age`。循环结尾要求 `t = T0` 和 `t = T1` 画面相同，改完跑 `render.mjs loop`。
- 量人声卡点：`python3 tools/eval_lyrics.py <新 lyrics.json> <参考 lyrics.json>`。
- 版本对齐认不出剪辑版的原因和试过的办法，写在 `scripts/version_align.py` 开头。
