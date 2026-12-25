# SeeU 的 Invar 界面

SeeU 采用 [AFK-surf/invar-component](https://github.com/AFK-surf/invar-component/tree/6579c914fa1b82d5ce5e5d12a4b93de29bef3b5b) 的桌面和手机设计。上游组件用 Pion 编写。SeeU 沿用浏览器 DOM、CSS 和原生表单，移植常用控件的外观与交互，直接提取颜色、字体和矢量图标。页面可在家庭局域网的 HTTP 入口使用，无需外部字体、CDN、WebGPU 或额外服务进程。

## 在哪里改

| 功能 | SeeU 文件 | 使用方式 |
|---|---|---|
| 颜色 | [invar.css](../seeu/web/invar.css) | 从两份上游 `TOKENS.md` 表格生成。默认跟随系统，区分桌面与手机、浅色与深色 |
| 矢量图标 | [invar-icons.js](../seeu/web/invar-icons.js) 和 [icons.js](../seeu/web/icons.js) | 使用 `icon(key)`。需要空心与实心两种状态时用 `icon(key, true)`。页面只挂载一份符号表 |
| 桌面 | [invar.js](../seeu/web/invar.js) | 侧栏、查找框、命令列表、悬停提示、键盘焦点和工具栏 |
| 手机 | [invar.js](../seeu/web/invar.js) | 可拖动的底部导航、下拉收起的操作面板、长按画面工具打开文字列表 |
| 表单和布局 | [style.css](../seeu/web/style.css)、[index.html](../seeu/web/index.html) | 桌面采用紧凑行高和细边框，手机使用大点击区、圆角分组和底部安全区。确认删除时保留独立对话框 |
| 外观 | [theme.js](../seeu/web/theme.js) | 在首次绘制前应用系统或本机主题。浏览器不允许持久存储时，当前页仍可切换 |
| 业务操作 | [app.js](../seeu/web/app.js)、[player.js](../seeu/web/player.js) | 名字、区域、隐私、历史、访问和镜头控制仍走 SeeU 原有接口。输入查找词不会修改相机设置 |

宽度小于 740 CSS 像素时切换为手机布局，740 至 1099 像素采用图标侧栏。更宽的桌面可以手动收起侧栏。宽屏触控设备保留双栏画面，并放大工具的点击区域。动画尊重系统的「减少动态效果」选择。

![命令面板，静态样图](commands.png)

## 重新提取资源

生成物已随代码提交。以下步骤仅用于维护资源。请使用上游的干净、公开版本。脚本会核对提交和工作区，并确认手机图标源是公开的 Lucide 包。

```sh
git clone https://github.com/AFK-surf/invar-component.git ../invar-component
git -C ../invar-component checkout --detach 6579c914fa1b82d5ce5e5d12a4b93de29bef3b5b
uv run --no-project --python 3.13 --with shapely==2.1.2 \
  python -I -B scripts/import_invar.py ../invar-component
git diff -- seeu/web/invar.css seeu/web/invar-icons.js seeu/web/InterVariable.woff2 seeu/web/notices.txt
```

- 桌面图标来自 `gen_invar_icons.masters()` 和 `icon_draw.drawn()`。生成脚本将 16 单位的构形转成保留孔洞的 SVG 路径。
- 手机图标从 `mobile_icon_pack/src/pack.pion` 的 Lucide 数据解码，保留 24 单位坐标和选中时的实心图案。未提供的图形沿用 Invar 原图标。
- 字体使用上游的 `InterVariable.woff2`。中文回退到设备的系统字体。
- 升级时核对两个平台的颜色表、图标名称和许可，再更新 [导入脚本](../scripts/import_invar.py) 中的 `REV`。运行[浏览器回归](operations.md#浏览器回归)，比较相同窗口尺寸、相同样例下的实时、足迹、设备和弹层。
- 本项目测试的是浏览器实现。原库的 Pion 渲染器、完整控件目录和原生动效引擎不随 SeeU 分发。

[许可与署名](../seeu/web/notices.txt) 与页面一起安装，包括 Invar Component 的 MIT、Lucide 的 ISC、Feather 的 MIT 和 Inter 的 SIL OFL 1.1。在「设备 → 开源许可」可以离线查看这些声明、[SeeU 的 GPLv3 许可](../LICENSE)和[模型许可](../seeu/models/LICENSE)。
