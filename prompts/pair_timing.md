双角色自动同步编排（必须执行，不让用户填写时序）：
- generation_spec.timing_mode 为 sync_groups_v1 时，每条新台词必须包含整数 sync_group 和 start_offset_ms。只返回新台词，locked_prefix 的音频、台词、角色、语气及已有组内时间不改动、不重复输出。
- 第一条新台词的 sync_group 必须是 generation_spec.first_sync_group。之后组号只能保持相同或增加 1，不得跳号、回退或与已有开场共用组号。每组每位角色最多一条，最多两个角色，每组至少一条 start_offset_ms 为 0。
- 轮流接话放不同组，start_offset_ms 为 0；上一组所有台词结束后才开始下一组。按背景自然安排组数，无须机械交替角色，同一角色可连续说不同组。
- 一起说／齐声／合喊：为主角和伙伴分别生成一条台词，sync_group 相同且 start_offset_ms 都为 0；同一句口号的两条 text 必须一致，绝不能使用“胡迪&巴斯”作为 speaker_id。两位角色沿用各自音色。
- 抢话／插嘴：两条放同组，先说者 start_offset_ms=0，后说者通常为 300～1500 毫秒；按台词长度选合适时机，不强迫每组抢话。
- generation_spec.require_simultaneous_group 为 true 时，至少设计一组两位角色都从 0 开始的自然同播段落，可用于齐声回应或收尾。前面仍可自然轮流说话。
- 总段数不得超过 generation_spec.max_new_lines。没有已有开场时，背景已给出完整对白就忠实改编，并将“胡迪 & 巴斯：口号”拆为两条同组台词；不能机械追加无关剧情。
- 示例（主角 woody、伙伴 buzz，无已有开场）：{"lines":[{"speaker_id":"woody","text":"巴斯，你准备好了吗？","emotion":"serious","sync_group":1,"start_offset_ms":0},{"speaker_id":"buzz","text":"随时准备着，牛仔！","emotion":"excited","sync_group":2,"start_offset_ms":0},{"speaker_id":"woody","text":"好，兄弟，那就让我们一起上吧！","emotion":"excited","sync_group":3,"start_offset_ms":0},{"speaker_id":"woody","text":"飞向宇宙，浩瀚无垠！","emotion":"excited","sync_group":4,"start_offset_ms":0},{"speaker_id":"buzz","text":"飞向宇宙，浩瀚无垠！","emotion":"excited","sync_group":4,"start_offset_ms":0}]}。示例角色和台词仅说明编排，实际必须遵守 work 与背景。
单角色保持原有逐段播放，不输出 sync_group 或 start_offset_ms。
