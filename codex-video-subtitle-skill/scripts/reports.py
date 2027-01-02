"""Build portable transcripts, notes, unresolved readings and audit trail for a version."""
from fractions import Fraction
from film import *
from assemble import optional
from cues import clock
from collections import Counter
import csv,io,platform,importlib.metadata
from render import FF,fontkey
from models import pins
def table(f,header,rows):
    stream=io.StringIO(newline='')
    w=csv.writer(stream,delimiter=',' if f.suffix=='.csv' else '\t',lineterminator='\n')
    w.writerow(header)
    for row in rows:
        w.writerow([("'"+v if isinstance(v,str) and v.startswith(('=','+','-','@')) else v) for v in row])
    write(f,'\ufeff'+stream.getvalue())
def clean(x):return str(x or '—').replace('|','／').replace('\n',' ／ ')
def doubts(p,dest,events,m):
    w=p/'work';r=w/'asr'
    other=read(r/'profile.json')['other'] if (r/'profile.json').exists() else 'w'
    pairs=[{d['id']:d['text'] for d in lines(r/(x+'-evidence.jsonl'))} for x in ('alt',other)]
    issues=[]
    def add(d,kind,why,ev):
        i=d['id']
        text=[d.get('asr',''),*(a.get(i,'') for a in pairs)]
        issues.append((d['start'],d['end'],i,kind,d.get('ru',''),d.get('zh',''),why,*text,ev))
    for d in events:
        if d['doubt']:add(d,'画面' if d['kind']=='screen' else '对白',d['doubt'],d['evidence'])
    seen={d['id'] for d in events}
    reviews={d['id']:d for d in lines(w/'reviews.jsonl')}
    for d in lines(w/'cues.jsonl'):
        if d['id'] not in seen:
            add(dict(d,asr=d['ru'],ru=''),'未采用',reviews[d['id']]['doubt'],d['refs'][0])
    for d in lines(w/'coverage.jsonl'):
        if not d['events']:add(d,'声音候选',d['reason'],'work/coverage.jsonl')
    for d in lines(w/'extra-review.jsonl'):
        if not d.get('target'):add(dict(d,asr=d['text']),'未上屏候选',d['reason'],','.join(d['words']))
    reviewed={d['id']:d for d in optional(dest/'research/recheck.jsonl')}
    for d in optional(p/'research/unreadable.jsonl'):
        row=reviewed.get(d['id'],{})
        partial=row.get('status')=='部分'
        refs='、'.join(dict.fromkeys(v['id'] for v in row.get('new',[])))
        why=d['reason']
        if refs:why+=' 关联字幕见 '+refs+'，有些取自同一物件的其他镜头。'
        add(d,'画面部分可辨' if partial else '画面未辨',why,d['evidence'])
    rows=sorted(issues)
    video=next(dest.glob('*.mp4')).name
    caption=Counter(r[3] for r in rows)
    show=caption['画面']+caption['对白']
    doc=[f"# 《{m['title']}》疑点清单",f"上屏存疑 {show} 处，其中对白 {caption['对白']} 处，画面 {caption['画面']} 处。另有 {len(rows)-show} 项未采用的读法、声音或画面线索。可能多次指向同一处，含配乐误报和重复识别，不宜按行数统计漏译。",
        "按时间排序。点时间可定位至本地 MP4 前约两秒，若阅读器不支持时间链接，可直接按时间码查找。附表 [CSV](疑点清单.csv) 分列保留原始识别和两次比对的局部候选，词级切点可能不同。",
        "证据路径从影片目录起算。D 为主切对白，U 为补入，V 为画面，A 为语音活动，X 为未就近对齐的词组。原始识别的模型字母后接窗口序号与从零计的词序号。","| 时间 | 编号 | 类别 | 采用原文及译文 | 依据和待核原因 |","|---|---|---|---|---|"]
    if any(d['kind']=='visual' for d in reviewed.values()):
        doc[1]=(f"对白仍有疑点 {caption['对白']} 处，上屏画面文字存疑 {caption['画面']} 处。另有 B 类线索 {caption['画面部分可辨']} 处部分可辨，"
                f"{caption['画面未辨']} 处仍未辨。详见[原声和画面逐项复核](research/recheck.md)。"
                "B 编号对应当时待查的物件或场景。一处可包含多项文字，读清的部分可能已译，只要还有内容未确认便继续保留。"
                "其余行列出声音识别和备选读法，同一时刻可能有多条记录。")
    doc[2]+=' 点击带链接的编号可打开[交互式复核索引](复核索引.html)，查看该处的听看记录与裁定。'
    for a,b,i,kind,ru,zh,why,base,alt,other,ev in rows:
        line=clean(ru)+'<br>'+clean(zh) if zh else '未上屏'+(' · '+clean(base) if base else '')
        if kind=='画面部分可辨':line='详见逐项复核'
        ref=f"[{i}](复核索引.html#{m.get('part',0)}-{i})" if i in reviewed else i
        doc.append(f'| [{clock(a)}](<{video}#t={max(0,a/1000-2):.2f}>) | {ref} | {kind} | {line} | {clean(why)}<br>{clean(ev)} |')
    write(dest/'疑点清单.md','\n\n'.join(doc[:4])+'\n\n'+'\n'.join(doc[4:])+'\n')
    table(dest/'疑点清单.csv','起点 终点 编号 类别 原文 中文 依据及疑因 主路或孤立候选 复切候选 对读候选 证据 片源路径 预看秒数'.split(),
          ([clock(a),clock(b),*tail,video,max(0,a/1000-2)] for a,b,*tail in rows))
    from viewer import index
    index(dest,m,events,rows)
    return dict(caption)
