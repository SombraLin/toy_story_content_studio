# 音乐舞蹈编舞算法与端到端链路经验总结（2026-11-30）

本文档沉淀本次 Minirobot（约 10cm 桌面玩偶）音乐舞蹈创作从音频分析、多算法分型、物理幅度标定到端到端（服务端 + Android APP + ESP32 固件）排障验证的核心经验与设计原则。

---

## 一、第一性原理：10cm 桌面玩偶音乐编舞的 5 条核心规律

1. **抒情 ≠ 小幅度，而是“慢速度 + 大幅度舒展 + 呼吸停顿”**
   - 玩偶身高约 10cm，手臂物理长度仅数厘米。实机验证表明，若主歌或抒情段把关节混合系数压到 `0.4 ~ 0.6`，叠加能量门控后肉眼几乎看不到动作。
   - **正确做法**：即使在抒情曲与前尾奏中，手臂与腰部行程也应保持在 `82% ~ 100%` 的饱满幅度（如胡迪左右臂拉满 `6° ~ 70°`），通过**拉长过渡时间（降低角速度）**、**增加停顿呼吸**以及**局部留白（单臂 vs 双臂）**来表达温柔与层次，而不是缩小行程。

2. **无鼓点音频（无伴奏美声/纯器乐）不能靠固定 BPM 踩拍**
   - **节拍自相关的低滞后偏置**：对平滑起伏的人声包络，自相关在最小滞后处天然更高。旧版 [`beat_dance.py`](../studio/beat_dance.py) 在 `lag ∈ [17, 50]` 上直接取最大值，会把 ~88 BPM 的《Canon.美声无伴奏版》顶死在左边界 `lag=17`（误判为 **176.47 BPM**），导致踩拍类算法高频碎步抖动（`max_vel = 325.0`）。
   - **修复原则**：必须先做**自相关局部极大值检测（过滤单调斜坡）** + **倍频/半频消歧（优先 `60 ~ 120 BPM` 基频）**，并引入分频带**脉冲突出度（`tempo_prominence`）**与**打击乐冲击度（`percussiveness`）**来识别“无鼓点抒情曲”。

3. **无鼓点音乐的节奏变化靠“局部起音密度（Local Onset Density）”感知**
   - 实测《Canon.美声无伴奏版》（159.7s）显示：即使没有鼓点，4~10 秒滑窗内的 `onset_envelope` 峰值密度仍会随复调推进发生 **5 倍变化**（开场 `2.4/s` → 复调展开 `9.6~11.4/s` → 花腔高潮 `12.6/s` → 80-90s 回落 `8.0/s` → 二次高潮 `12.2/s` → 尾奏 `1.0/s`）。
   - [`lyrical_sway_motion.py`](../studio/lyrical_sway_motion.py) 将 4 秒滑窗的局部起音密度归一化至 `[0, 1]` 并做跨步平滑，将动作周期动态映射在 **`0.96s ~ 2.40s`**，使玩偶自然呈现“开场舒缓 → 高潮渐快 → 尾奏渐收”的呼吸感，彻底消除节拍器式的匀速机械感。

4. **不单调与流畅度来自“乐句结构（A-A-B-C）+ 小节边界对齐”**
   - 人类编舞以 **4 拍 = 1 小节、8 拍 = 1 乐句** 为单位，通过 **A-A'-B-C**（主题 → 镜像 → 变奏 → 定格/收尾）组织动作，避免 3 分钟歌曲重复同一套 2 拍循环。
   - 所有变速分区切换（`0.5x / 1x / 2x`）与段落能量切换（`intro / verse / chorus / outro`）应严格对齐到 **4 拍小节线或乐句边界**，跨段处插入过渡桥姿态，避免半拍硬切导致顿挫。

5. **算法强度默认值需与场景匹配**
   - 音乐舞蹈属于高表现力场景，非 `legacy` 的新算法在 APP 端上传时应默认使用 `intensity='intense'`（`amplitude=1.0`），避免因默认 `natural`（`0.85` 缩放）导致动作偏收。

---

## 二、音乐分型与算法库矩阵

通过 [`music_analyzer.py`](../studio/music_analyzer.py)（纯标准库，单曲分析 <1s）将任意上传音频分型并路由到 4 套定位清晰、互不重叠的算法；APP 端通过 `GET /api/v1/user-creations/music/styles` 动态拉取纯中文短名列表（无括号、无冗长小字），默认选中「智能推荐」，同时允许用户按需手动切换：

