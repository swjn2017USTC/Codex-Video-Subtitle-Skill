"""Render the same timed events to ASS, dialogue SRT, and an embedded CJK subset."""
from film import Path,write,read,sha,jsonl,lines,ROOT,WORKSPACE
from cues import clock
from fontTools import subset
from fontTools.ttLib import TTFont
from PIL import ImageFont
from functools import lru_cache
from collections import Counter
import re,shutil,math,os,logging,subprocess,json,pysubs2
import imageio_ffmpeg
FF=imageio_ffmpeg.get_ffmpeg_exe()
FONT_DIR=WORKSPACE/'assets/fonts'
FONT=Path(os.getenv('FILM_FONT',str(FONT_DIR/'NotoSansCJKsc-Medium.otf')))
FACE=int(os.getenv('FILM_FACE','0'))
NAME='Film Subtitle SC'
TRACKS=['双语完整版','双语精简版','简体中文','俄语']
SRT=['双语','中文','俄语']
SERIF=Path(os.getenv('FILM_SCREEN_FONT',str(FONT_DIR/'NotoSerifCJKsc-SemiBold.otf')))
GOLOS=Path(os.getenv('FILM_ORIGINAL_FONT',str(FONT_DIR/'GolosText540.ttf')))
FACES={'Zh':(FONT,FACE,NAME,'FilmSC.otf'),'Ru':(GOLOS,0,'Film Golos','FilmGolos.ttf'),'Screen':(SERIF,0,'Film Song','FilmSong.otf')}
def license_file(style):
    prefix={'Zh':'FILM_FONT','Screen':'FILM_SCREEN_FONT','Ru':'FILM_ORIGINAL_FONT'}[style]
    if os.environ.get(prefix):
        path=os.environ.get(prefix+'_LICENSE')
        if not path or not Path(path).is_file():
            raise ValueError('更换字体后请同时指定对应许可文本 '+prefix+'_LICENSE')
        return Path(path)
    return ROOT/'assets/fonts'/('OFL-Golos.txt' if style=='Ru' else 'OFL-Noto.txt')
def fontkey():
    return [(n,i,sha(f),sha(license_file(st))) for st,(f,i,n,_) in FACES.items()]
def subset_font(d,chars,style='Zh'):
    fpath,index,family,filename=FACES[style]
    postname=family.replace(' ','')+'-Regular'

    dest=d/'fonts';dest.mkdir(exist_ok=True,parents=True)
    otf=dest/filename
    src=TTFont(fpath,fontNumber=index,recalcTimestamp=False)
    if src['OS/2'].fsType&0x102:raise ValueError('字体嵌入受限')
    required=set(chars.replace('\n',''))|set(' 0123456789…—*')
    missing=required-{chr(n) for n in src.getBestCmap()}
    if missing:raise ValueError('字库缺字 '+repr(missing))
    copyright=src['name'].getDebugName(0)
    opt=subset.Options()
    opt.name_IDs=['*'];opt.name_languages=['*']
    opt.layout_features=[];opt.drop_tables+=['BASE','vhea','vmtx','VORG','GSUB','GPOS','GDEF','DSIG']
    sub=subset.Subsetter(opt);sub.populate(text=''.join(sorted(required)));sub.subset(src)
    names={1:family,2:'Regular',3:postname+'-v2',4:family,6:postname,16:family,17:'Regular',18:family}
    src['OS/2'].usWeightClass=400
    table=src['name']
    table.names=[n for n in table.names if n.nameID not in names]
    for k,v in names.items():table.setName(v,k,3,1,1033)
    if 'CFF ' in src:
        cff=src['CFF '].cff
        cff.fontNames[0]=postname
        cff.topDictIndex[0].FamilyName=family
        cff.topDictIndex[0].FullName=family
    src.save(otf)
    assert required<={chr(n) for n in TTFont(otf).getBestCmap()}
    write(dest/(otf.stem+'-LICENSE.txt'),(copyright or '')+'\n'+license_file(style).read_text())
    return otf
def ass_time(ms):
    x=round(ms/10)
    return f'{x//360000}:{x//6000%60:02}:{x//100%60:02}.{x%100:02}'
