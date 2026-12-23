"""Shared camera planner. Both annotation modes can only select bounded camera operations."""
from __future__ import annotations
import copy
from dataclasses import dataclass
from math import cos, sin, radians, dist, hypot, tan, tanh
import re
import secrets
import unicodedata

from director_camera import add, sub, dot, unit, scale, actor_pos, basis, projection, aim
from director_model import apply_control, camera_values, motion_report, require, validate_control
from motion_track import sample, values
from render_audit import read


@dataclass(frozen=True)
class Op:
    kind: str
    value: float = 0.
    who: int = -1

    def resource(self):
        return {'height':'z','altitude':'z','dolly':'distance','pan':'yaw','truck':'x',
                'compose':'aim','shift':'aim','tilt':'aim','track':'aim',
                'roll':'roll','lens':'lens','zoom':'lens'}.get(self.kind,'path')


@dataclass
class Plan:
    index: int
    shot: int
    frame: int
    scope: str
    ops: list[Op]
    origin: str='本机'


NUM=r'(?:\d{1,4}(?:\.\d{1,4})?|\.\d{1,4})'
AMOUNT=r'(?:(?:一?点点?|一些|些|一点儿|少许)|('+NUM+r')(米|厘米|公分|cm|m))?'
SUBJECT=r'(?:(?:摄像机|摄影机|机位|镜头|相机|高度|镜位)(?:高度)?)?'
MILD=r'(?:(?:再|往|向|整体|稍微|稍|略微|略|轻轻|平稳|缓慢|慢慢|直接|往前|往后|快速|先|请|给我|帮我|把|让|将|来个|做一个|做个|给|更|改成|改为|调整为|变成|来一个|移到|放到|要|要一个)){0,5}'
VERB=r'(?:(?:放在|保持在|对在|置于|调到|改成|改为|变成|变为|调整为|调为|设为|设置为|改到|移到|在|放到|到|为|是|用|换成|使用|对准|对着)){0,2}'


def clean(text):
    s=unicodedata.normalize('NFKC',text).lower()
    return re.sub(r'\s+','',s).strip('，,。;；!！')


def identify(value, actors):
    """Use complete known names, never silently resolve '他' in a multi-actor shot."""
    names=sorted(enumerate(actors),key=lambda row:-len(row[1]['name']))
    hits=[(i,clean(a['name'])) for i,a in names if clean(a['name']) and clean(a['name']) in value]
    used=[]
    for who,name in hits:
        if name in value:
            value=value.replace(name,'@')
            used.append(who)
    if used:
        value_name=clean(actors[used[0]]['name'])
        require(sum(clean(a['name'])==value_name for a in actors)==1,"演员重名，请在调机面板中选择目标")
    require(len(set(used))<=1,"一条批注请只指定一名构图人物")
    return value,(used[0] if used else (0 if len(actors)==1 else -1))


def spoken_numbers(txt):
    # Handle common spoken measurements after names are masked. Leave shot names and fractions intact.
    digits={c:str(i) for i,c in enumerate('零一二三四五六七八九')}
    digits['两']='2'
    def integer(m):
        word=m[0]
        if '十' in word:
            hi,lo=word.split('十')
            return digits.get(hi,'1')+digits.get(lo,'0')
        return digits.get(word,word)
    txt=re.sub(r'(?<![\d零一二三四五六七八九十两])([一两二三四五六七八九]?十[一二三四五六七八九]?|[一两二三四五六七八九])(?=厘米|公分|毫米|米|度|cm|mm|m)',integer,txt)
    txt=re.sub(r'(?<![.\d])(\d+)米半',r'\1.5米',txt)
    return re.sub(r'(?<![.\d])半米','0.5米',txt)