| APP 显示名称 | 算法 ID | 自动匹配特征（`music_type`） | 核心编舞策略 |
| :--- | :--- | :--- | :--- |
| **智能推荐**（默认） | `auto` | 全部单/双角色音频 | 上传后自动分析音频特征并路由至最佳算法 |
| **嘻哈律动** | `hiphop_groove` | `hiphop`（`80~104 BPM`, `prom >= 0.65`, `perc >= 0.85`, `low/hi >= 2.5`, `low/mid >= 1.5`, `rms_dyn >= 1.45`） | 永不漏拍的 8 拍小节分段稳拍：右手打拍 → 双臂高潮 → 左手打拍 → 左右交替 → 双臂收尾 |
| **抒情摇摆** | `lyrical_sway` | `lyrical`（`prominence < 0.25` 或 `percussiveness < 0.28` 或低置信度） | 4s 滑窗局部起音密度动态变速（`0.96s~2.4s`）+ 满幅慢摆 + 呼吸停顿 |
| **动感踩拍** | `dynamic_tempo_rhythm` | `energetic_dance`（`confidence >= 0.45`, `prominence >= 0.30`, `active_ratio >= 0.70`） | 4 拍小节对齐的 `0.5x/1x/2x` 变速 + 8 拍 A-A-B-C 乐句组合 + 抒情倍频自适应折半 |
| **活力编舞** | `human_choreo_rhythm` | `pop_groove`（常规流行、儿歌、轻快曲） | 段落分层（前尾奏/主歌留白、副歌全开）+ 直达关键帧 + 定格亮 Pose |
| **蓄力卡点** | `buzz_arrangement_d3` | `dramatic`（`0.30 <= active_ratio < 0.70` 且 `energy_contrast >= 0.45`） | 封顶前奏蓄势（超过 9s 自动补伴舞）+ Ease-In 下砸卡点 + 回弹呼吸 |

*(双角色模式目前展示「智能推荐」「经典律动」，后台统一兼容 `legacy` 编排)*

---

## 三、代表曲目实测对比（胡迪 `MINI-WOODY`）

| 曲目 | 改造前表现 | 改造后表现 |
| :--- | :--- | :--- |
| **`Canon.美声无伴奏版`**（159.7s） | BPM 误判为 `176.47`，走 `dynamic_tempo_rhythm`，`399` 帧、`max_vel=325.0`（高频碎步抖动） | BPM 修正为 **`88.24`**，分型 `lyrical` → 自动推荐 **`lyrical_sway`**；`119` 帧、动态周期 **`0.96s ~ 2.40s`**、左右臂拉满 **`6° ~ 70°`**、`max_vel=120.0` |
| **`Alone2`**（161.25s） | 选 `buzz_arrangement_d3` 时前 22s 慢冻、`199` 帧、49s 静止 | BPM `96.77`、`prom=0.685`，分型 `energetic_dance` → 自动推荐 **`dynamic_tempo_rhythm`**（`333` 帧，小节对齐变速 + A-A-B-C 变奏）；手动选 `buzz_arrangement_d3` 时前段已补伴舞（`215` 帧） |
| **`Dr. Dre - The Next Episode`**（161.6s） | 走电音 `dynamic_tempo_rhythm`（416 帧）偏快甩，缺少嘻哈稳拍酷感 | BPM `93.75`、`low/hi=2.91`、`rms_dyn=1.84`，分型 `hiphop` → 自动推荐 **`hiphop_groove`**（`255` 拍 / `253` 帧严格锁拍，分 5 段在右手/双臂/左手/交替间清晰切换） |

---

## 四、端到端配套问题与修复备忘

本次排查中一并解决的 4 个端到端问题（避免后续同类回归）：

1. **Android 上传编舞偶发超时、重按即成功**
   - **根因**：[`ContentAPIClient.kt`](../../../RobosenAITool_Android/app/src/main/java/com/robosen/aitool/core/network/ContentAPIClient.kt) 仅设置了 OkHttp `callTimeout(300s)`，未设置 `readTimeout`/`writeTimeout`（默认 10s）。服务端同步 `ffmpeg` 转码 + 风格分析超过 10s 即触发客户端超时，但服务端后台继续完成入库，导致重按命中幂等键立刻成功。
   - **修复**：`uploadMusic` 显式配置 `connectTimeout=30s`、`writeTimeout=180s`、`readTimeout=180s`、`callTimeout=300s`。