def copy_evidence(p,dest):
    e=dest/'evidence';e.mkdir(exist_ok=True)
    for key in ['events.jsonl','cues.jsonl','reviews.jsonl','coverage.jsonl','extra-review.jsonl','pcm.json','screen/decisions.jsonl','screen/audit.json','screen/vision.jsonl','asr/timeline.json','asr/retry.json','asr/profile.json','asr/alt-evidence.jsonl','asr/w-evidence.jsonl','asr/p-evidence.jsonl']:
        src=p/'work'/key
        if src.is_file():
            path=e/key;path.parent.mkdir(exist_ok=True)
            shutil.copyfile(src,path)
    for sub in ('draft','review','final','batches'):
        if (e/sub).is_symlink():raise ValueError('证据路径异常')
        for stale in (e/sub).glob('*'):
            if stale.suffix in ('.tsv','.json') and not (p/'work'/sub/stale.name).is_file():stale.unlink()
        for f in (p/'work'/sub).glob('*'):
            if f.suffix not in ('.tsv','.json'):continue
            (e/sub).mkdir(exist_ok=True)
            shutil.copyfile(f,e/sub/f.name)
    research=dest/'research';research.mkdir(exist_ok=True)
    # A resumed stage may still contain a previous unreadable list.
    if not (p/'research/unreadable.jsonl').is_file():
        jsonl(research/'unreadable.jsonl',[])
    for f in (p/'research').iterdir():
        if f.name in ('recheck.jsonl','recheck.md'):continue  # written by review_index.package
        if f.is_file() and f.suffix in ('.md','.json','.jsonl','.tsv','.csv'):
            if f.suffix=='.md':write(research/f.name,f.read_text().replace('](../../../research/context.md)','](context.md)').replace('](../work/','](../../../work/').replace('](../source/','](../../../source/'))
            else:shutil.copyfile(f,research/f.name)
    # Keep the exact manifest outside the shareable copy. It may contain private source paths.
    mf=read(p/'manifest.json')
    for k in ('audio','video'):mf[k].pop('origin',None)
    mf.pop('origin_url',None)
    write(e/'source.json',mf)
    return research