def parse_part(txt,actors):
    txt,who=identify(txt,actors)
    txt=spoken_numbers(txt)
    requested=txt
    txt=re.sub('^'+MILD,'',txt)
    txt=re.sub(r'(?:一下|就好|即可|吧|一点儿)$','',txt)
    name=r'(?:@|这个人|人物|角色|主角|他|她)'
    prefix=SUBJECT+MILD
    # A direct request with a named actor and a single framing instruction.
    request=re.fullmatch(r'(?:(?:可以|能|能不能|能否|可否)(?:请)?让|请让|让)@(?:待在|保持在|放在|位于)画面(?:的)?(左边|左侧|右边|右侧|中央|正中间|正中央)(?:吗|么)?[?]?',requested)
    if request:
        require(who>=0,'请在构图指令中指明演员姓名')
        return Op('compose',1/3 if '左' in request[1] else 2/3 if '右' in request[1] else .5,who)
    m=re.fullmatch(prefix+r'(?:高度|机位高度|机高)?'+r'(?:设置为|设为|改为|改成|改到|调到|调至|降到|升到|高度为|到)('+NUM+r')(米|厘米|公分|cm|m)',txt)
    if m:
        z=float(m[1])*(.01 if m[2] in ('厘米','公分','cm') else 1)
        require(.05<=z<=100,"机位高度应在 0.05 至 100 米")
        return Op('altitude',z)
    m=re.fullmatch(prefix+r'(升高|上升|抬高|抬升|往上抬|提高|向上移动|上移|调高|抬|高|降低|下降|下移|调低|压低|压下|低|上调|上抬|上挪|上升高|下调|下压|下挪|往上挪|往下挪|往上调|往下调|拉近|推近|推进|推前|向前移动|往前推|前移|向前|往前|后移|拉远|拉开|往后拉|后退|退后|远离|靠近|左移|右移|左平移|右平移|左移动|右移动|向左移|向右移|横移向左|横移向右)'+AMOUNT,txt)
    if m:
        verb=m[1]
        v=float(m[2])*(.01 if m[3] in ('厘米','公分','cm') else 1) if m[2] else .2
        require(0<v<=10,"单次移动量须大于零且不超过 10 米")
        if re.search('低|下|左|后|拉开|拉远|远离',verb):v=-v
        if '左' in verb or '右' in verb:return Op('truck',v)
        return Op('dolly' if re.search('推|拉|前|后|靠近|远离',verb) else 'height',v)
    m=re.fullmatch(prefix+r'(?:焦距|焦段|镜头|使用)?'+MILD+VERB+r'('+NUM+r')(?:mm|毫米)(?:镜头|焦段|焦距)?',txt)
    if m:
        v=float(m[1])
        require(10<=v<=200,"焦距支持 10 到 200 mm")
        return Op('lens',v)
    m=re.fullmatch(prefix+r'(?:横滚|横滚角|倾斜|荷兰角)'+VERB+r'([+-]?'+NUM+r')(?:°|度)?',txt)
    if m:
        require(abs(float(m[1]))<=90,"单次横滚限制在 ±90°")
        return Op('roll',float(m[1]))
    m=re.fullmatch(prefix+r'(?:(?:低|高)(?:机位|角度))?(仰拍|仰视|俯拍|俯视|上仰|下俯|上摇|下摇|左摇|右摇)(?:一点|些|('+NUM+r')(?:°|度)?)?(?:镜头|角度)?',txt)
    if m:
        v=float(m[2] or 8)
        require(0<v<=70,'角度请控制在 0 至 70 度')
        if re.search('俯|下|左',m[1]):v=-v
        return Op('pan' if re.search('左|右',m[1]) else 'tilt',v)
    m=re.fullmatch(prefix+r'(?:从双人(?:中景|画面|镜头)?|从中景)?'+MILD+
                   r'(?:(?:推到|推进到|推近到|推向|推至|推进至|推近|推进|推成|切至|给|拍|对准|拉近到|拉到|变成|改成|对着|改为|取|聚焦|聚焦到|带到|给到|来个|来一个)){0,3}'+
                   r'(?:'+name+r')?(?:的)?(?:脸部|面部|脸上|脸|头部|上半身)?(?:一个|的|来个|来一个|的一个)?(大特写|特写|近景|中近景|半身|中景)(?:镜头|画面)?(?:并停稳|停稳|保持到结尾)?',txt)
    if m:
        require(who>=0,"请写出要拍的人名")
        require('切至' not in txt,"切换机位与连续推镜含义不同，请写明推到或保持特写")
        return Op('push' if re.search('推|拉近|拉到|带到',txt) else 'size',
                  {'大特写':.86,'特写':.755,'近景':.48,'中近景':.34,'半身':.275,'中景':.21}[m[1]],who)
    m=re.fullmatch(prefix+r'(?:(跟随|始终跟随|跟拍|锁定|持续跟随|保持|追踪|全程跟随))?(?:'+name+r')?(?:的)?'+MILD+VERB+
                   r'(?:画面|构图|屏幕)?(?:的)?(居中|正中|正中央|中间|中央|中心|左侧|右侧|左边|右边|左三分|右三分|左侧三分之?一?|右侧三分之?一?|左三分之一|右三分之一)(?:位置|处|线|上|线上|构图)?',txt)
    if m:
        require(who>=0,"请在构图指令中指明演员姓名")
        x=1/3 if '左' in m[2] else 2/3 if '右' in m[2] else .5
        return Op('track' if m[1] else 'compose',x,who)
    if re.fullmatch(prefix+r'(?:跟随|追踪|跟拍|锁定|持续跟随|全程跟随)'+name+r'(?:的脸|面部|脸部)?',txt):
        require(who>=0,"请写明跟随谁")
        return Op('track',.5,who)
    m=re.fullmatch(r'(?:让)?'+name+r'(?:再|稍微|稍|略)?(?:往|向|在)?(?:画面|构图|屏幕)?(?:的)?(左|右)(?:边|侧|方)?(?:偏|靠|挪|移动|移|放)?(?:一?点点?|一些|些|少许|一点儿)',txt)
    if m:
        require(who>=0,"请写明构图人物")
        return Op('shift',.08 if m[1]=='右' else -.08,who)
    m=re.fullmatch(prefix+r'(?:视野|画面|构图|景别|镜头)?(?:再|稍微|稍|略)?(收紧|紧|放宽|松|拉宽|放大|缩小)(?:一点|一些|些|点)?',txt)
    if m:return Op('zoom',1.15 if m[1] in ('收紧','紧','放大') else .87)
    if re.fullmatch(r'(?:在|把)?(?:片尾|最后|结尾|末尾|结束|后半段|收尾)(?:时|处)?(?:逐渐|慢慢|要|平滑)?(?:停住|停稳|停下|停止|定住|刹住|稳住|定格|停一下)',txt):
        return Op('hold',.2)
    if re.fullmatch(prefix+r'(?:环绕|运镜|镜头|推进|移动|节奏)?(?:的)?(?:速度|节奏)?(?:再|稍微)?(?:加快|加速|快)(?:一些|一点|点|些)?',txt):
        return Op('faster',.78)
    if re.fullmatch(prefix+r'(?:固定|固定机位|保持静止|不动|不要动|定镜头|固定镜头|锁定机位)',txt):
        return Op('static')
    m=re.fullmatch(prefix+r'(?:围绕|绕着|环绕|绕)'+name+r'(?:顺时针|逆时针)?(?:(?:转|环绕|绕)?(一圈|半圈|四分之一圈|'+NUM+r'度))',txt)
    if m:
        require(who>=0,"请写明环绕对象")
        v={'一圈':360,'半圈':180,'四分之一圈':90}.get(m[1])
        v=v if v else float(m[1][:-1])
        require(0<v<=360,"支持不超过一圈的环绕")
        return Op('orbit',-v if '顺时针' in txt and '逆' not in txt else v,who)
    raise ValueError('请说明机位、人物或移动量，或交给聊天中的 Agent 细化')


