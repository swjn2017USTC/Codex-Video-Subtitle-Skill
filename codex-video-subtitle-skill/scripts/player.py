"""Silent, temporary test IINA instance. Skip if a user session is open."""
from film import *
import socket,tempfile
CLI='/Applications/IINA.app/Contents/MacOS/iina-cli'
def run(soft,hard,dest,start=424):
    if not Path(CLI).is_file() or not subprocess.call(['pgrep','-x','IINA'],stdout=subprocess.DEVNULL):
        return {'ok':False,'reason':'IINA 未安装或已有窗口，未操作已有会话'}
    with tempfile.TemporaryDirectory(prefix='film-',dir='/tmp') as d:
        ipc=d+'/mpv'
        subprocess.run([CLI,'--no-stdin','--mpv-pause=yes','--mpv-mute=yes','--mpv-audio=no','--mpv-ao=null','--mpv-keep-open=yes','--mpv-sub-auto=no','--mpv-resume-playback=no','--mpv-save-position-on-quit=no','--mpv-start='+str(start),'--mpv-input-ipc-server='+ipc,soft],check=True,timeout=12)
        for _ in range(120):
            if Path(ipc).exists():break
            time.sleep(.1)
        ours=subprocess.check_output(['pgrep','-xf','.*'+ipc+'.*'],text=True).strip().splitlines()
        sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);sock.settimeout(12)
        sock.connect(ipc)
        f=sock.makefile('r')
        index=0
        def call(*args):
            nonlocal index
            index+=1
            sock.sendall((json.dumps({'command':list(args),'request_id':index})+'\n').encode())
            for l in f:
                o=json.loads(l)
                if o.get('request_id')==index:
                    if o['error']!='success':raise ValueError([o['error'],args])
                    return o.get('data')
            raise EOFError
        get=lambda name:call('get_property',name)
        out={'ok':False,'tested':[]}
        def ready(path):
            last=None
            for _ in range(80):
                try:
                    actual=get('path')
                    if Path(actual).resolve()==path.resolve() and get('video-params'):return True
                    last=repr(actual)
                except (TypeError,ValueError) as exc:
                    last=str(exc)
                    # The CLI may create an idle IPC endpoint without enqueuing the file.
                    if _==14 and path==soft and get('idle-active') and not get('playlist-count'):
                        call('set_property','pause',True)
                        call('set_property','mute',True)
                        call('loadfile',str(soft),'replace')
                time.sleep(.15)
            raise RuntimeError(f'IINA 打开 {path} 超时，最后返回 {last}')
        try:
            assert ready(soft)
            call('set_property','pause',True)
            call('set_property','mute',True)
            data=[t for t in get('track-list') if t['type']=='sub' and not t.get('external')]
            assert len(data)==4
            out['default']=get('sid')
            def check(t):
                call('set_property','pause',True)
                call('seek',start,'absolute+exact')
                time.sleep(.45)
                try:text=get('sub-text')
                except ValueError:text=''
                return dict(text=text,pts=get('time-pos'),video=get('video-params')['w'])
            for t in data:
                call('set_property','sid',t['id'])
                assert get('sid')==t['id']
                out['tested'].append([t['title'],check(t['id'])])
            call('set_property','sid','no')
            assert get('sid') in ('no',False,None,0)
            out['tested'].append(['off',check('off')])
            if hard:
                call('loadfile',str(hard),'replace')
                assert ready(hard)
                assert not [t for t in get('track-list') if t['type']=='sub']
                out['tested'].append(['MP4',check('hard')])
            out['ok']=True
        finally:
            try:
                if get('path') in [str(soft),str(hard)]:call('quit')
            except Exception:pass
            sock.close()
            for pid in ours:
                command=subprocess.run(['ps','-p',pid,'-o','command='],capture_output=True,text=True).stdout
                if ipc in command and str(soft) in command and command.startswith('/Applications/IINA.app/Contents/MacOS/IINA '):
                    try:os.kill(int(pid),15)
                    except ProcessLookupError:pass
        return out
if __name__=='__main__':
    dest=Path(sys.argv[1]).resolve();dest.mkdir(exist_ok=True,parents=True)
    try:result=run(Path(sys.argv[2]).resolve(),Path(sys.argv[3]).resolve(),dest,float(sys.argv[4]))
    except Exception as e:
        import traceback
        traceback.print_exc()
        result={'ok':False,'reason':str(e)}
    write(dest/'result.json',result);print(result)
