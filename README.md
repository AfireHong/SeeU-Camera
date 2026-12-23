# SeeU

**English** · [简体中文](README.zh-CN.md)

**Turn a USB webcam and a low-cost ROCK 2A into a home camera that works offline.** SeeU streams video, detects people, cats, and dogs, and keeps an activity log on the board. Open it in a browser on your local network. No cloud account or subscription is required.

[Why SeeU](#why-seeu) · [Try the demo](#try-the-demo) · [Install on a ROCK 2A](#install-on-a-rock-2a) · [Everyday use](#everyday-use) · [Data and privacy](#data-and-privacy) · [Development](#development) · [License](#license)

## Why SeeU

- **Fully local, even at first pairing.** Once installed, SeeU works on an isolated LAN. The model and web interface are bundled, so footage and detection results never need to leave your network.
- **Low hardware and running costs.** Reuse a compatible USB webcam. The 3.6 MiB NanoDet model runs on the same CPU that serves video. You need no separate server, GPU, NPU, or paid inference service.
- **Keep your setup when you change cameras.** SeeU uses standard UVC webcams and stores profiles, settings, and history in SQLite on the board. Swapping in a compatible webcam leaves your data in place.
- **Automate without sharing footage.** Configure Home Assistant to turn on a light when the entryway is occupied. SeeU’s read-only endpoint shares status, counts, and occupied zones. It provides no access to video, names, history, or camera controls.

![SeeU live view with a cat outlined in the demo image, recent activity, and board usage](docs/live.png)

## Try the demo

All you need is Python 3.9 or later. The demo uses the standard library and a sample image. Clone the repository or use **Code → Download ZIP** and extract it. Run this command in the folder containing `seeu/`.

```sh
python3 -m seeu --demo --port 8890
```

Open [http://127.0.0.1:8890/](http://127.0.0.1:8890/) on the same computer. The interface is in Simplified Chinese. Look for **演示画面** (demo image), select **年糕** (the cat) under **画面中** (in view), and give it a new name. Search for that name in **足迹** (activity log) to see the updated label on earlier events.

The demo listens only on the loopback address. The cat image is AI-generated, and the box comes from running the detector on that image. Events and device metrics are simulated. The demo uses an in-memory database, leaves real device profiles untouched, and discards changes when you press `Ctrl+C`.

## Install on a ROCK 2A

| Component | Tested setup |
| --- | --- |
| Board | Radxa ROCK 2A with 4 GB RAM, CPU inference |
| System | Debian 12 arm64, Python 3.11, systemd |
| Webcam | USB UVC at `/dev/video0` offering 1920 × 1080 MJPEG at 30 fps |
| Network | Board and browser on the same trusted LAN, TCP port 8890 |

### 1. Prepare the board

Copy the project to the board and enter its root directory. The commands below need access to a Debian package repository. For an offline installation, prepare the system packages in advance. Once installed, SeeU only needs your local network.

```sh
sudo apt-get update
sudo apt-get install -y python3-opencv python3-numpy python3-gi \
  gir1.2-gstreamer-1.0 gir1.2-gst-plugins-base-1.0 gstreamer1.0-tools \
  gstreamer1.0-plugins-base gstreamer1.0-plugins-good gstreamer1.0-plugins-bad \
  v4l-utils
v4l2-ctl --device=/dev/video0 --list-formats-ext
```

Look for `MJPG` at `1920x1080` and `30 fps`. Actual frame rates depend on the webcam and system load. If your camera uses another device path or format, adjust the [capture settings](seeu/camera.py) before installing.

### 2. Install and pair a browser

If the board already runs `rock2a-camera` or `rock2a-vision`, follow the [migration guide in Chinese](docs/operations.md#迁移与升级) first.

```sh
sudo ./deploy/install.sh
sudo seeuctl status
sudo seeuctl pair
```

The installer verifies the model and starts `seeu.service` under a dedicated `seeu` account. The dashboard starts at boot with **the camera off**.

1. On the same LAN, open `http://<board-address>:8890/` using the board’s IP address in place of `<board-address>`.
2. Enter the single-use code from the terminal and select **配对** (Pair). The code expires after 10 minutes by default. Generating a new code invalidates the previous one.
3. Select **开启镜头** (start camera) and choose a duration. The default is one hour. To pair another browser, use **设备 → 添加设备** (Device → Add device).

**Closing the tab only disconnects that viewer.** Select **关闭镜头** (stop camera) to stop capture and detection for everyone. On the board, `sudo seeuctl off` restarts the service with capture off.

## Everyday use

**How long did the cat spend on the sofa today?** Draw a zone around the sofa, name it “Sofa,” choose cats, and set a 30-second dwell time. Search for “Sofa” in the activity log to see when a cat entered, stayed, and left.

| Page | What you can do |
| --- | --- |
| Live · 实时 | Detect people and cats, optionally enable dogs, label a subject, draw zones, zoom, go full screen, save a snapshot, or record a clip. |
| Activity · 足迹 | Filter by day, hour, name, zone, or category. Review event images, star or delete events, and export the filtered results as CSV. |
| Device · 设备 | Check CPU, memory, disk, temperature, and SeeU process usage. Adjust detection frequency, privacy hours, retention, and browser access. |

<table>
  <tr>
    <td width="25%"><a href="docs/mobile.png"><img src="docs/mobile.png" alt="Mobile live view in dark mode with bottom navigation"></a></td>
    <td width="75%"><a href="docs/history.png"><img src="docs/history.png" alt="Activity by hour with filters for people, cats, dogs, and zones"></a></td>
  </tr>
</table>

- **Desktop** — Press `⌘K` to open the [command palette](docs/commands.png) or `⌘B` to toggle the sidebar on wide screens. Use `Ctrl` on Windows and Linux.
- **Mobile** — Swipe along the bottom bar to switch pages. Long-press the video tools to see their names. Pull down to dismiss an editing panel. The theme follows the system by default, with light and dark overrides.
- **Zones and clips** — Set up to six zones, each with a dwell time from five seconds to one hour. Supported browsers can save silent clips up to two minutes long.
- **Recognition limits** — SeeU matches labels by appearance. Clothing, lighting, and occlusion can cause mistakes. Use **认错了** (wrong match) to unlink the current track. Movement and dwell events are estimates from tracking. Being near a food bowl does not prove that a pet has eaten.

### Live video and detection speed

[GStreamer](seeu/camera.py) captures MJPEG once for up to six concurrent live streams. Each browser draws its own boxes. [OpenCV](seeu/vision.py) runs NanoDet on sampled frames. The default mode samples less often when the scene is still and no targets are present. The [tracker](seeu/tracking.py) turns tracks into events stored in [SQLite on the board](seeu/store.py).

On a 4 GB ROCK 2A with a two-core CPU quota, a synthetic 1080p feed yielded about **1.4 detection passes per second**. The live stream refreshes independently. Boxes can lag behind fast motion. See [data flow and resource limits](docs/operations.md#数据流) for the test conditions.

## Data and privacy

- **Network access.** SeeU uses unencrypted HTTP on the LAN. Use a trusted network and keep the port off the public internet. All paired browsers have administrator access. For automation, enable the separate [read-only Home Assistant endpoint](docs/home-assistant.md).
- **Retention.** By default, SeeU logs events as text for seven days and saves no footage. Choose 1, 3, 7, 14, or 30 days, with a maximum of 20,000 events. Starred events follow the same limits.
- **Optional images.** SeeU can save a frame before, during, and after each event. The database holds at most 1,500 images of up to 128 KiB each. That caps image data at 187.5 MiB. Database indexes, logs, and other data take additional space.
- **Names and history.** SQLite stores names and appearance features locally. **清空记录** (clear history) removes events, images, stars, and charts while keeping profiles and zones. Deleting a profile removes its name from past events. Manage downloaded pictures, clips, and CSVs on the device that saved them.
- **Automatic shutoff.** Capture stops on reboot, when the timer expires, or when daily privacy hours begin. It stays off until you start it again.

## Development

Run the unit tests from the project root. They use temporary data and simulated video sources without opening a physical camera.

```sh
python3 -m unittest discover
```

| Task | Command or guide |
| --- | --- |
| Benchmark the sample image | `python3 -m scripts.benchmark` with OpenCV and NumPy |
| Test capture, detection, zone events, and shutdown on the board | `python3 -m scripts.verify_board` with a synthetic GStreamer source |
| Check staged files and the next commit’s email addresses | `python3 -m scripts.check_privacy --identity` and the [pre-commit guide](docs/operations.md#提交前检查) |
| Test desktop controls, touch gestures, and downloads | [Chromium and WebKit tests](docs/operations.md#浏览器回归) |
| Manage the service, troubleshoot connections, or restore data | [Operations guide](docs/operations.md#目录与恢复) |

The detailed operations, Home Assistant, and Invar guides are in Simplified Chinese.

## License

Copyright © 2026 SeeU Contributors

SeeU’s own code is licensed under the [GNU General Public License, version 3 only](LICENSE) (`GPL-3.0-only`). You may use, modify, and redistribute it, including commercially. The software comes without warranty.

You do not have to publish changes you make for your own use. If you distribute a modified version, retain copyright and license notices, identify your changes and their dates, and license the modified work under GPLv3. When distributing executables or device images, provide recipients with the complete corresponding source or a compliant way to obtain it under [section 6 of the license](LICENSE).

Open **设备 → 开源许可** (Device → Open source licenses) to read the license and attributions offline. Third-party assets retain their own licenses.

- The bundled [NanoDet model from OpenCV Zoo](seeu/models/README.md) includes its original checksum and [Apache 2.0 license](seeu/models/LICENSE).
- The interface adapts the [Invar Component desktop and mobile designs](docs/invar.md) and includes icons and the Inter typeface. See [notices.txt](seeu/web/notices.txt) for licenses and credits.