def parse(take,note,index):
    text=clean(note['text'])
    require(0<len(text)<=240,"请将这条批注拆成简短的调机指令")
    shot=take.shots[note['shot']]
    here=note['frame']-shot['start']
    scope='all'
    m=re.match(r'^(?:(?:只|仅|就)?(?:在|改|调|对)?)?(本帧|此帧|这一帧|当前帧|这个点|这里|此处|整镜|整个镜头|全镜|全程|从这里开始|从此帧开始|从当前帧开始)[,，:、]?',text)
    if m:
        scope='from' if m[1].startswith('从') else 'all' if m[1] in ('整镜','整个镜头','全镜','全程') else 'frame'
        text=text[m.end():]
    actors=take.scene()['actors']
    # A clearly requested wider field of view is independent of actor identity.
    if re.fullmatch(r'(?:这(?:一)?镜(?:头)?|这个)?(?:画面|构图|取景)?(?:有点挤|太挤了?|太紧了?)?[,，]?(?:我)?(?:想|希望|请|想要|需要)?(?:看到|看见|拍到|带到|露出)(?:更多|多一点|更多的)(?:周围|四周|周边|身后)?(?:的)?(?:环境|场景|空间|背景)',text):
        text='画面放宽一点'
    parts=[x.strip() for x in re.split(r'[,;，。；、!！]|并且|同时|然后',text) if x.strip()]
    require(0<len(parts)<=6,"一条批注请写 1 至 6 个调机动作")
    ops=[parse_part(p,actors) for p in parts]
    if [o.kind for o in ops]==['faster','hold']:ops=[Op('faster',.76)]
    elif len(ops)==2 and ops[-1].kind=='hold' and ops[0].kind in ('push','orbit'):
        ops=ops[:1]
    require(len(set(o.resource() for o in ops))==len(ops),"同一条批注有重复或冲突的参数，请合并成一个目标")
    require(not any(o.resource()=='path' for o in ops) or len(ops)==1,"运镜与其他修改请分成两条批注")
    require(scope!='frame' or all(o.resource()!='path' and o.kind!='track' for o in ops),"连续运镜请选择整镜或从这里开始")
    return Plan(index,note['shot'],here,scope,ops)


