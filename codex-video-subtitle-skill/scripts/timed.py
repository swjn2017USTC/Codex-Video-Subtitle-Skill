"""Keep the source presentation clock for non-zero starts and variable frame spacing."""
from film import media,subprocess,os,sys
from encode import space
from render import render,burncmd,muxcmd,FF

def command(m,v,a,out,hardware):
    cmd=burncmd(m,v,a,out)
    cmd.insert(cmd.index('-i'),'-copyts')
    k=cmd.index('-c:v')
    if hardware:
        cmd[k:cmd.index('-pix_fmt')]=['-c:v','h264_videotoolbox','-allow_sw','0','-q:v','76','-bf','0']
    # One tick per source unit. Do not regularise B frames or the shortened last frame.
    num,den=map(int,m['video']['time_base'].split('/'))
    assert num>0 and den>0
    cmd[k:k]=['-fps_mode','passthrough','-enc_time_base:v',f'{num}:{den}','-video_track_timescale',str(den)]
    if (hardware and sys.platform=='darwin' and os.environ.get('FILM_AV1_VT')=='1'
            and m['video'].get('codec_name')=='av1'):
        j=cmd.index('-i')
        cmd[j:j]=['-hwaccel','videotoolbox','-c:v','av1']
    return cmd
def export(p,dest,events):
    m,v,a=media(p)
    space(p,2**30+v.stat().st_size+a.stat().st_size)
    subs,font=render(events,dest/'subtitles',m)
    name=f"{m['title']}（{m['year']}）"
    soft,hard=[dest/(name+ext) for ext in ['.mkv','.mp4']]
    cmd=muxcmd(m,v,a,subs,font,soft)
    cmd.insert(cmd.index('-i'),'-copyts')
    subprocess.run(cmd,check=True,cwd=dest)
    hw=sys.platform=='darwin' and os.environ.get('FILM_CPU')!='1' and b'h264_videotoolbox' in subprocess.check_output([FF,'-hide_banner','-encoders'])
    for use_hw in ([True,False] if hw else [False]):
        log=p/'work'/('export-hardware.log' if use_hw else 'export-software.log')
        with log.open('wb') as f:
            result=subprocess.run(command(m,v,a,hard,use_hw),cwd=dest,stderr=f)
        if result.returncode and use_hw and log.stat().st_size<65536:
            print('hardware encoder unavailable, retrying with libx264',flush=True)
            continue
        result.check_returncode()
        data=log.read_text(errors='replace')
        assert not any(x in data for x in ['Glyph 0x','Error while','failed to load','Non-monotonic DTS']),log
        return soft,hard
    raise RuntimeError('no video output')
