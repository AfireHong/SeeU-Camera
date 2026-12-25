# SeeU

**English** · [简体中文](README.zh-CN.md)

**Turn a USB webcam into a home camera that works offline.** SeeU detects people, cats, and dogs on your own hardware. Watch live video in a browser on your local network, or enable loop recording and jump from an event to the moment it happened. No cloud account or subscription is required.

[Why SeeU](#why-seeu) · [Try the demo](#try-the-demo) · [Installation](#installation) · [Everyday use](#everyday-use) · [Data and privacy](#data-and-privacy) · [Development](#development) · [License](#license)

## Why SeeU

- **Fully local, even at first pairing.** Once installed, SeeU works on an isolated LAN. The model and web interface are bundled, so footage and detection results never need to leave your network.
- **Low hardware and running costs.** Reuse a compatible USB webcam. The 3.6 MiB NanoDet model runs on the same CPU that serves video. You need no separate server, GPU, NPU, or paid inference service.
- **Change cameras without rebuilding your setup.** SeeU discovers compatible webcams and their video modes. Switch inputs in the browser and keep your local SQLite profiles, settings, and history.
- **Automate without sharing footage.** Configure Home Assistant to turn on a light when the entryway is occupied. SeeU’s read-only endpoint shares status, counts, and occupied zones. It provides no access to video, names, history, or camera controls.

![SeeU live view with a cat outlined in the demo image, recent activity, and system load](docs/live.png)

## Try the demo

All you need is Python 3.9 or later. The demo uses the standard library and a sample image. Clone the repository or use **Code → Download ZIP** and extract it. Run this command in the folder containing `seeu/`.

```sh
python3 -m seeu --demo --port 8890
```

Open [http://127.0.0.1:8890/](http://127.0.0.1:8890/) on the same computer. The interface is in Simplified Chinese. Look for **演示画面** (demo image), select **年糕** (the cat) under **画面中** (in view), and give it a new name. Search for that name in **足迹** (activity log) to see the updated label on earlier events.

The demo listens only on the loopback address. The cat image is AI-generated, and the box comes from running the detector on that image. Both simulated cameras use that same image. Events and system metrics are simulated too. The demo uses an in-memory database, leaves real device profiles untouched, and discards changes when you press `Ctrl+C`.

To try playback, open **设备 → 循环录像**, check **随镜头自动录像** and save. After eight seconds, open **足迹 → 录像**. The demo reuses a silent MP4 made from the sample image and keeps the last six entries in memory.

## Installation

| Component | What you need |
| --- | --- |
| Host | Linux with systemd, Python 3.9 or later, and access to V4L2 video devices |
| Video and detection | GStreamer with Python bindings, OpenCV with DNN support, NumPy, and `v4l-utils` |
| Camera | A webcam with a working system driver, typically USB UVC. SeeU supports MJPEG and common raw modes such as YUYV up to 1920 × 1080. |
| Network | Host and browser on the same trusted LAN, TCP port 8890 |

### 1. Check the camera

Run the following example from the project root on a host that uses `apt-get`. Package names vary across systems. For an offline installation, prepare the packages in advance.

```sh
sudo apt-get update
sudo apt-get install -y python3-opencv python3-numpy python3-gi \
  gir1.2-gstreamer-1.0 gir1.2-gst-plugins-base-1.0 gstreamer1.0-tools \
  gstreamer1.0-plugins-base gstreamer1.0-plugins-good gstreamer1.0-plugins-bad \
  gstreamer1.0-plugins-ugly v4l-utils
python3 -m seeu.devices
```

The [camera check](seeu/devices.py) lists video inputs, drivers, and preferred modes without starting a stream. If the list is empty, check the connection, system driver, and video device permissions. SeeU does not install drivers. Actual performance depends on the camera, CPU, and available codecs.

### 2. Install and pair a browser

If you are replacing a legacy camera service, read the [migration guide in Chinese](docs/operations.md#迁移与升级) first.

```sh
sudo ./deploy/install.sh
sudo seeuctl status
sudo seeuctl pair
```

The installer verifies the model and starts `seeu.service` under a dedicated `seeu` account. The dashboard starts at boot with **the camera off**.

1. Open `http://<host-address>:8890/` on the same LAN. Substitute the host’s local IP address.
2. Enter the single-use code from the terminal and select **配对** (Pair). The code expires after 10 minutes by default. Generating a new code invalidates the previous one.
3. With several cameras connected, first select one under **设备 → 摄像头** (Device → Camera). Select **开启镜头** (start camera) and choose a duration. The default is one hour. Use **设备 → 添加设备** (Device → Add device) to pair another browser.

**Closing the tab only disconnects that viewer.** Select **关闭镜头** (stop camera) to stop capture, detection, and loop recording for everyone. On the host, `sudo seeuctl off` restarts the service with capture off.

## Everyday use

**How long did the cat spend on the sofa today?** Draw a zone around the sofa, name it “Sofa,” choose cats, and set a 30-second dwell time. Search for “Sofa” in the activity log to see when a cat entered, stayed, and left.

| Page | What you can do |
| --- | --- |
| Live · 实时 | Detect people and cats, optionally enable dogs, label a subject, draw zones, zoom, go full screen, save a snapshot, or record a clip. |
| Activity · 足迹 | Filter by day, hour, name, zone, or category. Review event images, star or delete events, and export the filtered results as CSV. |
| Device · 设备 | Select a camera and video mode. Check CPU, memory, disk, temperature, and SeeU process usage. Adjust detection frequency, privacy hours, retention, and browser access. |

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

### Choose a camera

Open [**设备 → 摄像头** (Device → Camera)](docs/cameras.png) to see the name, driver, device path, and video modes of each input. Use **重新检测** (rescan) after plugging in a webcam. **自动** (auto) prefers native MJPEG to keep CPU usage low. You can also choose a specific resolution, frame rate, and format.

- **First start.** SeeU picks the only compatible camera automatically. With several available, it waits for you to choose. Saving a selection while the camera is off keeps it off.
- **Live switch.** One camera is active at a time. Switching changes the feed for every viewer, starts a new recording segment if recording is enabled, and preserves the shutoff timer. Check the framing of your zones after moving or changing cameras.
- **Reconnection.** SeeU remembers the camera and its physical port across restarts and device number changes. If the camera disconnects, capture waits for the same input. Reconnect it to the same port or explicitly select another input. Identical cameras without unique serials are distinguished by port.

### Local loop recording

1. Open **设备 → 循环录像** (Device → Loop recording). Check **随镜头自动录像**, choose 1, 3, or 5 minutes per file and a storage limit from 1 to 128 GiB, then save. Recording is off by default. The initial settings are one minute and 4 GiB.
2. Start the camera. If it is already on, recording starts when you save. Choose **直到手动关闭** to run without a timer. SeeU keeps recording when you close the browser. A timer or privacy period still stops the camera.
3. Open **足迹 → 录像** (Activity → Recordings) to filter completed videos by date and hour, seek, download, or delete. If a recording covers an event, **回看当时录像** jumps to up to two seconds before it. Save important files before they rotate out.

The [recorder](seeu/recording.py) writes silent H.264 MP4 files from the same webcam feed. Where supported, hardware encoding handles up to 1080p at 15 fps. The software fallback uses `x264enc` at 960 × 540 and up to 5 fps. After a minute of saved footage, the settings panel estimates retention from actual file sizes and available space. See the [storage and recovery notes](docs/operations.md#循环录像).

### Live video and detection speed

[GStreamer](seeu/camera.py) captures one feed for up to six concurrent live streams. Native MJPEG passes through directly. Raw video is converted to JPEG once. Each browser draws its own boxes. [OpenCV](seeu/vision.py) runs NanoDet on sampled frames. The default mode samples less often when the scene is still and no targets are present. The [tracker](seeu/tracking.py) turns tracks into events stored in [local SQLite](seeu/store.py).

In one test with 4 GB RAM and a two-core CPU quota, a synthetic 1080p feed yielded about **1.4 detection passes per second**. The live stream refreshes independently. Boxes can lag behind fast motion. See [data flow and resource limits](docs/operations.md#数据流) for the test conditions.

## Data and privacy

- **Network access.** SeeU uses unencrypted HTTP on the LAN. Use a trusted network and keep the port off the public internet. All paired browsers have administrator access. For automation, enable the separate [read-only Home Assistant endpoint](docs/home-assistant.md).
- **Retention.** By default, SeeU logs events as text for seven days and saves no footage. Choose 1, 3, 7, 14, or 30 days, with a maximum of 20,000 events. Starred events follow the same limits.
- **Optional images.** SeeU can save a frame before, during, and after each event. The database holds at most 1,500 images of up to 128 KiB each. That caps image data at 187.5 MiB. Database indexes, logs, and other data take additional space.
- **Video storage.** SeeU removes the oldest completed videos to stay within the quota, reserve 1 GiB of free space, and keep at most 10,000 segments. It pauses recording if it cannot maintain the reserve. Disabling recording keeps existing files. The trash button at the top of the recordings page clears all completed segments across dates, leaving an active segment and the activity log intact.
- **Names and history.** SQLite stores names and appearance features locally. **清空动态** (clear activity) removes events, images, stars, and charts while keeping videos, profiles, and zones. Deleting a profile removes its name from past events. Manage downloaded pictures, clips, and CSVs on the device that saved them.
- **Automatic shutoff.** Capture stops on reboot, when the timer expires, or when daily privacy hours begin. It stays off until you start it again.

## Development

Run the unit tests from the project root. They use temporary data and simulated video sources without opening a physical camera.

```sh
python3 -m unittest discover
```

| Task | Command or guide |
| --- | --- |
| Benchmark the sample image | `python3 -m scripts.benchmark` with OpenCV and NumPy |
| Test capture, detection, zone events, and shutdown on the host | `python3 -m scripts.verify_board` with a synthetic GStreamer source |
| Switch inputs and decode both recordings | `python3 -m scripts.verify_cameras` with synthetic MJPEG and YUYV video and OpenCV’s FFmpeg backend. Add `--software` to test CPU encoding. |
| Test loop recording without a viewer, segment rotation, and playback metadata | `python3 -m scripts.verify_recording` with a synthetic stream on the host |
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
