# 有声读物 ZIP 与单角色 APP 内容

入口：`http://182.92.117.29/toy-studio/audiobooks.html`，使用现有平台访问码登录；首页导航新增“有声读物”。

1. 导入有声读物服务导出的章节 ZIP，包内须有 `performance.json` 和对应完整章节 MP3。最多256 MB，章节最长30分钟。导入验证角色、对白时间、音频 SHA-256、大小、MP3 编码和实际时长，不执行包内脚本。
2. 点击“生成角色对白动作”。使用当前 `co_speech_gesture_v2` 对白语义及音频驱动算法，不重新生成台词或音频，不调用模型。未匹配的短句保持待机，列表显示数量；时间待校准的章节不能准备和发布。
3. 试听后点击“发布内容”，章节进入 APP 内容列表。下架后新激活不可用，已经授权的当前播放继续读同一份不可变资源。相同 ZIP 重复导入复用同一章节；音频/时间线改变则另建内容，不覆盖旧版本。

所有动作帧的内嵌音频标记统一清除为 `0xFCFC`，不沿用短对白“动作触发音频”的控制头，避免动作切换重启或打断整章音频。

原始 MP3 逐字节保留，整章连续播放；只有胡迪 cue 触发动作，旁白、其他角色、留白均待机。章节不写入旧的短对白随机推荐池。它作为工作人员已发布的目录内容出现在 APP；用户自己的创作仍按账号隔离。

## 工作台接口

需要平台 Cookie；修改请求须有 `X-Studio-Request: 1` 并通过同源校验。

| 方法 | 路径 | 内容 |
| --- | --- | --- |
| GET | `/toy-studio/api/audiobooks` | 章节及动作状态 |
| POST | `/toy-studio/api/audiobooks/upload` | `application/octet-stream` 原始 ZIP |
| GET | `/toy-studio/api/audiobooks/detail?id=ab_...` | 章节和胡迪时间线 |
| POST | `/toy-studio/api/audiobooks/prepare` | JSON `{"id":"ab_..."}`，后台生成动作 |
| POST | `/toy-studio/api/audiobooks/publish` | JSON `{"id":"ab_...","enabled":true}`，false 为下架 |

已保存音频的工作台试听地址为 `/toy-studio/audiobook-media/ab_.../chapter.mp3`，支持 HTTP Range，需要登录。

## APP 接口

基址 `http://182.92.117.29/toy-studio`。沿用 `apptoken`、`refreshtoken` 账号鉴权；激活时实时校验设备归属，不能以工作台访问码替代 APP 账号。

- `GET /api/v1/user-creations?device_sn=设备SN&doll_id=MINI-WOODY`：原有账号私有创作＋已发布胡迪章节，返回原有 `contents`、`next_cursor`。公开章节使用 `ab_` ID，并提供 `content_type=audiobook`、`creation_request`、`device`、`partner=null`、`duration_ms`、`can_activate`，兼容 APP 列表卡片。其他玩偶的请求不会列出胡迪章节；空 SN 的旧请求仅列原有私有作品。
- `GET /api/v1/audiobooks?device_sn=设备SN&doll_id=MINI-WOODY`：仅已发布有声读物，返回 `contents`。
- `GET /api/v1/user-creations/ab_...` 或 `/api/v1/audiobooks/ab_...`：章节详情。
- `POST /api/v1/user-creations/ab_.../activations` 或 `/api/v1/audiobooks/ab_.../activations`：请求头增加唯一 `Idempotency-Key`。JSON：`{"device":{"sn":"设备SN","doll_id":"MINI-WOODY"},"partner":null}`。
- 激活返回原有 `staging_commands` 和 `device_command`，分别通过 LAN `user_content_stage` 和 `user_content_play` 下发，不在 HTTP 服务中伪造设备已播放。
- 查询、取消、设备事件与凭据保护沿用用户创作：`.../activations/act_...`、`.../cancel`、`/api/v1/device/user-playbacks/act_.../events`。60秒内需领取，开始播放后按章节时长＋5分钟授权，最少15分钟。