def safe(s):
    assert s.strip() and not any(c in s for c in '\\{}\r\t'),s
    return s.strip().replace('\n',r'\N')
def header(w):
    above='&H0088DAFF'
    return f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: 1080
ScaledBorderAndShadow: yes
WrapStyle: 2
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Zh,{NAME},74,&H00DFF4FF,&H00FFFFFF,&H0815100D,&H92040100,0,0,0,0,100,100,0,0,1,3.5,1.6,2,45,45,50,1
Style: Ru,{FACES['Ru'][2]},48,&H00FFDEBF,&H00FFFFFF,&H0815100D,&H92040100,0,0,0,0,100,100,0,0,1,2.8,1.3,2,45,45,50,1
Style: Screen,{FACES['Screen'][2]},62,{above},&H00FFFFFF,&H0414161C,&H94000000,0,0,0,0,100,100,0,0,1,3,1.4,8,50,50,48,1
Style: Note,{NAME},51,&H00D7F1AE,&H00FFFFFF,&H00191716,&H70000000,0,0,0,0,100,100,0,0,1,2.8,1,8,50,50,46,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
@lru_cache(None)
def face(px,style):return ImageFont.truetype(str(FACES[style][0]),px,index=FACES[style][1])
def fit(text,nominal,bound,style='Zh'):
    # libass scales font size by the font ascent and descent.
    width=max(face(100,style).getlength(x) for x in text.splitlines())
    h=sum(face(100,style).getmetrics())
    chosen=min(nominal,math.floor(bound*h/max(width,1)))
    return chosen,round(width*chosen/h)
def compose(d,track,w):
    x=w//2
    kind=d['kind']
    layer=0
    if kind=='dialogue':
        txt=[]
        dims=[]
        if track!=3:
            fs,width=fit(d['zh'],75,w-132)
            dims.append([fs,width])
            txt.append(r'{\fs%d}'%fs+safe(d['zh']))
        if track!=2:
            fs,width=fit(d['ru'],47 if track!=3 else 54,w-132,'Ru')
            dims.append([fs,width])
            txt.append(r'{\rRu\fs%d}'%fs+safe(d['ru']))
        style='Ru' if track==3 else 'Zh'
        y=d.get('pos_y',1030)
        body=r'{\an2\pos(%d,%d)}'%(x,y)+r'\N'.join(txt)
        region='bottom'
        if track==3:body=r'{\an2\pos(%d,%d)\fs%d}'%(x,y,fs)+safe(d['ru'])
    else:
        if track==3 or (kind=='note' and track!=0):return
        style='Screen' if kind=='screen' else 'Note'
        region=d.get('pos','top')
        an,y={'top':(8,49),'mid':(5,538),'bottom':(2,1020)}[region]
        y=d.get('pos_y',y)
        border=w-130
        # An insert can sit beside the original writing, in the shot's free space.
        if 'pos_x' in d:
            x=d['pos_x']
            if kind!='screen' or type(x)!=int or d.get('side') or min(x,w-x)<100:
                raise ValueError(f"画面字位置无效 {d['id']}")
            border=2*min(x,w-x)-96
        size=63 if kind=='screen' else 51
        if d.get('side'):
            an,x,y,size,border=1,44,995,(56 if w>=2250 else 44),int(w*(.24 if w>=2250 else .2))-28
            region='side'
        fs,width=fit(d['zh'],size,border,'Screen' if kind=='screen' else 'Zh')
        if 'pos_x' in d and (width>border or fs<34):
            raise ValueError(f"画面字空间不足 {d['id']}")
        body=r'{\an%d\pos(%d,%d)\fs%d}'%(an,x,y,fs)+safe(d['zh'])
        dims=[[fs,width]]*len(d['zh'].splitlines())
        layer=1
    line=f"Dialogue: {layer},{ass_time(d['start'])},{ass_time(d['end'])},{style},{d['id']},0,0,0,,{body}\n"
    return line,region,dims