def shot_from(ctrl,up):
    out={'id':'preview'}
    apply_control(out,ctrl)
    if up is not None:out['camera_up']=up
    return out


def key_at(ctrl,up,f,n):
    return dict(frame=f,**camera_values(sample(shot_from(ctrl,up),f,n)))


def path(keys,curve='smooth'):
    return {'keys':keys,'interpolation':curve,'explicit':len(keys)>2}


def anchor(take,who,f,height=None):
    h=height if height is not None else take.scene()['actors'][who]['height']*.85
    return add(actor_pos(take,who,f),[0,0,h])


def head(take,who):
    actor=take.timeline['actors'][who]
    geometry=read(take.root/'actor-geometry.json')[actor['id']]
    part=next((p for p in geometry.get('parts',[]) if p.get('id')=='head'),None)
    require(part and 'location' in part and 'dimensions' in part,
            "该模型没有可验证的头部参考，请手动选择构图")
    z=part['location'][2]
    h=part['dimensions'][2]
    require(z>0 and h>0,'缺少有效的头部尺寸')
    return z,h


def closeup(take,shot,ctrl,op,start):
    """Straight-line dolly with a tapered stop. The actor motion remains on the source timeline."""
    n=shot['end']-shot['start']
    up=shot['up']
    z,h=head(take,op.who)
    moving=op.kind=='push'
    remain=n-start
    require(not moving or remain>=5,'推进剩余帧数不足，请将批注往前移')
    first=key_at(ctrl,up,start,n)
    p=first['position']
    point=anchor(take,op.who,shot['start']+start,z)
    offset=sub(p,point)
    flat=hypot(*offset[:2])
    require(flat>.12 and not up,"正上方或特殊朝向不适合自动推脸，请先改成平视角度")
    w,height=take.timeline['width'],take.timeline['height']
    size=op.value
    fl=max(40,min(68,max(first['lens'],45)))
    goal=fl*max(w,height)*h/(36*height*size)
    if moving and goal>=flat*.92:
        fl=max(22,flat*.76*36*height*size/(max(w,height)*h))
        goal=fl*max(w,height)*h/(36*height*size)
        require(goal<flat and fl<=110,"当前已是近距离机位，可用“特写”调整整镜")
    if moving:
        where=projection(take,first,up,shot['start']+start,point)
        require(0<=where[0]<=1 and 0<=where[1]<=1,"人物起幅在画外，先用人物构图定位")
    forward=unit([-offset[0],-offset[1],0])
    right=cross_vertical(forward)
    mat=take.track['frames'][shot['start']+start]['actors'][op.who]
    facing=[mat[2],-mat[10],mat[6]]
    # Local front is -Y in the asset, i.e. +Z after Y-up conversion.
    lead=dot(facing,right)
    x=.552 if lead<-.15 else .448 if lead>.15 else .5
    y=.48 if size>=.6 else .345 if size>=.4 else .30
    target_offset=[offset[0]*goal/flat,offset[1]*goal/flat,.015]
    # Preserve the exact motion before an interior cue, including smooth curves.
    keys=[key_at(ctrl,up,k,n) for k in range(start)]
    if start:require(moving,"整镜景别请省略时间范围，或改成从这里开始推近")
    moving_actor=any(dist(actor_pos(take,op.who,shot['start']+start),actor_pos(take,op.who,t))>.0001
                     for t in range(shot['start']+start,shot['end']))
    # A moving target needs a key per sample to keep its projected height.
    if moving_actor:indices=range(start,n)
    elif moving:indices=sorted({start+round((remain-1)*v) for v in (0,.067,.145,.235,.325,.415,.495,.55,.62,.70,.80,1)})
    else:indices=sorted({start,n-1})
    for k in indices:
        if moving and k==start:
            keys.append(first)
            continue
        t=(k-start)/max(1,remain-1)
        u=min(1,t/.655)
        q=(1-(1-u)**2.48*(1+1.45*u)) if moving else 1
        q=.984*q+.016*(1-(1-min(1,t/.80))**1.35) if moving else q
        point=anchor(take,op.who,shot['start']+k,z)
        cam={'frame':k,'position':add(point,add(scale(offset,1-q),scale(target_offset,q))),
             'lens':first['lens']+(fl-first['lens'])*q,'roll_degrees':first['roll_degrees']}
        xy=(x,y)
        if moving:
            mix=1-(1-u)**2*(1+1.30*u)
            xy=add(scale(where,1-mix),scale((x,y),mix))
        aim(take,cam,up,shot['start']+k,point,*xy)
        keys.append(cam)
    result=path(keys)
    final=shot_from(result,up)
    for k in range(start,n):
        cam=sample(final,k,n)
        point=anchor(take,op.who,shot['start']+k,z)
        top=projection(take,cam,up,shot['start']+k,add(point,[0,0,h/2]))
        bottom=projection(take,cam,up,shot['start']+k,sub(point,[0,0,h/2]))
        require(.008<=top[1] and bottom[1]<=.995 and .04<top[0]<.96,"当前路径可能裁掉头部，请检查人物是否入画")
    return result


