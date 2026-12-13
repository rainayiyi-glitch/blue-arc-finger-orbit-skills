# 蓝底弧字与指尖环绕相册

给口播加蓝底和人物身后的弧形大字。遇到清晰的手指绕圈，使用当期精修照做跟手转动的相册。

## 安装和调用

将本包里的 talking-head-layered-edit 和 finger-orbit 两个目录并排放到 ~/.codex/skills/ 下，在新的 Codex 对话中附上口播和精修照或选图目录，然后说「按上次的蓝底弧字版剪这条口播」。已有同名个人版本时，先比较改动再合并。

只用相册也可以说「用 $finger-orbit，让这组精修照跟着我的手指转」。


## 按编号点选剪法

安装后可以直接说「用参考片菜单 02＋09 剪这条口播。抬手讲价格时托出数字，说到看成片时再用文件夹展开精修图。」支持单选、组合，也可以按手法名称调用。

[查看 01–17 完整菜单与调用例句](talking-head-layered-edit/references/reference-edit-menu.md)

## 本地运行

自动人像分割和手部跟踪使用 macOS Vision 和 Swift 命令行工具。Python 辅助脚本使用 Python 3、Pillow 和 NumPy，视频合成需要 FFmpeg 和 FFprobe。两份 SKILL.md 分别链接到具体制作步骤和可替换的示例参数。

源代码和说明采用 MIT 许可证。使用者自行提供视频、照片与字体。
