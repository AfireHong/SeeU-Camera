# Home Assistant 只读接入

默认关闭。在「设备 → 访问管理 → Home Assistant」生成只读密钥，只会显示一次。接口不返回名字、外观特征、图片或事件历史。集成密钥不能控制镜头。停用接口立即撤销密钥。

```http
GET /api/seeu/summary HTTP/1.1
Host: camera.local:8890
Authorization: Bearer <token>
```

```json
{"status":"online","person":1,"cat":1,"dog":0,"zones":["沙发"]}
```

状态可能为 `off`、`starting`、`online`、`closing`、`error`。`zones` 是当前目标正在停留的区域名称去重列表。仅直播或识别不可用时数量也可能为零。不要把零计数直接解释为家中无人。

在 Home Assistant 的 `secrets.yaml` 里保存完整的授权头，使用自己的密钥替换占位值。

```yaml
seeu_authorization: "Bearer <token>"
```

将下方示例合并到已有的 `rest` 列表内，把 `camera.local` 改为 Home Assistant 能直接访问的板端主机名或局域网地址。不要填写观看电脑的回环转发地址。这里仅提供配置示例，不会修改现有 Home Assistant 实例。

```yaml
rest:
  - resource: "http://camera.local:8890/api/seeu/summary"
    scan_interval: 10
    headers:
      Authorization: !secret seeu_authorization
    sensor:
      - name: "SeeU"
        unique_id: seeu_status
        value_template: "{{ value_json.status }}"
        json_attributes:
          - person
          - cat
          - dog
          - zones
```

字段定义可查阅 Home Assistant 的 [RESTful 集成](https://www.home-assistant.io/integrations/rest/)、[REST 传感器](https://www.home-assistant.io/integrations/sensor.rest/)和 [secrets.yaml 用法](https://www.home-assistant.io/docs/configuration/secrets/)。