def cross_vertical(d):
    return unit([d[1],-d[0],0])


def retime(take,shot,ctrl,start,ratio):
    """Advance along the original path, never advance actors to match the camera."""
    up=shot['up']
    n=shot['end']-shot['start']
    source=shot_from(ctrl,up)
    span=n-start-1
    initial=shot['start']+start
    original=[sample(source,k,n) for k in range(n)]
    # A fixed camera cannot be accelerated by adding redundant keyframes.
    require(any(dist(values(c),values(original[start]))>1e-6 for c in original[start+1:]),
            '所选范围内机位没有运动，无法加快或提前停稳')
    # Preserve the visible parts of moving subjects at their original timecodes.
    # Test the whole move with one time curve so that the camera cannot jerk
    # from a safe position to an unsafe one or jump off the existing rail.
    watch=[[] for _ in range(n)]
    for who,actor in enumerate(take.scene()['actors']):
        pos=actor_pos(take,who,initial)
        if not any(dist(pos,actor_pos(take,who,f))>.001 for f in range(initial+1,shot['end'])):
            continue
        for k in range(start+1,n-1):
            f=shot['start']+k
            for fraction in (.5,.96,.04):
                point=anchor(take,who,f,actor['height']*fraction)
                try:x,y=projection(take,original[k],up,f,point)
                except ValueError:continue
                if 0<=x<=1 and 0<=y<=1:watch[k].append((point,x,y))

    def protected(k,cam):
        for point,x,y in watch[k]:
            try:a,b=projection(take,cam,up,shot['start']+k,point)
            except ValueError:return False
            if not (min(.025,x)<=a<=max(.975,x) and min(.025,y)<=b<=max(.975,y)
                    and abs(a-x)<=.16 and abs(b-y)<=.16):
                return False
        return True

    def advance(k,limit):
        if k<=start or k==n-1:return k
        t=k-start
        if limit is None:
            u=min(1,t/(span*ratio))
            if u>.8:
                x=(u-.8)*5
                u=.8+.2*(x+x*x-x**3)
            return start+min(1,u)*span
        # Bound the time lead on a tracking shot. Match speed smoothly in
        # the middle, then brake to zero and hold the real final camera pose.
        lead=limit*tanh((1/ratio-1)*t/limit)
        gap=span-t-lead
        width=limit*.40
        if gap>=width:return k+lead
        return n-1-max(0,gap+width)**2/(4*width)

    limit=None
    while True:
        keys=[]
        for k in range(n):
            t=advance(k,limit)
            cam=original[k] if t==k else sample(source,t,n)
            if t!=k and not protected(k,cam):break
            keys.append(dict(frame=k,**camera_values(cam)))
        else:
            return path(keys,'linear')
        if limit is not None and limit<=2.1:break
        limit=max(2.1,(limit or span*(1-ratio))*.70)
        if span*(1/ratio-1)<=2.1:break
    raise ValueError('加速会使运动人物出画，请保留原节奏或手动调整跟拍距离')