设备资源入口为 `/api/v1/device/user-playbacks/act_.../assets/manifest`、`.../assets/chapter.mp3`、`.../assets/actions/0001.bin`。必须同时发送激活返回的 `Authorization: Bearer credential`、`X-Playback-Ticket`、`X-Device-SN`；票据不得混用，取消/过期/完成后拒绝资源读取。发布目录可跨账号浏览，但激活和资源访问不能跨账号或跨设备冒用。

## 长章节播放协议与设备适配边界

清单 `kind=audiobook`、`timing_mode=audiobook_timeline_v1`、`required_capabilities=["audiobook_timeline_v1"]`。这是完整章节播放协议，不是旧的每段最多60秒的串行对白清单。

- `audio`：唯一完整章节 MP3 的相对文件名、大小、哈希。
- `duration_ms`：完整章节时长。
- `cues`：只有胡迪的章节绝对起止时间、台词、unitId、lineId。
- `actions`：动作文件、哈希、章节绝对起止时间、来源诊断；`skipped_actions` 是保留待机的短句。
- `clock=chapter_audio_position_ms`，`outside_cue_behavior=idle`。

设备须流式读取整章并以实际播放位置调度动作；暂停/恢复跟随播放器，停止清理动作，不能用下载耗时或独立墙钟代替播放时钟。不能把整个 MP3 塞进旧短对白预加载预算，也不能忽略所需能力后按旧格式执行。

本次服务端和 APP 列表/激活接入可独立测试。当前所给 `apps/robosen_app` 源码未包含 `user_content_stage/play` 播放器实现，故本次没有把设备长章节执行标记为完成，亦未烧录设备。新清单不能代表旧固件已经支持它。真实玩偶完整播放与动作同步需对应固件适配后验收；本地 API 模拟只证明授权及资源链路。


### 免费内容平台后续接入

APP 免费页已改用 [真实目录与双链接播放](free-content-api.md)。工作台已发布的章节会生成完整动作 `.sh`，配合原 MP3 通过 WebSocket `media/play_audio` 指令调用设备播放器；该路径不要求设备支持本页前述 `audiobook_timeline_v1` 清单。旧的 user-creations 目录与激活接口保留兼容。无需同一 Wi-Fi 或开启 MCP HTTP 服务；设备需更新到支持该业务的固件，实体连续播放和动作同步以用户实测为准。

### 精简发布导入包（2026-12-04）

有声读物工程新增「导出发布平台导入包」，仅包含完整合并的
`chapter/chapter.mp3` 和 `performance.json`。
`performance.json.dialogueTimeline` 保存全部角色及旁白的逐句台词、角色类型、
章节绝对起止毫秒与时间来源；外层 `cues` 继续用于胡迪动作。
工程导出前须完成全部台词的时间定位，不向用户交付待校准的专用包。
导入时校验全部角色时间线与同一整章音频的关联，保留所有台词及时间戳。
旧章节编辑包仍可导入；没有 dialogueTimeline 时沿用旧流程。

### 最新对白动作与章节管理（2026-12-04）

章节卡片顶部固定提供「生成角色对白动作」「发布内容」「删除内容」；发布后按钮
变为「下架内容」。生成期间锁定操作，尚无动作时说明发布不可用的原因。
胡迪对白使用与自定义对白一致的 `co_speech_gesture_v2` 语义及音频驱动算法，
旁白和其他角色发声期间待机。整章 MP3、台词及时间线保持原样。

动作缓存包含当前引擎源码与姿态数据的指纹，算法升级后不再复用旧动作。
已有动作且算法过期的章节显示「按最新算法生成动作」；生成新章节副本，
保留旧发布和已授权播放所用的不可变资源，新副本试听后须手动发布。
生成错误会显示具体失败，不把算法异常当成短句待机；不足500毫秒的片段仍待机。

新增 `POST /api/audiobooks/delete`，JSON `{"id":"ab_..."}`，沿用员工鉴权、
同源及操作审计。删除同时下架并从章节列表及内容目录移除；保留音频与动作供
已授权播放读取。生成中的章节拒绝删除，重复导入相同 ZIP 可恢复章节。
