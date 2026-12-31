"""Place exactly one verified, independent viewing copy in Downloads."""
from pathlib import Path
import itertools,os,re,shutil,subprocess,sys,tempfile
from film import lock,read,sha,write

def candidates(folder,source,version):
    yield folder/source.name
    stem=f'{source.stem}-{version}'
    yield folder/(stem+'.mp4')
    for number in itertools.count(2):
        yield folder/f'{stem}-{number}.mp4'

def copy_verified(source,expected,version,folder):
    if source.is_symlink() or not source.is_file() or sha(source)!=expected:
        raise ValueError('交付的 MP4 与验收清单不符，未复制')
    folder.mkdir(parents=True,exist_ok=True)
    # Only expose a complete file. Link the temporary clone, never the master.
    with tempfile.TemporaryDirectory(prefix='.film-copy-',dir=folder) as scratch:
        tmp=Path(scratch)/'movie.mp4'
        for target in candidates(folder,source,version):
            if target.is_symlink():continue
            if target.exists():
                if (target.is_file() and not target.samefile(source)
                    and target.stat().st_size==source.stat().st_size and sha(target)==expected):
                    return target,False
                continue
            if not tmp.exists():
                if sys.platform!='darwin' or subprocess.call(['cp','-c',source,tmp],stderr=subprocess.DEVNULL):
                    shutil.copyfile(source,tmp)
                if tmp.samefile(source) or sha(tmp)!=expected:raise IOError('临时副本校验失败')
            try:os.link(tmp,target)
            except FileExistsError:continue
            tmp.unlink()
            if target.is_symlink() or target.samefile(source) or sha(target)!=expected:
                raise IOError('下载目录副本校验失败')
            return target,True

def deliver(p,version=None,folder=None):
    with lock(p,'download-copy'):
        base=(p/'deliveries').resolve(strict=True)
        path=(base/(f'v{version:03}' if version is not None else 'current')).resolve(strict=True)
        if path.parent!=base or not re.fullmatch(r'v[0-9]{3,}',path.name):
            raise ValueError('仅可复制已发布版本')
        menu=read(path/'files.json')
        report=path/'验收报告.json'
        if menu['version']!=path.name or sha(report)!=menu['sha256'][report.name]:
            raise ValueError('验收记录与发布清单不符')
        result=read(report)
        if result['version']!=path.name or result['manifest']!=sha(p/'manifest.json'):
            raise ValueError('影片或版本不匹配')
        names=[n for n in menu['sha256'] if Path(n).name==n and n.endswith('.mp4')]
        if len(names)!=1:raise ValueError('需要唯一的完整版 MP4')
        name=names[0]
        expected=menu['sha256'][name]
        decoded=result['media']['mp4']['decode']
        if not decoded['full'] or decoded['sha256']!=expected:raise ValueError('缺少全片解码记录')
        target,created=copy_verified(path/name,expected,path.name,folder or Path.home()/'Downloads')
        receipt=dict(version=path.name,file=target.name,bytes=target.stat().st_size,
                     sha256=expected,verified=True)
        write(p/'work/verify'/('downloads-'+path.name+'.json'),receipt)
        print('副本已复制并核验' if created else '已有相同副本，校验通过',target,expected)
        return target