def render(events,folder,manifest):
    folder.mkdir(exist_ok=True,parents=True)
    w=round(1080*manifest['video']['width']/manifest['video']['height'])
    languages=manifest['language']
    tracks=[*TRACKS[:3],{'ru':'俄语','en':'英语','fr':'法语','de':'德语','ja':'日语'}.get(languages,'原文')]
    events=sorted(events,key=lambda d:(d['start'],d['id']))
    if len({e['id'] for e in events})!=len(events):raise ValueError('duplicate id')
    for e in events:
        assert 0<=e['start']<e['end']<=manifest['video']['ms'] and ass_time(e['start'])!=ass_time(e['end']),e
    chars=''.join(d['zh']+(d['ru'] if d['kind']=='dialogue' else '') for d in events)
    font=[subset_font(folder,''.join(d[field] for d in events if d['kind'] in kinds),sty)
          for sty,field,kinds in [('Zh','zh',('dialogue','note')),('Ru','ru',('dialogue',)),('Screen','zh',('screen',))]]
    layouts=[];result=[]
    for tr,label in enumerate(tracks):
        ass=folder/(label+'.ass')
        content=header(w);last={};entries=0
        for d in events:
            data=compose(d,tr,w)
            if data is None:continue
            entry,band,sizes=data
            if round(d['start']/10)<last.get(band,0):raise ValueError(f"字幕冲突 {d['id']} {band} {last[band]} {d['start']}")
            last[band]=round(d['end']/10)
            entries+=1
            content+=entry
            if tr==0:layouts.append(dict(id=d['id'],region=band,sizes=sizes))
        write(ass,content)
        loaded=pysubs2.load(str(ass),encoding='utf-8')
        assert len(loaded)==entries and all(e.end>e.start and e.plaintext.strip() for e in loaded)
        result.append(ass)
    ds=[x for x in events if x['kind']=='dialogue']
    for label,keys in zip(['双语','中文',tracks[3]],[['zh','ru'],['zh'],['ru']]):
        srt=folder/(label+'.srt')
        data=''
        for i,d in enumerate(ds,1):
            ts=[clock(d[k]).replace('.',',') for k in ('start','end')]
            data+=f"{i}\n{ts[0]} --> {ts[1]}\n"+'\n'.join(d[k] for k in keys)+'\n\n'
        write(srt,data)
        if ds:
            items=pysubs2.load(str(srt),encoding='utf-8')
            assert len(items)==len(ds) and all(a.start==b['start'] and a.end==b['end'] for a,b in zip(items,ds))
    jsonl(folder.parent/'layout.jsonl',layouts)
    return result,font
def muxcmd(m,v,a,subs,font,out):
    args=['ffmpeg','-hide_banner','-loglevel','error','-y','-i',str(v),'-i',str(a)]
    for sub in subs:args+=['-i',str(sub)]
    args+=['-map','0:'+str(m['video']['index']),'-map','1:'+str(m['audio']['index'])]
    for i in range(len(subs)):args+=['-map',str(i+2)+':s:0']
    lang={'ru':'rus','en':'eng','ja':'jpn','de':'deu','fr':'fra'}.get(m['language'],m['language'])
    args+=['-map_metadata','-1','-c','copy','-metadata:s:a:0','language='+lang,'-metadata','title='+m['title']]
    for i,sub in enumerate(subs):
        args+=['-metadata:s:s:'+str(i),'title='+sub.stem,'-metadata:s:s:'+str(i),'language='+(lang if i==3 else 'chi'),'-disposition:s:'+str(i),'default' if i==0 else '0']
    for i,f in enumerate(font):
        args+=['-attach',str(f),'-metadata:s:t:'+str(i),'mimetype=font/'+f.suffix[1:],'-metadata:s:t:'+str(i),'filename='+f.name]
    return args+[str(out)]
def burncmd(m,v,a,out,crf=18,preset='veryfast'):
    # Run in the release directory so libass paths contain no user/title characters.
    return [FF,'-hide_banner','-loglevel','info','-nostdin','-y','-i',str(v),'-i',str(a),'-map','0:'+str(m['video']['index']),'-map','1:'+str(m['audio']['index']),'-map_metadata','-1','-vf','ass=filename=subtitles/双语完整版.ass:fontsdir=subtitles/fonts','-c:v','libx264','-crf',str(crf),'-preset',preset,'-pix_fmt','yuv420p','-c:a','copy' if m['audio']['codec_name']=='aac' else 'aac','-movflags','+faststart','-metadata','title='+m['title'],str(out)]