def alter_path(take,shot,ctrl,op,start,here):
    if op.kind in ('push','size'):
        return closeup(take,shot,ctrl,op,start)
    n=shot['end']-shot['start']
    up=shot['up']
    require(n-start>=3,"剩余镜头不足以重排路径")
    if op.kind in ('faster','hold'):
        return retime(take,shot,ctrl,start,op.value if op.kind=='faster' else 1-op.value)
    first=key_at(ctrl,up,start,n)
    keys=[]
    for k in range(n):
        t=max(0,(k-start)/(n-1-start))
        if k<start:
            v=key_at(ctrl,up,k,n)
        elif op.kind=='static':
            v=key_at(ctrl,up,here if not start else start,n)
        elif op.kind=='glide':
            ray=unit(sub(first['target'],first['position']))
            require(dist(first['target'],first['position'])>op.value+.18,'推进会越过目标，请缩小幅度')
            v={**first,'position':add(first['position'],scale(ray,op.value*t*t*(3-2*t)))}
        elif op.kind=='orbit':
            require(not up,'特殊朝向请用手绘路径调整')
            if op.who<0:
                # A group orbit retains the compositional centre. For an in-shot
                # start, join the existing key exactly instead of jumping sideways.
                pivot=focus=first['target']
                a=radians(op.value)*(t*t*(3-2*t)-(0 if start else .5))
            else:
                pivot=anchor(take,op.who,shot['start']+start)
                focus=anchor(take,op.who,shot['start']+k)
                a=radians(op.value)*min(1,t/.90)
            x,y,z=sub(first['position'],pivot)
            require(hypot(x,y)>.45,'环绕半径太小')
            v={**first,'position':add(focus,[x*cos(a)-y*sin(a),x*sin(a)+y*cos(a),z]),'target':focus}
        else:raise ValueError('不支持此运镜')
        keys.append({**v,'frame':k})
    return path(keys,'linear')


def apply_op(take,plan,ctrl,op):
    shot=take.shots[plan.shot]
    n=shot['end']-shot['start']
    up=shot['up']
    start=plan.frame if plan.scope=='from' else 0
    if op.resource()=='path':
        return alter_path(take,shot,ctrl,op,start,plan.frame)
    updated=copy.deepcopy(ctrl)
    if plan.scope=='frame':
        key=next((k for k in updated['keys'] if k['frame']==plan.frame),None)
        if key is None:
            key=key_at(ctrl,up,plan.frame,n)
            updated['keys'].append(key)
            updated['keys'].sort(key=lambda x:x['frame'])
            updated['explicit']=True
        keys=[key]
    elif op.kind=='track' or start>0:
        updated=path([key_at(ctrl,up,f,n) for f in range(n)],'linear')
        keys=updated['keys'][start:]
    else:keys=updated['keys']
    for key in keys:
        f=shot['start']+key['frame']
        value=op.value
        # Gradually blend into a requested change after an interior timecode.
        if start:
            before=copy.deepcopy(key)
        if op.kind=='height':key['position'][2]+=value
        elif op.kind=='altitude':key['position'][2]=value
        elif op.kind=='lens':key['lens']=value
        elif op.kind=='zoom':key['lens']*=value
        elif op.kind=='roll':key['roll_degrees']=value
        elif op.kind in ('compose','shift','track'):
            focus=anchor(take,op.who,f)
            if op.kind=='shift':
                x,y=projection(take,key,up,f,focus)
                x+=value
                require(.06<x<.94 and .06<y<.94,'横向调整会让主体出画，请改用左三分或右三分')
            else:x,y=value,.405
            aim(take,key,up,f,focus,x,y)
        else:
            right,vertical,ray=basis(key,up,take.track['frames'][f]['camera'])
            length=dist(key['position'],key['target'])
            if op.kind=='dolly':
                require(length-value>.18,"推近后会越过目标，请减小距离")
                key['position']=add(key['position'],scale(ray,value))
            elif op.kind=='truck':
                for field in ('position','target'):key[field]=add(key[field],scale(right,value))
            elif op.kind=='tilt':
                direction=unit([ray[0],ray[1],0])
                direction[2]=tan(radians(value))
                key['target']=add(key['position'],scale(unit(direction),length))
            elif op.kind=='pan':
                direction=unit(add(ray,scale(right,tan(radians(value)))))
                key['target']=add(key['position'],scale(direction,length))
            else:raise ValueError('无法执行该相机动作')
        if start:
            span=min(n-1-start,max(4,round(take.timeline['fps']*.50)))
            require(span>=2,"结尾剩余帧数不足，请提前设置起点")
            u=min(1,(key['frame']-start)/span)
            u=u*u*(3-2*u)
            for field in ('position','target'):
                key[field]=add(scale(before[field],1-u),scale(key[field],u))
            for field in ('lens','roll_degrees'):
                key[field]=before[field]*(1-u)+key[field]*u
        require(.04<=key['position'][2] or op.kind not in ('height','altitude'),"机位低于地面")
    validate_control(updated,n)
    return updated


