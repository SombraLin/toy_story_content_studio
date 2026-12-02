# 玩偶动作生成完整技术方案与参数规范

> 适用仓库：`host_tools/toy_story_content_studio` 与 `host_tools/aliyun_realtime_mock`  
> 对应线上版本：`studio-8bb8d9660e7f10b0`（`/opt/toy_story_content_studio/current`）  
> 目标读者：后续接手维护、调优算法或扩展玩偶动作能力的研发与 AI Agent

---

## 0. 核心结论：当前线上算法是否会从动作库拼凑动作？

**分场景不同，单人音频驱动与长音频已不再拼凑原厂动作序列：**

| 场景 / 路由 | 实际调用函数 | 是否从 `action-library` 提取原厂动作拼凑？ |
|---|---|---|
| **胡迪单人（任意入口 / 任意时长）** | [`generate_woody_speech_action`](file:///home/mario/MyWork/gitee_work/ai_coding_esp32_project/host_tools/toy_story_content_studio/studio/woody_speech_motion.py) / [`generate_doll_motion`](file:///home/mario/MyWork/gitee_work/ai_coding_esp32_project/host_tools/toy_story_content_studio/studio/doll_motion.py) | **否（纯实时生成）**：完全不拼原厂动作片段；按 16kHz PCM 能量包络/辅音/节拍与语义姿态库逐帧规划全新关节轨迹。 |
| **所有 6 款单人玩偶走 `app-free` 通道**（长音频 >50s/30s、经过音轨编辑、或带 `motion_style` 对白/音乐 × 轻微/自然/剧烈） | [`generate_doll_motion`](file:///home/mario/MyWork/gitee_work/ai_coding_esp32_project/host_tools/toy_story_content_studio/studio/doll_motion.py) | **否（不拼动作片段，仅采姿态安全点）**：从 `action-library` 提取单帧静态安全姿态（`poses_low/mid/high`）、待机位与关节限速，再按音频重音/拍点实时缩放幅度并自主生成全段轨迹。 |
| **双人作品（`pair`）及未启用 `motion_style` 的非胡迪单人短音频（≤30s 走 `peer-greetings`）** | `realtime_mock.authored_actions.match()`（位于 [publish_device_continuation.py](file:///home/mario/MyWork/gitee_work/ai_coding_esp32_project/host_tools/toy_story_content_studio/scripts/publish_device_continuation.py#L73)） | **是（原厂动作拼接/裁剪）**：从 `action-library` 中选取整段原厂 `.bin` 动作或截取前缀+收尾段，通过循环填充来匹配音频时长。 |

---

## 1. 总体架构与双发布通道

`toy_story_content_studio` 针对不同播放场景与时长预算，将动作编译与发布拆分为两条独立通道：

| 通道 | 适用范围 | 音频时长/体积上限 | 动作格式与上限 | 下游消费方 |
|---|---|---|---|---|
| **设备预加载通道 (`peer-greetings`)** | 双人同播、伙伴打招呼、短时单人内容（胡迪 ≤50s，其余角色 ≤30s，单段 ≤1MB，总包 ≤2MB） | 单段 ≤1 MB；`duration_ms = audio_ms + 10000 ≤ 60000ms` | `.bin`（单段 ≤16384 B，59B/帧） | ESP32 固件 `peer_greeting.c` + App `FreeContent` (`rc_<ver>_<sid>`) |
| **App 点播流式通道 (`app-free`)** | 单人任意长度导入音频（0.5s～30min，上传 ≤64MB）、经过裁剪/增益/淡入淡出编辑或指定 `motion_style` 的单人作品 | ≤30 分钟（`1800000ms`），24kHz 单声道 96kbps MP3 | `.sh`（`content_tracks.motion_track` 编译，≤512 KB） | App `/api/v1/free-contents` (`ab_<32hex>`, `role_content`) + 设备 `action_play` (`tool_servo.c`) |

### 为什么长音频必须走 `app-free`？
ESP32 固件 [peer_greeting.c](file:///home/mario/MyWork/gitee_work/ai_coding_esp32_project/apps/robosen_app/components/app_idle/src/peer_greeting.c#L48-L67) 对离线预加载包写死了硬件与内存护栏：`duration_ms` 必须在 `500..60000`、`NATIVE_AUDIO_MAX = 1MB`、`ACTION_MAX = 16384B`；而 App 点播通道通过 HTTP 流式拉取 MP3 并以 `motion.sh`（上限 `512 KB`）驱动 `action_play`，可原生支持长达 30 分钟的连续动作。

---

## 2. 动作帧二进制协议与运动学硬约束

所有玩偶动作均由 **59 字节定长帧** 组成，运行在 **50ms/tick** 离散时间网格上：

| 字节偏移 | 长度 | 含义 | 约束 |
|---|---|---|---|
| `0` | 1 | 循环标志 | `0`（扩展绝对帧；`frames()` 要求必须为 `0`） |
| `1..6` | 6 | 保留/旧协议头 | 必须全 `0` (`bytes(6)`) |
| `7..54` | 48 | `48` 路舵机/通道目标值 (`uint8`) | 核心运动为 `s0..s3`（索引 `0..3`），其余通道保持待机值 |
| `55` | 1 | `speed` (`ticks`) | `1 <= speed < 200`，对应耗时 `speed * 50 ms` |
| `56` | 1 | `delay` (`ticks`) | `0..255`，对应保持耗时 `delay * 100 ms` |
| `57..58` | 2 | 内嵌音频控制码 | 首帧可为 `0x0201`（`peer-greetings`）；流式轨道/章节必须为 `0xFCFC`（禁止内嵌播放） |

### 强制校验不变量
1. **严格 50ms 网格**：每帧总时长 `(speed * 50 + delay * 100) ms`，总帧时长必须精确等于 `((duration_ms // 50) * 50)`。
2. **待机姿态闭环**：序列最后一帧的 `frame[7:55]` 必须严格等于该玩偶的 `stand_joints`（即 `action-library` 中 `initial_file` 的 48 字节待机态），否则 [content_tracks.py](file:///home/mario/MyWork/gitee_work/ai_coding_esp32_project/host_tools/toy_story_content_studio/studio/content_tracks.py#L34) 会拒绝合并。
3. **单帧与总量预算**：流式 `motion.sh` ≤ `512 * 1024` 字节（约 8,886 帧）；`peer-greetings` `.bin` ≤ `16384` 字节（约 277 帧）。
4. **关节角速度护栏**：任意相邻帧过渡所需最小 tick 数 `min_ticks = max(2, ceil(abs(dst[j] - src[j]) / max_vel[j] / 0.05))`，确保永不超速丢步。

---

## 3. 全部 6 款单人玩偶详细参数表

数据源：`host_tools/aliyun_realtime_mock/assets/action-library`（经实机标定的出厂动作库）与 `data/roles.json`。

| `role_id` | `doll_id` | 中文名 | 原厂动作数 | 核心 4 舵机待机值 `[s0, s1, s2, s3]` | 实测物理范围 `min` -> `max` | 最大安全速度 `[v0, v1, v2, v3]` (`units/s`) | 舵机物理含义 / 备注 |
|---|---|---|---|---|---|---|---|
| `woody` | `MINI-WOODY` | 胡迪 | 21 | `[70, 70, 40, 80]` | `[5, 5, 5, 10]` -> `[70, 70, 70, 155]` | `[275.0, 275.0, 325.0, 580.0]` | `s0` 左臂(`5`抬45°/`70`垂落)；`s1` 右臂(`5`抬45°/`70`垂落)；`s2` 点头(`5`低头30°/`40`平视/`70`抬头20°)；`s3` 腰(`10`左转30°/`80`正中/`155`右转30°) |
| `buzz` | `MINI-BUZZ` | 巴斯光年 | 12 | `[173, 173, 60, 90]` | `[10, 10, 10, 10]` -> `[173, 190, 95, 173]` | `[560.0, 466.7, 300.0, 420.0]` | `s0` 左臂(`10`上抬80°/`173`下放0°)；`s1` 右臂(`10`上抬80°/`190`下放0°)；`s2` 点头(`10`低头15°/`60`平视/`95`仰头15°)；`s3` 腰(`10`左转30°/`90`居中/`173`右转30°) |
| `jessie` | `MINI-JESSIE` | 翠丝 | 11 | `[20, 60, 20, 60]` | `[10, 10, 10, 5]` -> `[100, 105, 100, 60]` | `[266.7, 300.0, 260.0, 420.0]` | `s0` 左臂(`20`下放0°/`100`上抬90°)；`s1` 腰(`10`左转30°/`60`居中/`105`右转30°)；`s2` 右臂(`20`下放0°/`100`上抬90°)；`s3` 点头(`5`低头15°/`60`居中平视) |
| `rex` | `MINI-REX` | 抱抱龙 | 11 | `[170, 60, 90, 170]` | `[15, 10, 20, 20]` -> `[170, 150, 170, 170]` | `[620.0, 466.7, 400.0, 500.0]` | 速度响应较快；`s0/s3` 高位为待机 |
| `alien` | `MINI-ALIEN` | 三眼仔 | 10 | `[80, 80, 150, 150]` | `[20, 10, 10, 20]` -> `[150, 130, 150, 150]` | `[466.7, 400.0, 400.0, 420.0]` | 主运动在 `s0..s3`；原厂部分动作含通道 `21, 24..47` 辅助标识，统一生成时保持通道 `4..47` 为 `0` 待机 |
| `lotso` | `MINI-LOTSO` | 草莓熊 | 13 | `[10, 180, 180, 180]` | `[10, 100, 30, 0]` -> `[70, 180, 180, 180]` | `[220.0, 220.0, 375.0, 428.6]` | `s0` 低位待机(`10`)，`s1..s3` 高位待机(`180`)，注意单关节限速相对保守 |

> **安全设计原则**：除胡迪使用人工语义标定的 28 个姿态（[woody_speech_motion.py](file:///home/mario/MyWork/gitee_work/ai_coding_esp32_project/host_tools/toy_story_content_studio/studio/woody_speech_motion.py)）外，其余 5 款玩偶的姿态库均由 [`load_doll_catalog`](file:///home/mario/MyWork/gitee_work/ai_coding_esp32_project/host_tools/toy_story_content_studio/studio/doll_motion.py#L60) 在运行时**直接从各自原厂 `.bin` 动作帧中提取并按位移 L1 距离分级（low / mid / high）**，因此**天然满足机械限位与无干涉约束**。

### 3.1 巴斯光年与翠丝实机标定舵机明细（适配胡迪方案必读）

将胡迪单人动作方案迁移到巴斯光年、翠丝时，**不可直接复用关节数值或通道顺序**，必须按以下实机标定结果做通道与方向映射：

#### 巴斯光年（`MINI-BUZZ`）
- **初始待机位置**：`[173, 173, 60, 90]`（通道顺序与胡迪一致：`[左臂, 右臂, 点头, 腰部]`）
- **左臂 (`s0`)** `[10..173]`：`10` 上抬（与躯干成 `80°`），`173` 下放（与躯干成 `0°`）——**小值上抬、大值下放**（与胡迪同向）。
- **右臂 (`s1`)** `[10..190]`：`10` 上抬（与躯干成 `80°`），`190` 下放（与躯干成 `0°`）——**小值上抬、大值下放**（与胡迪同向；注意待机位为 `173`，最大下放限位为 `190`）。
- **点头 (`s2`)** `[10..95]`：`10` 低头（最低 `15°`），`60` 平视（待机位），`95` 仰头（最高 `15°`）——**小值低头、大值仰头**（与胡迪同向）。
- **腰部 (`s3`)** `[10..173]`：`10` 左转腰 `30°`，`90` 腰居中（待机位），`173` 右转腰 `30°`——**小值左转、大值右转**（与胡迪同向）。

#### 翠丝（`MINI-JESSIE`）
- **初始待机位置**：`[20, 60, 20, 60]`（⚠️ **注意通道顺序为 `[左臂, 腰部, 右臂, 点头]`**，与胡迪/巴斯不同！）
- **左臂 (`s0`)** `[10..100]`：`20` 下放（与躯干成 `0°`，待机位），`100` 上抬（与躯干成 `90°`）——**大值上抬、小值下放**（与胡迪/巴斯**反向**；`10..20` 为下放微调余量）。
- **腰部 (`s1`)** `[10..105]`：`10` 最左转腰 `30°`，`60` 居中（待机位），`105` 最右转腰 `30°`——**小值左转、大值右转**（方向同胡迪，但通道在 `s1` 而非 `s3`）。
- **右臂 (`s2`)** `[10..100]`：`20` 下放（与躯干成 `0°`，待机位），`100` 上抬（与躯干成 `90°`）——**大值上抬、小值下放**（与胡迪/巴斯**反向**，且通道在 `s2` 而非 `s1`）。
- **点头 (`s3`)** `[5..60]`：`5` 低头（最低 `15°`），`60` 头居中平视（待机位）——**小值低头、大值回正**，机械上限即平视（`60`），**无仰头区间**，且通道在 `s3` 而非 `s2`。

---

## 4. 核心动作生成算法设计

目前由两套紧密协同、零第三方依赖（仅 Python 标准库 + `ffmpeg`）的引擎组成：

### 4.1 引擎入口与路由规则
- 统一入口：[`generate_doll_motion`](file:///home/mario/MyWork/gitee_work/ai_coding_esp32_project/host_tools/toy_story_content_studio/studio/doll_motion.py#L246)
  - 参数：`audio_path`, `duration_ms`, `role`, `motion_type` (`dialogue` | `music`), `intensity` (`gentle` | `natural` | `intense`), `start_ms`, `emotion`, `text`, `audio_code`, `seed_material`。
  - **兼容与特化分支**：当 `role == 'woody'` 且 `motion_type == 'dialogue'` 且 `intensity == 'natural'` 时，委托给胡迪专用语义语音引擎 [`generate_woody_speech_action`](file:///home/mario/MyWork/gitee_work/ai_coding_esp32_project/host_tools/toy_story_content_studio/studio/woody_speech_motion.py#L519)。
  - 其余所有组合（胡迪音乐/轻微/剧烈，以及巴斯、翠丝、抱抱龙、三眼仔、草莓熊的对白/音乐 × 三档节奏）均由 `doll_motion.py` 统一执行。

### 4.2 音频特征提取（16kHz Mono PCM）

1. **对白模式（`dialogue`）**：
   - 使用 `ffmpeg` 解码目标时间窗 `[start_ms, start_ms + span_ms]` 为 `16kHz` 单声道 `s16le` PCM。
   - **20ms 帧窗（`hop=320`, `win=640`）**：通过前缀和以 $O(N)$ 计算短时 RMS 能量与一阶高通辅音 Onset 能量。
   - **自适应 VAD 语段切分**：基于全段能量 10% / 90% 分位数计算动态门限 `vad_thr`，合并间隔 `≤ 0.24s` 的邻近有声段形成语义分句 `_Clause`。
   - **重音峰值检测（`_Peak`）**：在每个分句内部按 `min_gap` 贪心提取显著峰值（`salience = 0.65 * norm_rms + 0.35 * onset`），并标定强重音 `is_strong`。
   - **胡迪专用语用扩展**：在 `woody_speech_motion.py` 中还会结合句末能量比 `end_ratio`、标点（`?`/`!`）与情绪标签映射 4 种 SpeechProfile（`intense`/`animated`/`conversational`/`calm`）及 28 个语义姿态（摊手、左指、右指、点头、倾听、环视等）。

2. **音乐模式（`music`）**：
   - 算法实现：[`_analyze_music_pcm`](file:///home/mario/MyWork/gitee_work/ai_coding_esp32_project/host_tools/toy_story_content_studio/studio/doll_motion.py#L179)。
   - **节拍周期估测**：计算 20ms 归一化 Onset Flux（高频突增 + RMS 增量），在滞后区间 `lag ∈ [17, 50]`（对应 **60～176 BPM**）做自相关搜索主拍周期 `beat_sec`。
   - **拍点吸附**：沿预测节拍网格在 `±0.12s` 窗口内吸附至局部最强 Onset 峰值，并在静音前奏/间奏处自动抑制无效动作，生成贯穿乐曲的连续律动锚点。

### 4.3 三档节奏 / 强度参数矩阵（`TIERS`）

| 档位 (`intensity`) | 中文 | 振幅缩放 `amp_scale` | 最快关节速度上限 `speed_max` (ticks) | 对白最小峰距 `min_gap_dialogue` | 音乐最小拍距 `min_gap_music` | 高幅度姿态倾向 |
|---|---|---|---|---|---|---|
| `gentle` | **轻微** | `0.38` | `11` (`550ms`) | `0.70s` | `0.68s` | 否（低幅微动） |
| `natural` | **自然** | `0.72` | `8` (`400ms`) | `0.42s` | `0.38s` | 否（均衡表达） |
| `intense` | **剧烈** | `1.00` | `5` (`250ms`) | `0.24s` | `0.22s` | 是（`prefer_wide=True`） |

**振幅缩放公式**：对于选定目标姿态 `raw_pose`，各主舵机按线性插值缩放到对应强度：
`target[k] = round(stand[k] + (raw_pose[k] - stand[k]) * amp_scale)`（确保动作方向一致且绝不越界）。

### 4.4 长音频切片与整轨编译
对于超过 30 秒的单人音频（最长达 30 分钟）：
1. 按 `count = ceil(span_ms / 30000)` 切分为若干 `50ms` 网格对齐的窗口 `[s0, s1)`。
2. 逐段调用 `generate_doll_motion(..., start_ms=s0, audio_code=0xFCFC)` 生成动作段。
3. 经过 `authored_actions.expand()` 展开并统一由 [`content_tracks.motion_track`](file:///home/mario/MyWork/gitee_work/ai_coding_esp32_project/host_tools/toy_story_content_studio/studio/content_tracks.py#L21) 拼接补齐帧间隙，输出单个 `motion.sh`（严格校验 `<= 512 KB` 与末尾待机归位）。

---

## 5. 音轨非破坏性编辑与自动触发链路

参考 `T1-4` 工程的音轨编辑流程，[custom.py](file:///home/mario/MyWork/gitee_work/ai_coding_esp32_project/host_tools/toy_story_content_studio/studio/custom.py) 与 [custom.js](file:///home/mario/MyWork/gitee_work/ai_coding_esp32_project/host_tools/toy_story_content_studio/web/custom.js) 提供以下闭环：

1. **波形提取**：`GET /api/custom/waveform?asset=<sha256>` 用 `ffmpeg` 输出 `8000Hz` mono float32 并降采样为最多 `2400` 个 `[min, max]` 峰值桶，缓存在 `<asset>.peaks.json`。
2. **预览试听**：`POST /api/custom/preview-audio` 基于**原始上传文件**（`source_asset_id`，确保多次编辑不叠加有损压缩）构建 `ffmpeg` 滤镜链：
   - 局部选区增益（`aeval` 平滑斜坡，最多 20 段不重叠区间，`-24～+18 dB`）
   - 全局增益（`volume={gainDb}dB`）
   - 裁剪（`atrim=start=...:end=...,asetpts=PTS-STARTPTS`，保留 ≥0.5s）
   - 淡入淡出（`afade=t=in` / `afade=t=out`）
   - 峰值保护（`alimiter=limit=0.94:attack=5:level=false`）
3. **确认并自动生成**：`POST /api/custom/audio-edit` 传入 `audio_edit` 与 `motion_style` (`{type, intensity}`)，服务端生成新内容寻址音频资产并保存草稿版本，随后当 `auto_prepare=true` 时立即异步触发 `Custom.start(..., publish=False)` 生成对应玩偶的动作轨道。

---

## 6. 关键代码索引与后续优化建议

### 核心文件清单
- [studio/doll_motion.py](file:///home/mario/MyWork/gitee_work/ai_coding_esp32_project/host_tools/toy_story_content_studio/studio/doll_motion.py) — 全玩偶通用动作引擎（对白/音乐 × 轻微/自然/剧烈）
- [studio/woody_speech_motion.py](file:///home/mario/MyWork/gitee_work/ai_coding_esp32_project/host_tools/toy_story_content_studio/studio/woody_speech_motion.py) — 胡迪精细语用动作引擎与 28 组语义姿态
- [studio/content_tracks.py](file:///home/mario/MyWork/gitee_work/ai_coding_esp32_project/host_tools/toy_story_content_studio/studio/content_tracks.py) — `50ms` 时隙校验与 `motion.sh` 整轨编译
- [studio/custom.py](file:///home/mario/MyWork/gitee_work/ai_coding_esp32_project/host_tools/toy_story_content_studio/studio/custom.py) — 上传、波形、非破坏性编辑、App 点播打包发布
- [studio/free_content.py](file:///home/mario/MyWork/gitee_work/ai_coding_esp32_project/host_tools/toy_story_content_studio/studio/free_content.py) — App `/api/v1/free-contents` 目录与播放资源映射

### 回归测试命令
```bash
cd /home/mario/MyWork/gitee_work/ai_coding_esp32_project/host_tools/toy_story_content_studio
python3 -m unittest tests/test_doll_motion.py tests/test_woody_speech_motion.py tests/test_custom.py tests/test_custom_ui.py tests/test_free_content.py -v
```

### 给后续 Agent 的优化切入点
1. **为其余 5 款玩偶补充语义姿态命名**：目前除胡迪外均采用从原厂 `.bin` 自动聚类的位移分级姿态（low/mid/high）；若为 `buzz`/`jessie`/`rex`/`alien`/`lotso` 标定各关节物理意义与情绪映射（如抱抱龙张嘴/挥爪、巴斯敬礼/展臂），可进一步提升对白表现力。
2. **音乐分段动态切换（能量段落识别）**：当前 `_analyze_music_pcm` 使用全局 BPM 与统一档位，可在副歌（高 RMS 段）与主歌/间奏（低 RMS 段）之间自动切换 `poses_high` 与柔和摇摆，并加入左右对称交替的节拍编舞（如偶数拍左倾、奇数拍右倾）。
3. **长音频 `.sh` 体积自适应压缩**：对于接近 30 分钟的高密度 `intense` 音乐，若帧数逼近 `512 KB`（约 8,886 帧）上限，可在 `doll_motion.py` 中按总时长动态略微放宽 `min_gap`（如 25 分钟以上 `min_gap >= 0.35s`），从源头保证永不触及 `MAX_ACTION`。