def notes(dest,research,m,events):
    ds=[e for e in events if e['kind']=='dialogue']
    lang={'ru':'俄文','en':'英文','fr':'法文','ja':'日文','de':'德文'}.get(m['language'],'原文')
    pair={'ru':'中俄','en':'中英','fr':'中法','ja':'中日','de':'中德'}.get(m['language'],'双语')
    write(dest/('校定'+lang+'.txt'),'\n'.join('['+clock(d['start'])+'] '+d['ru'] for d in ds)+'\n')
    table(dest/(pair+'对照.tsv'),'编号 起点 终点 类别 原文 中文 疑点 证据'.split(),([d['id'],clock(d['start']),clock(d['end']),{'dialogue':'对白','screen':'画面','note':'注释'}[d['kind']],d['ru'],d['zh'],d['doubt'],d['evidence']] for d in events))
    doc=[f"# 《{m['title']}》随片译注",re.sub(r'https?://[^\s]+',lambda x:'[片源页面]('+x[0]+')',m.get('source_note') or ''),"含剧情细节。下方暖白为中文，雾蓝为原声对白。金色宋体翻译画面上的文字，浅绿小字为译注。选择“双语精简版”会隐去译注。","## 上屏注释"]
    for d in events:
        if d['kind']=='note':doc.extend([f"**{clock(d['start'])}　{d['zh']}**",d['explanation']+'　参见 '+d['source']+'。'])
    doc+=['## 画面上的文字','| 时间 | 画面原文 | 中文 |','|---|---|---|']
    for d in events:
        if d['kind']=='screen':doc.append(f"| {clock(d['start'])} | {clean(d['ru'])} | {clean(d['zh'])} |")
    doc+=['','## 考证与复核','']
    doc.append('- [交互式复核索引](复核索引.html)')
    if (dest/'典故导览.html').is_file():doc.append('- [交互式典故导览](典故导览.html)')
    for file,label in [('recheck.md','原声与原画逐条复核'),('context.md','影片、人物关系与史料来源'),('glossary.tsv','人名和术语表'),('screen.md','画面原帧、辨读及抽检'),('editor.md','校订说明'),('acoustic.md','局部频谱复核的原始记录')]:
        if (research/file).exists():doc.append(f'- [{label}](research/{file})')
    write(dest/'随片译注.md','\n\n'.join(doc[:doc.index('## 画面上的文字')+1])+'\n\n'+'\n'.join(doc[doc.index('## 画面上的文字')+1:])+'\n')