def describe(op,actors):
    v=op.value
    who=actors[op.who]['name'] if op.who>=0 else ''
    if op.kind in ('push','size'):
        return ('推到' if op.kind=='push' else '保持')+who+{.86:'大特写',.755:'特写',.48:'近景',.34:'中近景',.275:'半身',.21:'中景'}[v]
    if op.kind in ('track','compose'):
        return ('跟随' if op.kind=='track' else '')+who+('居中' if v==.5 else '左三分' if v<.5 else '右三分')
    if op.kind=='orbit':
        return '环绕'+(who or '构图中心')+('逆时针' if v>0 else '顺时针')+f' {abs(v):g}°'
    if op.kind=='glide':return ('平滑推进' if v>0 else '平滑拉远')+f' {abs(v):g} m'
    return {'height':f'机位 {v*100:+g} cm','altitude':f'机高 {v:g} m','truck':f'横移 {v*100:+g} cm',
            'dolly':f'推拉 {v*100:+g} cm','lens':f'焦距 {v:g} mm','zoom':f'焦距 × {v:g}',
            'tilt':f'俯仰 {v:g}°','pan':f'横摇 {v:+g}°','roll':f'横滚 {v:g}°',
            'shift':who+('向左' if v<0 else '向右')+' 8%','static':'固定机位','hold':'结尾停稳',
            'faster':'加快运镜并停稳'}[op.kind]


def overlaps(a,b):
    if a.shot!=b.shot:return False
    if a.scope==b.scope=='frame' and a.frame!=b.frame:return False
    if a.scope=='frame' and b.scope=='from' and a.frame<b.frame:return False
    if b.scope=='frame' and a.scope=='from' and b.frame<a.frame:return False
    one={o.resource() for o in a.ops}
    two={o.resource() for o in b.ops}
    return bool(one&two or 'path' in one or 'path' in two)


def validate_adjustment(take,edits):
    spec=take.revised(edits)
    hints=motion_report(take,spec,edits['shots'])
    if hints:
        h=hints[0]
        raise ValueError(f"{take.shots[h['shot']]['id']} 第 {h['frame']} 帧{h['issue']}，请减小调整量")
    return spec