2. **Android 退出创作页/歌单页即停止播放，且“播放全部”漏播创作内容**
   - **根因**：`CreationPlayer` 与协程作用域绑定在页面 Composable 生命周期内；歌单页“播放全部”仅调用设备端 `ximalayaService.playlistPlay`，不包含云端创作列表。
   - **修复**：引入应用级 [`CreationPlaybackManager`](../../../RobosenAITool_Android/app/src/main/java/com/robosen/aitool/core/creation/CreationPlaybackManager.kt) 挂载至 `AppSession`，支持跨页面持续播放，并在歌单“播放全部”中串联先播完“我的创作”再衔接设备歌单。

3. **设备端正在播放时，APP 点播导致只动不出声**
   - **根因**：ESP32 固件 [`tool_servo.c`](../../../apps/robosen_app/components/mcp_tools/src/tool_servo.c) 先武装 `s_action_play_direct_active = true` 与音频回调，再停止旧动作；旧动作异步派发的 `ACTION_PLAYER_EVENT_FINISHED` 误把新状态清零，吞掉了新动作的 `ACTION_PLAYER_EVENT_PLAY_AUDIO`。
   - **修复**：在武装直接播放状态与替换回调前，先停止 `action_player` 与 `audio_player` 并等待 `action_player_is_busy()` 退出及旧事件排空。

4. **创作内容删除闭环**
   - 服务端新增 `POST /api/v1/user-creations/{id}/delete`（同步清理 `app_contents` 与 `creation_playlist`），Android 端在作品列表与详情页提供带二次确认的删除入口，删除时若正在播放则先停止。

5. **URL 动作预载 PSRAM + I2S 音频主时钟闭环同步（ESP32 固件）**
   - **根因**：此前动作先落盘 SD 卡再读，且在 `PLAYER_EVENT_STARTED`（HTTP 首包未解码）即开环起跑，网络抖动卡顿一次就会导致整首曲目永久错拍。
   - **修复**：在 [`config.h`](../../../apps/robosen_app/components/common_utils/include/config.h) 新增宏开关 `CONFIG_ACTION_URL_PSRAM_AUDIO_SYNC_ENABLE`（默认 `1`）；[`tool_servo.c`](../../../apps/robosen_app/components/mcp_tools/src/tool_servo.c) 将远程 `.sh` 直接下载至外部 PSRAM；[`action_player.c`](../../../apps/robosen_app/components/platform_drivers/src/action_player.c) 新增 `action_player_play_psram_synced`，等待 I2S 实际吐出首帧（`audio_player_get_played_ms > 0`）后启动，并在播放全程按 `drift = played_ms - frame_start_ms` 做卡顿暂停、裁减 `dl` 平滑追平及 PSRAM 跳帧纠偏。
   - **真机日志验证**（[esp32_log_20261130_114842.log](../esp32_log_20261130_114842.log)）：161.35s 全曲零跳帧、零卡顿超时、零报错，音频与动作结束时间仅差 **60ms**。

---

## 五、关键代码与测试索引
- 节拍分析与特征：[`studio/beat_dance.py`](../studio/beat_dance.py)、[`studio/music_analyzer.py`](../studio/music_analyzer.py)
- 音乐编舞算法库：[`studio/hiphop_groove_motion.py`](../studio/hiphop_groove_motion.py)、[`studio/lyrical_sway_motion.py`](../studio/lyrical_sway_motion.py)、[`studio/dynamic_tempo_motion.py`](../studio/dynamic_tempo_motion.py)、[`studio/human_choreo_motion.py`](../studio/human_choreo_motion.py)、[`studio/arranged_motion.py`](../studio/arranged_motion.py)
- 算法注册与 API：[`data/motion_algorithms.json`](../data/motion_algorithms.json)、[`studio/motion_library.py`](../studio/motion_library.py)、[`studio/app_creation_library.py`](../studio/app_creation_library.py)、[`studio/app_content_http.py`](../studio/app_content_http.py)
- 自动化测试：[`tests/test_lyrical_and_analyzer.py`](../tests/test_lyrical_and_analyzer.py)、[`tests/test_creation_library.py`](../tests/test_creation_library.py)、[`tests/test_motion_library.py`](../tests/test_motion_library.py)
