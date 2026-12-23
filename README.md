# SeeU

**把 ROCK 2A 和一只 USB 摄像头变成家庭摄像机。** 在手机或电脑上看直播，按名字、时间和区域回看人和宠物的活动记录。采集、识别和存储都在开发板上完成。

想知道猫什么时候上了沙发？把沙发框成关注区域，选择「猫」，将停留阈值设为 30 秒。下次打开「足迹」搜索「沙发」，就能查到进入、停留和离开的时间。

[运行演示](#运行演示) · [安装到开发板](#安装到开发板) · [日常使用](#日常使用) · [数据与隐私](#数据与隐私) · [开发与验证](#开发与验证) · [开源许可](#开源许可)

![SeeU 桌面端实时页面，演示猫咪的识别框、最近动态与设备占用](docs/live.png)

## 运行演示

只需要 Python 3.9 或更高版本，无需安装第三方依赖或连接摄像头。克隆仓库，或用 GitHub 的 **Code → Download ZIP** 下载并解压，在包含 `seeu/` 的项目根目录运行以下命令。

```sh
python3 -m seeu --demo --port 8890
```

在同一台电脑打开 [http://127.0.0.1:8890/](http://127.0.0.1:8890/)。看到左上角的「演示画面」就启动成功了。点「画面中」的「年糕」改名，再到「足迹」搜索新名字，看看识别框和历史动态如何同步。

演示只监听本机回环地址。样图由模型生成，框的位置取自该图的检测结果，事件和设备指标使用模拟数据。演示不读取真实设备档案，按 `Ctrl+C` 退出后改动即丢弃。

## 安装到开发板

| 项目 | 已验证的配置 |
| --- | --- |
| 开发板 | Radxa ROCK 2A，4 GB 内存，CPU 推理 |
| 系统 | Debian 12 arm64，Python 3.11，systemd |
| 摄像头 | USB UVC，`/dev/video0`，支持 1920 × 1080 MJPEG、30 FPS 协商模式 |
| 网络 | 开发板与浏览器位于同一个可信局域网，管理页使用 TCP 8890 |

### 1. 准备环境

将项目复制到开发板，进入项目根目录。模型、前端、图标和字体都随仓库提供，无需另行下载。

```sh
sudo apt-get update
sudo apt-get install -y python3-opencv python3-numpy python3-gi \
  gir1.2-gstreamer-1.0 gir1.2-gst-plugins-base-1.0 gstreamer1.0-tools \
  gstreamer1.0-plugins-base gstreamer1.0-plugins-good gstreamer1.0-plugins-bad \
  v4l-utils
v4l2-ctl --device=/dev/video0 --list-formats-ext
```

检查输出中是否有 `MJPG` 的 `1920x1080`、`30 fps` 模式。实际帧率受相机和负载影响。设备节点或格式不同，可在安装前调整 [采集配置](seeu/camera.py)。

### 2. 安装和配对

```sh
sudo ./deploy/install.sh
sudo seeuctl status
sudo seeuctl pair
```

安装程序校验模型并启动 `seeu.service`。服务使用独立的 `seeu` 账户，开机自动启动管理页，**镜头保持关闭**。从旧版服务迁移时，请先看[迁移说明](docs/operations.md#迁移与升级)。

1. 在同一局域网打开 `http://<开发板地址>:8890/`，将占位符换成开发板的实际地址。
2. 输入终端显示的一次性配对码。默认有效期 10 分钟，生成新码会使旧码失效。
3. 需要采集时，点「开启镜头」并选择时长。默认 1 小时。可在「设备 → 添加设备」为另一个浏览器配对。

**关闭网页只会断开当前预览。** 点「关闭镜头」才会停止板端采集和识别，所有浏览器同步生效。也可在板端执行 `sudo seeuctl off`，重启管理服务并关闭镜头。

## 日常使用

| 页面 | 常用操作 |
| --- | --- |
| 实时 | 检测人和猫，可选狗。点目标改名，框选关注区域，放大、全屏、保存快照或录制短片。 |
| 足迹 | 按日期、小时、名字、区域或类别筛选。点开查看关键帧、收藏或删除，按当前筛选导出 CSV。 |
| 设备 | 查看 CPU、内存、磁盘、温度和 SeeU 进程占用。调整识别频率、隐私时段、存储期限和已配对设备。 |

<table>
  <tr>
    <td width="25%"><a href="docs/mobile.png"><img src="docs/mobile.png" alt="手机深色界面和底部导航"></a></td>
    <td width="75%"><a href="docs/history.png"><img src="docs/history.png" alt="按小时查看足迹，筛选人、猫、狗和区域动态"></a></td>
  </tr>
</table>

- **桌面**　`⌘K` 打开[查找面板](docs/commands.png)，`⌘B` 收起或展开宽屏侧栏。Windows 和 Linux 使用 `Ctrl` 组合键。
- **手机**　滑动底栏切页，长按画面工具查看操作名称，下拉收起编辑面板。外观默认跟随系统，也可选择浅色或深色。
- **识别边界**　名字通过外观特征匹配，衣着、光线和遮挡可能造成误配。可用「认错了」解除本次匹配。活动、停留和进出由轨迹推断，靠近食盆无法证明宠物进食。

### 画面和识别有多快

[采集模块](seeu/camera.py)用 GStreamer 获取 MJPEG，浏览器直接显示画面并绘制识别框。[检测模块](seeu/vision.py)用 OpenCV 在 CPU 上抽帧运行 NanoDet，[跟踪器](seeu/tracking.py)根据轨迹生成动态，存入[本机 SQLite](seeu/store.py)。

4 GB ROCK 2A 在双核配额下用虚拟 1080p 视频实测约每秒识别 1.4 次。直播独立刷新，快速移动时识别框会滞后。详见[数据流和资源策略](docs/operations.md#数据流)。

## 数据与隐私

- **访问范围**　服务使用局域网 HTTP，传输未加密。只在可信网络使用，不要将端口直接暴露到公网。所有已配对浏览器都有管理权限。需要自动化时，可单独启用 [Home Assistant 只读接口](docs/home-assistant.md)。
- **默认保存**　板端默认保留 7 天文字动态。可选 1、3、7、14 或 30 天。开启事件图片后，每条最多保留前、中、后三帧。收藏同样受保留期限和容量限制。
- **名字与清空**　名字和外观特征存入板端 SQLite。「清空记录」删除动态、图片、收藏和曲线，保留识别档案与区域。删除档案会移除历史名字。已下载的快照、短片和 CSV 需在观看设备上自行管理。
- **自动关闭**　设备重启、到达定时截止点或进入每日隐私时段时关闭镜头。隐私时段结束后仍需手动开启。

## 开发与验证

在项目根目录运行单元测试。测试使用临时数据和模拟视频源，不访问物理摄像头。

```sh
python3 -m unittest discover
```

| 任务 | 入口 |
| --- | --- |
| 用样图测量推理性能 | `python3 -m scripts.benchmark`，需要 OpenCV 和 NumPy |
| 在板端验证采集、识别、区域事件和关停 | `python3 -m scripts.verify_board`，使用 GStreamer 虚拟视频源 |
| 检查准备提交的文件 | `python3 -m scripts.check_privacy --identity`，见[提交前检查](docs/operations.md#提交前检查) |
| 验证桌面、触摸手势和浏览器下载 | [Chromium 与 WebKit 回归](docs/operations.md#浏览器回归) |
| 管理服务、排查连接和恢复数据 | [运维手册](docs/operations.md#目录与恢复) |

## 开源许可

Copyright © 2026 SeeU Contributors

SeeU 的自有代码采用 [GNU 通用公共许可证第 3 版](LICENSE)（仅限第 3 版，`GPL-3.0-only`）。你可以使用、修改和再分发 SeeU，包括用于商业项目。软件按现状提供，不附带任何担保。

自己使用修改版，无需公开改动。向他人分发修改版时，请保留版权和许可声明，注明修改内容及日期，并按 GPLv3 许可分发。分发可执行程序或设备镜像时，须按[许可证第 6 条](LICENSE)向接收者提供完整的对应源代码或符合条款的获取方式。

在「设备 → 开源许可」可以离线查看许可全文和第三方署名。以下资源保留各自的许可。

- [OpenCV Zoo 的 NanoDet 模型](seeu/models/README.md)随项目分发，附原始校验值和 [Apache 2.0 许可](seeu/models/LICENSE)。
- 界面基于 [Invar Component 的桌面与手机设计](docs/invar.md)移植，内置图标和 Inter 字体。相关许可及署名见 [notices.txt](seeu/web/notices.txt)。