def reports(p,dest,events,alerts,m,result):
    research=copy_evidence(p,dest)
    notes(dest,research,m,events)
    issues=doubts(p,dest,events,m)
    c=Counter(d['kind'] for d in events)
    flags=Counter(z for a in alerts for z in a['alerts'])
    result.update(issues=issues,counts=dict(c),flags=dict(flags),fonts=fontkey(),models=pins)
    speech=result['speech'];screen=result['screen'];media=result['media'];samples=result['samples']
    result['tools']={'python':sys.version.split()[0],'platform':platform.platform(),
        'ffmpeg':subprocess.check_output(['ffmpeg','-version'],text=True).splitlines()[0],
        'ass_encoder':subprocess.check_output([FF,'-version'],text=True).splitlines()[0]}
    for pkg in ['yt-dlp','parakeet-mlx','mlx-whisper','mlx','pysubs2','fonttools','silero-vad-lite','imageio-ffmpeg','Pillow']:
        try:result['tools'][pkg]=importlib.metadata.version(pkg)
        except importlib.metadata.PackageNotFoundError:pass
    jsonl(dest/'evidence/readability.jsonl',alerts)
    parts=list((p/'work/parts').glob('*/receipt.json'))
    pilots=[read(f) for f in sorted((p/'work/pilot').glob('*/result.json'))]
    result['runs']=dict(parts=len(parts),encoding_seconds=sum(read(t)['elapsed'] for t in parts) if parts else (result.get('export_seconds') or 0),
                        pilot_ms=[[q['start'],q['end']] for q in pilots],work_bytes=sum(f.stat().st_size for f in (p/'work').rglob('*') if f.is_file()))
    table(dest/'阅读提示.tsv','编号 时间 毫秒 中文每秒 原文每秒 提示'.split(),([d['id'],d['time'],d['ms'],d['zhCPS'],d['ruCPS'],'、'.join(d['alerts'])] for d in alerts))
    write(dest/'验收报告.json',result)
    lang='俄文' if m['language']=='ru' else '原文'
    version=result['version']
    overview=f"本版含 {c['dialogue']} 条对白，其中补入 {sum(d['id'].startswith('U') for d in events)} 条。另有 {c['screen']} 条画面翻译和 {c['note']} 条注释。"
    if result.get('guide'):
        overview+="可在[典故导览](典故导览.html)按主题检索。"
        if result['guide']['routes']:overview+=f"另有 {result['guide']['routes']} 条导读线索。"
    review=result['recheck']
    stats='、'.join(f"{k} {v} 处" for k,v in review['counts'].items()) or '没有列入逐项复核的疑点'
    overview+=(f"成片前逐项复核对白 {review['dialogue']} 处，画面 {review['visual']} 处。{stats}。"
               f"[疑点清单](疑点清单.md) 保留 {issues.get('对白',0)} 处对白和 {issues.get('画面',0)} 处上屏画面文字的疑问，"
               f"另有 B 类线索 {issues.get('画面部分可辨',0)} 处部分可辨，{issues.get('画面未辨',0)} 处仍未辨。"
               "可查阅[复核索引](复核索引.html)、[逐项记录](research/recheck.md)和[随片译注](随片译注.md)。")
    linesout=[f"# 《{m['title']}》{version} 验收报告",
        f"画面 {m['video']['width']} × {m['video']['height']}，{float(Fraction(m['video']['avg_frame_rate'])):.3f} 帧/秒，时长 {clock(m['video']['ms'])}。音轨 {clock(m['audio']['ms'])}，{m['audio']['channels']} 声道，{m['audio']['sample_rate']} Hz。两路源时长差 {m['audio']['ms']-m['video']['ms']} 毫秒，未伸缩声画。",
        '## 阅读与复查',
        '在浏览器中打开[观影索引](观影索引.html)，按中外文、时间或字幕编号检索，点击条目即可从本地 MP4 提前一秒回看。请将网页与 MP4 保存在同一文件夹。',
        overview,
        'MKV 可切换或关闭 ASS，默认双语完整版，内嵌三个字体子集。MP4 使用同一份完整版事件烧录。单独播放 ASS 时，播放器需要加载 subtitles/fonts 中的字体。三份 SRT 仅含对白，不带位置和颜色。',
        '## 识别和译校',
        f"初切 {speech['base_count']} 条，逐批绑定原稿、初译和独立审校，共 {speech['batches']} 批。与初切相比，{speech['changed']} 条原文经规范化比较后仍有文字差异，排除 {speech['skipped']} 条。原始识别候选的处理记录见 [reviews](evidence/reviews.jsonl)。",
        f"语音检测 {speech['vad']} 段，{speech['unresolved_vad']} 段未关联上屏对白，已逐项说明。两轮比对共有 {speech['extra']} 组词未与初切就近重合，其中 {speech['excluded']} 组未上屏。[覆盖记录](evidence/coverage.jsonl) 与 [额外候选](evidence/extra-review.jsonl) 可逐一回查。"]
    for k,v in speech.items():
        if isinstance(v,dict):
            linesout.append(f"- {k} · "+({'p':'Parakeet','w':'Whisper'}[v['engine']])+f"　{v['windows']} 个窗口，{v['tokens']} 个词项，记录耗时 {v['seconds']} 秒。")
    if speech['base']['engine']=='w':linesout.append('此配置仅用 Whisper，变更切分只能检查同一模型的稳定性。')
    linesout.extend([f"低分辨率逐帧分析 {screen['decoded']} 帧，精选 {screen['sampled']} 帧做本机 OCR，其中 {screen['frames_with_hits']} 帧有检测结果，共 {screen['hits']} 个框。[候选处理记录](evidence/screen/decisions.jsonl) 包含 {screen['decisions']} 帧。抽样最长间隔 {screen['biggest_gap_ms']} 毫秒。小字、运动模糊、手写与短暂闪现仍可能漏读。",
        '## 版面与速度',
        '逐条回读四份 ASS、三份 SRT，检查范围、字形、文字实测宽度及同屏区域。中文每秒 9 字、每行 16 字，原文每秒 17 字符、每行 42 字符为提醒值。中文半角按半字计。条目时长参考 0.84 至 7 秒，连续对白至少间隔 80 毫秒。',
        '、'.join(k+' '+str(v) for k,v in flags.items())+'。详见 [阅读提示](阅读提示.tsv)。没有列出的项目为零。',
        f'保留与画面同长的片头标题。会议抢话、长姓名和连续陈述中，部分{lang}读速较快，保留语气与原话，按实际字宽适配。双语观看以中文为主，逐字研读可参照对照稿。自动测量不能保证每一帧都不遮挡面部或道具。',
        '## 媒体验证'])
    for k in ['mkv','mp4']:
        v=media[k]
        x=v['video_pts'];a=v['audio_pts']
        counted=f"共解码 {v['decode']['frames']} 帧，" if 'frames' in v['decode'] else ''
        linesout.append(f"**{k.upper()}**　{v['video']} / {v['audio']}，{v['duration']} 秒，{v['bytes']/1e9:.3f} GB。音画全长解码通过，{counted}用时 {v['decode']['seconds']} 秒。逐一比较 {x['packets']} 个画面时间戳，最大偏差 {x['max_ms']} 毫秒。"+(f"原声包内容一致，{a['packets']} 个音频时间戳最大偏差 {a['max_ms']} 毫秒。" if a else '声音转为 AAC。'))
    if 'av1_temporal_delimiter' in media:
        linesout.append('MKV 封装省略了 AV1 时间单元分隔符。恢复分隔符后的视频流与原片 SHA-256 一致。对原片做反向处理后也与 MKV 视频流一致。')
    linesout+=['MKV 视频去封装后与原片内容一致。四轨字幕逐条提取核对起止、样式名和正文，三份字体附件逐字节核对通过。',
        f"硬字幕入点、出点共抽查 {len(result['entries'])} 个边界。时间戳和图像检测用于检查是否新增偏移。未逐句人工听校，也未全片核验口型。原始音画是否存在局部偏差仍以观看为准。",
        'IINA 静音实测四条软字幕轨的选择、关字幕和 MP4 打开成功。此项检查播放器状态，不据此认定全部显示效果。' if samples['iina'].get('ok') else 'IINA 实测未通过或未执行。'+samples['iina'].get('reason',''),
        '硬字幕抽帧　'+'　'.join(f'[{ss} 秒](stills/{ss}.jpg)' for ss in samples['times']),
        '## 复现',
        f"早期样片 {len(pilots)} 段。工作目录逻辑大小 {result['runs']['work_bytes']/1e9:.2f} GB，{('缓存 '+str(len(parts))+' 个编码分段，累计编码约') if parts else '本次封装和编码约'} {result['runs']['encoding_seconds']:.1f} 秒。各阶段可并行，缓存时长不含全部试错，不能直接相加为端到端工时。未记录峰值内存和模型用量。",
        '[机器报告](验收报告.json) 含模型与工具版本、实测时间戳和流摘要。[输入指纹](evidence/source.json) 与 [交付清单](files.json) 记录 SHA-256。清单不含自身。语音和画面原始证据保留在影片工作目录，移动交付文件夹后部分原帧链接会失效。']
    write(dest/'验收报告.md','\n\n'.join(linesout)+'\n')
