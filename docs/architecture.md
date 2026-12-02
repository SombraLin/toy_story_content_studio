# 内容平台首版边界与数据流

## 数据组织

- `data/roles.json`：六位原作角色设定。角色 ID 不随中文显示名称变化。
- `data/native_catalog.json`：原厂素材索引、音频/动作 SHA256、原始路径、时长、已知原声台词。
- `assets/native/<source-id>/`：原始 MP3 与 SpeAction 文件的无损副本。
- `prompts/cp_writer.md`：可查看的预置系统 Prompt，强制双人、原声已发生、四句收场及原作性格。
- SQLite `cards`：一条原声共用的标题、台词补录、主线、补充说明及版本。
- SQLite `drafts`：以 `(source, partner)` 唯一定位一个 CP，保存补充 Prompt、对白、语气和版本。
- SQLite `revisions`：每次手动保存和 Qwen 生成的不可变历史快照。
- SQLite `jobs`：显式生成请求、状态、生成时上下文、模型用量和结果。失败保留状态但不自动重试。

原厂音频和文档已有的台词不能在编辑接口覆盖。补录未知原声不调用 ASR。平台同时支持用户逐句点击合成的试听缓存；导出文件 `kind=cp_dialogue_draft` 不等于设备可播放包。

## 生成

浏览器点击后先保存当前编辑，再带稿件版本、剧情卡版本和唯一 request_id 发起 POST。服务端检查在场角色、非纯音乐、原声文本已录入，再请求 Qwen 的 OpenAI-compatible chat/completions 接口。每个 CP 同时最多一项生成，全平台最多两项。

Qwen 只能返回四句结构化对白，顺序固定为伙伴、主角、伙伴、主角。服务端检查输出角色、语气枚举、文字长度、舞台提示和原声复述等结构约束；语义与原作性格仍由用户审阅。系统 Prompt 固定，用户的补充要求作为素材传入，不能覆盖角色与播放规则。

生成时不持有 SQLite 写锁。如果生成过程中另一窗口修改了稿件或剧情卡，返回内容保留在生成记录中，不覆盖新稿，用户可手动载入。相同 request_id 不会再次付费请求；生成失败时只有用户再次点击才会提交新请求。服务重启将未结束的本平台任务标为失败，不恢复或自动继续生成。

## 接口

所有编辑、内容读取及音频接口需要访问码登录后的 HttpOnly/SameSite cookie。状态修改要求 JSON、同源标识，并验证 Origin。静态登录页与基础健康检查公开；私有模型配置、数据库和源码不作为静态文件暴露。

- `GET api/catalog`：角色、原声索引、系统 Prompt 和模型配置状态，不测试或调用模型。
- `GET api/workspace?source=...&partner=...`：剧情卡与当前 CP。
- `POST api/card` / `POST api/draft`：带版本保存。
- `POST api/generate`：对白生成入口，携带用户选择的 Qwen 模型。
- `POST api/tts`：逐句手动语音合成，绑定当前角色对应音色。
- `GET api/tts`：只读取当前文案/模型/语速的音频缓存状态，不调用 TTS。
- `GET tts-media/<fingerprint>.mp3`：已完整合成并验证的试听 MP3，登录后可播放/下载，支持 Range。
- `GET api/history`：版本历史与生成记录。
- `GET api/export`：文案 JSON 导出。
- `GET media/<source-id>`：白名单原音频，支持 HEAD / Range，供网页试听。

## 验收界限

源码测试通过模拟模型验证 API 请求和结果处理。生产配置通过不生成内容的 `/models` 查询验证凭据可用及 `qwen-plus` 可见；本次没有调用真实 chat/completions。公网逐一核对 78 段原声 SHA256 及 Range，五个巴斯 Action1 的 CP 稿件和生成记录保持空白。

浏览器 UI 自动验收因当前 Chrome 控制工具持续出现 `timeoutMs` 接口异常未完成；已做 HTML/JS 语法、接口和静态资源交付检查。需区分接口可用与浏览器实际点击验收。

## TTS 与音频缓存

`data/tts_models.json` 保存模型与角色音色绑定，不能由网页请求任意指定音色。`studio/speech.py` 独立实现现有服务采用的 DashScope 双工 run-task / continue-task / finish-task 协议，不导入原实时服务代码。只有收到匹配任务的 task-finished 且 ffprobe 通过校验时才发布试听文件。

SQLite `speech` 按内容指纹保存生成状态和音频元数据；`speech_requests` 记录幂等请求。模型、音色、语速或文本变化会得到新的指纹；CosyVoice 不支持的语气不进入实际合成文本。音频保存在独立数据目录，发布代码不会覆盖。

本轮测试使用真实协议实现与模拟 WebSocket/MP3，不自动调用云端生成对白或合成语音。真实角色声音的听感和音色授权仍需用户在页面点击合成后验收。
