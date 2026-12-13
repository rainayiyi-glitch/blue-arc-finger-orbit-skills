# 本地制作

以下命令从技能目录执行。Python 辅助工具使用 Pillow 和 NumPy；合成需要 PATH 上的 FFmpeg、FFprobe。选择已具备这些依赖的本地 Python，示例以 `python` 表示。所有示例路径和时间都是可替换参数。将每次输出放到该次编辑的新工作目录。

**先统一坐标。** 使用最终裁切和镜像后的画面，时间从当前成片首帧起算，原点在左上，右、下为正。以下示例为 30 fps，手势区间 2–5 秒。起点对齐帧，结束时间为开区间。区间包含展开与收住的余量；指尖测量只取实际转动及停顿。原始素材若有变速、删节或二次构图，按成片重新跟踪最直接。

**取得角度。** 在 Mac 上可用 Vision 读取同一只手的指尖。下面的四个数圈定活动指尖的搜索范围，按实际位置填写。快动作可按源帧率采点。遇到双手交叠或误识别时，检查原帧、缩小区域或手动校正。手动输入同样可用，例如 `{"samples":[{"t":2.1,"x":0.72,"y":0.66},…]}`，补足各极点和中间点。

```sh
swift scripts/track_hand.swift edit.mp4 2 5 30 0.35,0.45,0.99,0.9 > points.json
python scripts/phase.py --points points.json --out phase.json
```

`phase.json` 输出按时间排序的 `t,angle,x,y`，展开角单位为弧度，顺时针为正。短弧可给 `phase.py` 加实测 `--center x,y`；多手、追踪跳点或圆心大幅移动时，检查轨迹并按动作分段或直接标记角度。照片圆心与测量手势用的圆心可不同。

**将真实手指放在相册前面。** 优先复用当前片段已验证的逐帧手部遮罩；也可手工描手部外轮廓，在移动最快、轮廓变化或手指交叉处加密关键帧，再执行：

```sh
python scripts/hand_mattes.py --keys hand.json --start 2 --end 5 --fps 30 --size 1080x1920 --out masks
```

`hand.json` 的每个 `samples` 元素含 `t` 和 `points`。后者是一圈有序的归一化顶点 `[[x,y],…]`；相邻帧保持相同顶点数、起始地标与绕向，关键帧覆盖输出范围。输出或自备的遮罩为与画布同尺寸的灰度 PNG，白色代表手，按**手势区间相对帧号**命名，从 `f000000.png` 起。在相册与手完全分离的构图中可以省略遮罩。

**生成相册并放回原片。** 建立 UTF-8 的 `photos.json`，按顺序写图像路径，例如 `["photos/01.jpg","photos/02.jpg","photos/03.jpg"]`。先为竖向纸片准备好人脸与细节的取景；路径相对于清单或使用绝对路径。

```sh
python scripts/render_orbit.py --photos photos.json --phase phase.json --start 2 --end 5 --fps 30 --size 1080x1920 --center .55,.73 --radii .275,.097 --gain .45 --masks masks --out overlay
python scripts/composite.py --base edit.mp4 --overlays overlay --start 2 --fps 30 --out finger-orbit.mp4
```

`--center` 是画布宽、高的比例；`--radii` 是横、纵半径分别占宽、高的比例。在横版或正方形中重新取景和调半径，使投影像倾斜的圆。相册 PNG 带直通 alpha，包含照片和相纸边。合成器支持归零的 Rec.709 底片以及有色彩标记的 Rec.2020 HLG 底片；保留所选原声，不添加音效。项目若要单独调色，可将相册作为透明素材放回工程；需要照片与实拍一起套 LUT 时，在照片层和装饰层分别输出对应画面，再验证遮挡。
