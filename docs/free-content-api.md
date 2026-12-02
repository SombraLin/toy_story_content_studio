# APP 免费内容平台：真实目录与双链接播放

免费页从工作台已发布内容读取，移除舞蹈、故事场景等静态演示卡片与延时后提示“成功”的模拟操作。当前接入的玩偶决定目录；切换设备/玩偶会清空旧列表并重新加载，无内容时显示真实空状态，不用示例数据补位。

首版提供：有声读物章节与 `purpose=content / performance_mode=solo` 的已上架角色内容。双角色作品需要双机表演，不作为当前单玩偶内容展示。App 私有用户创作仍在原入口，未发布草稿、下架作品和其他角色不进入免费页。

## HTTP

基址：`http://182.92.117.29/toy-studio/`。列表和创建播放链接必须带 `apptoken`、`refreshtoken`，沿用 APP 账号服务。

```http
GET /api/v1/free-contents?doll_id=MINI-WOODY
```

返回 `contents`；条目包含 `content_id`、`title`、`content_type`（`audiobook` / `role_content`）、`doll_id`、`duration_ms`。角色内容合并前没有精确时长时返回 null，APP 不显示猜测时长。玩偶别名 `HD-O-WJZDY5`、`BSGN-O-WJZDY5` 分别归一为胡迪和巴斯。

```http
POST /api/v1/free-contents/{content_id}/playback
Content-Type: application/json

{"device":{"sn":"设备SN","doll_id":"MINI-WOODY"}}
```

服务端实时校验设备归属与已发布目录的角色匹配，然后准备不可变播放资源。返回：

```json
{
  "content_id": "ab_...",
  "device_sn": "设备SN",
  "doll_id": "MINI-WOODY",
  "title": "章节标题",
  "duration_ms": 229967,
  "audio_url": "http://.../api/v1/free-playbacks/随机令牌/audio.mp3",
  "action_url": "http://.../api/v1/free-playbacks/随机令牌/motion.sh",
  "expires_at": 0,
  "tool": {"name":"action_play","arguments":{"audio_url":"...","action_url":"..."}}
}
```

链接有效期为内容长度＋10分钟，最少15分钟；令牌只允许读取本次完整音频与动作，目录和其他素材不可读。MP3 支持 Range。已领取播放后下架不打断当前链接，但下架后不能重新领取；过期返回410，重新点击播放领取新链接。链接包含播放授权，不写入应用日志或持久配置。

## 音频与动作

- 有声读物直接复制已确认的完整 MP3，哈希保持一致，不重新分段、归一化或转码。
- 把胡迪各句动作编成一条完整 `.sh`，在旁白、其他角色和留白期间使用该角色原生待机姿态帧；全部内嵌音频触发码清为 `0xFCFC`。
- `.sh` 使用现有59字节动作帧，每帧50毫秒单位，动作起点向后量化不到50毫秒；原动作帧保持原速度且不得跨出对白范围，章末最多补不足50毫秒的待机。整个动作文件不超过设备已有512 KB下载预算。
- 已发布单角色内容按完整表演清单复用原声、台词和动作，按实测音频/动作长度编排；不把旧的执行超时预算当作实际时长，不做额外响度处理。无法安全合并的动作会返回明确失败，不播放只有音频的降级版本。

## APP 播放通道

APP 使用已登录的设备 WebSocket 会话，通过现有 `0x20/0x01` 单包业务透传下发：

```json
{
  "biz_type": "media",
  "sub_type": "play_audio",
  "seq_id": 123,
  "payload": {
    "sn": "设备SN",
    "doll_id": "MINI-WOODY",
    "audio_url": "http://.../audio.mp3",
    "action_url": "http://.../motion.sh"
  }
}
```

`seq_id` 由会话 SDK 分配。整条消息最多800个 UTF-8字节，每个URL小于256字节；不发送剧本正文和标题，不使用分片。APP 等待 `media/play_audio_resp`，最长30秒。回执负载包含 `code`、`status`、`message`、`sn`、`doll_id`；只有 `code=0`、`status=accepted` 且目标身份一致才提示“设备已接收播放”。超时和设备拒绝均显示错误，不自动重发造成重复播放。

设备沿用云端加密 WebSocket 接收指令，在独立任务中获取完整动作文件，以现有音频/动作播放器播放。设备在下载前、下载后及初始弹起动作完成后检查本机SN和实时接入玩偶；没有接入玩偶或已换角色时拒绝执行。准备期间的新请求返回忙，不阻塞WebSocket心跳。回执表示播放器已接受任务，并不代表扬声器已经出声或完整播放结束。

手机与设备不要求在同一Wi-Fi，双方需连接现有云端服务，设备还需能够访问HTTP资源链接。无需打开MCP HTTP服务、扫描设备IP或调用8080端口。HTTP返回中的旧 `tool` 字段仅保留历史调试兼容，APP不使用它。

旧固件没有此业务处理时会超时，需更新到包含 `cloud_media_playback` 的固件后测试。该修正只完成源码和本地验证，不自动安装APK、刷写固件或对实体设备下发播放。
