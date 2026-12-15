"""Explicit scene emotions, translated only at the supported TTS boundary."""
import re

MODEL = 'qwen-audio-3.1-tts-flash'
CONTROL_TAGS = ('sad','amazed','deep and loud shouting','trembling','angry','excited',
    'sarcastic','curious','like dracula','bored','tired','scornful','shouting','asmr',
    'panicked','mischievously','empathetic','whispers','reluctantly','crying','serious',
    'very slowly','very fast')
RICH_TAGS = ('gasp','sighing','clears throat','giggles','laughing','cough','snorts')
EMOTIONS = ('neutral', *CONTROL_TAGS)
ALL_TAGS = (*CONTROL_TAGS, *RICH_TAGS)
EMOTION_LABELS = dict(zip(EMOTIONS, ('自然','悲伤','惊叹','低沉呐喊','颤抖','愤怒','兴奋',
    '讥讽','好奇','吸血鬼腔调','无聊','疲倦','轻蔑','大喊','ASMR 轻声','惊慌',
    '俏皮','共情','耳语','不情愿','哭泣','认真','非常缓慢','非常快速')))
RICH_LABELS = dict(zip(RICH_TAGS, ('倒吸气','叹息','清嗓','轻笑','大笑','咳嗽','哼声／嗤笑')))

TAG = re.compile(r'\[(?:'+ '|'.join(re.escape(t) for t in ALL_TAGS) +r')\]', re.I)
SFX_TAG = re.compile(r'\[sfx:([A-Za-z0-9_\-\u4e00-\u9fff]{1,40})\]')


def supports_emotion(model):
    return model == MODEL


def validate_emotion(value):
    if not isinstance(value,str) or value not in EMOTIONS:
        raise ValueError('Unsupported scene emotion')
    return value


def selected_emotion(model, value='neutral'):
    return validate_emotion(value) if supports_emotion(model) else 'neutral'


def plain_text(text):
    """Known audio markup never appears in subtitles or dialogue history."""
    clean = SFX_TAG.sub('', TAG.sub('', text))
    opening = clean.rfind('[')
    if opening >= 0 and ']' not in clean[opening:] and any(('['+tag+']').startswith(clean[opening:].lower()) for tag in ALL_TAGS):
        clean = clean[:opening]  # An unfinished streamed tag is not spoken text.
    return clean


def speech_tags(text):
    return [match[0][1:-1].lower() for match in TAG.finditer(text)]


class SpeechMarkupStream:
    """Per-utterance style scope and atomic tags across streamed fragments."""
    def __init__(self, model, emotion='neutral', *, expressions_enabled=True):
        self.expressions_enabled = expressions_enabled
        self.enabled = supports_emotion(model)
        self.control = selected_emotion(model, emotion) if expressions_enabled else 'neutral'
        self.pending = ''

    def feed(self, text='', *, final=False):
        text = self.pending+text
        self.pending = ''
        if not self.expressions_enabled:
            # Also drop invented English style tags; never speak tag names.
            opening = text.rfind('[')
            if opening >= 0 and ']' not in text[opening:] and re.fullmatch(r'[A-Za-z -]*', text[opening+1:]):
                if not final: self.pending = text[opening:]
                text = text[:opening]
            return re.sub(r'\[[A-Za-z][A-Za-z -]*\]', '', text)

        opening = text.rfind('[')
        if opening >= 0 and ']' not in text[opening:] and any(('['+tag+']').startswith(text[opening:].lower()) for tag in ALL_TAGS):
            if not final:self.pending=text[opening:]
            text=text[:opening]
        if not self.enabled:return TAG.sub('',text)
        out=[]; need_control=True
        def literal(words):
            nonlocal need_control
            for part in re.split(r'([。！？!?；;])',words):
                if not part:continue
                if need_control and part.strip():
                    if self.control!='neutral':out.append('['+self.control+']')
                    need_control=False
                out.append(part)
                if part in '。！？!?；;':need_control=True
        pos=0
        for match in TAG.finditer(text):
            literal(text[pos:match.start()])
            tag=match[0][1:-1].lower()
            if tag in CONTROL_TAGS:
                self.control=tag;need_control=True
            else:
                # A nonverbal event does not replace the current style.
                if need_control and self.control!='neutral':out.append('['+self.control+']')
                out.append('['+tag+']');need_control=False
            pos=match.end()
        literal(text[pos:])
        return ''.join(out)


def tts_text(text, model, emotion='neutral', *, expressions_enabled=True):
    return SpeechMarkupStream(model, emotion, expressions_enabled=expressions_enabled).feed(text,final=True)


def validate_markup(value, text):
    if not isinstance(value,str) or len(value)>1000:raise ValueError('Qwen 语音标签内容无效或过长')
    if not value:return ''
    clean=SFX_TAG.sub('',TAG.sub('',value))
    plain_ref=SFX_TAG.sub('',text)
    if '[' in clean or ']' in clean or clean!=plain_ref:raise ValueError('Qwen 语音表现去除标签后必须与台词逐字一致，且只能使用支持的英文标签或 [sfx:标签]')
    if len(speech_tags(value))>16:raise ValueError('单句 Qwen 语音标签过多')
    return value
