"""Bounded natural-language proposals. Never submits or guesses a robot task."""
import re, unicodedata,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from framework.policy import POLICY
from framework.contracts import proposal
MESSAGES = {
    'map_room': '新建当前房间地图，保存后返回本轮起点',
    'find_bottle': '找瓶子并拍照，然后返回本轮出发点',
    'cancel': '取消当前任务并请求停车',
    'status': '查询当前任务状态',
}
PHRASES = {
    'map_room': {'开始建图', '去建图', '建图', '新建地图', '开始建立地图'},
    'find_bottle': {'找瓶子', '寻找瓶子', '开始找瓶子', '帮我找瓶子', '找瓶子拍照', '找瓶子并拍照', '帮我找瓶子并拍照', '寻找瓶子并拍照', '找瓶子拍照后回来', '找瓶子拍照然后回来'},
    'cancel': {'取消任务', '停止任务', '停止', '停车', '停一下', '取消搜索', '停下来', '停下', '停止建图', '取消建图', '停止搜索'},
    'status': {'查询状态', '查看状态', '任务状态', '现在进行到哪了', '现在到哪了', '任务进行到哪了', '现在怎么样了', '现在在做什么', '任务完成了吗'},
}
# Whole-utterance grammar, not substring/fuzzy matching. One task per utterance.
PREFIX = r'(?:请|麻烦)?(?:你)?(?:帮我|给我)?(?:去)?'
PHOTO = r'(?:拍照|拍(?:一|个|张|一张)?照片|拍张照)'
PATTERNS = {
    'find_bottle': PREFIX + r'(?:找|寻找|找找)(?:一下)?(?:一个|那个|这个)?瓶子(?:并且|并|然后|再)?(?:' + PHOTO + r')?(?:(?:之后|以后|后|然后|再)(?:回来|返回起点))?(?:吧)?',
    'map_room': PREFIX + r'(?:开始)?(?:给|为)?(?:这个|当前|这间)?(?:房间)?(?:建图|建立地图|建(?:一张|个)?地图)(?:吧)?',
}

def propose(text):
    unknown = {'action': 'unknown', 'message': '没听清具体任务，请一次说一个意思，例如“帮我找一下瓶子”或“给这个房间建个地图”', 'requires_confirmation': True}
    if not isinstance(text, str) or len(text) > 200:
        return unknown
    normalized = unicodedata.normalize('NFKC', text)
    normalized = re.sub(r'[\s，。！？、,.!?：:；;]', '', normalized)
    for action, phrases in PHRASES.items():
        if normalized in phrases or (action in PATTERNS and re.fullmatch(PATTERNS[action], normalized)):
            return {'action': action, 'message': MESSAGES[action], 'requires_confirmation': True}
    for target,label in POLICY['search']['supported_targets'].items():
        if target=='bottle':continue
        pattern=PATTERNS['find_bottle'].replace('瓶子',re.escape(label))
        if re.fullmatch(pattern,normalized):
            return {'action':'find_object','target':target,'message':'找'+label+'并拍照，然后返回本轮出发点','requires_confirmation':True,'plan':proposal('find_object',target)}
    return unknown