def plan_batch(take,draft,options,progress):
    """Plan first, then validate the combined proposal. Never mark success before a verified trial."""
    edits=copy.deepcopy(draft['edits'])
    notes=edits['notes']
    pending=[i for i,n in enumerate(notes) if n.get('status','pending')=='pending']
    require(pending,"没有待处理的批注")
    actors=take.scene()['actors']
    mode=getattr(options,'agent','auto')
    progress(f"整理 {len(pending)} 条待处理批注")
    plans=[]
    reasons={}
    for idx in pending:
        note=notes[idx]
        if 'id' not in note:note['id']=secrets.token_hex(8)
        note.update(status='pending')
        note.pop('result',None)
        try:plans.append(parse(take,note,idx))
        except (ValueError,ArithmeticError) as exc:
            reasons[idx]=str(exc)
    ai=0
    detail=''
    elapsed=0
    if mode=='gpt':
        from director_gpt import design
        plans,reasons,elapsed=design(take,edits,pending,plans,actors,progress)
    elif reasons and mode!='rules':
        from director_language import language_plans
        try:
            alternatives,detail=language_plans(take,notes,reasons,options,progress)
            for idx,phrase in alternatives.items():
                if idx not in reasons:continue
                try:
                    choice=parse(take,{**notes[idx],'text':phrase},idx)
                    choice.origin='本机模型'
                    plans.append(choice)
                    reasons.pop(idx)
                    ai+=1
                except ValueError:pass
        except (OSError,ValueError,RuntimeError,TypeError,KeyError,AttributeError) as exc:
            detail='本机模型暂不可用，未识别的批注已保留。'+str(exc)[:140]
    plans.sort(key=lambda p:p.index)
    duplicates={}
    conflicts=set()
    work=[]
    for p in plans:
        same=next((a for a in work if overlaps(a,p) and a.scope==p.scope and a.ops==p.ops
                   and (a.frame==p.frame or a.scope=='all' and p.ops[0].kind!='static')),None)
        if same is not None:
            duplicates[p.index]=same.index
        else:
            for a in work:
                if overlaps(a,p):
                    conflicts.update((a.index,p.index))
            work.append(p)
    for idx in conflicts:reasons[idx]='本镜有冲突修改，请合并为一条目标或指定不同的帧'
    work=[p for p in work if p.index not in conflicts]
    # Each request is atomic. Leave a failing note pending without discarding safe changes elsewhere.
    success={}
    shots=edits['shots']
    original=copy.deepcopy(shots)
    by_shot={}
    for p in work:by_shot.setdefault(p.shot,[]).append(p)
    for i,items in by_shot.items():
        ctrl=shots.get(str(i),take.shots[i]['control'])
        for p in items:
            try:
                proposed=copy.deepcopy(ctrl)
                for op in p.ops:proposed=apply_op(take,p,proposed,op)
                require(proposed!=ctrl,"当前机位已满足这条要求，请直接确认")
                validate_control(proposed,take.shots[i]['end']-take.shots[i]['start'])
                apply_label={'all':'整镜','frame':'本帧','from':'从此帧'}[p.scope]
                success[p.index]=p.origin+' · '+apply_label+' · '+'，'.join(describe(op,actors) for op in p.ops)
                ctrl=proposed
                shots[str(i)]=ctrl
            except (ValueError,ArithmeticError,IndexError,KeyError) as exc:
                reasons[p.index]=str(exc)[:180]
    edits=take.clean_edits(edits)
    shots=edits['shots']
    spec=None
    if success:
        progress(f"校对 {len(by_shot)} 个镜头的取景与安全距离")
        try:
            spec=validate_adjustment(take,edits)
        except ValueError:
            # Diagnose by shot only when the combined path check failed.
            for i,items in by_shot.items():
                k=str(i)
                if not any(p.index in success for p in items):continue
                try:
                    require(k in shots,"修改与原机位相同")
                    validate_adjustment(take,{'shots':{k:shots[k]},'notes':[]})
                except ValueError as exc:
                    for p in items:
                        if p.index in success:
                            reasons[p.index]=str(exc)[:180]
                            del success[p.index]
                    if k in original:shots[k]=original[k]
                    else:shots.pop(k,None)
            if success:spec=validate_adjustment(take,edits)
    for idx,src in duplicates.items():
        if src in success:success[idx]='重复意见已合并，参数仅调整一次'
        else:reasons[idx]=reasons.get(src,'重复意见，请先处理原条目')
    for i in pending:
        if i in success:notes[i].update(status='applied',result=success[i][:260])
        else:notes[i].update(status='pending',result=reasons.get(i,'请明确修改目标')[:260])
    applied=[i for i in pending if i in success]
    focus=notes[applied[0] if applied else pending[0]]['frame']
    one=next((p for p in plans if p.index in applied),None)
    who=next((op.who for op in one.ops if op.who>=0),-1) if one else -1
    return edits,spec,dict(applied=len(applied),pending=len(pending)-len(applied),merged=len(duplicates),
                           focus=focus,subject=who,model=ai,detail=detail,
                           processor='gpt' if mode=='gpt' else 'local',gptSeconds=elapsed)
